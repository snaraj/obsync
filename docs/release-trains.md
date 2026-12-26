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
| [v1.1.13](https://github.com/snaraj/obsync/milestone/34) | Pairing confirmation, physical-phone blind-start/readback, remaining concurrent-input timing and conflict-notice acceptance | #290, #314, #339, #340 |
| [v1.1.14](https://github.com/snaraj/obsync/milestone/35) | Management authentication, existing-server setup, device lifecycle, MCP observe, readable logs and final integrated acceptance | #254, #256, #257, #258, #261, #262, #321 |
| [v1.1.15](https://github.com/snaraj/obsync/milestone/32) | Deferred export, storage/deployment, backup/recovery and co-editing engine | #259, #260, #315, #317 |
| [v1.1.16](https://github.com/snaraj/obsync/milestone/36) | Large-file limits, mobile streaming and measured device ceilings | #330, #331, #332 |

#325 separates the immediate measurements, pipeline improvements, reviewed
state/migration design and bounded experiments from #315's later engine. Its
experimental engine code does not ship in 1.1.7. #319 moves out of the deferred
bucket into 1.1.7. #254 and #262 close only after the integrated 1.1.14 management
train's public artifact and live acceptance; the explicit 1.1.15 work stays open.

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

## Composition and acceptance

Each numbered release is assembled into one artifact PR before owner merge.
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
- 1.1.13 requires pairing-state readback and physical-phone acceptance; emulator
  rehearsal is supplemental evidence.
- 1.1.14 requires the integrated CLI, native Obsidian and real MCP-host journeys,
  applicable security/performance gates and exact public artifact proof.
- 1.1.15 depends on the reviewed designs and retains every deferred security,
  recovery, native-device, mixed-version and convergence requirement.
- 1.1.16 requires measured size and watermark boundaries, mixed-version
  refusals and real-phone evidence before raising advertised limits.

Security, E2EE, durability and performance requirements remain unchanged.
The 1.1.6 handoff on 2026-10-04 added CLI help, diagnostics and XDG defaults
(#329) to the 1.1.7 scope while preserving the existing machine interface.
Each capability needs its applicable V01–V19, S01–S12 and P01–P10 evidence from
the [acceptance plan](validation-plans/cli-mcp-v1.1.6.md). Deferred capabilities
remain visibly unsupported until delivered. No unit-test or CI result substitutes
for a required live observation.

Later additions, moves, deferrals or renumbering require owner agreement on the
exact issue list, recorded here and in the milestones, per [AGENTS.md](https://github.com/snaraj/obsync/blob/main/AGENTS.md).
Newly discovered work remains explicitly unassigned until that decision.
