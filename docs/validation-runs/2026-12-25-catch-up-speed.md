# Catching up on edited notes: before and after 1.1.13's run rule — 2026-12-25

How long a device that was away takes to catch up on notes another device
edited many times, on 1.1.12 and with the change in 1.1.13 that applies a run
of edits as its last one ([architecture](../architecture.md), section 4).

**These are the author's own runs. Nobody else has reproduced them.** They are
a harness on one laptop, not the Obsidian app and not a device campaign.

## Setup

- Apple M1 Max, 64 GiB, macOS 27.0.1, Node 26.13.0, APFS on the internal disk.
  Other work shared the laptop, so each run carries its one-minute load
  average, taken when it ended.
- **Before:** plugin and server at `32d6ddae` (1.1.12). **After:** the plugin at
  the commit that adds this record; `main.js` SHA-256
  `519963f3f12176c56c9b91ff7d5151717a8839c7fb0501d665b4826e6e1c2a22`. Both used
  the same `32d6ddae` server binary, a release build on loopback.
- Runs alternate before, after, before, after, one process each. Timings waited
  for a lock, so no two overlapped.

## Method, closely enough to rebuild it

1. Start `obsyncd serve` on an empty data folder (`OBSYNC_EDGE=none`, port 0).
2. Enrol device A and pair device B through the plugin's own `Transport` and
   pairing code. A uses the in-memory vault of `plugin/test/fake.mjs`. B uses
   the real `ObsidianHost` in its desktop file mode over a real folder, the
   real `SyncEngine`, and HTTP through `fetchHttp`.
3. A writes N notes of about 3 KB under `Notes/` and pushes them. B syncs them
   and stops; its folder, saved data and secrets are kept as the starting point.
4. A pushes V more versions of each note, 12 notes in flight, so the versions of
   different notes interleave in the feed as they would from real editing.
5. Each timed run copies B's folder and saved data, starts a new engine on them,
   and stops the clock when the feed position has reached the server's head,
   nothing is parked and no entry is waiting. Every flush, write and data save
   is real; B's data file is written as JSON at each save.
6. "Among N others" adds N one-byte notes, in 200 folders, to B's folder and
   records before the start.
7. Network cases put a TCP proxy between B and the server that delays each
   direction by half the round trip, caps the download rate, and in the drop
   case closes a connection once it has carried 3 MB. The background-priority
   case runs under `taskpolicy -b`.
8. After every run the text of every note is compared with the last version
   pushed, and the folder must hold exactly the N notes: a conflict copy or a
   missing note fails the run.

"Versions written" counts `decision=applied` lines, "runs taken" counts
`decision=caught_up`, "full flushes" counts `FileHandle.sync` calls.

## Results

| Case | Before: median | range (s) | runs | After: median | range (s) | runs | Ratio of medians |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 20 notes, 100 edits each | 27.49 s | 24.56 to 37.80 | 6 | 0.89 s | 0.80 to 1.17 | 6 | 30.9x |
| 20 notes, 10 edits each, among 8,000 others | 7.05 s | 7.04 to 7.08 | 3 | 0.97 s | 0.96 to 0.98 | 3 | 7.2x |
| 1 note, 1,500 edits (two pages) | 26.14 s | 24.57 to 26.94 | 3 | 0.36 s | 0.35 to 0.36 | 3 | 73.4x |
| 20 notes, 10 edits, 100 ms round trip, 10 Mbit/s | 4.20 s | 4.19 to 4.22 | 3 | 1.21 s | 1.21 to 1.21 | 3 | 3.5x |
| 20 notes, 10 edits, 300 ms round trip, 10 Mbit/s | 5.94 s | 5.93 to 6.00 | 3 | 2.41 s | 2.41 to 2.42 | 3 | 2.5x |
| 20 notes, 10 edits, background CPU priority (estimate of an old device) | 5.54 s | 5.31 to 6.00 | 3 | 1.30 s | 1.18 to 1.44 | 3 | 4.3x |
| 20 notes, 100 edits, 20 ms, 20 MB/s, connections dropped every 3 MB | 26.91 s | 26.63 to 27.18 | 2 | 1.11 s | 1.07 to 1.15 | 2 | 24.3x |
| 20 notes, 10 edits, among 50,000 others | 35.12 s | 33.72 to 37.15 | 3 | 4.68 s | 4.61 to 5.08 | 3 | 7.5x |

- The two batches of the headline case ran under different load: runs 1 to 3 at
  6.5 to 8.4 (before: 30.15 to 37.80 s; after: 0.95 to 1.17 s), runs 4 to 6 at
  4.4 to 6.1 (before: 24.56 to 24.84 s; after: 0.80 to 0.82 s).
- The gain grows with the number of edits to a note. At 10 edits it is 7.2 times
  among 8,000 other notes, not 10, and 2.5 to 3.5 times on a slow link, where
  the round trips and the page itself take most of what is left.
- In the 3 MB drop case the new build moved too little data to reach the drop:
  its runs had none. They say nothing about a dropped connection. The section
  "Dropped connections" does.

The feed comes in pages of up to 1,000 entries, so 2,000 versions of 20 notes
are more than one page and a note is written once for each page it appears in.

## Every run

**20 notes, 100 edits each**

| Run | Build | Time | Load | Versions written | Runs taken | Full flushes | Chunk requests | Saves (MiB) | Peak memory | Drops |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | before | 34.36 s | 6.6 | 2000 | 0 | 4000 | 33 | 2001 (15.0) | 129 MiB | 0 |
| 1 | after | 1.17 s | 6.5 | 32 | 32 | 64 | 3 | 33 (0.2) | 106 MiB | 0 |
| 2 | before | 37.80 s | 8.3 | 2000 | 0 | 4000 | 33 | 2002 (15.0) | 130 MiB | 0 |
| 2 | after | 1.03 s | 8.4 | 32 | 32 | 64 | 2 | 33 (0.2) | 107 MiB | 0 |
| 3 | before | 30.15 s | 7.8 | 2000 | 0 | 4000 | 33 | 2002 (15.0) | 126 MiB | 0 |
| 3 | after | 0.95 s | 7.5 | 32 | 32 | 64 | 2 | 34 (0.3) | 104 MiB | 0 |
| 4 | before | 24.56 s | 4.4 | 2000 | 0 | 4000 | 33 | 2002 (15.0) | 128 MiB | 0 |
| 4 | after | 0.80 s | 4.5 | 32 | 32 | 64 | 2 | 34 (0.3) | 108 MiB | 0 |
| 5 | before | 24.56 s | 5.3 | 2000 | 0 | 4000 | 33 | 2002 (15.0) | 132 MiB | 0 |
| 5 | after | 0.82 s | 5.3 | 32 | 32 | 64 | 2 | 34 (0.3) | 103 MiB | 0 |
| 6 | before | 24.84 s | 6.1 | 2000 | 0 | 4000 | 33 | 2002 (15.0) | 129 MiB | 0 |
| 6 | after | 0.81 s | 6.1 | 32 | 32 | 64 | 2 | 34 (0.3) | 102 MiB | 0 |

**20 notes, 10 edits each, among 8,000 others**

| Run | Build | Time | Load | Versions written | Runs taken | Full flushes | Chunk requests | Saves (MiB) | Peak memory | Drops |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | before | 7.05 s | 9.3 | 200 | 0 | 400 | 5 | 200 (530.5) | 342 MiB | 0 |
| 1 | after | 0.97 s | 9.8 | 20 | 20 | 40 | 1 | 20 (53.1) | 274 MiB | 0 |
| 2 | before | 7.08 s | 9.9 | 200 | 0 | 400 | 5 | 200 (530.5) | 344 MiB | 0 |
| 2 | after | 0.96 s | 9.5 | 20 | 20 | 40 | 1 | 20 (53.1) | 273 MiB | 0 |
| 3 | before | 7.04 s | 9.2 | 200 | 0 | 400 | 5 | 200 (530.5) | 341 MiB | 0 |
| 3 | after | 0.98 s | 10.0 | 20 | 20 | 40 | 1 | 20 (53.1) | 263 MiB | 0 |

**1 note, 1,500 edits (two pages)**

| Run | Build | Time | Load | Versions written | Runs taken | Full flushes | Chunk requests | Saves (MiB) | Peak memory | Drops |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | before | 24.57 s | 6.5 | 1500 | 0 | 3000 | 25 | 1502 (2.0) | 122 MiB | 0 |
| 1 | after | 0.36 s | 6.4 | 2 | 2 | 4 | 2 | 4 (0.0) | 106 MiB | 0 |
| 2 | before | 26.94 s | 5.8 | 1500 | 0 | 3000 | 25 | 1501 (2.0) | 127 MiB | 0 |
| 2 | after | 0.35 s | 5.8 | 2 | 2 | 4 | 2 | 4 (0.0) | 102 MiB | 0 |
| 3 | before | 26.14 s | 6.8 | 1500 | 0 | 3000 | 25 | 1501 (2.0) | 126 MiB | 0 |
| 3 | after | 0.36 s | 6.8 | 2 | 2 | 4 | 2 | 4 (0.0) | 106 MiB | 0 |

**20 notes, 10 edits, 100 ms round trip, 10 Mbit/s**

| Run | Build | Time | Load | Versions written | Runs taken | Full flushes | Chunk requests | Saves (MiB) | Peak memory | Drops |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | before | 4.20 s | 4.4 | 200 | 0 | 400 | 5 | 200 (1.5) | 100 MiB | 0 |
| 1 | after | 1.21 s | 4.4 | 20 | 20 | 40 | 1 | 21 (0.2) | 97 MiB | 0 |
| 2 | before | 4.19 s | 4.3 | 200 | 0 | 400 | 5 | 201 (1.5) | 101 MiB | 0 |
| 2 | after | 1.21 s | 4.2 | 20 | 20 | 40 | 1 | 20 (0.1) | 97 MiB | 0 |
| 3 | before | 4.22 s | 4.3 | 200 | 0 | 400 | 5 | 201 (1.5) | 100 MiB | 0 |
| 3 | after | 1.21 s | 4.3 | 20 | 20 | 40 | 1 | 21 (0.2) | 98 MiB | 0 |

**20 notes, 10 edits, 300 ms round trip, 10 Mbit/s**

| Run | Build | Time | Load | Versions written | Runs taken | Full flushes | Chunk requests | Saves (MiB) | Peak memory | Drops |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | before | 6.00 s | 4.5 | 200 | 0 | 400 | 5 | 201 (1.5) | 101 MiB | 0 |
| 1 | after | 2.41 s | 4.5 | 20 | 20 | 40 | 2 | 21 (0.2) | 98 MiB | 0 |
| 2 | before | 5.94 s | 4.4 | 200 | 0 | 400 | 5 | 201 (1.5) | 101 MiB | 0 |
| 2 | after | 2.41 s | 4.4 | 20 | 20 | 40 | 2 | 21 (0.2) | 98 MiB | 0 |
| 3 | before | 5.93 s | 4.7 | 200 | 0 | 400 | 5 | 201 (1.5) | 102 MiB | 0 |
| 3 | after | 2.42 s | 4.7 | 20 | 20 | 40 | 2 | 21 (0.2) | 98 MiB | 0 |

**20 notes, 10 edits, background CPU priority (estimate of an old device)**

| Run | Build | Time | Load | Versions written | Runs taken | Full flushes | Chunk requests | Saves (MiB) | Peak memory | Drops |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | before | 5.54 s | 4.8 | 200 | 0 | 400 | 5 | 200 (1.5) | 99 MiB | 0 |
| 1 | after | 1.18 s | 4.8 | 20 | 20 | 40 | 1 | 21 (0.2) | 95 MiB | 0 |
| 2 | before | 6.00 s | 4.6 | 200 | 0 | 400 | 5 | 200 (1.5) | 98 MiB | 0 |
| 2 | after | 1.30 s | 4.6 | 20 | 20 | 40 | 2 | 20 (0.1) | 96 MiB | 0 |
| 3 | before | 5.31 s | 4.3 | 200 | 0 | 400 | 5 | 201 (1.5) | 99 MiB | 0 |
| 3 | after | 1.44 s | 4.9 | 20 | 20 | 40 | 2 | 20 (0.1) | 95 MiB | 0 |

**20 notes, 100 edits, 20 ms, 20 MB/s, connections dropped every 3 MB**

| Run | Build | Time | Load | Versions written | Runs taken | Full flushes | Chunk requests | Saves (MiB) | Peak memory | Drops |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | before | 26.63 s | 7.0 | 2000 | 0 | 4000 | 33 | 2002 (15.0) | 124 MiB | 2 |
| 1 | after | 1.07 s | 6.8 | 32 | 32 | 64 | 2 | 34 (0.3) | 103 MiB | 0 |
| 2 | before | 27.18 s | 6.3 | 2000 | 0 | 4000 | 33 | 2001 (15.0) | 128 MiB | 2 |
| 2 | after | 1.15 s | 6.1 | 32 | 32 | 64 | 3 | 33 (0.2) | 108 MiB | 0 |

**20 notes, 10 edits, among 50,000 others**

| Run | Build | Time | Load | Versions written | Runs taken | Full flushes | Chunk requests | Saves (MiB) | Peak memory | Drops |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | before | 33.72 s | 9.1 | 200 | 0 | 400 | 5 | 200 (3289.5) | 1120 MiB | 0 |
| 1 | after | 4.61 s | 9.0 | 20 | 20 | 40 | 1 | 20 (328.9) | 1072 MiB | 0 |
| 2 | before | 35.12 s | 9.4 | 200 | 0 | 400 | 5 | 200 (3289.5) | 1153 MiB | 0 |
| 2 | after | 5.08 s | 12.3 | 20 | 20 | 40 | 1 | 20 (328.9) | 1042 MiB | 0 |
| 3 | before | 37.15 s | 16.1 | 200 | 0 | 400 | 5 | 200 (3289.5) | 1136 MiB | 0 |
| 3 | after | 4.68 s | 18.5 | 20 | 20 | 40 | 1 | 20 (328.9) | 1047 MiB | 0 |

## Killed part way

While a device on the new build caught up on 20 notes with 100 edits each, the
saved data and the folder were copied at several moments: what a kill at that
moment leaves. Each copy was then started again and run to the end.

| Copy | Saved feed position | Restart to caught up | Runs taken | Result |
| --- | --- | --- | --- | --- |
| 1 | 52 of 4054 | 0.84 s | 32 | every note at its last version, no copy |
| 2 | 55 of 4054 | 0.89 s | 30 | every note at its last version, no copy |
| 3 | 59 of 4054 | 0.82 s | 28 | every note at its last version, no copy |
| 4 | 63 of 4054 | 0.92 s | 26 | every note at its last version, no copy |
| 5 | 67 of 4054 | 0.89 s | 24 | every note at its last version, no copy |
| 6 | 71 of 4054 | 0.73 s | 22 | every note at its last version, no copy |
| 7 | 2053 of 4054 | 0.70 s | 19 | every note at its last version, no copy |
| 8 | 2055 of 4054 | 0.44 s | 18 | every note at its last version, no copy |
| 9 | 2059 of 4054 | 0.60 s | 15 | every note at its last version, no copy |
| 10 | 2063 of 4054 | 0.38 s | 14 | every note at its last version, no copy |
| 11 | 2067 of 4054 | 0.35 s | 12 | every note at its last version, no copy |
| 12 | 2071 of 4054 | 0.32 s | 10 | every note at its last version, no copy |

This copies the state in place of killing the process, so it does not cover a
power loss that drops writes the disk had accepted.

## Dropped connections

A first attempt closed a connection once it had carried 1.3 MB, a little over
one page of the feed. The new build again met no drop, because its 2.2 MB is
spread over several connections:

| Run | Build | Time | Load | Drops | Versions written | Runs taken | Chunk requests |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | after | 1.27 s | 14.0 | 0 | 32 | 32 | 3 |
| 2 | after | 1.34 s | 13.7 | 0 | 32 | 32 | 3 |
| 3 | before | 31.55 s | 10.5 | 6 | 2000 | 0 | 33 |
| 4 | after | 1.19 s | 10.2 | 0 | 32 | 32 | 3 |

So the proxy instead closed every open connection at set moments of the
catch-up (new build, 20 ms round trip, 5 MB/s). This checks the result, not
the speed:

| Cut at | Caught up in | Lines naming a lost request | Versions written | Runs taken | Result |
| --- | --- | --- | --- | --- | --- |
| 100 ms (position 52, 0 written), 300 ms (position 52, 0 written), 500 ms (position 52, 0 written) | 2.35 s | 3 | 32 | 32 | every note at its last version, no copy |
| 200 ms (position 52, 0 written), 400 ms (position 52, 0 written), 600 ms (position 52, 0 written) | 2.47 s | 1 | 32 | 32 | every note at its last version, no copy |
| 250 ms (position 52, 0 written), 450 ms (position 52, 0 written), 650 ms (position 52, 0 written) | 2.64 s | 1 | 32 | 32 | every note at its last version, no copy |
| 350 ms (position 52, 0 written), 550 ms (position 52, 0 written), 750 ms (position 52, 0 written) | 2.86 s | 1 | 32 | 32 | every note at its last version, no copy |
| 700 ms (position 63, 5 written), 900 ms (position 73, 10 written) | 2.19 s | 0 | 32 | 32 | every note at its last version, no copy |

The first four runs were cut while the page or the first chunks were on their
way, before anything was written. In the fifth, writing had begun and its
chunks had already arrived, so no request was lost. No run here lost the
download of a run's last edit half way; `plugin/test/catch-up.test.mjs` ("a
connection lost during a run leaves the cursor before it, and the run lands
when it is back") covers that on the test rig.

## Opening a page of manifests first

A run's manifests are opened before its last edit is written. For one note with
1,000 versions in one page (the test rig's in-memory vault, load 40, five
rounds): 185, 201, 180, 183 and 180 ms, 6 to 9 MiB of short-lived memory, none
of it kept. The page itself is 1.0 MiB of JSON already in memory. Before,
each of those manifests was opened too, one at a time.

## Failed or discarded

- The first three attempts to create the data stopped at once: an editing
  mistake had cut the harness's library short. No timing came from them.
- No timed run was discarded.
- The first kill test failed before it tested anything (`pin_mismatch`): the
  harness restarted each copy with the secret store of a later moment. It now
  copies both at once, and the run above is the one after that repair.
- One attempt at the kill and drop runs died at start: the machine's Node was
  being upgraded. The run above used the official Node 26.13.0 build, checked
  against its published SHA-256; the earlier runs used the package manager's 26.13.0.
- An earlier trial patch, which skipped an edit on the server's word that a newer
  one exists, was dropped because it failed two existing tests. Its times are not
  used here.

## What was not measured

- The Obsidian app itself, on a desktop or a phone. The journeys of
  [validation](../validation.md) are still required.
- Windows, Linux, iOS and Android; a real slow network; a real old device
  (background priority on this laptop is only an estimate).
- An account with 50,000 versions waiting. The largest backlogs here are 2,000
  versions of 20 notes and 1,500 of one note.
- A note open in an editor while the device catches up.
- Battery or energy use.
