/** Encrypted rewrite holds: schema, replay, bounded publication and the Resume UI. */
import { strict as assert } from "node:assert";
import test from "node:test";
import { createRequire } from "node:module";
import { rmSync } from "node:fs";
import { join } from "node:path";
import { rig, sandbox, FakeTimers } from "./fake.mjs";
const require = createRequire(import.meta.url);
const { applyChange, parseEntry, resumePaused, publishHeld, decryptRecordManifest } = require("../build/sync/pull.js");
const { publishPause, pauseId } = require("../build/sync/pause.js");
const { postManifest, pushFile } = require("../build/sync/push.js");
const { parseData } = require("../build/state.js");
const { CHUNK_MAX } = require("../build/chunker.js");
const { SyncEngine } = require("../build/sync/engine.js");
const { ApiError } = require("../build/transport.js");
const NOTE = "Notes/held.md", TARGET = "ab".repeat(16), PEER = "ff".repeat(16);
const manifest = (r, paused = true) => ({ v: 3, kind: "pause", path: NOTE, target: TARGET, paused, domain: r.context.domainId, size: 0, chunks: [], sha256: "", deleted: false });
const control = async (r, value = manifest(r), options = {}) => r.server.publishManifest({ fileId: await pauseId(r.context, TARGET), manifest: value, sids: [], parents: [], deviceId: PEER, manifestKey: r.keys.manifestKey, bytes: 0, ...options });

test("a control validates every field before it can hold a note", async () => {
  const r = await rig(), valid = manifest(r);
  assert.deepEqual(parseEntry(JSON.stringify(valid)), valid);
  for (const delta of [{ kind: "file" }, { target: "../x" }, { target: "AB".repeat(16) }, { paused: 1 }, { deleted: true }, { size: 1 }, { sha256: "x" }, { chunks: [{}] }, { chunks: null }, { domain: null }, { path: "../outside.md" }]) {
    assert.throws(() => parseEntry(JSON.stringify({ ...valid, ...delta })), JSON.stringify(delta));
  }
  const file = { ...valid, v: 1, mtime: 1, chunks: [], answer: false };
  assert.throws(() => parseEntry(JSON.stringify(file)), /answer/);
});

test("a peer pause is bound to its control id and encrypted record", async () => {
  for (const options of [{ fileId: "ac".repeat(16) }, { domainId: "ad".repeat(16) }, { sids: ["ad".repeat(32)] }, { bytes: 1 }, { deleted: true }]) {
    const r = await rig();
    const frame = await control(r, manifest(r), options);
    assert.equal(await applyChange(r.context, frame), "refused", JSON.stringify(options));
    assert.deepEqual(r.state.data.paused, {});
    assert.equal(r.host.files.size, 0);
  }
});

test("a peer hold leaves content alone, says so once, and survives reload", async () => {
  const r = await rig();
  r.host.seed(NOTE, "unpublished text\n");
  const frame = await control(r);
  assert.equal(await applyChange(r.context, frame), "skipped");
  assert.equal(await applyChange(r.context, frame), "skipped");
  assert.equal(r.host.text(NOTE), "unpublished text\n");
  assert.equal(r.host.notices.length, 1);
  assert.deepEqual(r.state.data.paused, { [TARGET]: { path: NOTE, remote: true } });
  assert.deepEqual(parseData(r.state.data, false).paused, r.state.data.paused);
  assert.deepEqual((await r.reload()).data.paused, r.state.data.paused, "the peer hold was not saved before returning");
  for (const malformed of [{ [TARGET]: { path: "../escape.md" } }, { bad: { path: NOTE } }, { [TARGET]: null }, [NOTE]]) assert.deepEqual(parseData({ paused: malformed }, false).paused, {});
  assert.deepEqual(parseData({ paused: { [TARGET]: { path: NOTE, remote: "yes" } } }, false).paused, { [TARGET]: { path: NOTE } });
});

test("a cleared historical pause cannot re-pause a replaying client", async () => {
  const r = await rig();
  const old = await control(r);
  const clear = await control(r, manifest(r, false), { parents: [old.version_id] });
  assert.equal(await applyChange(r.context, old), "skipped");
  assert.equal(await applyChange(r.context, clear), "skipped");
  assert.deepEqual(r.state.data.paused, {});
  assert.equal(r.host.notices.length, 0);
});

test("announcing a hold is idempotent across repeated writes and an engine restart", async () => {
  const r = await rig();
  r.state.data.paused[TARGET] = { path: NOTE };
  const getFile = r.transport.getFile.bind(r.transport);
  let reads = 0;
  r.transport.getFile = async (...args) => { reads++; return getFile(...args); };
  for (let count = 0; count < 5; count++) await publishPause(r.context, TARGET, NOTE, true);
  assert.equal(reads, 1, "every automatic rewrite asked the server again after the hold was acknowledged");
  assert.equal(r.server.journal.length, 1);
  r.state.data.paused[TARGET] = { path: NOTE }; // a restarted device's parsed object
  await publishPause(r.context, TARGET, NOTE, true);
  assert.equal(r.server.journal.length, 1);
  await publishPause(r.context, TARGET, NOTE, false);
  await publishPause(r.context, TARGET, NOTE, false);
  assert.equal(r.server.journal.length, 2);
});

test("an unreadable pause position is not treated as a missing position", async () => {
  const r = await rig();
  r.transport.getFile = async () => { throw new ApiError(503, "unreachable", "try later"); };
  await assert.rejects(publishPause(r.context, TARGET, NOTE, true), (error) => {
    assert.ok(error instanceof ApiError);
    assert.equal(error.status, 503);
    assert.equal(error.code, "unreachable");
    assert.equal(error.detail, "try later", "the caller still receives the reason");
    assert.equal(error.message, "503 unreachable", "the diagnostic carries no server free text");
    return true;
  });
  assert.equal(r.server.journal.filter((entry) => entry.bytes > 0).length, 0);
});

test("concurrent opposite controls do not adopt each other; explicit Resume closes the fork", async () => {
  const r = await rig(), id = await pauseId(r.context, TARGET);
  const held = await postManifest(r.context, id, [], [], manifest(r), 0, true);
  const resumed = await postManifest(r.context, id, [], [], manifest(r, false), 0, true);
  assert.notEqual(held.versionId, resumed.versionId, "Resume adopted a pause because their clear fields match");
  assert.equal(r.server.files.get(id).heads.length, 2);
  await publishPause(r.context, TARGET, NOTE, false);
  assert.equal(r.server.files.get(id).heads.length, 1);
  assert.deepEqual(r.server.files.get(id).versions[0].parents.sort(), [held.versionId, resumed.versionId].sort());
});

test("Show sync status resumes the selected held note through the actual plugin method", async (t) => {
  const box = sandbox();
  t.after(() => rmSync(box.home, { recursive: true, force: true }));
  const obsidian = box.require("obsidian");
  const rows = [];
  obsidian.Setting.prototype.setName = function (name) { this.name = name; rows.push(this); return this; };
  obsidian.Setting.prototype.setDesc = function (description) { this.description = description; return this; };
  obsidian.Setting.prototype.addButton = function (build) {
    const button = { setButtonText(text) { this.text = text; return this; }, onClick(click) { this.click = click; return this; } };
    this.button = button; build(button); return this;
  };
  const { StatusModal } = box.require(join(box.home, "build/ui/modals.js"));
  const Plugin = box.require(join(box.home, "build/main.js")).default;
  const calls = [], plugin = new Plugin();
  plugin.engine = { resume: async (...args) => calls.push(args) };
  plugin.state = { data: parseData({ paused: { [TARGET]: { path: NOTE } } }, false), localBytes: () => 0 };
  plugin.statusText = () => "paused";
  const modal = new StatusModal({}, plugin);
  const element = { createEl: () => element, empty() {} };
  modal.contentEl = element;
  modal.setTitle = () => {};
  let closed = false;
  modal.close = () => { closed = true; };
  modal.onOpen();
  assert.equal(rows.length, 1);
  assert.equal(rows[0].name, NOTE);
  assert.equal(rows[0].button.text, "Resume");
  rows[0].button.click();
  await new Promise(setImmediate);
  assert.deepEqual(calls, [[TARGET, "status"]]);
  assert.equal(closed, true);
});


async function recordedNote() {
  const r = await rig();
  r.host.seed(NOTE, "recorded\n");
  r.post = await pushFile(r.context, NOTE);
  return r;
}

test("resume fallbacks preserve untracked, deleted, large and unavailable recorded content", async () => {
  const r = await recordedNote();
  assert.equal(await resumePaused(r.context, TARGET), "untracked");
  r.host.files.delete(NOTE);
  assert.equal(await resumePaused(r.context, r.post.fileId), "deleted_here");
  r.host.seed(NOTE, "new text\n");
  const stat = r.host.stat.bind(r.host);
  r.host.stat = async (path) => ({ ...await stat(path), size: CHUNK_MAX + 1 });
  assert.equal(await resumePaused(r.context, r.post.fileId), "ordinary");
  r.host.stat = stat;
  r.server.files.get(r.post.fileId).versions = [];
  assert.equal(await resumePaused(r.context, r.post.fileId), "ordinary");
});

test("unchanged paused bytes require no backup or server read", async () => {
  const r = await recordedNote();
  r.transport.getFile = async () => assert.fail("unchanged content asked the server");
  assert.equal(await resumePaused(r.context, r.post.fileId), "unchanged");
  assert.equal(r.host.files.size, 1);
});

test("Resume refuses to silently consume a foreign live head", async () => {
  const r = await recordedNote();
  const theirs = await r.server.publish({ fileId: r.post.fileId, path: NOTE, bytes: new TextEncoder().encode("other unpublished head\n"), mtime: r.host.clock + 1000, parents: [], domainKey: r.keys.domainKey, manifestKey: r.keys.manifestKey });
  r.host.seed(NOTE, "held editor text\n");
  assert.equal(await publishHeld(r.context, r.post.fileId, NOTE), "published_held");
  const copies = [...r.host.files.keys()].filter((path) => path !== NOTE);
  assert.equal(copies.length, 1);
  assert.equal(r.host.text(copies[0]), "other unpublished head\n");
  assert.equal(r.server.files.get(r.post.fileId).heads.length, 1);
  assert.equal(r.host.text(NOTE), "held editor text\n");
});

test("a hold also prevents a new local file at the same path from being pushed", async (t) => {
  const r = await rig(), timers = new FakeTimers();
  r.state.data.paused[TARGET] = { path: NOTE, remote: true };
  r.host.seed(NOTE, "new local file\n");
  const engine = new SyncEngine({ ...r, timers, now: () => r.host.clock });
  t.after(() => { engine.stop(); r.server.releaseFeed(); });
  await engine.start();
  await timers.run(50, () => r.host.logs.some((line) => line.includes("reason=paused file=untracked")));
  assert.equal(r.state.fileByPath(NOTE), undefined);
  assert.equal(r.server.journal.filter((entry) => entry.bytes > 0).length, 0);
});


test("concurrent deliveries of one peer hold produce one notice", async () => {
  const r = await rig(), frame = await control(r);
  await Promise.all([applyChange(r.context, frame), applyChange(r.context, frame)]);
  assert.equal(r.host.notices.length, 1);
});

test("a peer-held note that changes during Resume stays held", async (t) => {
  const r = await recordedNote(), timers = new FakeTimers();
  const engine = new SyncEngine({ ...r, timers, now: () => r.host.clock });
  t.after(() => { engine.stop(); r.server.releaseFeed(); });
  await engine.start();
  r.state.data.paused[r.post.fileId] = { path: NOTE, remote: true };
  const read = r.host.read.bind(r.host);
  r.host.read = async (path) => { const bytes = await read(path); if (path === NOTE) r.host.seed(path, "newer text while uploading\n", r.host.clock + 1); return bytes; };
  await engine.resume(r.post.fileId, "status");
  assert.deepEqual(r.state.data.paused[r.post.fileId], { path: NOTE, remote: true });
  assert.equal(r.host.text(NOTE), "newer text while uploading\n");
});

test("a detector keeps its hold when a resume backup has no free name", async (t) => {
  const r = await recordedNote(), timers = new FakeTimers();
  const engine = new SyncEngine({ ...r, timers, now: () => r.host.clock });
  t.after(() => { engine.stop(); r.server.releaseFeed(); });
  await engine.start();
  r.state.data.paused[r.post.fileId] = { path: NOTE };
  r.host.seed(NOTE, "held after pause\n", r.host.clock + 1);
  const stat = r.host.stat.bind(r.host);
  r.host.stat = async (path) => path === NOTE ? stat(path) : ({ path, size: 1, mtime: 1 });
  await engine.resume(r.post.fileId, "status");
  assert.deepEqual(r.state.data.paused[r.post.fileId], { path: NOTE });
  assert.equal(r.host.text(NOTE), "held after pause\n");
  assert.ok(r.host.logs.some((line) => line.includes("decision=resumed outcome=failed_error")));
});

test("resume refuses a saved record that was deleted, moved, or has multiple chunks", async () => {
  for (const kind of ["deleted", "moved", "chunks"]) {
    const r = await recordedNote();
    const original = r.server.files.get(r.post.fileId).versions[0];
    const value = await decryptRecordManifest(r.context, { ...original, file_id: r.post.fileId, domain_id: r.context.domainId });
    if (kind === "moved") value.path = "Notes/elsewhere.md";
    if (kind === "deleted") Object.assign(value, { deleted: true, size: 0, chunks: [], sha256: "" });
    if (kind === "chunks") { value.size = CHUNK_MAX + 1; value.chunks = [{ sid: "ab".repeat(32), cid: "cd".repeat(32), len: CHUNK_MAX }, { sid: "ef".repeat(32), cid: "12".repeat(32), len: 1 }]; }
    const old = await r.server.publishManifest({ fileId: r.post.fileId, manifest: value, sids: value.chunks.map((chunk) => chunk.sid), parents: [], deviceId: PEER, manifestKey: r.keys.manifestKey, bytes: value.size });
    r.state.setFile(NOTE, { ...r.state.fileByPath(NOTE), versionId: old.version_id });
    r.host.seed(NOTE, "held after pause\n", r.host.clock + 1);
    assert.equal(await resumePaused(r.context, r.post.fileId), "ordinary", kind);
    assert.equal(r.host.text(NOTE), "held after pause\n", kind);
    assert.equal(r.host.files.size, 1, kind);
  }
});

test("an incomplete control lookup is never mistaken for an already-published hold", async () => {
  for (const heads of [[], ["12".repeat(32)]]) {
    const r = await rig(), fileId = await pauseId(r.context, TARGET);
    r.server.files.set(fileId, { domain_id: r.context.domainId, versions: [], heads });
    await publishPause(r.context, TARGET, NOTE, true);
    assert.equal(r.server.journal.length, 1);
  }
});

test("a detector keeps its hold if a save lands during its resume backup", async (t) => {
  const r = await recordedNote(), timers = new FakeTimers();
  const engine = new SyncEngine({ ...r, timers, now: () => r.host.clock });
  t.after(() => { engine.stop(); r.server.releaseFeed(); });
  await engine.start();
  r.state.data.paused[r.post.fileId] = { path: NOTE };
  r.host.seed(NOTE, "held before Resume\n", r.host.clock + 1);
  const create = r.host.createWriter.bind(r.host);
  r.host.createWriter = async (...args) => {
    const writer = await create(...args), commit = writer.commit.bind(writer);
    writer.commit = async (...values) => { const result = await commit(...values); r.host.seed(NOTE, "saved inside Resume\n", r.host.clock + 2); return result; };
    return writer;
  };
  await engine.resume(r.post.fileId, "status");
  assert.deepEqual(r.state.data.paused[r.post.fileId], { path: NOTE });
  assert.equal(r.host.text(NOTE), "saved inside Resume\n");
  assert.ok(r.host.logs.some((line) => line.includes("decision=resumed outcome=failed_error")));
});

test("publishing a held editor does not make a copy of its own recorded ancestor", async () => {
  const r = await recordedNote();
  r.host.seed(NOTE, "held latest editor text\n", r.host.clock + 1);
  await publishHeld(r.context, r.post.fileId, NOTE);
  assert.equal(r.host.files.size, 1);
  assert.equal(r.host.text(NOTE), "held latest editor text\n");
});

test("control adoption checks kind and target as well as its paused state", async () => {
  for (const delta of [{ kind: "other" }, { target: "ac".repeat(16) }, { v: 2 }]) {
    const r = await rig(), id = await pauseId(r.context, TARGET);
    const bad = await postManifest(r.context, id, [], [], { ...manifest(r), ...delta }, 0, false);
    const valid = await postManifest(r.context, id, [], [], manifest(r), 0, true);
    assert.notEqual(valid.versionId, bad.versionId, JSON.stringify(delta));
  }
});

test("a newly paired device can explicitly Resume a note held before its first download", async (t) => {
  const r = await rig(), timers = new FakeTimers();
  await r.server.publish({ fileId: TARGET, path: NOTE, bytes: new TextEncoder().encode("already on the server\n"), mtime: r.host.clock, parents: [], domainKey: r.keys.domainKey, manifestKey: r.keys.manifestKey });
  r.state.data.paused[TARGET] = { path: NOTE, remote: true };
  const engine = new SyncEngine({ ...r, timers, now: () => r.host.clock });
  t.after(() => { engine.stop(); r.server.releaseFeed(); });
  await engine.start();
  await timers.run(50, () => r.state.data.lastSeq >= r.server.seq);
  assert.equal(r.host.text(NOTE), null);
  await engine.resume(TARGET, "status");
  assert.equal(r.host.text(NOTE), "already on the server\n");
  assert.deepEqual(r.state.data.paused, {});
});

test("Resume keeps a local deletion instead of applying the note it deliberately held back", async (t) => {
  const r = await recordedNote(), timers = new FakeTimers();
  const engine = new SyncEngine({ ...r, timers, now: () => r.host.clock });
  t.after(() => { engine.stop(); r.server.releaseFeed(); });
  await engine.start();
  r.state.data.paused[r.post.fileId] = { path: NOTE };
  r.host.files.delete(NOTE);
  await r.server.publish({ fileId: r.post.fileId, path: NOTE, bytes: new TextEncoder().encode("remote text held back\n"), mtime: r.host.clock + 1, parents: [r.post.versionId], domainKey: r.keys.domainKey, manifestKey: r.keys.manifestKey });
  await engine.resume(r.post.fileId, "status");
  assert.equal(r.host.text(NOTE), null);
  assert.deepEqual(r.state.data.paused, {});
});

test("a stop prevents a queued Resume from publishing or forgetting the hold", async () => {
  const r = await recordedNote(), timers = new FakeTimers();
  const engine = new SyncEngine({ ...r, timers, now: () => r.host.clock });
  await engine.start();
  r.state.data.paused[r.post.fileId] = { path: NOTE, remote: true };
  engine.stop(); r.server.releaseFeed(); await engine.stopAndWait();
  const count = r.server.journal.length, logged = r.host.logs.length;
  await engine.resume(r.post.fileId, "status");
  assert.equal(r.server.journal.length, count);
  assert.deepEqual(r.state.data.paused[r.post.fileId], { path: NOTE, remote: true });
  // Not tried and refused: a stopped transport also fails the publish and
  // puts the hold back, so only the absence of the attempt tells them apart.
  assert.deepEqual(r.host.logs.slice(logged).filter((line) => /^(http|pull) /.test(line)), []);
});

test("Resume refuses a server head whose version it cannot read", async () => {
  const r = await recordedNote();
  r.server.files.get(r.post.fileId).heads = ["cd".repeat(32)];
  await assert.rejects(publishHeld(r.context, r.post.fileId, NOTE), /missing_head/);
  assert.equal(r.host.files.size, 1);
});


test("Resume selects heads after the older blocked upload is acknowledged", async () => {
  const r = await recordedNote();
  r.host.seed(NOTE, "older local upload\n", 2000);
  const post = r.transport.postVersion.bind(r.transport);
  let release, started, first = true;
  const arrived = new Promise(resolve => { started = resolve; });
  r.transport.postVersion = async (...args) => {
    if (first) { first = false; started(); await new Promise(resolve => { release = resolve; }); }
    return post(...args);
  };
  const older = pushFile(r.context, NOTE);
  await arrived;
  r.host.seed(NOTE, "held editor text\n", 3000);
  const resuming = publishHeld(r.context, r.post.fileId, NOTE);
  // Let an incorrectly eager lookup finish before acknowledging the old upload.
  await new Promise(setImmediate);
  release();
  const [prior] = await Promise.all([older, resuming]);
  const file = r.server.files.get(r.post.fileId);
  assert.equal(file.heads.length, 1, "Resume forked over parents selected before the upload acknowledgment");
  const tip = file.versions.find(version => version.version_id === file.heads[0]);
  assert.deepEqual(tip.parents, [prior.versionId]);
  assert.equal(r.host.text(NOTE), "held editor text\n");
  assert.equal(r.state.fileByPath(NOTE).versionId, file.heads[0]);
});

for (const [kind, point] of [
  ["same-content", "read"], ["same-content", "preparation"], ["same-content", "rename"],
  ["text", "preparation"], ["text", "rename"], ["text", "staging"],
]) {
  test(`stopping a ${kind} merge at ${point} preserves the fork for retry`, async () => {
    const r = await rig(), { host, context, server, transport } = r;
    const { pendingPublication } = require("../build/sync/push.js");
    const renamed = "Notes/moved.md", mine = "first local\nsecond\n";
    host.seed(NOTE, "first\nsecond\n", ++host.clock);
    const base = await pushFile(context, NOTE);
    host.seed(NOTE, mine, ++host.clock);
    const local = await pushFile(context, NOTE);
    const peer = await server.publish({
      fileId: base.fileId, path: point === "staging" ? NOTE : renamed, parents: [base.versionId],
      bytes: new TextEncoder().encode(kind === "same-content" ? mine : "first\nsecond remote\n"),
      mtime: ++host.clock, domainKey: r.keys.domainKey, manifestKey: r.keys.manifestKey,
    });
    const file = server.files.get(base.fileId), heads = [local.versionId, peer.version_id].sort();
    assert.deepEqual([...file.heads].sort(), heads);
    const stop = new AbortController();
    context.signal = stop.signal;
    let updates = 0;
    if (point === "read") {
      const read = host.read.bind(host), record = r.state.setFile.bind(r.state);
      r.state.setFile = (...args) => { updates++; return record(...args); };
      host.read = async path => { const bytes = await read(path); stop.abort(); return bytes; };
    } else if (point === "preparation" && kind === "same-content") {
      // Request the chunk again, then stop as the upload completes.
      const put = transport.putChunk.bind(transport);
      transport.missingChunks = async sids => sids;
      transport.putChunk = async (...args) => { await put(...args); stop.abort(); };
    } else if (point === "preparation") {
      const log = host.log.bind(host);
      host.log = line => { log(line); if (line.includes("decision=merge_inputs_read")) stop.abort(); };
    } else if (point === "rename") {
      const move = host.move.bind(host);
      host.move = async (...args) => { const result = await move(...args); stop.abort(); return result; };
    }
    const writer = host.writer.bind(host);
    let staged = 0, aborted = 0;
    host.writer = async (...args) => {
      const sink = await writer(...args);
      staged++;
      const write = sink.write.bind(sink), abort = sink.abort.bind(sink);
      sink.write = async bytes => { await write(bytes); if (point === "staging") stop.abort(); };
      sink.abort = async () => { aborted++; await abort(); };
      return sink;
    };
    await assert.rejects(applyChange(context, peer), error => error instanceof ApiError && error.code === "cancelled");
    assert.ok(stop.signal.aborted);
    if (point === "read") assert.equal(updates, 0, "a stopped comparison changed the local head");
    assert.deepEqual([staged, aborted], point === "staging" ? [1, 1] : [0, 0]);
    const path = point === "rename" ? renamed : NOTE;
    assert.equal(host.text(path), mine);
    assert.equal((await r.reload()).pathByFileId(base.fileId), path);
    assert.deepEqual([...file.heads].sort(), heads);
    for (const turn of [NOTE, renamed, "/pause/" + base.fileId]) assert.equal(pendingPublication(context, turn), undefined);
  });
}

for (const editor of [false, true]) for (const timing of [
  "opening", editor ? "staged" : "queued", "committing", "awaiting its receipt",
  ...(editor ? [] : ["queued at stop", "waiting to move", "moving", "moving on an older client"]),
]) {
  test(`a peer pause and a returning edit preserve their history while the merge is ${timing}${editor ? " with an active editor" : ""}`, async (t) => {
    const r = await rig(), { host, server, transport } = r;
    const { assembleBytes } = require("../build/sync/pull.js");
    const { serialPublication, pendingPublication } = require("../build/sync/push.js");
    const renamed = "Notes/renamed.md";
    const moving = timing.startsWith("moving");
    const stale = timing === "moving on an older client";
    const path = moving ? renamed : NOTE;
    const destination = timing === "waiting to move" ? renamed : path;
    const publish = (text, parent, path = NOTE) => server.publish({
      fileId: TARGET, path, bytes: new TextEncoder().encode(text), mtime: ++host.clock,
      parents: parent ? [parent.version_id] : [], domainKey: r.keys.domainKey, manifestKey: r.keys.manifestKey,
    });
    async function start(state) {
      const timers = new FakeTimers();
      const engine = new SyncEngine({ ...r, state, timers, now: () => timers.now });
      t.after(() => { engine.stop(); server.releaseFeed(); });
      await engine.start();
      return { engine, drain: () => timers.run(0, () => engine.pulls === 0 &&
        (!engine.started || (state.data.lastSeq === server.seq && engine.uploads().length === 0))),
        stop: async () => { engine.stop(); server.releaseFeed(); await engine.stopAndWait("restart"); } };
    }
    const committed = timing === "committing" || timing === "awaiting its receipt";
    const base = await publish("held\n");
    const left = await start(r.state);
    await left.drain();
    await left.stop();
    const first = await publish("pre 1\n", base);
    const second = await publish("pre 2\n", first);
    const pause = await control(r);
    const third = await publish("post 1\n", second);
    const last = await publish("post 2\n", third, destination);
    // The editor saved offline after a download was interrupted. Its next
    // upload sees a fork at the same time that the feed delivers a pause.
    const mine = "offline replacement\n";
    const typed = "saved while the merge was staged\n";
    host.seed(NOTE, mine, ++host.clock);
    const state = await r.reload();
    // Wait until the feed has reached the pause before acknowledging the
    // offline save. Its fork is reconciled by the upload, never by this page.
    const reading = Promise.withResolvers(), writing = Promise.withResolvers(), release = Promise.withResolvers();
    t.after(() => { reading.resolve(); writing.resolve(); release.resolve(); });
    const get = transport.getFile.bind(transport), post = transport.postVersion.bind(transport);
    const writer = host.writer.bind(host), notify = host.notify.bind(host), log = host.log.bind(host);
    const held = () => state.data.paused[TARGET] !== undefined;
    let commits = 0, aborts = 0, late = 0, combined = 0, queued = false;
    const move = host.move.bind(host), chunks = transport.getChunks.bind(transport);
    let engine, stopping, moves = 0, staged = 0, readingMerge = false;
    host.move = async (from, to) => {
      if (from === NOTE && to === renamed) {
        moves++;
        writing.resolve();
        await release.promise;
        if (held()) late++;
      }
      return move(from, to);
    };
    if (timing === "waiting to move") transport.getChunks = async (...args) => {
      // A page prefetch can run in parallel. Only block the merge's
      // exact base and peer inputs once the upload has made the fork.
      if (args[0].length === 2 && args[0].includes(base.sids[0]) && args[0].includes(last.sids[0])) {
        readingMerge = true;
        writing.resolve();
        await release.promise;
      }
      return chunks(...args);
    };
    transport.getFile = async (id, ...args) => {
      if (id === pause.file_id) { reading.resolve(); await writing.promise; }
      return get(id, ...args);
    };
    transport.postVersion = async (...args) => {
      if (args[0] === TARGET) await reading.promise;
      if (args[0] === TARGET && commits && timing === "awaiting its receipt") {
        writing.resolve();
        await release.promise;
      }
      if (held()) late++;
      return post(...args);
    };
    host.notify = notice => {
      if (notice.kind === "combined") { combined++; if (held()) late++; }
      if (held()) release.resolve();
      notify(notice);
    };
    host.log = line => {
      if (timing.startsWith("queued") && !queued && line.includes("decision=publishing reason=merge_receipt")) {
        queued = true;
        void serialPublication(engine.contextValue, NOTE, () => {
          if (timing === "queued at stop") {
            stopping = engine.stopAndWait("before merge commit");
            release.resolve();
          }
          writing.resolve();
          return release.promise;
        });
      }
      if (line.includes("decision=waiting reason=merge_commit")) release.resolve();
      log(line);
    };
    host.writer = async (path, ...args) => {
      const sink = await writer(path, ...args);
      if (path !== NOTE && path !== renamed) return sink;
      staged++;
      if (timing === "opening") { writing.resolve(); await release.promise; }
      if (timing === "staged") {
        const write = sink.write.bind(sink);
        sink.write = async bytes => {
          await write(bytes);
          host.seed(NOTE, typed, ++host.clock);
          writing.resolve();
          await release.promise;
        };
      }
      const commit = sink.commit.bind(sink), abort = sink.abort.bind(sink);
      sink.commit = async (...params) => {
        if (timing === "committing") { writing.resolve(); await release.promise; }
        if (held()) late++;
        commits++;
        return commit(...params);
      };
      sink.abort = () => { aborts++; return abort(); };
      return sink;
    };
    const { typing, editorReady } = host;
    let ready = 0;
    if (editor) {
      host.typing = path => path === NOTE;
      host.editorReady = async path => { if (path === NOTE) ready++; return true; };
    }
    const interrupted = await start(state);
    engine = interrupted.engine;
    await interrupted.drain();
    if (timing === "queued at stop") {
      assert.ok(stopping);
      await stopping;
      assert.equal(engine.started, false);
    }
    await interrupted.stop();
    host.move = move;
    transport.getChunks = chunks;
    assert.equal(readingMerge, timing === "waiting to move");
    assert.equal(moves, moving ? 1 : 0);
    assert.equal(state.data.paused[TARGET]?.path, path);
    assert.equal(state.pathByFileId(TARGET), path);
    host.typing = typing;
    host.editorReady = editorReady;
    assert.equal(ready > 0, editor);
    assert.equal(held(), true);
    assert.equal(late, 0, "a paused note received a write, publication or combined-edit notice");
    for (const key of [NOTE, renamed, "/pause/" + TARGET]) {
      assert.equal(pendingPublication(engine.contextValue, key), undefined);
    }
    const file = server.files.get(TARGET);
    const local = file.versions.find(v => v.device_id === state.data.deviceId && v.parents.length === 1);
    const content = async v => new TextDecoder().decode(await assembleBytes(r.context,
      await decryptRecordManifest(r.context, { ...v, file_id: TARGET, domain_id: file.domain_id })));
    assert.equal(await content(local), mine);
    assert.equal(await content(file.versions.find(v => v.version_id === last.version_id)), "post 2\n");
    assert.deepEqual(local.parents, [base.version_id]);
    const heads = [local.version_id, last.version_id].sort();
    if (committed) {
      assert.deepEqual([commits, aborts, combined], [1, editor ? 1 : 0, 1]);
      assert.equal(file.heads.length, 1);
      assert.deepEqual([...file.versions[0].parents].sort(), heads);
      assert.equal(host.text(path), await content(file.versions[0]));
    } else {
      assert.equal(queued, timing.startsWith("queued"));
      if (destination === NOTE) assert.equal(staged, 1);
      assert.deepEqual([commits, aborts, combined], [0, staged, 0]);
      assert.equal(host.text(path), timing === "staged" ? typed : mine);
      assert.deepEqual([...file.heads].sort(), heads);
    }
    transport.getFile = get;
    transport.postVersion = post;
    host.writer = writer;
    host.notify = notify;
    host.log = log;
    const heldText = host.text(path);
    const reloaded = await r.reload();
    assert.deepEqual(reloaded.data.paused[TARGET], { path, remote: true });
    assert.equal(reloaded.pathByFileId(TARGET), path);
    if (stale) reloaded.data.paused[TARGET].path = NOTE;
    const resumed = await start(reloaded);
    await resumed.drain();
    assert.equal(host.text(path), heldText);
    const unrelated = "unrelated draft\n";
    if (stale) host.seed(NOTE, unrelated, ++host.clock);
    await resumed.engine.resume(TARGET);
    await resumed.drain();
    await resumed.stop();
    assert.equal(reloaded.data.paused[TARGET], undefined);
    assert.equal(host.text(path), heldText);
    assert.equal(file.heads.length, 1);
    const tip = file.versions.find(v => v.version_id === file.heads[0]);
    assert.equal(await content(tip), heldText);
    if (!committed) {
      if (stale) {
        assert.equal(host.text(NOTE), unrelated);
        assert.equal((await Promise.all(file.versions.map(content))).includes(unrelated), false);
      }
      const copies = [...host.files.keys()].filter(name => name !== path && !(stale && name === NOTE));
      assert.equal(copies.length, 1);
      if (moving) assert.ok(copies[0].startsWith("Notes/renamed ("));
      assert.equal(host.text(copies[0]), "post 2\n");
      assert.deepEqual([...tip.parents].sort(), heads);
    }
  });
}

for (const kind of ["identical", "binary"]) for (const event of [
  "pause", "stop", ...(kind === "binary" ? ["stop on claim", "stop during release", "stop during copy", "stop after typing", "stop as the keeper"] : []),
]) {
  test(`a ${event} while preparing ${kind} content leaves both heads for Resume`, async () => {
    for (let draw = 0; draw < 64; draw++) {
      const r = await rig(), { context, host, server, transport } = r;
      const publish = (text, parents) => server.publish({
        fileId: TARGET, path: NOTE, bytes: new TextEncoder().encode(text), mtime: ++host.clock,
        parents, domainKey: r.keys.domainKey, manifestKey: r.keys.manifestKey,
      });
      const base = await publish("base\n", []);
      await applyChange(context, base);
      const mine = kind === "binary" ? "mine " + draw + "\0\n" : "same\n";
      const remote = await publish("between\n", [base.version_id]);
      const other = await publish(kind === "binary" ? "theirs\0\n" : mine, [remote.version_id]);
      host.seed(NOTE, mine, ++host.clock);
      const local = await pushFile(context, NOTE);
      // Both sides need a receipt for the copy. Only the losing side
      // may replace the original with its peer's bytes afterwards.
      const keeping = event === "stop as the keeper";
      if (kind === "binary" && (local.versionId < other.version_id) !== keeping) continue;
      const pause = await control(r);
      const file = server.files.get(TARGET);
      const heads = [...file.heads].sort(), journal = server.journal.length;
      assert.deepEqual(heads, [local.versionId, other.version_id].sort());
      const controller = new AbortController();
      context.signal = controller.signal;
      const { serialPublication, pendingPublication } = require("../build/sync/push.js");
      const turn = "/pause/" + TARGET;
      const block = async () => {
        if (event === "stop") return controller.abort();
        assert.equal(context.state.data.paused[TARGET], undefined);
        await applyChange(context, pause);
        assert.equal(context.state.data.paused[TARGET]?.remote, true);
      };
      const typing = event === "stop after typing";
      const typed = "new content while copying\n";
      const copying = event === "stop during copy" || typing || keeping;
      let claims = 0, lookups = 0, occupied;
      if (kind === "binary" && !copying && event !== "pause") {
        const { state } = context;
        const set = state.setFile.bind(state), save = state.save.bind(state), stat = host.stat.bind(host);
        state.setFile = (path, record) => {
          set(path, record);
          if (path === NOTE && record.versionId === other.version_id) {
            claims++;
            // Stop before the queued copy can start looking for a free name.
            if (event === "stop on claim") queueMicrotask(() => controller.abort());
          }
        };
        host.stat = async path => {
          if (path.startsWith("Notes/held (conflict from ")) {
            lookups++;
            if (event === "stop during release" && !occupied) {
              occupied = path;
              host.seed(path, "unrelated saved note", ++host.clock);
            }
          }
          return stat(path);
        };
        state.save = async () => {
          await save();
          if (occupied && state.fileByPath(NOTE)?.versionId === local.versionId) controller.abort();
        };
      }
      if (copying) {
        const post = transport.postVersion.bind(transport);
        transport.postVersion = async (...args) => {
          const receipt = await post(...args);
          if (args[0] !== TARGET) {
            if (typing) host.seed(NOTE, typed, ++host.clock);
            controller.abort();
          }
          return receipt;
        };
      } else if (kind === "binary" && (event === "stop" || event === "pause")) {
        const writer = host.writer.bind(host);
        host.writer = async (...args) => {
          const sink = await writer(...args);
          if (args[0] === NOTE) {
            if (event === "pause") await block();
            else {
              // Stop while the yield is waiting for an earlier file turn.
              const gate = Promise.withResolvers(), stat = host.stat.bind(host);
              void serialPublication(context, turn, async () => { await gate.promise; await block(); });
              host.stat = async path => {
                if (path === NOTE) setImmediate(gate.resolve);
                return stat(path);
              };
            }
          }
          return sink;
        };
      } else if (kind === "identical") {
        const missing = transport.missingChunks.bind(transport);
        transport.missingChunks = async sids => { await block(); return missing(sids); };
      }
      const change = { ...other, heads, conflicted: true };
      if (event === "pause") {
        await applyChange(context, change);
        assert.equal(context.state.data.paused[TARGET]?.remote, true);
      } else {
        await assert.rejects(applyChange(context, change), error => error instanceof ApiError && error.code === "cancelled");
        assert.equal(controller.signal.aborted, true);
        assert.equal(context.state.data.paused[TARGET], undefined);
      }
      assert.equal(pendingPublication(context, turn), undefined);
      assert.equal(host.text(NOTE), typing ? typed : mine);
      if (kind === "binary" && event.startsWith("stop") && !copying) {
        assert.equal(claims, event === "stop" ? 0 : 1);
        assert.equal(lookups, event === "stop during release" ? 1 : 0);
        if (event === "stop during release") assert.equal(host.text(occupied), "unrelated saved note");
        assert.equal((await r.reload()).fileByPath(NOTE).versionId, local.versionId);
      }
      assert.equal(host.files.size, copying || occupied ? 2 : 1);
      assert.deepEqual([...file.heads].sort(), heads);
      assert.equal(server.journal.length, journal + Number(copying));
      if (copying) {
        const state = await r.reload();
        assert.equal(state.fileByPath(NOTE).versionId, local.versionId);
        const restarted = { ...context, state, signal: undefined };
        const copy = [...host.files.keys()].find(name => name !== NOTE);
        assert.equal(host.text(copy), keeping ? "theirs\0\n" : mine);
        if (typing) {
          const saved = await pushFile(restarted, NOTE);
          assert.equal(saved.status, "pushed");
          assert.deepEqual(file.versions.find(v => v.version_id === saved.versionId).parents, [local.versionId]);
          return;
        }
        await applyChange(restarted, change);
        assert.equal(host.files.size, 2);
        assert.equal(host.text(NOTE), keeping ? mine : "theirs\0\n");
        assert.equal(file.heads.length, 1);
        assert.deepEqual([...file.versions[0].parents].sort(), heads);
      }
      return;
    }
    assert.fail("could not draw the requested binary head");
  });
}
