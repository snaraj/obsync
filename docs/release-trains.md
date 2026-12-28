# Release trains after 1.1.5

The [approved scope](https://github.com/snaraj/obsync/issues/254#issuecomment-5973109483)
of 2026-10-03 keeps the **v1.1.x patch train** and replaces the descriptive
milestones and proposed 1.2.0 start. The table lists the work assigned to
each version. See [Composition and acceptance](#composition-and-acceptance)
for the evidence required before a release is complete.

| Release | Scope | Issues |
| --- | --- | --- |
| [v1.1.6](https://github.com/snaraj/obsync/milestone/31) | Native Rust CLI discovery, contexts and verified installation | #255 |
| [v1.1.7](https://github.com/snaraj/obsync/milestone/33) | First-sync writes, background performance, load-test regressions, measured pipeline/design work and CLI usability | #274, #277, #283, #319, #325, #329 |
| [v1.1.8](https://github.com/snaraj/obsync/milestone/37) | End-to-end encryption assurance, strict recovery, client key custody, configurable device revocation and build/CI dependency updates | #344, #346; dependency PRs #348–#355 |
| [v1.1.9](https://github.com/snaraj/obsync/milestone/38) | Security dependency repairs: Node build runtime, server trust bundle and documentation certifi | #357, #362, #363 |
| [v1.1.10](https://github.com/snaraj/obsync/milestone/39) | Maintenance: dependency updates, CI flake repairs, dashboard language and control contrast, neutral documentation, comment cleanup outside the plugin | #328, #338, #341, #343, #359, #360, #361, #366 |
| [v1.1.11](https://github.com/snaraj/obsync/milestone/40) | Force sync with the server, a copyable recovery backup with a direct way back to the encryption upgrade, and pairing again after a missed encryption upgrade | #364, #369, #370 |
| [v1.1.12](https://github.com/snaraj/obsync/milestone/41) | Pairing again after a rotation without a false upload question, and the mobile harness tests' disk-space dependence | #373, #376 |
| [v1.1.13](https://github.com/snaraj/obsync/milestone/34) | One folder record per folder id, conflict notices grouped per note, a too-large file refused before upload, plain HTTP refused at the transport, a stopped status, a revoked device's addresses deleted after 30 days, quieter server logs, the Node and Rust builder images, a peer pause during an offline edit, and folder selection changes | #321, #330, #340, #341, #375, #386, #387, #419 (dependency PRs #392 and #395), #421, #422, #425, #431 |
| [v1.1.14](https://github.com/snaraj/obsync/milestone/35) | Management authentication, device lifecycle, MCP observe, pairing confirmation and physical-phone blind-start/readback evidence, remaining concurrent-input timing, and final integrated acceptance | [#254](https://github.com/snaraj/obsync/issues/254): phone acceptance (from #290, #314, #339), roadmap features (from #256, #258, #261), closing evidence (from #262) |
| [v1.1.15](https://github.com/snaraj/obsync/milestone/32) | Deferred export, backup/recovery and co-editing engine | [#254](https://github.com/snaraj/obsync/issues/254): roadmap features (from #260, #315, #317) |
| [v1.1.16](https://github.com/snaraj/obsync/milestone/36) | Large-file limits, mobile streaming and measured device ceilings | [#254](https://github.com/snaraj/obsync/issues/254): large files (from #331, #332) |

#325 separates the immediate measurements, pipeline improvements, reviewed
state/migration design and bounded experiments from #315's later engine. Its
experimental engine code does not ship in 1.1.7. #319 moves out of the deferred
bucket into 1.1.7. #254 closes only after the integrated 1.1.14 management
train's public artifact and live acceptance, with #262's closing evidence among
its sections since 2026-11-10; the explicit 1.1.15 work stays open there.

**2026-10-12.** The security release (#344, #346, PR #347) takes **v1.1.8**.
The former v1.1.8–v1.1.11 groups move forward one patch with their original
scope and acceptance criteria. These include #339 and #340 for pairing and
phone validation (2026-10-09) and #330, #331 and #332 for large files
(2026-10-05).

**2026-10-13.** All six Dependabot PRs (#348–#353) are part of the
**v1.1.8** security artifact PR (#347). This updates the Node
build runtime/image to 26.11.1, the Rust builder image to 1.99.0, CodeQL
actions to 4.38.3, setup-node to 7.1.0, upload-artifact to 7.0.2 and
download-artifact to 8.0.2. The repository Rust compiler stays pinned to
1.98.0 independently of its builder image. These changes require coherent
pins and fresh composed validation; the six PRs do not publish separate
releases. Later release memberships and numbering remain unchanged.

**2026-10-19.** Two further **v1.1.8** updates supersede the Node and
CodeQL pins above. #354 specifies Node 26.12.0 with npm 11.20.0 and #355
specifies CodeQL 4.39.0. The other dependencies and Rust compiler pin
remain unchanged.

For this release only, the owner waived physical-phone verification as a
merge gate. The three unattended Android-emulator/native-desktop runs in
[the measured record](validation-runs/2026-10-17-unattended-mobile-acceptance.md)
remain emulator evidence. Physical-phone acceptance remains **NOT_RUN**;
the waiver does not establish iOS, stock Android, OEM lifecycle or
hardware-backed credential-storage behavior. The general physical-device
requirement and later trains are unchanged. Required CI and independent
approval of the final commit still apply.

**2026-11-01.** Three releases changed the order of the remaining groups.
Each moved the following groups forward one patch without changing their
membership or acceptance requirements.

- **v1.1.9** covers the dependency repairs in #357, #362 and #363. The
  former v1.1.9–v1.1.12 groups move to v1.1.10–v1.1.13.
- **v1.1.10** covers maintenance (#328, #338, #341 F1/F2, #343, #359, #360,
  #361, #366). The former v1.1.10–v1.1.13 groups move to v1.1.11–v1.1.14.
- **v1.1.11** adds Force sync (#369) and restores pairing for devices that
  missed an encryption upgrade (#370), alongside #364. The former
  v1.1.11–v1.1.14 groups move to v1.1.12–v1.1.15, confirmed on 2026-11-02.

**2026-11-02.** For **v1.1.11** only, the owner waived physical-phone
verification before merge. The [desktop run](validation-runs/2026-11-02-train-1.1.11.md)
stands. The post-publication check requires pairing a physical iPhone
removed by the upgrade, keeping its older key, and running Force sync.
The waiver establishes no iPhone result and leaves later requirements intact.

On **v1.1.11**, pairing again prompted an upload of 149 notes already on
the server (#376). **v1.1.12** combines the fix with #373. The former
v1.1.12–v1.1.15 groups move to v1.1.13–v1.1.16 with their membership and
acceptance requirements unchanged.

From v1.1.12 an Android emulator running the official Obsidian app may
stand in for the phone under AGENTS.md step 7. For **v1.1.12** only,
the owner waived both pre-merge journeys and required pairing a physical
iPhone on the published release instead. For both v1.1.11 and v1.1.12,
record the post-publication result and fix any failure in the next patch.
The [phone record](validation-runs/2026-11-02-phone-1.1.12.md)
distinguishes successful pairing on v1.1.12 from Force sync on the phone,
which remains unverified.

## v1.1.13 release scope

The folder, notice, transport and sync-status fixes ship together with
the build updates. The file-size check in #330 rejects files that cannot
fit before sending any content. Larger limits remain tracked in #254.
The server logs answered health probes at debug level and records one
`device_joined` event per pairing (#321). The remaining log changes stay
open. The privacy changes in #341 cover revoked-device address retention
and the Privacy page.

A returning device can receive a pause while reconciling an offline
edit (#421). Check that a queued merge leaves the paused bytes alone,
that an active write finishes before the pause, and that both versions
remain available after a restart and Resume.

For #422, move a note outside the synced folders, then expand the selection
to include its new location. Check that both devices show one note with
the same history. When the move completes during replay, verify that sync
avoids fetching the same file record again and still recovers a missing
version.

The build updates (#419) replace #372 and #381. The Rust builder uses
the 1.100.1 version requested in #392 with a refreshed image digest.
Node 26.15.1 supersedes 26.15.0 from #395 and includes npm 11.21.3.
The compiler versions remain Rust 1.98.0 and TypeScript 5.9.3.
Neither image update releases separately. The release also updates the
merge instructions (#425) and makes stalled candidates visible in the
weekly audit (#431). See the [desktop and Android emulator results](validation-runs/2026-12-28.md).

The [remaining work](https://github.com/snaraj/obsync/issues/254#issuecomment-6786811177)
tracks device, management and large-file acceptance across later releases.
The phone readback and concurrent typing checks from #314 and #339 remain
required alongside pairing confirmation (#290). The native conflict-notice
check remains on #340. Existing-server setup (#257) and storage deployment
(#259) are outside the planned scope. Outstanding acceptance evidence from
#321, #340 and #341 stays on those issues through delivery,
then moves to #254.

## Composition and acceptance

Each numbered release is assembled into one artifact PR before the merge.
Internal work branches can remain separate during implementation and review.
This preserves automatic publication on an artifact merge while keeping the
approved train intact. Documentation-only changes do not publish a version.
The release order follows the table; no date or completed capability is promised.

- 1.1.6 requires real Windows/Linux/macOS CLI acceptance, visible manual checks,
  independent context/install readback and verified public installation.
- 1.1.7 requires measured before/after results, bounded-load regression proof,
  reviewed design and applicable desktop/phone sync evidence.
- 1.1.8 requires the security claim-to-evidence map, required confidentiality
  regressions, encrypted local custody or pre-persistence refusal, native
  desktop acceptance and the recorded unattended Android evidence, verified
  dependency pins and composed build/CI compatibility, and exact-head
  independent approval. Physical-phone verification has the release-specific
  owner waiver above; it is not reported as passed.
- 1.1.9 requires vulnerable-baseline and repaired Node controls, verified trust-bundle
  contents, composed build gates, independent exact-head review, authenticated
  artifacts and live server delivery. It introduces no new product behavior.
- 1.1.10 requires composed build gates, a shipped `main.js` and `styles.css`
  byte-identical to 1.1.9's (so no device journey is owed), independent
  exact-head review, authenticated artifacts and live server delivery. It
  introduces no new plugin behavior.
- 1.1.11 requires the plugin's desktop and physical-phone journeys (pairing again
  after a key rotation, the pending-transition restart, Force sync) recorded in
  `docs/validation-runs/`, composed build gates, independent exact-head review,
  authenticated artifacts and live server delivery. Physical-phone verification
  has the release-specific owner waiver above and runs on the published release.
- 1.1.12 requires the #376 failure and its repair shown against the live
  server's evidence and the plugin suite, composed build gates, independent
  exact-head review, authenticated artifacts and live server delivery. Its
  phone journey has the release-specific owner decision above.
- 1.1.13 requires composed build gates, its desktop validation runs (#375 on a
  case-folding filesystem, #290's live pairing during a long first sync)
  recorded with what they do not show, independent exact-head review,
  authenticated artifacts and live server delivery. #340's native visual
  proof while typing stays open on that issue.
- 1.1.14 requires the integrated CLI, native Obsidian and real MCP-host journeys,
  applicable security/performance gates and exact public artifact proof, and
  pairing-state readback and physical-phone acceptance for #290 and for #254's
  phone items (from #314 and #339); emulator rehearsal is supplemental evidence.
- 1.1.15 depends on the reviewed designs and retains every deferred security,
  recovery, native-device, mixed-version and convergence requirement.
- 1.1.16 requires measured size and watermark boundaries, mixed-version
  refusals and real-phone evidence before raising advertised limits.

For #375, use the official Obsidian desktop app on a case-folding
filesystem. Sync a top-level folder containing a nested folder and note.
Change only the case of the top-level folder name and repeat **Force sync**.
Verify one current record per folder ID, the new spelling throughout the
tree and unchanged note bytes. Record the desktop result separately from
the physical phone journey in V28.

Security, E2EE, durability and performance requirements remain unchanged.
The 1.1.6 handoff on 2026-10-04 added CLI help, diagnostics and XDG defaults
(#329) to the 1.1.7 scope while preserving the existing machine interface.
Each capability needs its applicable V01–V19, S01–S12 and P01–P10 evidence from
the [acceptance plan](validation-plans/cli-mcp-v1.1.6.md). Deferred capabilities
remain visibly unsupported until delivered. No unit-test or CI result substitutes
for a required live observation.

Record fixes found during release testing here and in the active milestone.
The [release rules](https://github.com/snaraj/obsync/blob/main/AGENTS.md)
cover scope changes and acceptance.
