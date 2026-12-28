/**
 * The sync engine end to end against a fake vault and a fake obsyncd.
 *
 * The fake server verifies every signature, every uploaded chunk's sid and
 * every posted version id, so these tests exercise the real transport, the
 * real crypto and the real version-id preimage. What is faked is Obsidian and
 * the socket, nothing else.
 */

import { strict as assert } from "node:assert";
import test from "node:test";
import { createRequire } from "node:module";
import { FakeTimers, KEYS, keys, outcomeWithin, rig } from "./fake.mjs";

const require = createRequire(import.meta.url);
const { Transport } = require("../build/transport.js");
const { SyncEngine, HEARTBEAT_MS, SCAN_MS, stopped } = require("../build/sync/engine.js");
const { pushDelete, pushFile } = require("../build/sync/push.js");
const { applyChange, assembleBytes, decodeRecordManifest, fetchRemoteOnly, remoteOnlyList, commonAncestor } = require("../build/sync/pull.js");
const c = require("../build/crypto.js");
const seal2 = require("../build/seal2.js");
const dm = require("../build/domainmap.js");

const enc = (text) => new TextEncoder().encode(text);
const deferred = () => { let resolve; const promise = new Promise((done) => { resolve = done; }); return { promise, resolve }; };

/**
 * What the server can READ of a request body: every field except the AES-GCM
 * ciphertext, which is opaque to it by construction.
 *
 * Scanning the ciphertext for a short word is not a test, it is a coin toss:
 * `manifest_ct` is base64 of a fresh random-nonce encryption, so a three
 * letter word like `vrk` turns up in it about once every 540 posted versions
 * (measured: 37 hits in 20 000 encryptions of one manifest). That is what
 * made this suite flake. The claim worth pinning is about the CLEAR fields —
 * ids, sizes, hashes — and it is exact.
 */
function clearFields(json) {
  if (json === null) return "";
  const parsed = JSON.parse(json);
  delete parsed.manifest_ct;
  return JSON.stringify(parsed);
}

/** Every manifest the server holds, decrypted the way another device reads it. */
async function postedPaths(server, k) {
  const paths = [];
  for (const frame of server.journal) {
    const json = new TextDecoder("utf-8", { fatal: true }).decode(await seal2.openRecord(
      k.manifestKey, 1, { generation: k.generation, domainId: KEYS.domainId, fileId: frame.file_id,
        parents: frame.parents, sids: frame.sids }, c.unbase64(frame.manifest_ct)));
    paths.push(JSON.parse(json).path);
  }
  return paths;
}

test("a push uploads ciphertext and posts a version the server recomputes", async () => {
  const { host, server, state, context, keys: k } = await rig();
  host.seed("Notes/Ideas.md", "# Ideas\nthe plaintext marker\n", 1000);
  const outcome = await pushFile(context, "Notes/Ideas.md");

  assert.equal(outcome.status, "pushed");
  assert.equal(server.chunks.size, 1);
  assert.deepEqual(server.vaultFiles().length, 1);
  const record = state.fileByPath("Notes/Ideas.md");
  assert.equal(record.versionId, outcome.versionId);
  assert.equal(record.size, 29);

  // Blind server: no chunk body, and no readable JSON field, carries the
  // plaintext or the path.
  for (const chunk of server.chunks.values()) {
    assert.equal(Buffer.from(chunk).includes("plaintext marker"), false);
  }
  for (const request of server.requests) {
    const clear = clearFields(request.json);
    assert.equal(clear.includes("Ideas"), false, request.target);
    assert.equal(clear.includes("Notes/"), false, request.target);
  }
  // And the path really is inside the ciphertext: the claim above is about
  // what the server can read, not about the path having gone missing.
  assert.deepEqual(await postedPaths(server, k), ["Notes/Ideas.md"]);
});

test("pushing an unchanged file posts nothing", async () => {
  const { host, server, context } = await rig();
  host.seed("a.md", "same", 1000);
  await pushFile(context, "a.md");
  const versions = server.journal.length;
  host.files.get("a.md").mtime = 2000;
  const second = await pushFile(context, "a.md");
  assert.equal(second.status, "unchanged");
  assert.equal(server.journal.length, versions);
});

test("a large file is chunked, and a resumed upload sends only what is missing", async () => {
  const { host, server, context } = await rig();
  const size = 12 << 20;
  const data = new Uint8Array(size);
  let x = 0x1234abcd;
  for (let i = 0; i < size; i++) {
    x ^= (x << 13) >>> 0;
    x >>>= 0;
    x ^= x >>> 17;
    x ^= (x << 5) >>> 0;
    x >>>= 0;
    data[i] = x & 0xff;
  }
  host.seed("big.bin", data, 1000);

  // Pretend a previous run uploaded the first chunk before dying.
  const { chunkStream, bytesSource } = require("../build/chunker.js");
  const first = (await chunkStream(bytesSource(data)).next()).value;
  const sealed = await seal2.encryptChunk2(context.domainKey, context, first);
  server.chunks.set(sealed.sid, sealed.ciphertext);

  await pushFile(context, "big.bin");
  const puts = server.requests.filter((request) => request.method === "PUT");
  assert.ok(server.chunks.size >= 2, "the file is more than one chunk");
  assert.equal(puts.length, server.chunks.size - 1, "the chunk already present was not re-sent");
});

test("a pull writes the other device's file and records its version", async () => {
  const { host, server, state, context, keys: k } = await rig();
  const frame = await server.publish({
    fileId: "11".repeat(16),
    path: "Notes/From iPhone.md",
    bytes: enc("written elsewhere\n"),
    mtime: 1757200001000,
    domainKey: k.domainKey,
    manifestKey: k.manifestKey,
  });
  assert.equal(await applyChange(context, frame), "applied");
  assert.equal(host.text("Notes/From iPhone.md"), "written elsewhere\n");
  assert.equal(state.fileByPath("Notes/From iPhone.md").versionId, frame.version_id);
  assert.equal(context.written.has("Notes/From iPhone.md:1757200001000:18"), true, "the write is echo-tagged");
});

test("a pull refuses content whose plaintext hash does not match its manifest", async () => {
  const { host, server, context, keys: k } = await rig();
  const frame = await server.publish({
    fileId: "12".repeat(16),
    path: "Notes/Tampered.md",
    bytes: enc("honest bytes\n"),
    mtime: 1757200001000,
    domainKey: k.domainKey,
    manifestKey: k.manifestKey,
  });
  // Swap the stored chunk for a different, correctly encrypted one: the
  // manifest's cid no longer matches, so the chunk must be refused.
  const other = await seal2.encryptChunk2(k.domainKey, { generation: k.generation, domainId: KEYS.domainId }, enc("substituted bytes\n"));
  server.chunks.set(frame.sids[0], other.ciphertext);
  await assert.rejects(() => applyChange(context, frame), { name: "Unwritable", reason: "chunk_authentication" });
  assert.equal(host.files.has("Notes/Tampered.md"), false, "nothing unverified reached the vault");
});

test("a manifest that lies about its plaintext hash is refused before the write", async () => {
  const { host, server, context, keys: k } = await rig();
  const content = enc("honest bytes\n");
  const { cid, sid, ciphertext } = await seal2.encryptChunk2(k.domainKey, { generation: k.generation, domainId: KEYS.domainId }, content);
  server.chunks.set(sid, ciphertext);
  const frame = await server.publishManifest({
    fileId: "17".repeat(16),
    manifest: {
      v: 1,
      path: "Notes/Lying.md",
      size: content.length,
      mtime: 1757200001000,
      domain: "0123456789abcdef0123456789abcdef",
      chunks: [{ sid, cid: c.hex(cid), len: content.length }],
      sha256: "00".repeat(32),
      deleted: false,
    },
    sids: [sid],
    parents: [],
    deviceId: "ffffffffffffffffffffffffffffffff",
    manifestKey: k.manifestKey,
    bytes: content.length,
  });
  await assert.rejects(() => applyChange(context, frame), /plaintext hash mismatch/);
  assert.equal(host.files.has("Notes/Lying.md"), false, "nothing unverified reached the vault");
});

test("an encrypted manifest for a path outside the vault is refused, and nothing is written", async () => {
  const { host, server, state, context, keys: k } = await rig();
  const fileId = "18".repeat(16);
  // The reviewer's mutant: a manifest this vault's key would decrypt happily,
  // naming a path two levels above the vault root.
  const frame = await server.publish({
    fileId,
    path: "../../outside-the-vault.md",
    bytes: enc("attacker bytes\n"),
    mtime: 1757200001000,
    domainKey: k.domainKey,
    manifestKey: k.manifestKey,
  });

  assert.equal(await applyChange(context, frame), "refused");
  assert.equal(host.files.size, 0, "not one byte reached a writer");
  assert.deepEqual(host.trashed, [], "and nothing was deleted either");
  assert.deepEqual(Object.keys(state.data.files), [], "the version was not recorded");
  assert.deepEqual(Object.keys(state.data.remoteOnly), []);
  assert.ok(
    host.logs.some((line) => line.includes(`decision=refused reason=path_dot_segment file=${fileId}`)),
    `the refusal names the file id and the rule: ${host.logs.join(" | ")}`,
  );
  assert.match(host.notices.join(" "), /skipped a change from .+: it was damaged or named a file this device cannot write/);
});

test("every escaping, hidden or malformed manifest path is refused the same way", async () => {
  const cases = [
    ["/etc/obsync-escape.md", "path_absolute"],
    ["a/../../b.md", "path_dot_segment"],
    [".obsidian/plugins/obsync/main.js", "path_hidden_segment"],
    [".obsidian/plugins/obsync/data.json", "path_hidden_segment"],
    ["Notes/pass\u0000wd.md", "path_control_character"],
    ["..\\..\\Windows\\evil.md", "path_backslash"],
    ["C:/Windows/evil.md", "path_drive_letter"],
    ["", "path_empty"],
    ["Notes//Ideas.md", "path_empty_segment"],
  ];
  const { host, server, context, keys: k } = await rig();
  for (const [index, [path, reason]] of cases.entries()) {
    const fileId = String(index).padStart(2, "0").repeat(16);
    const frame = await server.publish({
      fileId,
      path,
      bytes: enc(`payload ${index}\n`),
      mtime: 1757200001000,
      domainKey: k.domainKey,
      manifestKey: k.manifestKey,
    });
    assert.equal(await applyChange(context, frame), "refused", path);
    assert.ok(
      host.logs.some((line) => line.includes(`reason=${reason} file=${fileId}`)),
      `${path} should be refused as ${reason}: ${host.logs.join(" | ")}`,
    );
  }
  assert.equal(host.files.size, 0, "none of them reached the vault");
  assert.equal(host.notices.length, cases.length, "each hostile file is reported once");
});

test("a refused file is reported once, however many versions it sends", async () => {
  const { host, server, context, keys: k } = await rig();
  const fileId = "19".repeat(16);
  for (let attempt = 0; attempt < 3; attempt++) {
    const frame = await server.publish({
      fileId,
      path: ".obsidian/plugins/obsync/main.js",
      bytes: enc(`attempt ${attempt}\n`),
      mtime: 1757200001000 + attempt,
      domainKey: k.domainKey,
      manifestKey: k.manifestKey,
    });
    assert.equal(await applyChange(context, frame), "refused");
  }
  assert.equal(host.notices.length, 1, "one notice per file, not per version");
  assert.equal(
    host.logs.filter((line) => line.includes("decision=refused")).length,
    3,
    "every refusal is still logged",
  );
});

test("a manifest whose fields are the wrong shape is refused before a chunk is fetched", async () => {
  const { host, server, context, keys: k } = await rig();
  const content = enc("honest bytes\n");
  const { cid, sid, ciphertext } = await seal2.encryptChunk2(k.domainKey, { generation: k.generation, domainId: KEYS.domainId }, content);
  server.chunks.set(sid, ciphertext);
  const frame = await server.publishManifest({
    fileId: "1a".repeat(16),
    manifest: {
      v: 1,
      path: "Notes/Malformed.md",
      size: "quite large",
      mtime: 1757200001000,
      domain: "0123456789abcdef0123456789abcdef",
      chunks: [{ sid, cid: c.hex(cid), len: content.length }],
      sha256: "",
      deleted: false,
    },
    sids: [sid],
    parents: [],
    deviceId: "ffffffffffffffffffffffffffffffff",
    manifestKey: k.manifestKey,
    bytes: content.length,
  });

  assert.equal(await applyChange(context, frame), "refused");
  assert.ok(host.logs.some((line) => line.includes("reason=size file=1a1a")), host.logs.join(" | "));
  assert.equal(host.files.has("Notes/Malformed.md"), false);
  assert.equal(
    server.requests.some((request) => request.target.startsWith("/v1/chunks/get")),
    false,
    "the shape is checked before any chunk is downloaded",
  );
});

test("our own versions are dropped on the way back down the feed", async () => {
  const { host, server, context } = await rig();
  host.seed("echo.md", "mine", 1000);
  const outcome = await pushFile(context, "echo.md");
  context.authored.add(outcome.versionId);
  const frame = server.journal[server.journal.length - 1];

  assert.equal(await applyChange(context, frame), "echo");
  assert.equal(context.authored.has(outcome.versionId), false, "the echo is consumed once");
  // Even without the authored set, the device id alone stops it.
  assert.equal(await applyChange(context, frame), "echo");
});

test("a tombstone deletes locally", async () => {
  const { host, server, state, context, keys: k } = await rig();
  const created = await server.publish({
    fileId: "13".repeat(16),
    path: "Notes/Doomed.md",
    bytes: enc("bye\n"),
    mtime: 1757200001000,
    domainKey: k.domainKey,
    manifestKey: k.manifestKey,
  });
  await applyChange(context, created);
  const tombstone = await server.publishTombstone({
    fileId: "13".repeat(16),
    path: "Notes/Doomed.md",
    manifestKey: k.manifestKey,
    parents: [created.version_id],
  });
  assert.equal(await applyChange(context, tombstone), "deleted");
  // The note, and then the folder it was the last thing in. No device ever
  // published a record for `Notes`, so nothing will ever tombstone it and the
  // note leaving is the only signal there is (issue #104, `pruneEmptyParents`).
  assert.deepEqual(host.trashed, ["Notes/Doomed.md", "Notes"]);
  assert.equal(state.fileByPath("Notes/Doomed.md"), undefined);
});

/**
 * DELETE VERSUS EDIT KEEPS BOTH, and a deletion is the one change that keeps
 * nothing (`docs/architecture.md`, section 4).
 *
 * A tombstone says the file was deleted on ANOTHER device. It says nothing
 * about what this one has written since, and the file standing here may hold
 * bytes no version holds -- typed while Obsidian was closed, or while this
 * folder was outside the selection, which a widening then replays the whole
 * feed against. Three placements below: the file has moved under its record,
 * the tombstone forks from the version this device holds, and a save lands
 * inside the removal itself.
 */
const doomed = async (options) => {
  const r = await rig(options);
  const created = await r.server.publish({
    fileId: "13".repeat(16),
    path: "Notes/Doomed.md",
    bytes: enc("bye\n"),
    mtime: 1757200001000,
    domainKey: r.keys.domainKey,
    manifestKey: r.keys.manifestKey,
  });
  await applyChange(r.context, created);
  return { ...r, created };
};

test("a tombstone does not take an edit this device never published", async () => {
  const { host, state, server, context, keys: k, created } = await doomed();
  // Typed while nothing was watching: the record still describes the version
  // above, and the push that would carry these bytes has not run.
  host.seed("Notes/Doomed.md", "TYPED WHILE CLOSED SENTINEL\n", 1757200009000);
  const tombstone = await server.publishTombstone({
    fileId: "13".repeat(16),
    path: "Notes/Doomed.md",
    manifestKey: k.manifestKey,
    parents: [created.version_id],
  });

  assert.equal(await applyChange(context, tombstone), "skipped");

  assert.deepEqual(host.trashed, [], "a file holding bytes that exist nowhere else was deleted");
  assert.equal(host.text("Notes/Doomed.md"), "TYPED WHILE CLOSED SENTINEL\n");
  assert.ok(state.fileByPath("Notes/Doomed.md"), "the record was dropped, so nothing will publish those bytes");
  assert.ok(
    host.logs.some((line) => line.includes("path_class=tombstone decision=local_edit_kept reason=local_edit")),
    host.logs.filter((line) => line.startsWith("pull")).join(" | "),
  );
  // COMPOSED BEHAVIOUR (#106 meeting #98). Keeping the bytes is no longer
  // the whole answer: they are published again under the SAME file id, so
  // the note returns on every device instead of waiting for the next push.
  // The weaker "did not delete" notice is what a revive that could not
  // reach the server falls back to, and the test below is that side.
  assert.deepEqual(host.notices, [], "a settled deletion needs no notice (#178)");
  assert.ok(
    host.logs.some((line) => line.includes("decision=local_edit_kept reason=local_edit published=pushed")),
    host.logs.filter((line) => line.startsWith("pull")).join(" | "),
  );
});

test("a tombstone whose revive cannot publish keeps the file and says only that", async () => {
  const { host, state, server, context, keys: k, created } = await doomed();
  host.seed("Notes/Doomed.md", "TYPED WHILE CLOSED SENTINEL\n", 1757200009000);
  // The note is still being written when the tombstone arrives, so the
  // revive's own end-of-read guard abandons it (issue #99). Nothing was
  // published, so the notice must not claim the note is back everywhere --
  // it says the true, weaker thing, and the next push carries the bytes.
  const realRead = host.read.bind(host);
  host.read = async (path) => {
    const bytes = await realRead(path);
    host.seed(path, "TYPED WHILE CLOSED SENTINEL, AND STILL TYPING\n", 1757200010000);
    return bytes;
  };
  const tombstone = await server.publishTombstone({
    fileId: "13".repeat(16),
    path: "Notes/Doomed.md",
    manifestKey: k.manifestKey,
    parents: [created.version_id],
  });

  assert.equal(await applyChange(context, tombstone), "skipped");

  assert.deepEqual(host.trashed, [], "a file holding bytes that exist nowhere else was deleted");
  assert.ok(state.fileByPath("Notes/Doomed.md"), "the record was dropped, so nothing will publish those bytes");
  assert.ok(
    host.logs.some((line) => line.includes("decision=local_edit_kept reason=local_edit published=growing")),
    host.logs.filter((line) => line.startsWith("pull")).join(" | "),
  );
  assert.match(host.notices.join(" "), /kept "Doomed": .+ deleted it without having seen the changes made here, so they are sent again/);
  assert.doesNotMatch(
    host.notices.join(" "),
    /published again/,
    "the user was told the note is back on every device when nothing was published",
  );
});

test("a tombstone that forks from the version this device holds is one side of a fork", async () => {
  const { host, state, server, context, keys: k, created } = await doomed();
  // Published from here, so the record moves on: the tombstone below is a
  // sibling of that version, not its descendant, which is what a replayed
  // feed hands a device that edited after the deletion it never saw.
  host.seed("Notes/Doomed.md", "PUBLISHED FROM HERE SENTINEL\n", 1757200009000);
  await pushFile(context, "Notes/Doomed.md");
  const tombstone = await server.publishTombstone({
    fileId: "13".repeat(16),
    path: "Notes/Doomed.md",
    manifestKey: k.manifestKey,
    parents: [created.version_id],
  });

  assert.equal(await applyChange(context, tombstone), "skipped");

  assert.deepEqual(host.trashed, [], "a version newer than the deletion was deleted by it");
  assert.equal(host.text("Notes/Doomed.md"), "PUBLISHED FROM HERE SENTINEL\n");
  assert.ok(state.fileByPath("Notes/Doomed.md"));
  assert.ok(
    host.logs.some((line) => line.includes("path_class=tombstone decision=local_edit_kept reason=delete_vs_edit")),
    host.logs.filter((line) => line.startsWith("pull")).join(" | "),
  );
  // And the notice says what happened (issue #173): the version here is
  // already on the server, so there is nothing "not uploaded yet" to upload.
  assert.deepEqual(host.notices, [], "the edit wins and the deletion moves to history (#178)");
  assert.equal(server.files.get(created.file_id).heads.length, 1);
});

test("a save landing between the tombstone's check and its removal is kept", async () => {
  const { host, state, server, context, keys: k, created } = await doomed();
  const stat = host.stat.bind(host);
  let asked = 0;
  host.stat = async (path) => {
    const answer = await stat(path);
    // The first answer is the check's, and the save lands right after it: the
    // file the removal then names is not the file that was checked.
    if (path === "Notes/Doomed.md" && ++asked === 1) return answer;
    if (path === "Notes/Doomed.md") return { ...answer, mtime: 1757200009000, size: 99 };
    return answer;
  };
  const tombstone = await server.publishTombstone({
    fileId: "13".repeat(16),
    path: "Notes/Doomed.md",
    manifestKey: k.manifestKey,
    parents: [created.version_id],
  });

  assert.equal(await applyChange(context, tombstone), "skipped");

  assert.deepEqual(host.trashed, [], "the removal was not bound to the bytes it was told to remove");
  assert.ok(state.fileByPath("Notes/Doomed.md"), "the record was dropped for a file that is still there");
  assert.ok(
    host.logs.some((line) => line.includes("decision=local_edit_kept reason=source_changed_in_trash")),
    host.logs.filter((line) => line.startsWith("pull")).join(" | "),
  );
});

test("a host that cannot bind a removal still applies the deletion", async () => {
  for (const options of [{ isMobile: true }, undefined]) {
    const { host, state, server, context, keys: k, created } = await doomed(options);
    if (options === undefined) {
      // A desktop whose filesystem refuses the hold or the move answers
      // `unheld`: nothing was removed, and the deletion must still apply
      // rather than be dropped by a feed that never delivers it again.
      const trash = host.trash.bind(host);
      host.trash = async (path, expect) => (expect === undefined ? await trash(path) : "unheld");
    }
    const tombstone = await server.publishTombstone({
      fileId: "13".repeat(16),
      path: "Notes/Doomed.md",
      manifestKey: k.manifestKey,
      parents: [created.version_id],
    });

    assert.equal(await applyChange(context, tombstone), "deleted");

    // THE EMPTY PARENT GOES WITH IT (issue #104). A folder this device holds no
    // record for exists only to hold the file that is leaving, and nothing will
    // ever tombstone it, so the pull path takes it once the last file under it
    // is gone. A vault that has finished a startup reconciliation has a record
    // for every folder and the walk stops at the first one, which is why a
    // folder on a real device goes only by its own tombstone.
    assert.deepEqual(host.trashed, ["Notes/Doomed.md", "Notes"], JSON.stringify(options));
    assert.equal(state.fileByPath("Notes/Doomed.md"), undefined);
  }
});

test("a delete pushes a tombstone with no sids", async () => {
  const { host, server, state, context } = await rig();
  host.seed("gone.md", "content", 1000);
  await pushFile(context, "gone.md");
  host.files.delete("gone.md");
  const outcome = await pushDelete(context, "gone.md");
  assert.ok(outcome);
  const frame = server.journal[server.journal.length - 1];
  assert.equal(frame.deleted, true);
  assert.deepEqual(frame.sids, []);
  assert.equal(state.fileByPath("gone.md"), undefined);
});

test("a policy ceiling makes a file remote-only, and a fetch overrides it", async () => {
  const { host, server, state, context, keys: k } = await rig({
    isMobile: true,
    policy: { perFileMaxBytes: 16, totalBudgetBytes: 0 },
  });
  const frame = await server.publish({
    fileId: "14".repeat(16),
    path: "Attachments/large.bin",
    bytes: enc("this payload is larger than sixteen bytes"),
    mtime: 1757200001000,
    domainKey: k.domainKey,
    manifestKey: k.manifestKey,
  });
  assert.equal(await applyChange(context, frame), "remote_only");
  assert.equal(host.files.has("Attachments/large.bin"), false);
  assert.deepEqual(state.data.remoteOnly["14".repeat(16)], { path: "Attachments/large.bin", size: 41 });

  const listed = remoteOnlyList(context);
  assert.equal(listed.length, 1);
  assert.match(listed[0].why, /per-file ceiling/);

  const path = await fetchRemoteOnly(context, "14".repeat(16));
  assert.equal(path, "Attachments/large.bin");
  assert.equal(host.text("Attachments/large.bin"), "this payload is larger than sixteen bytes");
  assert.equal(state.data.remoteOnly["14".repeat(16)], undefined, "it is no longer remote-only");
});

test("a total budget also holds files back", async () => {
  const { server, context, keys: k } = await rig({
    isMobile: true,
    policy: { perFileMaxBytes: 0, totalBudgetBytes: 8 },
  });
  const frame = await server.publish({
    fileId: "15".repeat(16),
    path: "big.txt",
    bytes: enc("nine bytes"),
    mtime: 1757200001000,
    domainKey: k.domainKey,
    manifestKey: k.manifestKey,
  });
  assert.equal(await applyChange(context, frame), "remote_only");
  assert.match(remoteOnlyList(context)[0].why, /total budget/);
});

test("concurrent edits with a common ancestor merge, keeping both", async () => {
  const { host, server, state, context, keys: k } = await rig();
  host.seed("Notes/Shared.md", "one\ntwo\nthree\n", 1000);
  const base = await pushFile(context, "Notes/Shared.md");

  // The other device edits the last line from the same base.
  const theirs = await server.publish({
    fileId: base.fileId,
    path: "Notes/Shared.md",
    bytes: enc("one\ntwo\nTHREE\n"),
    mtime: 1757200002000,
    domainKey: k.domainKey,
    manifestKey: k.manifestKey,
    parents: [base.versionId],
  });
  // We edit the first line locally, without seeing theirs.
  host.seed("Notes/Shared.md", "ONE\ntwo\nthree\n", 2000);
  const mine = await pushFile(context, "Notes/Shared.md");
  assert.equal(mine.ack.conflicted, true, "the server keeps both heads");

  const head = server.journal.find((frame) => frame.version_id === theirs.version_id);
  const result = await applyChange(context, { ...head, conflicted: true });
  assert.equal(result, "merged");
  assert.equal(host.text("Notes/Shared.md"), "ONE\ntwo\nTHREE\n");
  assert.match(host.notices.join(" "), /combined your edits to "Shared" with/);

  const merged = server.journal[server.journal.length - 1];
  assert.deepEqual([...merged.parents].sort(), [mine.versionId, theirs.version_id].sort());
  assert.equal(state.fileByPath("Notes/Shared.md").versionId, merged.version_id);
});

/**
 * A fork of one note that does not merge: this device's version and another
 * device's, with the ORDER of their ids chosen. The ids are hashes over a
 * fresh nonce, so a fork is drawn until it has the order a test needs; each
 * draw is even odds, and 64 misses in a row is not a thing that happens.
 */
async function forkOf(path, base, mine, theirs, lower) {
  for (let draw = 0; draw < 64; draw++) {
    const r = await rig();
    r.host.seed(path, base, 1000);
    const first = await pushFile(r.context, path);
    const other = await r.server.publish({
      fileId: first.fileId, path, bytes: typeof theirs === "string" ? enc(theirs) : theirs, mtime: 1757200002000,
      domainKey: r.keys.domainKey, manifestKey: r.keys.manifestKey, parents: [first.versionId],
    });
    r.host.seed(path, mine, 2000);
    const ours = await pushFile(r.context, path);
    if ((ours.versionId < other.version_id) === (lower === "ours")) {
      const head = r.server.journal.find((frame) => frame.version_id === other.version_id);
      return { r, fileId: first.fileId, ours, theirs: other, head: { ...head, conflicted: true } };
    }
  }
  throw new Error("no fork with that order in 64 draws");
}

/** The version that closed a fork: both heads as parents, one head's chunks. */
const closing = (server, fileId) => server.files.get(fileId).versions.find((version) => version.parents.length === 2);

/**
 * Overlapping edits do not merge, and are settled by rule (issue #135): the
 * lower version id keeps the note on every device, the other is ONE copy on
 * every device, and one version naming both closes the fork. Both vantage
 * points, because a rule that holds from one side is not a rule.
 */
test("two devices replacing the same line keep both texts in one note, without a copy (#339)", async () => {
  const { mergeText } = require("../build/sync/conflict.js");
  for (const lower of ["ours", "theirs"]) {
    const { r, fileId, head } = await forkOf("Notes/Clash.md", "original line\n", "my line\n", "their line\n", lower);
    assert.equal(await applyChange(r.context, head), "merged");
    assert.equal(r.host.text("Notes/Clash.md"), mergeText("original line\n", "my line\n", "their line\n"));
    assert.ok(r.host.text("Notes/Clash.md").includes("my"), "this device's word is in the note");
    assert.deepEqual([...r.host.files.keys()].filter((path) => path.includes("conflict from")), []);
    assert.equal(r.server.files.get(fileId).heads.length, 1, "the fork was left open");
  }
});

// Text merges (#339): a NUL byte makes these edits content with no merge,
// which the rule below still settles.
test("edits that do not merge: the lower id, this device's, keeps the note and the other is one copy", async () => {
  const { r, fileId, ours, theirs, head } = await forkOf("Notes/Clash.md", "original line\n", "my line\0\n", "their line\0\n", "ours");

  assert.equal(await applyChange(r.context, head), "skipped");
  assert.equal(r.host.text("Notes/Clash.md"), "my line\0\n", "our edit is untouched");
  const copy = [...r.host.files.keys()].filter((path) => path.includes("conflict from"));
  assert.equal(copy.length, 1, JSON.stringify(copy));
  assert.match(copy[0], /^Notes\/Clash \(conflict from iPhone, \d{4}-\d{2}-\d{2} \d{4} UTC, [0-9a-f]{6}\)\.md$/);
  assert.equal(r.host.text(copy[0]), "their line\0\n");
  const closed = closing(r.server, fileId);
  assert.deepEqual([...closed.parents].sort(), [ours.versionId, theirs.version_id].sort());
  assert.deepEqual(closed.sids, r.server.files.get(fileId).versions.find((v) => v.version_id === ours.versionId).sids);
  assert.deepEqual(r.server.files.get(fileId).heads, [closed.version_id], "the fork was left open");
  assert.equal(r.state.fileByPath("Notes/Clash.md").versionId, closed.version_id);
  assert.match(r.host.notices.join(" "), /kept both versions/);
});

test("edits that do not merge: the lower id, the other device's, takes the note and this device's is one copy", async () => {
  const { r, fileId, theirs, head } = await forkOf("Notes/Clash.md", "original line\n", "my line\0\n", "their line\0\n", "theirs");

  assert.equal(await applyChange(r.context, head), "applied");
  assert.equal(r.host.text("Notes/Clash.md"), "their line\0\n");
  const copy = [...r.host.files.keys()].filter((path) => path.includes("conflict from"));
  assert.equal(copy.length, 1, JSON.stringify(copy));
  assert.match(copy[0], /^Notes\/Clash \(conflict from this device, /);
  assert.equal(r.host.text(copy[0]), "my line\0\n", "this device's edit is not in its copy");
  const closed = closing(r.server, fileId);
  assert.deepEqual(closed.sids, theirs.sids);
  assert.deepEqual(r.server.files.get(fileId).heads, [closed.version_id], "the fork was left open");
  assert.equal(r.state.fileByPath("Notes/Clash.md").versionId, closed.version_id);
});

test("a binary conflict is never merged", async () => {
  const bytes = (last) => Uint8Array.from([0x89, 0x50, 0x4e, 0x47, 0x00, last]);
  for (const lower of ["ours", "theirs"]) {
    const { r, head } = await forkOf("image.png", bytes(1), bytes(3), bytes(2), lower);
    assert.equal(await applyChange(r.context, head), lower === "ours" ? "skipped" : "applied");
    assert.ok(!r.host.logs.some((line) => line.includes("decision=merged")), "a binary file was merged");
    const copy = [...r.host.files.keys()].filter((path) => path.startsWith("image (conflict from "));
    assert.equal(copy.length, 1);
    assert.deepEqual(
      [[...r.host.files.get("image.png").bytes], [...r.host.files.get(copy[0]).bytes]],
      lower === "ours" ? [[...bytes(3)], [...bytes(2)]] : [[...bytes(2)], [...bytes(3)]],
    );
  }
});

test("a conflict copy whose version is already posted is still written when sync stops meanwhile (#196)", async () => {
  // The copy's version goes to the server BEFORE its bytes are downloaded
  // here (`keepLost`), so a stop between the two must not leave a copy every
  // other device has and this one does not: that download is not a stop's to end.
  const bytes = (last) => Uint8Array.from([0x89, 0x50, 0x4e, 0x47, 0x00, last]);
  const { r, fileId, ours, theirs, head } = await forkOf("image.png", bytes(1), bytes(3), bytes(2), "ours");
  const halt = new AbortController();
  const post = r.transport.postVersion.bind(r.transport), get = r.transport.getChunk.bind(r.transport);
  const events = [], before = r.server.journal.length;
  r.transport.postVersion = async (id, version) => {
    assert.notEqual(id, fileId, "the original fork must stay open for retry");
    const receipt = await post(id, version);
    assert.equal(receipt.outcome, "ok");
    assert.equal(receipt.value.version_id, version.version_id);
    assert.deepEqual(r.server.files.get(id).heads, [version.version_id]);
    assert.equal(r.host.files.size, 1);
    events.push("posted");
    halt.abort();
    return receipt;
  };
  r.transport.getChunk = async (sid, ...args) => {
    assert.equal(halt.signal.aborted, true);
    assert.deepEqual([sid], theirs.sids);
    events.push("download");
    return get(sid, ...args);
  };
  await assert.rejects(applyChange({ ...r.context, signal: halt.signal }, head), stopped);
  assert.deepEqual(events, ["posted", "download"]);
  assert.equal(r.server.journal.length, before + 1);
  const posted = r.server.journal.at(-1);
  const copy = [...r.host.files.keys()].filter((path) => path.startsWith("image (conflict from "));
  assert.equal(copy.length, 1, JSON.stringify([...r.host.files.keys()]));
  assert.deepEqual([...r.host.files.get(copy[0]).bytes], [...bytes(2)]);
  assert.deepEqual([...r.host.files.get("image.png").bytes], [...bytes(3)]);
  const reloaded = await r.reload();
  assert.equal(reloaded.fileByPath(copy[0])?.fileId, posted.file_id);
  assert.equal(reloaded.fileByPath(copy[0])?.versionId, posted.version_id);
  assert.equal(reloaded.fileByPath("image.png")?.versionId, ours.versionId);
  assert.deepEqual([...r.server.files.get(fileId).heads].sort(), [ours.versionId, theirs.version_id].sort());
});

test("a stop before the conflict copy is posted leaves both heads for retry (#196)", () =>
  stopBeforeCopy("before apply"));

test("a stop during the conflict copy lookup prevents the post and keeps both heads (#196)", () =>
  stopBeforeCopy("during lookup"));

async function stopBeforeCopy(when) {
  const { r, fileId, ours, theirs, head } = await forkOf("image.png", "base", "mine\0", "peer\0", "ours");
  const halt = new AbortController(), before = r.server.journal.length;
  const stat = r.host.stat.bind(r.host);
  let lookups = 0, posts = 0, downloads = 0;
  r.host.stat = async (path) => {
    const entry = await stat(path);
    if (path.startsWith("image (conflict from ")) {
      assert.equal(entry, null);
      lookups++;
      halt.abort();
    }
    return entry;
  };
  r.transport.postVersion = async () => { posts++; assert.fail("posted after stop"); };
  r.transport.getChunk = async () => { downloads++; assert.fail("downloaded after stop"); };
  if (when === "before apply") halt.abort();
  await assert.rejects(applyChange({ ...r.context, signal: halt.signal }, head), stopped);
  assert.equal(lookups, when === "during lookup" ? 1 : 0);
  assert.deepEqual([posts, downloads], [0, 0]);
  assert.equal(r.server.journal.length, before);
  assert.equal(r.host.files.size, 1);
  assert.equal(r.host.text("image.png"), "mine\0");
  assert.equal(r.state.fileByPath("image.png").versionId, ours.versionId);
  assert.deepEqual([...r.server.files.get(fileId).heads].sort(), [ours.versionId, theirs.version_id].sort());
}

/**
 * The fake server, wrapped so it spends nonces exactly as obsyncd does and
 * loses one answer. `before` loses the request instead, so the server never
 * saw it: the two together are the whole ambiguity a lost answer creates.
 * `meanwhile` is what happens on this device while the loss is being settled
 * -- it runs once, before the first request after the loss.
 */
function lossy(server, host, state, { target, before = false, meanwhile = null }) {
  const spent = new Set();
  let lost = false;
  return new Transport({
    request: async (request) => {
      if (lost && meanwhile !== null) {
        const run = meanwhile;
        meanwhile = null;
        await run();
      }
      const nonce = request.headers["X-Obsync-Nonce"];
      if (nonce !== undefined) {
        if (spent.has(nonce)) {
          return {
            status: 401,
            headers: {},
            text: JSON.stringify({ error: "replayed_nonce", detail: "seen within 600 s" }),
            arrayBuffer: new ArrayBuffer(0),
          };
        }
        spent.add(nonce);
      }
      const losing = !lost && request.url.endsWith(target);
      if (losing && before) {
        lost = true;
        throw new Error("the request never arrived");
      }
      const response = await server.request(request);
      if (losing) {
        lost = true;
        throw new Error("the answer was lost");
      }
      return response;
    },
    serverUrl: () => state.data.serverUrl,
    device: () => ({ id: KEYS.deviceId, secret: Uint8Array.from(Buffer.from(KEYS.deviceSecret, "hex")) }),
    edgeHeaders: () => [],
    now: () => host.clock,
    sleep: async () => undefined,
    maxAttempts: 2,
    log: (line) => host.logs.push(line),
  });
}

test("a version post the server accepted but never acknowledged stores one version", async () => {
  const { host, server, state, context } = await rig();
  const lossyContext = { ...context, transport: lossy(server, host, state, { target: "/versions" }) };
  host.seed("Notes/Lost.md", "one line\n", 1000);

  const outcome = await pushFile(lossyContext, "Notes/Lost.md");

  assert.equal(outcome.status, "pushed");
  const file = server.files.get(outcome.fileId);
  assert.equal(file.versions.length, 1);
  assert.deepEqual(file.heads, [outcome.versionId], "it did not fork the file");
  assert.equal(
    posts(server, outcome.fileId),
    1,
    "the answer was read back, not bought with a second write and a second nonce",
  );
  assert.equal(
    host.logs.some((line) => line.includes("status=401") || line.includes("replayed_nonce")),
    false,
    "no refusal this device manufactured for itself",
  );
  assert.ok(host.logs.some((line) => line.includes("decision=reconciled") && line.includes("committed=true")));
});

/** How many version posts of `fileId` the server actually received. */
function posts(server, fileId) {
  return server.requests.filter(
    (request) => request.method === "POST" && request.target === `/v1/files/${fileId}/versions`,
  ).length;
}

test("a version post that never arrived is posted again under a fresh signature", async () => {
  const { host, server, state, context } = await rig();
  const lossyContext = { ...context, transport: lossy(server, host, state, { target: "/versions", before: true }) };
  host.seed("Notes/Never.md", "one line\n", 1000);

  const outcome = await pushFile(lossyContext, "Notes/Never.md");

  assert.equal(outcome.status, "pushed");
  assert.equal(server.files.get(outcome.fileId).versions.length, 1);
  assert.equal(posts(server, outcome.fileId), 1, "the server saw the post exactly once: the re-post");
  assert.ok(host.logs.some((line) => line.includes("decision=reconciled") && line.includes("committed=false")));
  assert.equal(host.logs.some((line) => line.includes("status=401")), false);
});

/**
 * A DELETION WHOSE FIRST SEND WAS LOST IS DECIDED AGAIN BEFORE IT IS SENT
 * AGAIN (issue #173). Settling a lost answer reads the file back with retries
 * -- 45 seconds of them in the battery -- and the note can come back in that
 * time: restored here, or rewritten by another device's change pulled in the
 * meantime. The re-send used to go out on the first send's word, deleting a
 * note that was back and forking its file on the server for good.
 */
async function lostDeletion(path, meanwhile) {
  const r = await rig();
  r.host.seed(path, "one line\n", 1000);
  const created = await pushFile(r.context, path);
  r.host.files.delete(path);
  const transport = lossy(r.server, r.host, r.state, { target: "/versions", before: true, meanwhile: () => meanwhile(r, created) });
  const outcome = await pushDelete({ ...r.context, transport }, path);
  return { ...r, created, outcome };
}

test("a lost deletion is sent again only while the note is still gone", async () => {
  const { host, server, state, created, outcome } = await lostDeletion("Notes/Gone.md", async () => undefined);

  assert.ok(outcome, "a deletion that is still true was dropped");
  assert.equal(posts(server, created.fileId), 2, "the create and the one re-send");
  assert.equal(server.journal.at(-1).deleted, true);
  assert.equal(state.fileByPath("Notes/Gone.md"), undefined);
  assert.ok(host.logs.includes(`push path_class=tombstone decision=resent reason=still_gone file=${created.fileId} age_ms=0`), host.logs.join(" | "));
});

test("a lost deletion is not sent again once the note is back on the disk", async () => {
  const { host, server, state, created, outcome } = await lostDeletion("Notes/Back.md", async ({ host }) => {
    host.seed("Notes/Back.md", "one line\n", 1000);
  });

  assert.equal(outcome, null, "a stale deletion was sent for a note that is back");
  assert.equal(posts(server, created.fileId), 1, "the deletion was re-sent");
  assert.deepEqual(server.files.get(created.fileId).heads, [created.versionId]);
  assert.equal(host.text("Notes/Back.md"), "one line\n");
  assert.ok(state.fileByPath("Notes/Back.md"), "the record of a note that is here was dropped");
  assert.ok(host.logs.includes(`push path_class=tombstone decision=withdrawn reason=file_present file=${created.fileId} age_ms=0`), host.logs.join(" | "));
  // The user put it back: nothing happened that they do not already know.
  assert.deepEqual(host.notices, []);
});

test("a lost deletion is not sent again once another device's change brought the note back", async () => {
  // The battery's shape (S79): deleted here while offline, edited and renamed
  // on the other devices, and pulled back under its new name while this
  // device was still settling its lost deletion.
  const { host, server, created, outcome } = await lostDeletion("Notes/n13.md", async ({ server, context, host, keys: k }, created) => {
    host.clock += 45000;
    const renamed = await server.publish({
      fileId: created.fileId,
      path: "Notes/n13-final.md",
      bytes: enc("one line\nA-line\n"),
      mtime: 1757200002000,
      domainKey: k.domainKey,
      manifestKey: k.manifestKey,
      parents: [created.versionId],
    });
    await applyChange(context, renamed);
  });

  assert.equal(outcome, null, "a stale deletion was sent for a note another device changed");
  const file = server.files.get(created.fileId);
  assert.equal(file.heads.length, 1, "the file forked on the server");
  assert.equal(server.journal.some((frame) => frame.deleted), false);
  assert.equal(host.text("Notes/n13-final.md"), "one line\nA-line\n");
  assert.ok(host.logs.includes(`push path_class=tombstone decision=withdrawn reason=record_changed file=${created.fileId} age_ms=45000`), host.logs.join(" | "));
  // Said on the device where it happened: the note it deleted is back.
  assert.equal(host.notices.length, 1, host.notices.join(" | "));
  assert.match(host.notices[0], /did not delete "n13" from your other devices/);
  assert.match(host.notices[0], /back as "n13-final"\.$/);
  assert.match(host.notices[0], /another device changed it/);
});

test("a lost deletion withdrawn for another device's edit at the same name says the note is back, not back under its own name", async () => {
  const { host, created, outcome } = await lostDeletion("Notes/Same.md", async ({ server, context, keys: k }, created) => {
    const edited = await server.publish({
      fileId: created.fileId,
      path: "Notes/Same.md",
      bytes: enc("one line\nedited elsewhere\n"),
      mtime: 1757200002000,
      domainKey: k.domainKey,
      manifestKey: k.manifestKey,
      parents: [created.versionId],
    });
    await applyChange(context, edited);
  });

  assert.equal(outcome, null);
  assert.equal(host.text("Notes/Same.md"), "one line\nedited elsewhere\n");
  assert.equal(host.notices.length, 1, host.notices.join(" | "));
  assert.match(host.notices[0], /another device changed it before the deletion reached your server, so this device has it back\.$/);
});

test("a lost deletion is not sent again once the note has moved past the version it was decided from", async () => {
  // Another device's edit is pulled in while the loss is settled, and the
  // note is deleted here again at once: the path is empty again, but the
  // first send's tombstone names a version the note has moved past, and sent
  // it would fork the file -- the second deletion is the one to publish.
  const { host, server, created, outcome } = await lostDeletion("Notes/Twice.md", async ({ server, context, host, keys: k }, created) => {
    const edited = await server.publish({
      fileId: created.fileId,
      path: "Notes/Twice.md",
      bytes: enc("one line\nB-line\n"),
      mtime: 1757200002000,
      domainKey: k.domainKey,
      manifestKey: k.manifestKey,
      parents: [created.versionId],
    });
    await applyChange(context, edited);
    host.files.delete("Notes/Twice.md");
  });

  assert.equal(outcome, null, "a tombstone for a version the note has moved past was sent");
  assert.equal(server.files.get(created.fileId).heads.length, 1, "the file forked on the server");
  assert.equal(server.journal.some((frame) => frame.deleted), false);
  assert.ok(host.logs.includes(`push path_class=tombstone decision=withdrawn reason=record_changed file=${created.fileId} age_ms=0`), host.logs.join(" | "));
  // Nothing came back here, so there is nothing to tell.
  assert.deepEqual(host.notices, []);
});

test("the common ancestor walk finds the shared base, or nothing", () => {
  const versions = [
    { version_id: "c", parents: ["a"] },
    { version_id: "b", parents: ["a"] },
    { version_id: "a", parents: [] },
  ];
  assert.equal(commonAncestor(versions, "b", "c"), "a");
  assert.equal(commonAncestor([{ version_id: "x", parents: [] }, { version_id: "y", parents: [] }], "x", "y"), null);
});

test("the common ancestor is the newest both heads reach, not the oldest", () => {
  // A diamond: `main` and `side` fork from `root`, `merge` joins them, and a
  // head hangs off each side. Both `side` and `root` are common; only one of
  // them replays no edits into the merge.
  const versions = [
    { version_id: "left-head", parents: ["merge"] },
    { version_id: "right-head", parents: ["side"] },
    { version_id: "merge", parents: ["main", "side"] },
    { version_id: "side", parents: ["root"] },
    { version_id: "main", parents: ["root"] },
    { version_id: "root", parents: [] },
  ];
  assert.equal(commonAncestor(versions, "left-head", "right-head"), "side", "root is common too, and older");
  assert.equal(commonAncestor(versions, "merge", "side"), "root", "a head is never its own ancestor");
});

/** `n` versions newest first; the oldest names `tail` as its parents. */
function chain(prefix, n, tail) {
  const versions = [];
  for (let i = n - 1; i >= 0; i--) {
    versions.push({ version_id: `${prefix}${i}`, parents: i === 0 ? tail : [`${prefix}${i - 1}`] });
  }
  return versions;
}

test("the common ancestor walk stays linear over a 2 000-version history", () => {
  // Two heads with 25 private versions each over a 1 950-version shared
  // trunk: the file a conflict actually lands on is the file with history.
  const versions = [...chain("r", 25, ["v1949"]), ...chain("l", 25, ["v1949"]), ...chain("v", 1950, [])];
  assert.equal(versions.length, 2000);
  const byId = new Map(versions.map((version) => [version.version_id, version.parents]));
  let lookups = 0;
  const parentsOf = (id) => {
    lookups++;
    return byId.get(id) ?? [];
  };

  assert.equal(commonAncestor(versions, "l24", "r24", parentsOf), "v1949");
  assert.ok(lookups >= versions.length, `the seam counts the walk, it is not dead (${lookups})`);
  assert.ok(
    lookups <= 2 * versions.length,
    `one walk per side, never one per candidate (${lookups} lookups over ${versions.length} versions)`,
  );
});

test("a wait for an outcome gives up on a wall clock and says so", async () => {
  const timers = new FakeTimers();
  const started = Date.now();
  await assert.rejects(
    () => timers.run(1000, () => false, 50),
    /waited 50 ms of real time and the condition never held/,
    "an exhausted wait is a clear failure, not a quiet false",
  );
  assert.ok(Date.now() - started >= 50, "it waited the budget it was given");
});

test("a wait for nothing drains a real window without walking the clock into the heartbeat", async () => {
  const timers = new FakeTimers();
  let fired = 0;
  timers.set(() => fired++, HEARTBEAT_MS);
  await timers.run(1000);
  assert.equal(fired, 0, "an hour of virtual time never elapsed");
  assert.ok(timers.now <= 41 * 1000, `the virtual clock stayed bounded (${timers.now} ms)`);
});

test("the engine queues, debounces and pushes what the watcher reports", async () => {
  const { host, server, state } = await rig();
  const timers = new FakeTimers();
  const statuses = [];
  const engine = new SyncEngine({
    state,
    transport: new Transport({
      request: server.request,
      serverUrl: () => state.data.serverUrl,
      device: () => ({ id: KEYS.deviceId, secret: Uint8Array.from(Buffer.from(KEYS.deviceSecret, "hex")) }),
      edgeHeaders: () => [],
      now: () => host.clock,
      sleep: async () => undefined,
      maxAttempts: 2,
    }),
    host,
    now: () => host.clock,
    timers,
    onStatus: (status) => statuses.push(status.kind),
  });

  host.seed("Existing.md", "already here", 1000);
  await engine.start();
  await timers.run(1000, () => state.fileByPath("Existing.md") !== undefined);
  assert.equal(server.heartbeats, 1);
  assert.ok(host.logs.includes("heartbeat decision=reported policy_schema=v1"));
  assert.equal(state.fileByPath("Existing.md") !== undefined, true, "startup reconciliation pushed it");

  host.seed("New.md", "typed just now", 2000);
  engine.changed("New.md");
  // The record lands when the post answers; the engine reads idle a few turns
  // later, once the queue is drained. Waiting on the record alone raced that
  // on a loaded CI container ('syncing' !== 'idle', proxy (traefik), c3294a9).
  await timers.run(1000, () => state.fileByPath("New.md") !== undefined && statuses[statuses.length - 1] === "idle");
  assert.equal(state.fileByPath("New.md") !== undefined, true);
  assert.ok(statuses.includes("syncing"));
  assert.equal(statuses[statuses.length - 1], "idle");
  engine.stop();
});

test("the growing-file guard waits for a file to stop changing", async () => {
  const { host, server, state } = await rig();
  const timers = new FakeTimers();
  const engine = new SyncEngine({
    state,
    transport: new Transport({
      request: server.request,
      serverUrl: () => state.data.serverUrl,
      device: () => ({ id: KEYS.deviceId, secret: Uint8Array.from(Buffer.from(KEYS.deviceSecret, "hex")) }),
      edgeHeaders: () => [],
      now: () => host.clock,
      sleep: async () => undefined,
    }),
    host,
    timers,
  });
  await engine.start();

  // Every stat reports a different size, as a file being copied would.
  let calls = 0;
  const realStat = host.stat.bind(host);
  host.stat = async (path) => {
    const stat = await realStat(path);
    if (stat && path === "Copying.bin") stat.size += calls++;
    return stat;
  };
  host.seed("Copying.bin", "growing", 3000);
  engine.changed("Copying.bin");
  await timers.run(1000, () => calls >= 4);
  assert.equal(state.fileByPath("Copying.bin"), undefined, "nothing torn was uploaded");
  assert.ok(calls >= 4, `the guard kept re-checking instead of pushing (${calls} stats)`);

  host.stat = realStat;
  await timers.run(1000, () => state.fileByPath("Copying.bin") !== undefined);
  assert.equal(state.fileByPath("Copying.bin") !== undefined, true, "it pushes once the file settles");
  engine.stop();
});

test("a note queued while the drain saves its records is still sent (#313)", async () => {
  const rigged = await rig();
  const { host, state } = rigged;
  const timers = new FakeTimers();
  const engine = engineOf(rigged, timers);
  await engine.start();
  await timers.run(1000);

  // Hold the save the drain makes once its queue is empty (#274), as a slow
  // disk does, and make the second note while it is held.
  const save = state.save.bind(state);
  let release = null;
  state.save = () => {
    const exiting = engine.draining && engine.queue.length === 0 && engine.active === 0 && engine.pushing.size === 0;
    if (release !== null || !exiting) return save();
    return new Promise((resolve, reject) => { release = () => save().then(resolve, reject); });
  };
  // Advance only a timer this watcher actually owns. While stat/crypto runs,
  // freeze virtual time instead of spending its advance limit on promises.
  const watcherUntil = (condition) => outcomeWithin(timers, () => {
    if (condition()) return true;
    const handles = new Set([...engine.pending.values()].map((pending) => pending.handle));
    const next = Math.min(...timers.entries.filter((entry) => handles.has(entry.handle)).map((entry) => entry.due));
    if (Number.isFinite(next)) timers.now = Math.max(timers.now, next);
    return false;
  });
  host.seed("First.md", "the first note", 3000);
  engine.changed("First.md");
  await watcherUntil(() => release !== null);
  assert.notEqual(release, null, "the drain never saved its records");
  host.seed("Second.md", "made while the save ran", 3100);
  engine.changed("Second.md");
  await watcherUntil(() => engine.queue.includes("Second.md"));
  assert.equal(engine.queue.includes("Second.md"), true, "the second note never reached the queue");

  release();
  // No time passes: what sends the second note is the drain that saved, not a
  // later timer that happens to queue something else (on the Windows runner
  // nothing did, for two minutes).
  const sent = await timers.run(0, () => state.fileByPath("Second.md") !== undefined, 2000).catch(() => false);
  assert.equal(sent, true, `a note queued during the save was left: queue=${engine.queue} draining=${engine.draining}`);
  assert.notEqual(state.fileByPath("First.md"), undefined);
  engine.stop();
});

test("a new note gone before it settled is dropped in one line, and nothing is sent (#313)", async () => {
  const rigged = await rig();
  const { host, state } = rigged;
  const timers = new FakeTimers();
  const engine = engineOf(rigged, timers);
  await engine.start();
  host.seed("Brief.md", "here a moment", 3000);
  engine.changed("Brief.md");
  host.files.delete("Brief.md");
  await timers.run(1000);
  assert.equal(state.fileByPath("Brief.md"), undefined, "a note that never settled was recorded");
  assert.ok(host.logs.includes("watch path_class=file decision=dropped reason=absent_at_settle"), host.logs.join(" | "));
  engine.stop();
});

/**
 * A SAVE THE MODIFICATION TIME CANNOT SEE (issue #175). FAT32 keeps a file's
 * modification time to the even second, so a second save of the same size
 * inside one step leaves `(mtime, size)` exactly as the first push recorded
 * it, and nothing that compares those two numbers can tell it happened. The
 * engine's clock here is the timers' own, so "later" means the same thing to
 * the push that measures an age and to the timer that fires on it.
 */
const STEP = 1790244622000;

function coarseRig(rigged, timers, start = STEP + 300) {
  Object.defineProperty(rigged.host, "clock", { get: () => start + timers.now, configurable: true });
  const reads = [];
  const read = rigged.host.read.bind(rigged.host);
  rigged.host.read = async (path) => {
    reads.push(path);
    return await read(path);
  };
  return reads;
}

const rechecks = (host) => host.logs.filter((line) => line.startsWith("push path_class=file decision=recheck"));

test("a second save of the same size inside one coarse mtime step is still sent", async () => {
  const rigged = await rig();
  const { host, state } = rigged;
  const timers = new FakeTimers();
  const reads = coarseRig(rigged, timers);
  const engine = engineOf(rigged, timers);

  host.seed("Notes/n05.md", "LINE 3\nline 4\n", STEP);
  await engine.start();
  // The start's push needs no timer, so the clock is held while it runs: it
  // reads 300 ms into the step however long the machine takes to push, and
  // the step closes exactly 1700 ms later.
  await timers.run(0, () => state.fileByPath("Notes/n05.md") !== undefined);
  const first = state.fileByPath("Notes/n05.md");

  // 0.6 s later, the same number of bytes, and the volume stamps it with the
  // same even second.
  host.seed("Notes/n05.md", "LINE 3\nLINE 4\n", STEP);
  engine.changed("Notes/n05.md");
  await timers.run(100, () => state.fileByPath("Notes/n05.md").versionId !== first.versionId);

  const now = state.fileByPath("Notes/n05.md");
  assert.equal(now.mtime, first.mtime, "the time never moved");
  assert.notEqual(now.sha256, first.sha256, "and the bytes that were sent are the second save's");
  assert.deepEqual(reads, ["Notes/n05.md", "Notes/n05.md"], "one read to publish, one when the step closed");
  assert.equal(rechecks(host).length, 1, host.logs.join(" | "));
  assert.match(rechecks(host)[0], /reason=coarse_mtime delay_ms=1700$/);
  engine.stop();
});

test("a file whose modification time can still move is never read twice", async () => {
  const rigged = await rig();
  const { host, state } = rigged;
  const timers = new FakeTimers();
  const reads = coarseRig(rigged, timers);
  const engine = engineOf(rigged, timers);

  // A fine-grained stamp (APFS, NTFS, ext4), a whole second long past, and a
  // whole second far ahead of this clock: none of them can hide a save.
  host.seed("Notes/fine.md", "a fine stamp\n", STEP + 123);
  host.seed("Notes/old.md", "an old stamp\n", STEP - 60_000);
  host.seed("Notes/ahead.md", "a stamp ahead\n", STEP + 86_400_000);
  await engine.start();
  await timers.run(100, () => ["fine", "old", "ahead"].every((name) => state.fileByPath(`Notes/${name}.md`) !== undefined));
  await timers.run(1000);

  assert.equal(reads.length, 3, reads.join(", "));
  assert.deepEqual(rechecks(host), []);
  engine.stop();
});

test("each start's first scan clears an interrupted write's leftovers under the pull lock, once, and a failed clean-up stops nothing (#159, #195)", async () => {
  const rigged = await rig();
  const { host, server, state, keys: k } = rigged;
  const order = [];
  let held = null;
  host.sweep = async () => {
    order.push("sweep");
    if (held !== null) await held.promise;
  };
  const list = host.list.bind(host);
  host.list = async () => {
    order.push("list");
    return await list();
  };
  const timers = new FakeTimers();
  const engine = engineOf(rigged, timers);
  await engine.start();
  // The start lists and reconciles without the walk (#195).
  assert.deepEqual(order, ["list"]);

  // THE PULL LOCK: a page that arrives while the sweep walks waits for it.
  held = deferred();
  await timers.run(SCAN_MS, () => order.includes("sweep"));
  await server.publish({ fileId: "5a".repeat(16), path: "Arrived.md", bytes: enc("arrived during the sweep\n"), mtime: 1000, domainKey: k.domainKey, manifestKey: k.manifestKey });
  await timers.run(100);
  assert.equal(state.fileByPath("Arrived.md"), undefined, "a page applied beside the sweep");
  held.resolve();
  await timers.run(100, () => state.fileByPath("Arrived.md") !== undefined);
  // Once per start, however many scans follow.
  await timers.run(SCAN_MS, () => order.filter((step) => step === "list").length >= 3);
  assert.equal(order.filter((step) => step === "sweep").length, 1, order.join(", "));
  engine.stop();

  // A walk that stops part way -- a file this user cannot stat -- is logged,
  // and the scan goes on.
  host.sweep = async () => {
    order.push("sweep");
    throw Object.assign(new Error("EACCES: permission denied"), { code: "EACCES" });
  };
  order.length = 0;
  const againTimers = new FakeTimers();
  const again = engineOf(rigged, againTimers);
  await again.start();
  await againTimers.run(SCAN_MS, () => order.includes("sweep") && order.filter((step) => step === "list").length >= 3);
  again.stop();
  assert.equal(order.filter((step) => step === "sweep").length, 1, order.join(", "));
  assert.ok(host.logs.includes("host path_class=temp decision=failed reason=sweep code=EACCES"), host.logs.join(" | "));
});

/** The engine, wired to one rig. The domain comes from the vault's map. */
function engineOf({ host, server, state }, timers, extra = {}) {
  return new SyncEngine({
    state,
    transport: new Transport({
      request: server.request,
      serverUrl: () => state.data.serverUrl,
      device: () => ({ id: KEYS.deviceId, secret: Uint8Array.from(Buffer.from(KEYS.deviceSecret, "hex")) }),
      edgeHeaders: () => [],
      now: () => host.clock,
      sleep: async () => undefined,
      maxAttempts: 2,
    }),
    host,
    now: () => host.clock,
    timers,
    ...extra,
  });
}

test("a vault with no domain map gets one, and syncs under the domain it declares", async () => {
  const rigged = await rig({ initializeMap: true });
  const { host, server, state, transport, keys: k } = rigged;
  // A vault nobody has synced yet: no map on the server at all.
  server.files.delete(k.map.fileId);
  server.mapFileId = null;
  const timers = new FakeTimers();
  const engine = engineOf(rigged, timers);

  host.seed("First.md", "the first note\n", 1000);
  await engine.start();
  await timers.run(1000, () => state.fileByPath("First.md") !== undefined);

  // The map the engine wrote is readable, is one default domain, and is the
  // domain the note was actually pushed under.
  const map = await dm.loadDomainMap(transport, k.map);
  assert.notEqual(map, null, "the engine wrote the vault's map");
  const domainId = dm.soleDomain(map);
  assert.equal(c.isHex(domainId, 16), true);
  assert.equal(engine.context.domainId, domainId);
  const fileId = state.fileByPath("First.md").fileId;
  assert.equal(server.files.get(fileId).domain_id, domainId);
  assert.ok(host.logs.some((line) => line.includes("domainmap decision=created")));

  // A second start reads the map instead of writing another one.
  engine.stop();
  const again = engineOf(rigged, timers);
  await again.start();
  assert.equal(again.context.domainId, domainId, "the map is the authority, not a fresh guess");
  assert.ok(host.logs.some((line) => line.includes("domainmap decision=loaded")));
  assert.equal(server.files.get(k.map.fileId).versions.length, 1, "one map, one version");
  again.stop();
});

test("a map declaring more than one domain stops this version instead of syncing part of it", async () => {
  const rigged = await rig();
  const { host, server, state, transport, keys: k } = rigged;
  const head = server.files.get(k.map.fileId).heads[0];
  await dm.saveDomainMap(
    transport,
    k.map,
    {
      v: 1,
      domains: [
        { id: KEYS.domainId, paths: [""] },
        { id: "9876543210abcdef9876543210abcdef", paths: ["Shared"] },
      ],
    },
    [head],
  );

  const engine = engineOf(rigged, new FakeTimers());
  host.seed("Untouched.md", "still here\n", 1000);
  await assert.rejects(
    () => engine.start(),
    (error) => error.name === "DomainMapError" && error.reason === "more_than_one_domain",
  );
  assert.equal(engine.context, null, "no keys were derived");
  assert.equal(state.fileByPath("Untouched.md"), undefined, "and nothing was pushed");
  assert.equal(server.vaultFiles().length, 0);
  assert.ok(host.notices.some((notice) => notice.includes("shared in a way this version of obsync cannot sync")));
});

test("the domain map on the feed is skipped, not written into the vault", async () => {
  const rigged = await rig();
  const { host, server, state, transport, keys: k } = rigged;
  const engine = engineOf(rigged, new FakeTimers());
  await engine.start();

  // Another device rewrote the map: it rides the same feed as any version.
  const head = server.files.get(k.map.fileId).heads[0];
  await dm.saveDomainMap(transport, k.map, dm.defaultDomainMap(KEYS.domainId), [head]);
  const frame = server.journal[server.journal.length - 1];
  assert.equal(frame.file_id, k.map.fileId);

  const before = host.files.size;
  assert.equal(await applyChange(engine.context, frame), "skipped");
  assert.equal(host.files.size, before, "nothing was written into the vault");
  assert.equal(Object.keys(state.data.files).length, 0);
  assert.equal(host.notices.length, 0, "and it is not reported as a refusal");
  assert.ok(host.logs.some((line) => line.includes("path_class=domainmap decision=skipped")));
  engine.stop();
});

test("a write made by the pull path does not bounce back up", async () => {
  const { host, server, state, keys: k } = await rig();
  const timers = new FakeTimers();
  const engine = new SyncEngine({
    state,
    transport: new Transport({
      request: server.request,
      serverUrl: () => state.data.serverUrl,
      device: () => ({ id: KEYS.deviceId, secret: Uint8Array.from(Buffer.from(KEYS.deviceSecret, "hex")) }),
      edgeHeaders: () => [],
      now: () => host.clock,
      sleep: async () => undefined,
    }),
    host,
    timers,
  });
  // The vault is empty, so startup has nothing to push: this only lets the
  // start-up timers fire before the pull below.
  await engine.start();
  await timers.run();

  const frame = await server.publish({
    fileId: "16".repeat(16),
    path: "Pulled.md",
    bytes: enc("from elsewhere\n"),
    mtime: 1757200005000,
    domainKey: k.domainKey,
    manifestKey: k.manifestKey,
  });
  await applyChange(engine.context, frame);
  const before = server.journal.length;

  // Obsidian now reports the write the pull just made.
  engine.changed("Pulled.md");
  await timers.run(1000, () => host.logs.some((line) => line.includes("echo_suppressed")));
  assert.equal(server.journal.length, before, "no version was posted for our own write");
  assert.ok(host.logs.some((line) => line.includes("echo_suppressed")));
  engine.stop();
});

test("a rename keeps the file id and moves the path inside the manifest", async () => {
  const { host, server, state } = await rig();
  const timers = new FakeTimers();
  const engine = new SyncEngine({
    state,
    transport: new Transport({
      request: server.request,
      serverUrl: () => state.data.serverUrl,
      device: () => ({ id: KEYS.deviceId, secret: Uint8Array.from(Buffer.from(KEYS.deviceSecret, "hex")) }),
      edgeHeaders: () => [],
      now: () => host.clock,
      sleep: async () => undefined,
    }),
    host,
    timers,
  });
  host.seed("Old name.md", "stable content", 1000);
  await engine.start();
  await timers.run(1000, () => state.fileByPath("Old name.md") !== undefined);
  const fileId = state.fileByPath("Old name.md").fileId;

  host.files.set("New name.md", host.files.get("Old name.md"));
  host.files.delete("Old name.md");
  engine.renamed("Old name.md", "New name.md");
  await timers.run(1000, () => (server.files.get(fileId)?.versions.length ?? 0) === 2);

  assert.equal(state.fileByPath("Old name.md"), undefined);
  assert.equal(state.fileByPath("New name.md").fileId, fileId, "the file kept its identity");
  assert.equal(server.vaultFiles().length, 1, "no second file was created");
  assert.equal(server.files.get(fileId).versions.length, 2);
  engine.stop();
});

test("a rename whose target is hidden is not synced, and neither is the plugin's own state", async () => {
  const { host, server, state, keys: k } = await rig();
  const timers = new FakeTimers();
  const engine = new SyncEngine({
    state,
    transport: new Transport({
      request: server.request,
      serverUrl: () => state.data.serverUrl,
      device: () => ({ id: KEYS.deviceId, secret: Uint8Array.from(Buffer.from(KEYS.deviceSecret, "hex")) }),
      edgeHeaders: () => [],
      now: () => host.clock,
      sleep: async () => undefined,
    }),
    host,
    timers,
  });
  host.seed("Notes/Secret.md", "content", 1000);
  await engine.start();
  // Both records the ordinary note produces -- itself and its folder -- so
  // the snapshot below counts everything sync legitimately posts.
  await timers.run(1000, () =>
    state.fileByPath("Notes/Secret.md") !== undefined && state.folderByPath("Notes") !== undefined);
  const posted = server.journal.length;

  // The vault key lives in this file. A watcher event for it must never
  // become an upload, and moving a note into a hidden folder must not either.
  host.seed(".obsidian/plugins/obsync/data.json", '{"vrk":"0f0f0f0f"}', 2000);
  engine.changed(".obsidian/plugins/obsync/data.json");
  host.files.set(".obsidian/Secret.md", host.files.get("Notes/Secret.md"));
  host.files.delete("Notes/Secret.md");
  engine.renamed("Notes/Secret.md", ".obsidian/Secret.md");
  await timers.run(1000);

  assert.equal(server.journal.length, posted, "nothing hidden was posted");
  assert.equal(state.fileByPath(".obsidian/Secret.md"), undefined, "the hidden path is not tracked");
  // The note is ALIVE, under a name this device may not sync. Keeping the
  // record here is what made the next scan publish a tombstone for it, and
  // every other device obeys a tombstone (issue #91), so the record goes and
  // nothing is published for either name.
  assert.equal(state.fileByPath("Notes/Secret.md"), undefined, "the record for the moved note is dropped");
  assert.ok(
    host.notices.some((notice) => notice.includes("moved out of the folders this device syncs")),
    host.notices.join(" | "),
  );
  assert.ok(
    host.logs.some((line) => line.includes("decision=not_synced reason=hidden_segment event=change")),
    host.logs.join(" | "),
  );
  assert.ok(
    host.logs.some((line) => line.includes("decision=not_synced reason=hidden_segment event=rename_to")),
    host.logs.join(" | "),
  );
  // The plugin's own data file holds the vault key, so what matters is that
  // it was never posted. Both halves of that are exact: no manifest the
  // server holds names a hidden path, and no field the server can read
  // carries the key itself (64 hex characters, not a three-letter word).
  // The note and the folder holding it, and nothing hidden: `.obsidian` and
  // every folder under it fail the same gate its files fail.
  assert.deepEqual(
    (await postedPaths(server, k)).sort(),
    ["Notes", "Notes/Secret.md"],
    "only the ordinary note and its folder were posted",
  );
  for (const request of server.requests) {
    assert.equal(clearFields(request.json).includes(KEYS.vrk), false, request.target);
  }

  // Startup reconciliation walks the same gate: the hidden files it sees are
  // counted as skipped, never queued.
  await engine.reconcile();
  await timers.run(1000);
  assert.ok(host.logs.some((line) => line.includes("reconcile decision=queued") && line.includes("skipped=2")));
  // And the scan cannot infer the deletion either: the note's absence from
  // `Notes/` is a move it already refused to publish.
  assert.equal(server.journal.filter((frame) => frame.deleted).length, 0, "the scan published a tombstone for a live note");
  // `.obsidian`, `.obsidian/plugins` and `.obsidian/plugins/obsync` fail the
  // same gate their files fail, and are counted apart from the files so the
  // two numbers stay readable (requirement 12).
  assert.ok(
    host.logs.some((line) => line.includes("reconcile decision=queued") && line.includes("folders_skipped=3")),
    host.logs.filter((line) => line.startsWith("reconcile")).join(" | "),
  );
  engine.stop();
});

test("a path the host cannot sync is skipped by the watcher and by reconciliation", async () => {
  const { host, server, state } = await rig();
  const timers = new FakeTimers();
  const engine = new SyncEngine({
    state,
    transport: new Transport({
      request: server.request,
      serverUrl: () => state.data.serverUrl,
      device: () => ({ id: KEYS.deviceId, secret: Uint8Array.from(Buffer.from(KEYS.deviceSecret, "hex")) }),
      edgeHeaders: () => [],
      now: () => host.clock,
      sleep: async () => undefined,
    }),
    host,
    timers,
  });
  // What the desktop host reports for a path under a symlinked folder: the
  // string is a fine vault path, the filesystem says otherwise.
  host.seed("Linked/note.md", "through a symlink", 1000);
  // The folder is what the link IS, so the host refuses the folder and the
  // file through it, exactly as `ObsidianHost.syncable` does.
  host.unsyncable.add("Linked/note.md");
  host.unsyncable.add("Linked");
  host.seed("Notes/ok.md", "an ordinary note", 1000);

  await engine.start();
  await timers.run(1000, () => state.fileByPath("Notes/ok.md") !== undefined);
  await timers.run(1000, () => state.folderByPath("Notes") !== undefined);
  assert.equal(state.fileByPath("Linked/note.md"), undefined, "reconciliation left it alone");
  assert.equal(state.folderByPath("Linked"), undefined, "and its folder was not published either");
  assert.equal(server.journal.length, 2, "only the ordinary note and its folder were posted");
  assert.ok(host.logs.some((line) => line.includes("reconcile decision=queued") && line.includes("skipped=1")));

  engine.changed("Linked/note.md");
  await timers.run(1000);
  assert.equal(server.journal.length, 2, "the watcher did not push it either");
  assert.equal(state.fileByPath("Linked/note.md"), undefined);
  engine.stop();
});

test("startup reconciliation tombstones a file deleted while Obsidian was closed", async () => {
  const { host, server, state } = await rig();
  const timers = new FakeTimers();
  const engine = new SyncEngine({
    state,
    transport: new Transport({
      request: server.request,
      serverUrl: () => state.data.serverUrl,
      device: () => ({ id: KEYS.deviceId, secret: Uint8Array.from(Buffer.from(KEYS.deviceSecret, "hex")) }),
      edgeHeaders: () => [],
      now: () => host.clock,
      sleep: async () => undefined,
    }),
    host,
    timers,
  });
  host.seed("Removed.md", "content", 1000);
  await engine.start();
  await timers.run(1000, () => server.journal.length === 1);
  assert.equal(server.journal.length, 1);

  host.files.delete("Removed.md");
  await engine.reconcile();
  await timers.run(1000, () => server.journal.length === 2);
  assert.equal(server.journal[server.journal.length - 1].deleted, true);
  assert.equal(state.fileByPath("Removed.md"), undefined);
  engine.stop();
});

/**
 * The scan lists the vault ONCE and then walks the state, and the pull path
 * writes between the two.
 *
 * `reconcileLocal` takes a listing, walks it, and then treats every recorded
 * path that listing did not contain as a file the vault no longer has -- which
 * is how an edit made while Obsidian was closed reaches the server, and is
 * right. But a version arriving from another device is written and recorded
 * while the scan is still walking, so its path is in the record and not in
 * the listing, and the inference names a file that is on the disk. The
 * tombstone that follows deletes it on EVERY device.
 *
 * The listing below is held open across exactly one pull, which is the same
 * interleaving a slow device reaches on its own: it was a hosted run of the
 * scope suite, on a loaded two-core runner, that produced it.
 */
test("a file the pull writes while the scan is listing is not published as a tombstone", async () => {
  const { host, server, state, context, keys: k } = await rig();
  const timers = new FakeTimers();
  const engine = new SyncEngine({
    state,
    transport: new Transport({
      request: server.request,
      serverUrl: () => state.data.serverUrl,
      device: () => ({ id: KEYS.deviceId, secret: Uint8Array.from(Buffer.from(KEYS.deviceSecret, "hex")) }),
      edgeHeaders: () => [],
      now: () => host.clock,
      sleep: async () => undefined,
    }),
    host,
    timers,
  });
  host.seed("Notes/Here.md", "already here", 1000);
  await engine.start();
  await timers.run(1000, () => state.fileByPath("Notes/Here.md") !== undefined);
  const posted = server.journal.length;

  const frame = await server.publish({
    fileId: "1a".repeat(16),
    path: "Notes/Arrived.md",
    bytes: enc("written by the other device\n"),
    mtime: 1757200001000,
    domainKey: k.domainKey,
    manifestKey: k.manifestKey,
  });
  const list = host.list.bind(host);
  let raced = false;
  host.list = async () => {
    const files = await list();
    // The listing is taken; the pull lands after it and before the state walk.
    if (!raced) {
      raced = true;
      assert.equal(await applyChange(context, frame), "applied");
    }
    return files;
  };

  await engine.reconcile();
  await timers.run(1000);

  assert.ok(raced, "the test never reached the window it exists for");
  assert.equal(host.text("Notes/Arrived.md"), "written by the other device\n");
  assert.notEqual(
    state.fileByPath("Notes/Arrived.md"),
    undefined,
    "the scan dropped the record of a file the pull had just written",
  );
  assert.deepEqual(
    server.journal.slice(posted).filter((frame) => frame.deleted),
    [],
    "the scan published a tombstone for a file that is on the disk",
  );
  assert.ok(
    host.logs.some((line) => line.includes("push path_class=tombstone decision=refused reason=file_present")),
    host.logs.filter((line) => line.includes("tombstone")).join(" | "),
  );
  engine.stop();
});

/**
 * The other half of the same guard: a deletion that is refused is still a
 * path with something at it, and something at a path is a CHANGE.
 *
 * A delete event queues a tombstone, and the file can be back before the
 * queue reaches it -- restored by the user, or written by the pull path a
 * moment later. Refusing the tombstone is only half an answer: the file that
 * is there now has bytes no version holds, and dropping the work would leave
 * them on this device alone until something else touched the file.
 */
test("a deletion refused because the file came back is published as the change it is", async () => {
  const { host, server, state } = await rig();
  const timers = new FakeTimers();
  const engine = new SyncEngine({
    state,
    transport: new Transport({
      request: server.request,
      serverUrl: () => state.data.serverUrl,
      device: () => ({ id: KEYS.deviceId, secret: Uint8Array.from(Buffer.from(KEYS.deviceSecret, "hex")) }),
      edgeHeaders: () => [],
      now: () => host.clock,
      sleep: async () => undefined,
    }),
    host,
    timers,
  });
  host.seed("Notes/Back.md", "the first text\n", 1000);
  await engine.start();
  await timers.run(0, () => state.fileByPath("Notes/Back.md") !== undefined);
  const first = state.fileByPath("Notes/Back.md").versionId;
  // BY FILE ID, not by position. From 1.1.0 the folder holding this note is
  // published as a record of its own (#104), so the note's versions are no
  // longer the whole journal and no longer at a fixed index in it.
  const noteId = state.fileByPath("Notes/Back.md").fileId;
  const posted = () => server.journal.filter((frame) => frame.file_id === noteId);

  host.files.delete("Notes/Back.md");
  // Back between the queue and the push, with text the server has never
  // seen: the window is the vault's, so the test opens it in the vault.
  const stat = host.stat.bind(host);
  let returned = false;
  host.stat = async (path) => {
    if (path === "Notes/Back.md" && !returned) {
      returned = true;
      host.seed("Notes/Back.md", "and the text it has now\n", 3000);
    }
    return stat(path);
  };
  engine.deleted("Notes/Back.md");

  // AND NOT BY THE PERIODIC SCAN. A dirty file is queued by the scan every
  // `SCAN_MS` (#101), so "a second version exists" is true even if the
  // refused deletion was dropped rather than republished as the change it
  // is. The scan count is taken here and asserted unchanged below, so what
  // is proved is this path and not that one.
  const queuedByScan = () =>
    host.logs.filter((line) => /^scan decision=queued .* queued=[1-9]/.test(line)).length;
  const scansBefore = queuedByScan();
  // A server frame is visible before its local record is saved. Wait for
  // the record asserted below too; otherwise WebCrypto scheduling can make
  // an unrelated mutation look like a deletion-republication failure.
  const deletion = timers.entries.find((entry) => entry.handle === engine.vanishHandle);
  const scan = timers.entries.find((entry) => entry.handle === engine.scanHandle);
  assert.ok(deletion && scan, "the deletion debounce and periodic scan each own a timer");
  assert.ok(deletion.due < scan.due, "the deletion can run before the periodic scan");
  // Fire the actual delete debounce, then let stat/crypto finish without
  // advancing into the independent periodic scan whose work must not prove this.
  timers.now = deletion.due;
  await timers.run(0, () => posted().length === 2 &&
    state.fileByPath("Notes/Back.md")?.versionId === posted()[1].version_id);
  assert.ok(timers.now < scan.due, "the outcome arrived before the periodic scan deadline");
  assert.ok(returned, "the test never reached the window it exists for");
  assert.equal(queuedByScan(), scansBefore,
    "the periodic scan published this change, so nothing here proves the refusal was republished");

  assert.equal(posted().length, 2, "the change was never published");
  assert.notEqual(posted()[1].deleted, true, "a tombstone was posted for a file that is there");
  assert.equal(state.fileByPath("Notes/Back.md").versionId, posted()[1].version_id);
  assert.notEqual(state.fileByPath("Notes/Back.md").versionId, first, "the new text was not published");
  assert.ok(
    host.logs.some((line) => line.includes("push path_class=tombstone decision=refused reason=file_present")),
    host.logs.filter((line) => line.includes("tombstone")).join(" | "),
  );
  engine.stop();
});

test("a failed rename bookkeeping save is handled and stops the engine", async () => {
  const r = await rig(), timers = new FakeTimers();
  const engine = new SyncEngine({ state: r.state, transport: r.transport, host: r.host, timers });
  r.host.seed("Old.md", "stable content", 1000);
  await engine.start();
  await timers.run(1000, () => r.state.fileByPath("Old.md") !== undefined);
  r.state.save = async () => { throw new Error("fixture rename persistence failed"); };
  engine.renamed("Old.md", "New.md");
  await new Promise(setImmediate);
  assert.equal(engine.started, false);
  assert.ok(r.host.logs.includes("rename decision=failed reason=state_not_saved"));
});

/**
 * "Sync now" while a drain is already running (issue #121).
 *
 * `host.read` is the seam both tests below hold: a push that cannot read its
 * file cannot finish, so what the queue holds at every step is a fact rather
 * than a race. Each queued path takes a free worker as it is queued (#196), so
 * both are in flight in the SAME drain, and Sync now joins it.
 */
function heldReads(host) {
  const gate = deferred();
  const reads = [];
  const real = host.read.bind(host);
  host.read = async (path) => {
    reads.push(path);
    await gate.promise;
    return real(path);
  };
  return { reads, release: () => { host.read = real; gate.resolve(); } };
}

/**
 * Hold the change feed's long poll open, as a server with nothing to report
 * holds it. The feed also posts an idle status for every page that carries
 * changes -- including this device's own versions coming back -- and the test
 * below uses the idle status as its seam, so the feed must not supply one.
 */
function parkedFeed(server) {
  const real = server.request;
  server.request = async (request) => {
    if (request.url.includes("/v1/changes?") && request.url.includes("wait=55")) return new Promise(() => {});
    return real(request);
  };
}

test("sync now waits for the drain already running, and says which decision it took", async () => {
  const rigged = await rig();
  const { host, server, state } = rigged;
  const timers = new FakeTimers();
  const engine = engineOf(rigged, timers);
  await engine.start();
  await timers.run();

  const held = heldReads(host);
  host.seed("One.md", "the first note\n", 2000);
  host.seed("Two.md", "the second note\n", 2000);
  engine.changed("One.md");
  engine.changed("Two.md");
  await timers.run(1000, () => held.reads.length === 2);
  assert.equal(server.journal.length, 0, "the drain is running and has posted nothing yet");

  let resolved = false;
  const now = engine.syncNow().then(() => { resolved = true; });
  await timers.run();
  assert.equal(resolved, false, "sync now returned while the drain it asked for still held the queue");
  assert.equal(server.journal.length, 0);

  held.release();
  await timers.run(1000, () => resolved);
  await now;
  assert.equal(state.fileByPath("One.md") !== undefined, true, "the first queued path was pushed");
  assert.equal(state.fileByPath("Two.md") !== undefined, true, "and so was the second");
  assert.deepEqual((await postedPaths(server, rigged.keys)).sort(), ["One.md", "Two.md"]);
  // What the press FOUND (#197): both pushes in flight, nothing queued.
  assert.ok(
    host.logs.some((line) =>
      line.startsWith("sync_now decision=joined_running_drain queued=0 in_flight=2 follow_up=0")),
    host.logs.join(" | "),
  );

  // The other decision, so the line distinguishes two states rather than
  // always naming one: no drain running; Sync now verifies the two records
  // even when their metadata has not changed (#179).
  await engine.syncNow();
  assert.ok(
    host.logs.some((line) => line.startsWith("sync_now decision=drained queued=0 in_flight=0 follow_up=0 examined=2 ")),
    host.logs.join(" | "),
  );
  engine.stop();
});

test("sync now drains again for work queued after the drain it joined took its last batch", async () => {
  const rigged = await rig();
  const { host, server, state } = rigged;
  const timers = new FakeTimers();
  // The window a join cannot cover: the drain's loop has ended, so an
  // enqueue landing in it joins a drain that will never look at the queue
  // again. In the field that enqueue is a debounce timer, a settled vault
  // deletion or a rename firing in the turn between the drain finishing and
  // "Sync now" resuming; here it is a rename -- the one of the three a vault
  // event queues in the same turn, since a deletion now waits for the other
  // half of a move (#139) -- made from the idle status the drain posts
  // inside that same turn.
  let armed = false;
  parkedFeed(server);
  const engine = engineOf(rigged, timers, {
    onStatus: (status) => {
      if (status.kind !== "idle" || !armed) return;
      armed = false;
      host.files.set("Moved.md", host.files.get("Gone.md"));
      host.files.delete("Gone.md");
      engine.renamed("Gone.md", "Moved.md");
    },
  });
  host.seed("Gone.md", "renamed while the drain ran\n", 1000);
  await engine.start();
  await timers.run(1000, () => state.fileByPath("Gone.md") !== undefined);
  const goneId = state.fileByPath("Gone.md").fileId;

  const held = heldReads(host);
  host.seed("One.md", "the first note\n", 2000);
  host.seed("Two.md", "the second note\n", 2000);
  engine.changed("One.md");
  engine.changed("Two.md");
  await timers.run(1000, () => held.reads.length === 2);
  armed = true;

  let movedAtReturn = null;
  const now = engine.syncNow().then(() => {
    movedAtReturn = server.journal.filter((frame) => frame.file_id === goneId).length === 2;
  });
  held.release();
  await timers.run(1000, () => movedAtReturn !== null);
  await now;

  assert.equal(armed, false, "the rename really was queued inside that window");
  assert.equal(movedAtReturn, true, "sync now returned before the path queued mid-drain was pushed");
  assert.equal(state.fileByPath("Moved.md").fileId, goneId, "and the move was recorded");
  assert.equal(state.fileByPath("One.md") !== undefined, true);
  assert.equal(state.fileByPath("Two.md") !== undefined, true);
  assert.ok(
    host.logs.some((line) =>
      line.startsWith("sync_now decision=joined_running_drain queued=0 in_flight=2 follow_up=1")),
    host.logs.join(" | "),
  );
  engine.stop();
});


test("a pull publication joining an older upload still sends the edit made while it waited", async (t) => {
  const r = await rig(), timers = new FakeTimers();
  const engine = new SyncEngine({ state: r.state, transport: r.transport, host: r.host, timers });
  t.after(() => engine.stop());
  await engine.start();
  r.host.seed("joined.md", "older upload\n", 1000);
  const post = r.transport.postVersion.bind(r.transport);
  const started = deferred(), release = deferred();
  let first = true;
  let reads = 0;
  const read = r.host.read.bind(r.host);
  r.host.read = async (path) => { if (path === "joined.md") reads++; return read(path); };
  r.transport.postVersion = async (...args) => {
    if (first) { first = false; started.resolve(); await release.promise; }
    return post(...args);
  };
  const older = engine.context.publish("joined.md");
  await started.promise;
  r.host.seed("joined.md", "latest edit made while upload waited\n", 2000);
  // This is the out-of-turn pull caller. No watcher event or periodic scan
  // supplies the second publication for it.
  const joined = Array.from({ length: 12 }, () => engine.context.publish("joined.md"));
  release.resolve();
  await Promise.all([older, ...joined]);
  for (const deadline = Date.now() + 10_000; r.state.fileByPath("joined.md")?.mtime !== 2000 && Date.now() < deadline;) await new Promise(setImmediate);
  const record = r.state.fileByPath("joined.md");
  assert.equal(record.mtime, 2000, "the joined request was dropped after the older acknowledgment");
  assert.equal(record.size, new TextEncoder().encode("latest edit made while upload waited\n").length);
  const file = r.server.files.get(record.fileId);
  assert.equal(file.versions.length, 2);
  assert.deepEqual(file.heads, [record.versionId]);
  assert.equal(reads, 2, "overlapping pull requests share one upload and one follow-up read, not one read per request");
});

for (const echo of ["during-write", "after-merge"]) test(`the real engine publishes a saved-editor delta despite its ${echo} modify echo`, async (t) => {
  const r = await rig(), timers = new FakeTimers(), path = "Typing.md";
  r.host.seed(path, "A: \nB: \n", 1000);
  const base = await pushFile(r.context, path);
  r.host.seed(path, "A: one\nB: \n", 2000);
  const own = await pushFile(r.context, path);
  parkedFeed(r.server);
  const engine = engineOf(r, timers);
  t.after(() => engine.stop());
  await engine.start();
  await timers.run(100);
  const incoming = await r.server.publish({ fileId: own.fileId, path,
    bytes: enc("A: \nB: remote\n"), mtime: 3000, parents: [base.versionId],
    domainKey: r.keys.domainKey, manifestKey: r.keys.manifestKey });
  r.host.seed(path, "A: one two\nB: \n", 4000);
  r.host.typing = (p) => p === path;
  r.host.editorReady = async () => true;
  r.host.savedSnapshot = (p, bytes) => p === path && new TextDecoder().decode(bytes) === "A: one two\nB: \n";
  const writer = r.host.writer.bind(r.host);
  r.host.writer = async (...args) => {
    const staged = await writer(...args);
    return { ...staged, commit: async (...commitArgs) => {
      const stat = await staged.commit(...commitArgs);
      if (echo === "during-write") engine.changed(path);
      return stat;
    } };
  };
  assert.equal(await applyChange(engine.context, incoming), "merged");
  if (echo === "after-merge") engine.changed(path);
  // A watcher echo is suppressed; it cannot be the publication path. No
  // manual pushFile, syncNow or periodic scan supplies the missing queue.
  // Hold virtual time below the periodic scan: advancing it repeatedly while
  // waiting for a missing child would let that scan hide a lost queueLocal.
  await timers.run(5, () => r.host.logs.some((line) => line.includes("echo_suppressed")));
  await timers.run(0);
  assert.ok(timers.now < SCAN_MS, "periodic discovery cannot rescue the publication under test");
  assert.ok(r.host.logs.some((line) => line.includes("echo_suppressed")));
  assert.ok(r.host.logs.some((line) => line.includes("saved_editor_rebase pending_local=true")));
  const file = await r.transport.getFile(own.fileId);
  assert.equal(file.heads.length, 1);
  const child = file.versions.find((v) => v.version_id === file.heads[0]);
  assert.equal(child.parents.length, 1, "the delta was published after the acknowledged merge");
  const merge = file.versions.find((v) => v.version_id === child.parents[0]);
  assert.deepEqual([...merge.parents].sort(), [own.versionId, incoming.version_id].sort());
  const text = async (version) => new TextDecoder().decode(await assembleBytes(engine.context,
    await decodeRecordManifest(engine.context, { ...version, file_id: own.fileId, domain_id: file.domain_id })));
  assert.equal(await text(merge), "A: one\nB: remote\n");
  assert.equal(await text(child), "A: one two\nB: remote\n");
  assert.equal(r.host.text(path), await text(child));
  assert.equal(r.state.fileByPath(path).versionId, child.version_id);
  assert.deepEqual([...r.host.files.keys()].filter((name) => name.includes("conflict")), []);
});
