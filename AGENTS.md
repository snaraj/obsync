# Agent contract — obsync

This file is the contributor contract. `CLAUDE.md` imports it.

## Start here

1. Read this file, [architecture](docs/architecture.md) and the
   [wire protocol](docs/protocol.md).
2. Fetch `origin` and use `origin/main` as the base. Check the active GitHub
   account and the signing identity under “Commit identity mechanics”.
3. Check the pins in `rust-toolchain.toml` (Rust 1.98.0 with `rustfmt`,
   `clippy` and `llvm-tools`) and `plugin/package.json` (Node 26.13.0, npm 11.20.0,
   one exact TypeScript compiler pin).
4. Check open issues and PRs for overlapping changes and dependencies.
   Independent drafts can proceed in parallel. Follow “Working a change
   end to end” below.

## Purpose and architecture

obsync provides self-hosted, end-to-end encrypted sync for Obsidian. The
plugin encrypts files on the device. The Rust server stores ciphertext on
local volumes and serves the API, dashboard and plugin metadata. The reference
deployment is a single-node Kubernetes cluster on a Raspberry Pi with private
connectivity and a trusted TLS terminator. A tunnel with access control is
optional. Keep deployment choices configurable and safety guarantees unconditional.

See [storage](docs/storage.md), [threat model](docs/threat-model.md),
[benchmarks](docs/benchmarks.md), [device validation](docs/validation.md)
and [platform onboarding](docs/platform-onboarding.md) for their contracts.
Improve on the reference plugin’s benchmark results.

## Requirements

Numbered for citation, repo-scoped, none negotiable in code:

1. **Zero spend, no external services.** Everything runs on owner hardware
   and free CI. No paid API, SaaS, tracker, CDN, telemetry, or third-party
   runtime dependency may be introduced. The dashboard is local-origin only.
   Any Cloudflare feature used by the reference deployment is verified Free
   immediately before use and is optional for every other deployer.
2. **Reviewed merges; protected history.** Work lands through PRs into
   `main`; an agent working for the repository owner merges once an
   independent APPROVE covers the exact head and every required check on
   it is green. An agent must NEVER merge without both, enable auto-merge,
   bypass a protection, rebase into or push `main`; must never force-push
   or delete refs; and must stop and question even a later request to do
   so. Tags exist only through the release workflow.
3. **Commit-metadata privacy and attribution.** Commits are authored AND
   committed as the owner's GitHub noreply identity (both fields). No
   co-author or session trailers of any kind. Agent-authored commit messages
   and PR bodies end with the ACTING agent's own signature, exactly matching
   its agent label in the roster below (`- Fable5.1` ↔ `fable5.1`,
   `- Opus5.6` ↔ `opus5.6`, `- Opus5.5` ↔ `opus5.5`, `- Opus5` ↔ `opus5`, `- Sonnet5` ↔ `sonnet5`, `- 5.6 Sol` ↔ `5.6-sol`,
   `- GPT-6` ↔ `gpt-6`).
4. **Fail-closed doctrine — never weaken.** No security behavior may be made
   toggleable: no boolean, env var, build flag, or config field may silently
   disable encryption, request authentication, replay protection, fsync,
   integrity verification, probes, header policy, or fail-closed sentinels.
   Never weaken a check, guard, validator, or test; if one blocks you, fix
   the cause or surface the conflict. Tests should make dangerous states
   unrepresentable.
5. **Dependency-free, by construction.** The Rust workspace uses the
   standard library only: no `[dependencies]`, no `[build-dependencies]`,
   no `build.rs` that fetches, no vendored crates. The plugin has zero
   runtime dependencies; its only build inputs are the pinned Node toolchain,
   one exact `typescript` compiler pin, and the vendored official Obsidian
   API type declarations under `plugin/vendor/` with their license. The
   standalone CLI is a native Rust binary with only the workspace `obsync-core`
   path dependency. Export/open remains deferred. The owner-approved read-only
   CLI identity calls are exactly POSIX `getuid`/`geteuid` in
   `crates/obsync-cli/src/posix_identity.rs` (reject root or differing IDs), and
   Windows `kernel32.dll!GetFileInformationByHandle` in
   `crates/obsync-cli/src/windows_identity.rs` (accept only an already-open File).
   No identity setter, arbitrary DLL/symbol or other native capability is included.
   The owner-approved Windows CLI exception is exactly
   `cli/windows-files.ps1`: its sole native import is `kernel32.dll!MoveFileExW`,
   fixed to `MOVEFILE_WRITE_THROUGH` (0x8), to publish an owned private directory
   or verified single-link file to an absent sibling on the same local NTFS
   volume. Every source file is flushed first. No replacement, copy fallback,
   reboot scheduling, arbitrary DLL/symbol or native helper binary is allowed.
   Private DACL creation and flushing use OS PowerShell 5.1's built-in .NET
   Framework. Explicit trusted setup binds the OS executable before use. This
   helper exception adds no additional Rust FFI or runtime package. The owner-approved macOS
   ACL reader accepts only an already-open directory descriptor and reads fixed
   Darwin metadata calls through Apple-signed `/usr/bin/osascript`. Its fixed
   source for the Rust CLI is `crates/obsync-cli/src/macos-acl.js`; it checks descriptor identity and every ACL
   result, changes no file or permission, and loads no downloaded executable.
   The CLI uses this same narrow reader for directory and runtime custody. The dashboard is hand-written HTML, CSS, and JavaScript with no framework and
   no remote asset. Content cryptography on the device uses the platform's built-in
   WebCrypto. The owner-approved desktop custody exception is the fixed
   `app.secretStorage.adapter.safeStorage` bridge: only `isEncryptionAvailable`,
   `encryptString`, `decryptString`, and Linux-only `getSelectedStorageBackend`,
   plus the built-in `buffer` module to decode ciphertext. It encrypts obsync's
   entire owned credential envelope before public SecretStorage receives it.
   Missing or changed interfaces, unavailable encryption and unprotected or
   unknown Linux backends refuse before secret persistence; there is no raw
   fallback. No arbitrary IPC, secret inventory, native setter, downloaded
   package or OS configuration change is included. This private Obsidian bridge
   is a deliberate compatibility constraint, not a public API guarantee.
   Mobile retains its public native SecretStorage path and separate physical
   acceptance. Cryptography on the server is implemented in
   `crates/obsync-core` against published test vectors. The server FFI surface
   remains `crates/obsyncd/src/signal.rs` (SIGTERM/SIGINT delivery); the only
   other surfaces are the two approved CLI identity modules above. Every other
   implementation module carries `#![forbid(unsafe_code)]`; the CLI crate root
   denies it and permits only those two named modules. CI tooling (cosign,
   helm, gitleaks, Python for the contract suites, a throwaway competitor
   container for benchmarks) is tooling, ships nothing, and is pinned by
   version and checksum. A dependency of any other kind is an owner
   decision, not a convenience.
6. **Blind server.** No code path sends, stores, or logs a vault key, a
   domain key, a chunk key, a plaintext chunk, or a clear file path to the
   server. The server never decrypts content and cannot: it holds no key
   material for it. Path names travel only inside encrypted manifests.
   `no_field_is_named_or_shaped_like_a_key_or_a_path` in
   `crates/obsyncd/src/doctrine_test.rs` checks selected field-name patterns in
   server source. It is a source guard, not a runtime confidentiality proof.
   The required `scripts/ci/e2ee.mjs` run exercises the real plugin engine
   and server, scans captured traffic and server storage/logs for seeded
   content and content keys, and requires planted leak controls to fail.
7. **Truthful serving contract, TLS outside the process.** The server
   listens on plain HTTP, port 8080 by default, and is always deployed behind
   a TLS terminator (a reverse proxy the owner trusts on the reference
   deployment; any reverse proxy or tunnel elsewhere). TLS is never implemented or linked in
   this process. `/livez` and `/readyz` stay truthful: readiness reflects
   real serving ability (volumes writable, journal replayed, not shutting
   down), never a hardcoded yes.
8. **Any size, one path.** Server code contains no fixed per-file or
   per-vault size limit. The only refusals are explicit, configurable, and
   visible: the free-space watermark on a volume (HTTP 507) and an account
   quota (HTTP 507). Device-side ceilings (mobile budget, per-file mobile
   ceiling) are plugin policy, defaulted per platform and shown in the UI.
9. **Ratchet-only quality floors.** The PR gate enforces the Rust line
   coverage floor `RUST_COVERAGE_FLOOR` (measured with the pinned
   `llvm-tools` component, no crate) and the plugin test floor. The first
   server PR sets each floor at its measured value; afterwards floors only
   rise. The floor is ONE fact recorded in this file, the Makefile, and
   `pr-gate.yml`, and the three move together. Current
   `RUST_COVERAGE_FLOOR`: 89 (measured 89.80 % on the composed bootstrap
   wave, 2026-09-07).
10. **Every artifact merge releases after the gate; deploy remains
    separate.** Every PR whose range touches any artifact surface advances
    exactly one SemVer STEP from its current protected base — one patch
    (`X.Y.Z+1`), one minor (`X.Y+1.0`), or one major (`X+1.0.0`), never a
    skip and never a step that leaves a field below the advanced one
    non-zero — in ALL lockstep locks:
    `VERSION`, the workspace `version` in `Cargo.toml`, chart `version` and
    `appVersion`, `chart/values.yaml` `image.tag` (`vX.Y.Z`),
    root `manifest.json` `version`, and the `CHANGELOG.md` `X.Y.Z` entry.
    A range confined to root `AGENTS.md`, `README.md`, `.gitignore`, `Makefile`,
    Markdown under `docs/` and the CI and test trees nothing shipped is built
    from (`NO_ARTIFACT_TREES`, `scripts/ci/release_contract.py`) is
    no-artifact and advances nothing. Two verdicts, no flag: any other path
    with an unchanged version denies. Successful main CI dispatches the
    publisher, which creates the annotated `X.Y.Z` tag at the exact merged
    SHA, emits the signed multi-arch image (linux/amd64, linux/arm64), the
    signed OCI chart, the plugin bundle and individual `main.js`,
    `manifest.json`, `styles.css` assets with their SHA-256 values in the
    evidence manifest, and one immutable GitHub Release. Releases through
    `v0.1.10` retain their original prefixed tags and v1 evidence for audit;
    new publication requires the root manifest and v2 evidence. Image tags
    remain `vX.Y.Z`. Images
    deploy by digest; publication is never deployment.
11. **No secrets, no private facts, no personal data.** No credential,
    token, private host fact, address, device identifier, or personal data
    enters this repository, including tests, fixtures, docs, and commit
    messages. Access control is always expressed by role.
12. **Failures are visible.** Every refusal, timeout, integrity mismatch,
    and budget overrun logs one structured line with the decision, the
    duration, and the budget it was measured against; long-running work
    (journal replay, garbage collection, scrub) logs START with a budget and
    a per-run SUMMARY. A fix for any failure also strengthens the logging
    that would have surfaced it sooner.
13. **Low code volume.** Deletion outranks addition; a net-negative PR is
    the ideal; every PR body carries its `+/−` accounting. Generality is
    earned by a second real caller, never anticipated.
14. **Portability is a requirement, not a hope.** The server builds and
    runs on linux/amd64 and linux/arm64 (the Pi) as a static binary and on
    macOS for development. The plugin runs on every Obsidian platform;
    mobile constraints (whole-file reads, HTTPS-only, memory) are named in
    `docs/architecture.md` and every plugin PR states its per-platform
    behavior.

### Deployment-provider contract

The server knows no ingress, DNS, edge, or access provider by name. Provider
behavior is selected by `OBSYNC_EDGE` (`none` | `cloudflare`), and provider
names live only in `chart/values.yaml` defaults and `docs/`. In
`cloudflare` mode the server requires the edge's connecting-address and
request-id headers on every request and refuses requests that lack them;
in `none` mode it trusts only `OBSYNC_TRUSTED_PROXY_CIDRS` for forwarded
addresses. `no_provider_name_outside_the_edge_setting` in `doctrine_test.rs`
checks source exceptions for the edge setting. Provider-specific header
constants are confined to `crates/obsyncd/src/api/edge.rs`; the adapter is an
explicit boundary, not a claim that the source contains no provider strings.

## Testing doctrine

- Every primitive in `crates/obsync-core` ships known-answer tests from the
  published vectors (FIPS 180-4, RFC 4231, RFC 5869, RFC 4648, the CRC-32
  check value, RFC 8259 test corpus) and a differential test against the
  CI host's `sha256sum`/`openssl` where one exists. Constant-time
  comparison has a test that proves early-exit is impossible by
  construction (single accumulator, no branch on data).
- The storage engine is tested with injected fault points: a crash
  between write and fsync, between fsync and rename, mid-journal-append,
  and a torn final frame. Each recovers to a consistent index and the test
  says which frames survived.
- The HTTP/1.1 parser has a hostile corpus: oversize headers, smuggled
  `Content-Length` pairs, invalid chunk sizes, absent `Host`, slowloris
  timing. Every case names the refusal it expects.
- Plugin tests run under `node --test` against Node's built-in WebCrypto
  and a hand-written fake of the Obsidian `Vault`/`DataAdapter` surface.
  Crypto fixtures are produced by WebCrypto, alongside published primitive
  vectors; a round-trip using one implementation is not independent proof of
  that implementation. The Rust primitive vectors have their own tests.
- `make e2ee` builds the actual plugin and server and runs their transport,
  pairing and sync paths together. The vault and timers are in-memory host
  adapters; this required CI regression does not replace native desktop or
  phone acceptance. Empty/incomplete captures, an empty needle set, parser
  failures and scanner-budget exhaustion must refuse PASS.
- Tests are stdlib-only with hand-written fakes; no assertion libraries,
  no mock frameworks. Fixture text is sentinel-only.
- Every test removes what it creates, on failure too: a plugin test's temp
  folders come from `scratch()` in `plugin/test/fake.mjs` or its own
  `t.after`. `npm test` runs the suite in a temp folder of its own and fails
  if anything is left in it.
- Repo-doctrine pins live in `crates/obsyncd/src/doctrine_test.rs`
  (blind server, provider neutrality, no-unsafe, dependency-free manifest).

## Package layout

- `crates/obsync-core` contains shared primitives with adjacent tests.
  Only the HTTP module performs I/O.
- `crates/obsyncd` owns storage, the API, dashboard serving and offline recovery.
  Keep declarations in each group’s `types.rs` and methods beside the logic.
- `crates/obsync-cli` builds the native management CLI. `cli/` holds its
  platform helpers and installation tests.
- `plugin/src/` contains the Obsidian plugin. `plugin/build.mjs` bundles it.
- `dashboard/` contains the static UI, development server and tests.

## Build, test, and release flows

`make check` is the canonical local gate. The [Makefile](Makefile) lists
the commands and `scripts/ci/makefile-invariants.sh` verifies CI parity.
Build and check the frontend and backend once natively. Only the final
image stage runs per target. See the [CI map](docs/ci-map.md).

The CLI's initial ratchet-only passing-test floor is 13 on POSIX and 2 on
Windows subprocess tests; skipped tests never count. Cargo runs the actual
process suites, and the native package journey checks independent resulting state. Native CLI jobs exercise actual subprocesses on
macOS arm64, Windows amd64 and both Linux architectures. Hosted success is required before
advertising the corresponding installation or filesystem capability. Windows
acceptance additionally requires the ordinary-user public installer and context
journey in `scripts/ci/cli-windows-native.ps1`.

Before publication, the read-only authorization job verifies the run,
repository, workflow path, push event, main branch, source SHA and PR-gate
job inventory. Only then may the publisher use write, packages and OIDC
permissions. Requirement 10 defines the artifacts and deployment boundary.

## Adversarial review protocol

Every substantive PR receives an independent adversarial review BEFORE it
leaves draft. Review depth is risk-based:

- **Security-surface changes** (crypto, auth, pairing, request parsing,
  storage durability, CI workflows, chart, release machinery) take focused
  tests, one full CI cycle, live validation when runtime behavior changes,
  and ONE independent adversarial review.
- **Normal code changes** take focused tests, one full local gate, one
  review.
- **Docs, comments, formatting** (requirement 10's documentation paths) run
  the relevant checks; review is the coordinator's routing decision.

**Code-scanning dispositions.** A CodeQL alert is resolved in exactly two
ways: the finding is fixed, or a reviewed entry in
`security/codeql-dispositions.json` accepts it with a rule, a scope, one of
CodeQL's three reasons, the sentence the dismissal will carry, and the issue
holding the reasoning. An acceptance over PRODUCT code also names what was
read — the exact line, or the sha256 of the reviewed file, re-verified on every
run — so an edit to accepted code cannot land without re-triage in the same PR.
The `dispositions` job fails any PR carrying an alert no entry covers, in the
changed range or on the base branch, whose alerts a diff-informed pull-request
analysis never shows and whose DISMISSED alerts count too. On `main` it
reconciles first: a dismissal nothing covers is reopened, a stored
justification that is not this file's is rewritten. Then it dismisses every
covered open alert and requires main to hold zero, which is a gate invariant
rather than a habit. Every judged alert must name the commit and this
workflow's analysis, with one exemption: a DISMISSED alert GitHub has stamped
`fixed_at`, on this ref and from this analysis, is no longer detected, so its
instance names the last commit that saw it by construction — it is skipped,
counted and named, never judged. An unstamped record on another commit, and an
OPEN alert on another commit, stay refused as superseded or foreign. That
exemption rests on the analysis being a successful one, so the base listing
refuses an analysis record reporting a non-empty `error`, or missing the fields
that would say, and never falls back to an older healthy record.
Nothing is excluded from analysis: no `query-filters`, no
`paths-ignore`, no `config-file`. Dismissing an alert by hand — in the UI or
through the API — is forbidden for everyone, the owner included, because a hand
dismissal is unreviewed, absent from this repository, and invisible to the next
reader; the next push to `main` reopens or rewrites it.

**Reviewer independence** is established by the POSTING ACTOR: a verdict
receipt is posted by the `snaraj-agent-reviews[bot]` GitHub App, a principal
granted Contents write in no repository. The signature line is lane
provenance, not identity. Same-lane review is permitted.

**Exact-head receipt.** One normal PR comment in exactly this shape:

```text
HEAD: <40-lowercase-hex>
VERDICT: APPROVE

1. <numbered finding, or explicit no-finding scope>

Mutation audit: <hostile mutation results>
Claim audit: <SUPPORTED and OVERSTATED results>
Full-gate and flake evidence: <commands, results, and capability boundaries>
Scratch cleanup: <disposable workspace and residue result>

- <Agent> (adversarial reviewer)
```

The verdict line may instead be exactly `VERDICT: REQUEST-CHANGES`. Any head
change invalidates the receipt. The review must: audit every claim in the
body against the diff and reproduce every number; build a mutation kill
matrix for every guard or test the PR adds (a surviving mutant is a
finding); probe vacuity (an assertion no input can fail is a finding); probe
flakes; check hygiene (identity, signature, labels, no trailers, secret
scan, out-of-lane paths untouched); check doctrine (nothing weakened). The
posted verdict removes `requires-review`. A REQUEST-CHANGES verdict returns
the work to the same branch owner for a delta re-review of the changed scope.

### Author reply delivery

The repository requires an observed reply route, not a particular monitoring
service. It must cover ordinary issue comments and inline PR review replies,
remain active after `requires-review` is removed, and deduplicate unchanged
content and the author's own comments. Routine progress needs no owner push.

Where the execution environment provides a monitor, subscribe the participating
author to this exact PR and verify discovery plus delivery of its current
conversation. A healthy process or accepted queue entry alone does not show
that the author read it. Reuse an existing monitor; do not create a duplicate.
Credentials, local service setup and session identifiers belong to that
environment, never this repository.

Otherwise, keep an explicit read-only polling route in the author environment.
With GitHub CLI, read `gh pr view NUMBER --repo OWNER/REPO --comments` and
`gh api --paginate repos/OWNER/REPO/pulls/NUMBER/comments` for inline replies.
Read both immediately before yielding and every 60–90 seconds while awaiting
review; retain comment IDs and body hashes so edits are detected and unchanged
replies do not wake an agent. Test the route against the current thread before
relying on it. If the environment cannot resume an author after a reply, state
that limitation rather than claim unattended delivery. These reads grant no
implementation, review or merge authority.

### After review, Ready

Only the coordinator marks a draft Ready. Require a current `main` base,
green checks and an independent APPROVE receipt on the exact final head,
resolved findings and proof of the release consequence. For artifact PRs
recheck the next release step against that base. No third review is required.
Then the coordinator merges.

## GitHub conventions

- **Issues first.** Substantive work is tracked as a labeled issue; PRs use
  an exact standalone `Closes #N` line.
- **Labels.** Use these repository labels:
  `production-readiness`, `conventions`, `security`, `tests`, `ci`, `docs`,
  `release`, `fix`, `provider-neutrality`, `delivery-lane`, `features`,
  `requires-review`, `cybersecurity-review-requested`, `priority-high`,
  `inprogress`, `dependencies`. New labels are added fleet-wide at once.
- **`requires-review`** is PR-head-only: applied by the author when the
  exact head, body, commits, and evidence are complete; removed by the
  reviewer with either verdict; reapplied only for a complete replacement
  head. Never on an issue.
- **Agent labels.** Every agent-created PR and issue carries `agent-authored`
  AND the acting agent's own label: `fable5.1` (Claude Fable 5.1, `D97706`),
  `opus5.6` (Claude Opus 5.6), `opus5.5` (Claude Opus 5.5), `opus5` (Claude Opus 5), `sonnet5` (Claude Sonnet 5, `0EA5E9`), `5.6-sol`
  (ChatGPT 5.6 Sol), `gpt-6` (Codex GPT-6). Body signature must match the label.
- **Drafts.** Open every agent PR as a draft. Never approve your own work.
  Requirement 2 governs merges and protected history.

- **Milestones and assignee.** Every PR and issue has the owner as assignee.
  Work with an agreed release carries that numbered milestone; proposed work
  awaiting a release decision follows the explicit exception below.
- **Numbered release trains and owner-agreed scope.** Release milestones are
  named `vX.Y.Z`; their descriptions explain the theme. A descriptive umbrella
  never substitutes for an actual target release. Before assigning or moving
  issues, agree the exact issue-to-release list with the owner and record the
  decision in the release plan. Newly discovered work is proposed for a named
  future release; it does not silently expand the active train or silently move
  out of it. Proposed, unapproved work stays explicitly unassigned until that
  decision. Split an issue that spans releases into independently verifiable
  issues; keep an umbrella's own acceptance and closing release explicit.
  Each artifact PR names its approved release and issues, and its milestone,
  version locks and changelog agree. Since every artifact merge publishes,
  work promised for one release must be composed and validated before that
  release's merge; an agent must not turn an agreed train into surprise partial
  releases. Scope changes, deferrals and renumbering require owner agreement.
  A milestone closes only after its scoped issues have acceptance evidence and
  the release's immutable artifacts and required live delivery are verified.
- **Linear history.** Squash or rebase merges only; branches auto-delete on
  merge; history is append-only.
- **Commits.** Detailed bodies to the review evidence standard: problem,
  mechanism, enumerated changes, evidence, `+/−` accounting, signed per lane.
- **Dependabot** covers `github-actions` and `docker` only. Dependency PRs obey the
  same release-step, changelog, exact-head review and base-freshness controls.

## Parallel agents in one checkout

- Keep the shared checkout clean on `main`. Use one writer per branch.
  If another writer changes your worktree, stop and coordinate.
- Create an isolated worktree with
  `git worktree add .worktrees/<lane> -b <branch> origin/main`.
  For dependent work, declare the predecessor and branch from it.
  Push only your branch. Remove your worktree when its PR closes.
- Review in a disposable worktree, remove it and record cleanup in the receipt.
- Check free space before long batches and stop below about 20 GB.
  Remove your temporary copies, test data, images, build caches, VMs and
  emulators on success or failure. Remove a retained lab once its evidence
  is committed. Preserve other workers’ resources.

## Working a change end to end

1. **Claim the work.** File or take the issue; label it (both agent
   labels), assign the owner and follow the milestone rules above.
2. **Branch from `origin/main`** after `git fetch origin`; grammar
   `<lane>-<effort>/<issue#>-<topic>` (e.g. `opus5-high/12-storage-engine`),
   effort in `low | med | high | xhigh | max`. A branch with no issue states
   why in its PR body. Reserve the exact next release step when the change
   touches any artifact surface. If another PR lands first, re-cut a fresh
   branch from current `main`, carry the diff, take the new release step,
   supersede the stale PR; never rewrite published history.
3. **Build the change** inside the requirements. Mutate every guard you
   add before hand-off: delete or invert it locally, prove the suite goes
   red, restore. The reviewer's mutation matrix is the second pass.
4. **Validate.** Run `make check` and the applicable checks in “Adversarial
   review protocol”. For documentation alone, run the relevant checks
   specified there. Run both secret scans before every push.
   Commit under the pinned identity with an evidence-standard body ending
   with your signature. Before every push: `git log -1 --format=%B | tail
   -1` shows the lane line last, and the range contains no trailer.
5. **Push and open a DRAFT PR** with `Closes #N`, both agent labels, owner
   assignee, applicable milestone and a signed body with reproducible numbers.
   Apply `requires-review` once complete-from-author.
6. **Adversarial review**; before yielding, establish how the author will
   receive replies on this exact PR, following "Author reply delivery".
   Reviewer-dispatch labels alone do not prove verdict delivery. Read any
   verdict already present, fix findings on the same branch without waiting
   for the owner to relay them, then request delta re-review. Keep the reply
   route active until the exchange is resolved.
7. **Run the user journeys** for a change to `plugin/` or the sync path: the
   affected journeys in `docs/validation.md`, on real devices, one desktop and
   one phone, with their outcomes recorded in `docs/validation-runs/`. From
   v1.1.12 the phone may be an Android emulator running the official Obsidian
   app (owner ruling, 2026-11-02); its rows then name that class, never
   "phone". Nothing else completes it, and the reviewer may demand that record
   for a verdict.
8. **Prove server release controls** for an automatic-release change per
   `docs/release.md`.
9. **Owner comments** are answered with reproduction, not assertion.
10. Follow “After review, Ready” above.

## Commit identity mechanics

Requirement 3, made operational. The identity, BOTH author and committer,
on every outgoing commit, is exactly:

    Samuel Naranjo <39077795+snaraj@users.noreply.github.com>

Pin it per command with environment variables, never with `git config`:

    GIT_AUTHOR_NAME='Samuel Naranjo' \
    GIT_AUTHOR_EMAIL='39077795+snaraj@users.noreply.github.com' \
    GIT_COMMITTER_NAME='Samuel Naranjo' \
    GIT_COMMITTER_EMAIL='39077795+snaraj@users.noreply.github.com' \
    git commit ...

Agent commits are SSH-signed per command with the owner-registered signing
key, selected explicitly by intersecting GitHub's registered signing keys
with the keys the agent holds, requiring exactly one match:

    signing_key() {
      local matched
      matched="$(comm -12 \
        <(gh api /users/snaraj/ssh_signing_keys --jq '.[].key' | sort) \
        <(ssh-add -L | awk '{print $1, $2}' | sort))"
      test "$(printf '%s' "${matched}" | grep -c '')" -eq 1 || {
        printf 'expected exactly one registered signing key in the agent\n' >&2
        return 1
      }
      printf '%s' "${matched}"
    }

    git -c gpg.format=ssh \
        -c user.signingkey="key::$(signing_key)" \
        commit -S ...

Every agent commit must show as Verified. Commit bodies end with the lane
signature and nothing after it.

## Docs and README conventions

- `docs/` holds durable design and operating documents, dated where facts
  drift. Process history stays out of product files.
- The onboarding pages lead with screenshot captures of the dashboard and the
  plugin. `docs/quickstart.md` carries the validated set -- the README is a
  short front door and links to it -- and the image files are committed under
  `docs/assets/` as PNG, never generated at build time.
  `docs/captures/README.md` is the convention: what each capture must show,
  the numbering, and the redaction rules. A PR that changes what either
  surface renders asks the owner for a fresh capture and says so in its body.
- Numbers in docs are reproducible: every figure names the command that
  produced it.

## Security invariants beyond the numbered requirements

- Request authentication is HMAC-SHA256 over method, path, query,
  timestamp, nonce, and body hash; the window is ±300 s and nonces are
  remembered for 600 s. Both values are constants, not configuration.
- Device secrets rest wrapped under the server key; the server key comes
  from `OBSYNC_SERVER_KEY` (a Kubernetes Secret on the reference
  deployment) or is generated once at first boot with mode 0600.
- Every write to a blob or journal is fsynced (file and directory) before
  the response that acknowledges it.
- Every response carries `Cache-Control: no-store`,
  `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` and
  `Referrer-Policy: no-referrer`. `X-Obsync-Seq` rides only a response to a
  caller that proved a credential: the journal head is write activity, and
  an unauthenticated caller polling it reconstructs when the owner writes.
  Every HTML response adds `Content-Security-Policy: default-src 'self';
  script-src 'self'; style-src 'self'; img-src 'self' data:;
  object-src 'none'; connect-src 'self'; frame-ancestors 'none';
  base-uri 'none'; form-action 'self'`, plus
  `Cross-Origin-Opener-Policy: same-origin` and
  `Cross-Origin-Resource-Policy: same-origin`. The
  framework's own refusals (400, 408, 431, 501, 505, 503, 500) are bare
  status lines with `Connection: close` and no body. The origin never
  emits `Strict-Transport-Security` or `Date`: the terminator owns the
  first and the second is a clock dependency with no consumer.
- The dashboard's cookies are `__Host-` prefixed, `Secure`, `Path=/`,
  `SameSite=Strict`, with the session cookie `HttpOnly` and the CSRF cookie
  readable by the page for the double-submit header; sessions end on an
  absolute limit, on an idle limit, on sign-out, on sign-out-everywhere, and
  when the device whose link opened them is revoked. It serves no inline
  script. `docs/security/dashboard.md` is that surface's threat model.
- Nothing listens except the one configured HTTP port and the health
  endpoints on it.
- The container runs as non-root with a read-only root filesystem, no
  capabilities, and no shell.
