/**
 * A device that was away applies a run of edits as its last one
 * (`pull.ts`, `CatchUp`), and ends exactly where applying each would.
 *
 * The oracle is the feed itself: one frame to a page holds no run, so a device
 * read that way applies every version, and a device read in full pages must
 * end with the same files, records, trash and server heads.
 */
import { strict as assert } from "node:assert";
import test from "node:test";
import { createRequire } from "node:module";
import { rig, FakeHost, FakeServer, FakeTimers, KEYS, keys, memorySecrets } from "./fake.mjs";

const require = createRequire(import.meta.url);
const { State } = require("../build/state.js");
const { Transport, ApiError } = require("../build/transport.js");
const { SyncEngine } = require("../build/sync/engine.js");
const { CatchUp, decodeRecordManifest, upcoming } = require("../build/sync/pull.js");
const c = require("../build/crypto.js");

const enc = (text) => new TextEncoder().encode(text);
const ID = "a1".repeat(16), ID2 = "a2".repeat(16), NOTE = "Notes/Edited.md";
const T = 1757100000000;

/** Another device's vault, one version at a time. */
async function elsewhere() {
  const server = new FakeServer(), k = await keys();
  await server.seedDomainMap(k.map, KEYS.domainId);
  let at = T;
  const sealed = { domainKey: k.domainKey, manifestKey: k.manifestKey };
  const edit = (text, parents, { fileId = ID, path = NOTE } = {}) =>
    server.publish({ fileId, path, bytes: enc(text), mtime: at += 1000, parents: parents.map((v) => v.version_id), ...sealed });
  const remove = (parents, { fileId = ID, path = NOTE } = {}) =>
    server.publishTombstone({ fileId, path, manifestKey: k.manifestKey, parents: parents.map((v) => v.version_id) });
  const line = async (from, texts, where) => {
    const made = [];
    for (const text of texts) made.push(from = await edit(text, from === null ? [] : [from], where));
    return made;
  };
  return { server, k, edit, remove, line };
}

/** One receiving device, its data file kept write by write. */
async function device(server, { stored = null, secrets = memorySecrets(), host = new FakeHost(), limit = 1000 } = {}) {
  const writes = [];
  const store = {
    loadData: async () => stored,
    saveData: async (value) => { writes.push(stored = JSON.parse(JSON.stringify(value))); },
  };
  const state = await State.open(store, false, secrets);
  if (state.data.deviceId === null) {
    state.data.serverUrl = "https://sync.example.invalid";
    await state.save();
    await state.stageEnrollment2(KEYS.vrk, "pair");
    await state.adoptSuite2({ root: KEYS.vrk, generation: (await keys()).generation, deviceId: KEYS.deviceId, deviceSecret: KEYS.deviceSecret, purpose: "pair" });
  }
  const transport = new Transport({
    request: (request) => server.request(request), serverUrl: () => state.data.serverUrl,
    device: () => ({ id: KEYS.deviceId, secret: c.unhex(KEYS.deviceSecret) }), edgeHeaders: () => [],
    now: () => host.clock, sleep: async () => undefined, maxAttempts: 2, log: (line) => host.logs.push(line),
  });
  const changes = transport.changes.bind(transport);
  const d = { state, host, transport, writes, secrets, limit };
  transport.changes = (since, wait, most, patience) => changes(since, wait, Math.min(most ?? 1000, d.limit), patience);
  d.timers = new FakeTimers();
  d.engine = new SyncEngine({ state, transport, host, timers: d.timers, now: () => d.timers.now });
  return d;
}

const caughtUp = (d, server) => d.state.data.lastSeq >= server.seq && d.engine.pulls === 0;
const read = async (d, server, until = () => true) => {
  await d.engine.start();
  await d.timers.run(0, () => caughtUp(d, server) && until());
  assert.ok(caughtUp(d, server) && until(), d.host.logs.slice(-40).join("\n"));
};
const stop = async (d, server) => {
  d.engine.stop();
  server.releaseFeed();
  await d.engine.stopAndWait();
};
/** The device reads what stands now, then leaves. */
async function away(server, options) {
  const d = await device(server, options);
  await read(d, server);
  await stop(d, server);
  server.requests.length = 0;
  return d;
}
/** The same device started again, over the same vault and data file, or one of its earlier writes. */
const again = (server, d, { stored = d.writes.at(-1), limit = 1000 } = {}) => {
  d.host.logs.length = 0;
  return device(server, { stored: structuredClone(stored), secrets: d.secrets, host: d.host, limit });
};
const asked = (server) => server.requests.flatMap((request) =>
  request.target === "/v1/chunks/get" ? JSON.parse(request.json).sids
    : request.target.startsWith("/v1/chunks/") ? [request.target.slice("/v1/chunks/".length)] : []);
const files = (d) => Object.fromEntries([...d.host.files.keys()].filter((path) => path.startsWith("Notes/")).sort().map((path) => [path, d.host.text(path)]));
const records = (d) => Object.fromEntries(Object.entries(d.state.data.files).map(([path, record]) => [path, [record.fileId, record.versionId]]).sort());
const texts = (n, tag = "edit") => Array.from({ length: n }, (_, i) => `${tag} ${i + 1}\n`);
const runs = (d) => d.host.logs.filter((line) => line.startsWith("pull decision=caught_up"));

/** Count the writes the vault takes at `path`. */
function written(host, path = NOTE) {
  const writer = host.writer.bind(host), count = { n: 0 };
  host.writer = async (at, ...rest) => { if (at === path) count.n++; return writer(at, ...rest); };
  return count;
}

test("a note edited many times while this device was away is downloaded and written once, however long the run", async () => {
  const { server, line } = await elsewhere();
  const [v0] = await line(null, ["held\n"]);
  let d = await away(server);
  const run = await line(v0, texts(600));
  d = await again(server, d);
  const count = written(d.host);
  await read(d, server);

  assert.equal(d.host.text(NOTE), "edit 600\n");
  assert.equal(d.state.fileByPath(NOTE).versionId, run.at(-1).version_id);
  assert.deepEqual(asked(server), [run.at(-1).sids[0]], "a version the run passed was downloaded");
  assert.equal(count.n, 1);
  assert.equal(server.requests.filter((request) => request.target.startsWith(`/v1/files/${ID}`)).length, 0, "the run asked the server what the page already proves");
  assert.equal(server.files.get(ID).heads.length, 1);
  assert.match(runs(d)[0], new RegExp(`^pull decision=caught_up file=${ID} versions=600 seq=${run[0].seq} through=${run.at(-1).seq} duration_ms=\\d+$`));
  await stop(d, server);
});

test("a run over several pages lands once a page, and never as a copy", async () => {
  const { server, line } = await elsewhere();
  const [v0] = await line(null, ["held\n"]);
  let d = await away(server);
  const run = await line(v0, texts(75));
  d = await again(server, d, { limit: 30 });
  const count = written(d.host);
  await read(d, server);

  assert.deepEqual(files(d), { [NOTE]: "edit 75\n" });
  assert.equal(count.n, 3);
  assert.equal(d.state.fileByPath(NOTE).versionId, run.at(-1).version_id);
  assert.equal(server.requests.filter((request) => request.target.startsWith(`/v1/files/${ID}`)).length, 0);
  await stop(d, server);
});

test("notes edited in turn are fetched together, and no passed version's chunk is asked for", async () => {
  const { server, edit } = await elsewhere();
  const where = (i) => ({ fileId: (0x10000000 + i).toString(16).padStart(32, "0"), path: `Notes/n${i}.md` });
  const newest = [];
  for (let i = 0; i < 20; i++) newest.push(await edit(`held ${i}\n`, [], where(i)));
  let d = await away(server);
  for (let round = 1; round <= 5; round++) for (let i = 0; i < 20; i++) newest[i] = await edit(`n${i} r${round}\n`, [newest[i]], where(i));
  d = await again(server, d);
  await read(d, server);

  for (let i = 0; i < 20; i++) assert.equal(d.host.text(`Notes/n${i}.md`), `n${i} r5\n`);
  assert.deepEqual(asked(server), newest.map((version) => version.sids[0]));
  assert.equal(server.requests.filter((request) => request.target.startsWith("/v1/chunks/")).length, 1);
  await stop(d, server);
});

test("a deletion after a run trashes the last edit, not the version held before it", async () => {
  const { server, line, remove } = await elsewhere();
  const [v0] = await line(null, ["held\n"]);
  let d = await away(server);
  const run = await line(v0, texts(12));
  await remove([run.at(-1)]);
  d = await again(server, d);
  let trashed;
  const trash = d.host.trash.bind(d.host);
  d.host.trash = async (path, ...rest) => { trashed = d.host.text(path); return trash(path, ...rest); };
  await read(d, server);

  assert.equal(trashed, "edit 12\n");
  assert.deepEqual(files(d), {});
  await stop(d, server);
});

for (const [name, breakIt, reason] of [
  ["whose chunk is missing", (server, last) => server.chunks.delete(last.sids[0]), "unknown_chunk"],
  ["the disk refuses", (server, last, d) => {
    const writer = d.host.writer.bind(d.host);
    d.host.writer = async (path, ...rest) => {
      const made = await writer(path, ...rest), write = made.write.bind(made);
      made.write = async (bytes) => {
        if (new TextDecoder().decode(bytes) === "edit 12\n") throw Object.assign(new Error("synthetic"), { code: "EPERM" });
        return write(bytes);
      };
      return made;
    };
  }, "EPERM"],
]) {
  test(`a run ending in a version ${name} leaves the newest that lands, and parks that one`, async () => {
    const { server, line } = await elsewhere();
    const [v0] = await line(null, ["held\n"]);
    let d = await away(server);
    const run = await line(v0, texts(12));
    d = await again(server, d);
    breakIt(server, run.at(-1), d);
    await read(d, server);

    assert.deepEqual(files(d), { [NOTE]: "edit 11\n" });
    assert.equal(d.state.fileByPath(NOTE).versionId, run[10].version_id);
    assert.equal(d.state.data.parked[ID]?.reason, reason);
    assert.deepEqual(d.host.logs.filter((line) => line.startsWith("pull decision=replayed ")).map((line) => line.replace(/ seq=.*/, "")),
      [`pull decision=replayed reason=${reason} file=${ID} versions=12`], "a run that did not land was tried again");
    await stop(d, server);
  });
}

test("a run ends before a version this device cannot open, and before one it may not hold", async () => {
  for (const kind of ["damaged", "large"]) {
    const { server, line } = await elsewhere();
    const [v0] = await line(null, ["held\n"]);
    let d = await away(server);
    const run = await line(v0, texts(11));
    const [last] = await line(run.at(-1), [kind === "large" ? "x".repeat(5000) : "damaged\n"]);
    if (kind === "damaged") server.journal.find((frame) => frame.version_id === last.version_id).manifest_ct = run[3].manifest_ct;
    d = await again(server, d);
    if (kind === "large") d.state.data.policy.perFileMaxBytes = 1000;
    await read(d, server);

    assert.deepEqual(files(d), { [NOTE]: "edit 11\n" }, kind);
    assert.equal(d.state.data.remoteOnly[ID] !== undefined, kind === "large");
    assert.equal(runs(d).length, 1, d.host.logs.join("\n"));
    await stop(d, server);
  }
});

test("no save puts the cursor past an edit that is not on disk, and every save is a place to start again", async () => {
  const { server, line, edit } = await elsewhere();
  const [v0] = await line(null, ["held\n"]);
  const [w0] = await line(null, ["other\n"], { fileId: ID2, path: "Notes/Other.md" });
  let d = await away(server);
  let v = v0, w = w0;
  for (let i = 1; i <= 20; i++) {
    v = await edit(`edit ${i}\n`, [v]);
    w = await edit(`other ${i}\n`, [w], { fileId: ID2, path: "Notes/Other.md" });
  }
  const seqs = new Map(server.journal.map((frame) => [frame.version_id, frame]));
  d = await again(server, d, { limit: 15 });
  const images = [];
  const save = d.state.save.bind(d.state);
  d.state.save = async (...args) => {
    await save(...args);
    images.push({ stored: d.writes.at(-1), files: new Map([...d.host.files].map(([path, file]) => [path, structuredClone(file)])) });
  };
  await read(d, server);
  await stop(d, server);

  assert.ok(images.length >= 6);
  for (const { stored } of images) for (const record of Object.values(stored.files)) {
    const owed = server.journal.filter((frame) => frame.file_id === record.fileId && frame.seq <= stored.lastSeq);
    assert.ok(seqs.get(record.versionId).seq >= owed.at(-1).seq, `the cursor ${stored.lastSeq} is past an edit not applied`);
  }
  for (const image of images) {
    const host = new FakeHost();
    host.clock = d.host.clock;
    for (const [path, file] of image.files) host.files.set(path, file);
    server.requests.length = 0;
    const next = await device(server, { stored: structuredClone(image.stored), secrets: d.secrets, host });
    await read(next, server);
    assert.deepEqual(files(next), { [NOTE]: "edit 20\n", "Notes/Other.md": "other 20\n" });
    assert.equal(server.requests.filter((request) => request.target.startsWith(`/v1/files/${ID}`)).length, 0, "a page read again asked about versions the held one was made from");
    assert.equal(server.files.get(ID).heads.length, 1);
    await stop(next, server);
  }
});

test("a connection lost during a run leaves the cursor before it, and the run lands when it is back", async () => {
  const { server, line } = await elsewhere();
  const [v0] = await line(null, ["held\n"]);
  let d = await away(server);
  await line(v0, texts(12));
  d = await again(server, d);
  const before = d.state.data.lastSeq;
  let lost = 0;
  const getChunk = d.transport.getChunk.bind(d.transport);
  d.transport.getChunk = async (...args) => {
    if (lost++ === 0) {
      assert.equal(d.state.data.lastSeq, before);
      throw new ApiError(0, "unreachable", "synthetic");
    }
    return getChunk(...args);
  };
  await d.engine.start();
  await d.timers.run(120000, () => caughtUp(d, server));
  assert.deepEqual(files(d), { [NOTE]: "edit 12\n" });
  assert.equal(lost, 2);
  await stop(d, server);
});

test("an edit made here, before the run or while its last version downloads, is merged and never written over", async () => {
  for (const when of ["before", "during"]) {
    const { server, k, line } = await elsewhere();
    const [v0] = await line(null, ["top\n\nmiddle\n\nend\n"]);
    let d = await away(server);
    await line(v0, Array.from({ length: 80 }, (_, i) => `top ${i + 1}\n\nmiddle\n\nend\n`));
    d = await again(server, d);
    // As obsyncd lists a file: its newest ten versions and every head.
    const getFile = d.transport.getFile.bind(d.transport);
    d.transport.getFile = async (...args) => {
      const file = await getFile(...args);
      return { ...file, versions: file.versions.filter((version, i) => i < 10 || file.heads.includes(version.version_id)) };
    };
    const mine = () => d.host.seed(NOTE, "top\n\nmiddle\n\nend, mine\n", T + 9e6);
    if (when === "before") mine();
    else {
      const getChunk = d.transport.getChunk.bind(d.transport);
      let once = true;
      d.transport.getChunk = async (...args) => {
        const body = await getChunk(...args);
        if (once) { once = false; mine(); }
        return body;
      };
    }
    await d.engine.start();
    const settled = () => caughtUp(d, server) && server.files.get(ID).heads.length === 1 && d.host.text(NOTE) === "top 80\n\nmiddle\n\nend, mine\n";
    await d.timers.run(60000, settled);
    assert.ok(settled(), `${when}: ${d.host.text(NOTE)}\n${d.host.logs.join("\n")}`);
    assert.equal(Object.keys(files(d)).length, 1, "a conflict copy was made");
    const head = server.files.get(ID).versions.find((version) => version.version_id === server.files.get(ID).heads[0]);
    assert.equal((await decodeRecordManifest({ manifestKey: k.manifestKey, state: d.state, ...d.engine.contextValue }, { ...head, file_id: ID })).size, 26);
    if (when === "before") assert.equal(d.host.logs.some((line) => /^pull decision=(caught_up|replayed) /.test(line)), false, "a note with an edit of its own started a run");
    await stop(d, server);
  }
});

test("a run ends before a move, a deletion, an automatic answer, a reseeded version, this device's own and a live fork", async () => {
  for (const kind of ["move", "deletion", "answer", "migration_origin", "own", "fork", "no_heads"]) {
    const { server, k, line, edit, remove } = await elsewhere();
    const [v0] = await line(null, ["held\n"]);
    let d = await away(server);
    const run = await line(v0, texts(4));
    const tip = run.at(-1);
    if (kind === "move") await edit("moved\n", [tip], { path: "Notes/Moved.md" });
    else if (kind === "deletion") await remove([tip]);
    else if (kind === "own") await server.publish({ fileId: ID, path: NOTE, bytes: enc("own\n"), mtime: T + 5e6, parents: [tip.version_id],
      deviceId: KEYS.deviceId, domainKey: k.domainKey, manifestKey: k.manifestKey });
    else if (kind === "fork" || kind === "no_heads") {
      const side = await edit("other side\n", [run[2]]);
      const next = await edit("edit 5\n", [tip]);
      await edit("both\n", [side, next]);
    } else {
      const manifest = await decodeRecordManifest(d.engine.contextValue ?? { ...(await rig()).context }, tip);
      await server.publishManifest({ fileId: ID, manifest: { ...manifest, [kind]: kind === "answer" ? true : "ab".repeat(48) }, sids: tip.sids,
        bytes: tip.bytes, parents: [tip.version_id], deviceId: "ff".repeat(16), manifestKey: k.manifestKey });
    }
    d = await again(server, d);
    const changes = d.transport.changes;
    d.transport.changes = async (...args) => {
      const page = await changes(...args);
      const side = page.changes.find((change) => change.version_id === server.journal.at(-3).version_id);
      if (side !== undefined && kind === "fork") side.heads = [side.version_id, ...side.heads];
      if (side !== undefined && kind === "no_heads") side.heads = [];
      return page;
    };
    await read(d, server);
    assert.match(runs(d)[0] ?? "", / versions=4 /, `${kind}\n${d.host.logs.join("\n")}`);
    await stop(d, server);
  }
});

test("a run goes on past the other side of a closed fork, which is still judged in its own turn", async () => {
  const { server, line, edit } = await elsewhere();
  const [v0, v1] = await line(null, ["older\n", "held\n"]);
  let d = await away(server);
  const early = await edit("early side\n", [v0]);
  const [v2, v3] = await line(v1, ["two\n", "three\n"]);
  const side = await edit("side\n", [v2]);
  const [v4] = await line(v3, ["four\n"]);
  await edit("both\n", [v4, side, early]);
  d = await again(server, d, { limit: 5 });
  await read(d, server);
  assert.deepEqual(files(d), { [NOTE]: "both\n" });
  assert.equal(runs(d).length, 1, d.host.logs.join("\n"));
  assert.match(runs(d)[0], / versions=3 /);
  for (const version of [early, side]) {
    assert.ok(d.host.logs.some((line) => line.includes("decision=skipped") && !line.includes("caught_up") && line.endsWith(` seq=${version.seq}`)), `seq ${version.seq} had no turn of its own`);
  }
  await stop(d, server);
});

test("a version for the background lane starts and joins no run", async () => {
  const r = await rig();
  const sealed = { domainKey: r.keys.domainKey, manifestKey: r.keys.manifestKey };
  const { applyChange } = require("../build/sync/pull.js");
  const made = [];
  for (const [i, text] of ["held\n", "one\n", "two\n", "large, large\n"].entries()) {
    made.push(await r.server.publish({ fileId: ID, path: NOTE, bytes: enc(text), mtime: T + i, parents: i === 0 ? [] : [made[i - 1].version_id], ...sealed }));
  }
  assert.equal(await applyChange(r.context, made[0]), "applied");
  r.context.catchUp = new CatchUp(r.context, made.slice(1), 10);
  assert.equal(await r.context.catchUp.apply(made[1]), true);
  assert.equal(r.host.text(NOTE), "two\n");
});

test("a paused note takes no run", async () => {
  const { server, line } = await elsewhere();
  const [v0] = await line(null, ["held\n"]);
  let d = await away(server);
  await line(v0, texts(5));
  d = await again(server, d);
  d.state.data.paused[ID] = { path: NOTE };
  await read(d, server);
  assert.deepEqual(files(d), { [NOTE]: "held\n" });
  await stop(d, server);
});

test("a page's chunks are asked for once a run, a move and a deletion included", () => {
  const frame = (id, parents = [], more = {}) => ({ version_id: id, parents, ...more });
  const a1 = frame("a1", ["a0"]), b1 = frame("b1", ["b0"]), a2 = frame("a2", ["a1"]), a3 = frame("a3", ["a1"]),
    a4 = frame("a4", ["a2", "a3"]), b2 = frame("b2", ["b1"], { deleted: true }), c1 = frame("c1");
  assert.deepEqual(upcoming([a1, b1, a2, a3, a4, b2, c1]).map((change) => change.version_id), ["a4", "b1", "b2", "c1"]);
});

/** A history another two devices could have made: edits, forks, merges, moves, deletions, and notes made again. */
async function history(seed) {
  const world = await elsewhere();
  const { server, edit, remove } = world;
  let x = seed * 2654435761 >>> 0;
  const roll = (n) => { x ^= x << 13; x >>>= 0; x ^= x >>> 17; x ^= x << 5; x >>>= 0; return x % n; };
  const notes = [0, 1, 2].map((i) => ({ fileId: `b${i}`.repeat(16), path: `Notes/r${i}.md`, heads: [], gone: false }));
  let n = 0;
  const act = async (note) => {
    const where = { fileId: note.fileId, path: note.path }, tip = note.heads[0];
    const roll20 = roll(20);
    if (note.heads.length === 2) {
      if (roll20 < 8) note.heads = [await edit(`t${n++}\n`, note.heads, where)];
      else { const side = roll(2); note.heads[side] = await edit(`t${n++}\n`, [note.heads[side]], where); }
    } else if (roll20 < 13 || note.gone) { note.heads = [await edit(`t${n++}\n`, [tip], where)]; note.gone = false; }
    else if (roll20 < 16) note.heads = [await edit(`t${n++}\n`, [tip], where), await edit(`t${n++}\n`, [tip], where)];
    else if (roll20 < 18) { where.path = note.path = `Notes/m${n}.md`; note.heads = [await edit(`t${n++}\n`, [tip], where)]; }
    else { note.heads = [await remove([tip], where)]; note.gone = true; }
  };
  for (const note of notes) note.heads = [await edit(`t${n++}\n`, [], note)];
  return { ...world, more: async (count) => {
    for (let i = 0; i < count; i++) await act(notes[roll(3)]);
    // Close every fork, so the end does not rest on which side a device settles first.
    for (const note of notes) if (note.heads.length === 2) note.heads = [await edit(`t${n++}\n`, note.heads, note)];
  } };
}

test("any history of edits, forks, merges, moves and deletions ends as it does applied one version at a time", async () => {
  let took = 0;
  for (let seed = 1; seed <= 40; seed++) {
    const ends = [];
    for (const limit of [1, 1000, 7]) {
      const { server, more } = await history(seed);
      let d = await away(server);
      await more(40);
      const heads = JSON.stringify([...server.files].map(([id, file]) => [id, file.heads.length]));
      d = await again(server, d, { limit });
      const trashed = [], trash = d.host.trash.bind(d.host);
      d.host.trash = async (path, ...rest) => { trashed.push([path, d.host.text(path)]); return trash(path, ...rest); };
      await read(d, server);
      if (limit === 1) assert.equal(runs(d).length, 0);
      if (limit === 1000) took += runs(d).length;
      const place = new Map(server.journal.map((frame) => [frame.version_id, frame.seq]));
      ends.push({ files: files(d), records: Object.entries(records(d)).map(([path, [id, version]]) => [path, id, place.get(version)]),
        trashed, heads: JSON.stringify([...server.files].map(([id, file]) => [id, file.heads.length])) === heads });
      await stop(d, server);
    }
    assert.deepEqual(ends[1], ends[0], `seed ${seed}, whole feed in one page`);
    assert.deepEqual(ends[2], ends[0], `seed ${seed}, pages of seven`);
  }
  assert.ok(took > 40, `only ${took} runs were taken`);
});
