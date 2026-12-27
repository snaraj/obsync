# obsync: one static server binary, its dashboard, and its own plugin bundle.
#
# Every stage that is not the final image runs on the BUILD platform. The
# plugin is bytes that do not vary by target, and Rust cross-compiles a static
# binary for any target from any host, so nothing here is emulated: the checks
# run once, natively, and only the final stage is per-target (AGENTS.md,
# "Build, test, and release flows").
#
# Every base image is pinned by digest, not by tag. A tag moves; a digest does
# not, and requirement 5 makes every build input a decision rather than
# whatever the registry served today.

# ---------------------------------------------------------------------------
# plugin -- the Obsidian plugin bundle, built by its own homegrown bundler.
# The exact-patch tag and multi-arch digest were resolved together; the digest
# is the immutable build input and the tag states the Node version a reader
# should expect from those bytes.
# ---------------------------------------------------------------------------
FROM --platform=$BUILDPLATFORM docker.io/library/node:26.15.1-trixie-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e AS plugin
WORKDIR /src/plugin
COPY plugin/package.json plugin/package-lock.json ./
# The tag and digest select Node; these checks also prove the npm bundled by
# that image is the separately reviewed package-manager pin. `--ignore-scripts`
# is not optional: it is the difference between installing a compiler and
# executing arbitrary install hooks (requirement 5).
RUN test "$(node --version)" = "v26.15.1" && \
    test "$(npm --version)" = "11.21.3" && \
    npm ci --ignore-scripts --no-audit --no-fund
COPY plugin/ ./
COPY manifest.json /src/manifest.json
# Transport tests inventory the server refusal vocabulary. These are test
# inputs only; the bundle stage below exports only the three plugin assets.
COPY crates/obsyncd/src/api/ /src/crates/obsyncd/src/api/
COPY crates/obsyncd/src/storage/types.rs /src/crates/obsyncd/src/storage/types.rs
COPY crates/obsyncd/src/storage/mod.rs /src/crates/obsyncd/src/storage/mod.rs
COPY crates/obsyncd/src/storage/rotation.rs /src/crates/obsyncd/src/storage/rotation.rs
RUN npm run build && npm test

# ---------------------------------------------------------------------------
# bundle -- exactly the three files a user installs into .obsidian/plugins.
# It exists so the Release asset and the directory the server serves are the
# SAME bytes: the publisher exports this stage with
# `docker buildx build --target bundle --output type=local`, and the final
# image copies the same stage. Two artifacts, one source of truth.
# ---------------------------------------------------------------------------
FROM scratch AS bundle
# All three come from `dist/`, which is what `plugin/build.mjs` actually wrote
# and printed a SHA-256 for. Copying manifest.json and styles.css from the
# repository root instead would be byte-identical today and one bundler change
# away from not being, and the release evidence manifest records a digest over
# these exact three files.
COPY --from=plugin /src/plugin/dist/main.js /main.js
COPY --from=plugin /src/plugin/dist/manifest.json /manifest.json
COPY --from=plugin /src/plugin/dist/styles.css /styles.css

# ---------------------------------------------------------------------------
# server -- test once natively, then cross-compile one fully static binary.
#
# Check the builder index with:
#   docker buildx imagetools inspect docker.io/library/rust:1.100.1-slim-trixie
# The compiler below remains selected by rust-toolchain.toml.
# ---------------------------------------------------------------------------
FROM --platform=$BUILDPLATFORM docker.io/library/rust:1.100.1-slim-trixie@sha256:ad7ede69a91f2774ba938f9beeb7971568f056854f269b7be7b27cfb4d72062e AS server
ENV CARGO_TERM_COLOR=never
WORKDIR /src
COPY rust-toolchain.toml Cargo.toml Cargo.lock ./
COPY crates/ ./crates/
# Install the compiler and components from rust-toolchain.toml. Keep the
# image's rustup version to avoid a second, unpinned update during the build.
RUN set -eux; \
    rustup toolchain install --no-self-update; \
    test "$(rustc --version | awk '{print $2}')" = "1.98.0"; \
    rustup target add x86_64-unknown-linux-musl aarch64-unknown-linux-musl
# The lint and the workspace test suite run ONCE, on the build platform,
# against the host target -- the same battery `make check` and the PR gate
# run, here on Linux: a `cfg(target_os)` branch the developer's own system
# never compiles is linted where it ships, so `make image` finds it before
# the gate does. Emulating a second architecture to re-run identical
# stdlib-only tests buys nothing and costs minutes per release.
RUN cargo clippy --workspace --all-targets --locked -- -D warnings
# Compile all tests once, then run the CLI process suites as an ordinary user.
# Root must never become an accepted CLI storage identity just to satisfy a build.
RUN set -eux; \
    cargo test --workspace --locked --no-run; \
    cargo test -p obsync-core -p obsyncd --locked; \
    count=0; \
    for suite in target/debug/deps/cli-* target/debug/deps/contexts-* target/debug/deps/package-*; do \
      if [ -f "$suite" ] && [ -x "$suite" ]; then \
        runuser -u nobody -- "$suite"; count=$((count + 1)); \
      fi; \
    done; \
    test "$count" -eq 3
# TARGETARCH enters the cache key at its first use, including an implicit
# use by RUN. Keep installation, lint and tests shared across both targets.
ARG TARGETARCH
# One fully static binary per target architecture. musl plus
# `+crt-static` and self-contained linking means the result has no dynamic
# loader and no libc to find at runtime, which is what lets the final image be
# distroless/static: no shell, no package manager, nothing to exec. The linker
# is the toolchain's own bundled `rust-lld`, reached by putting the target
# sysroot's bin directory on PATH, so cross-linking needs no C cross-toolchain
# and the build acquires no dependency (requirement 5).
RUN set -eux; \
    export PATH="$(rustc --print sysroot)/lib/rustlib/$(rustc -vV | awk '/^host: /{print $2}')/bin:${PATH}"; \
    case "${TARGETARCH}" in \
      amd64) target=x86_64-unknown-linux-musl ;; \
      arm64) target=aarch64-unknown-linux-musl ;; \
      *) echo "unsupported TARGETARCH ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    RUSTFLAGS="-C target-feature=+crt-static -C link-self-contained=yes -C linker=rust-lld" \
      cargo build --release --locked --target "${target}" -p obsyncd; \
    install -D -m 0755 "target/${target}/release/obsyncd" /out/obsyncd; \
    /out/obsyncd --version || true

# ---------------------------------------------------------------------------
# datadirs -- the two volume mount points, made to exist BEFORE anything is
# mounted over them.
#
# Docker initialises a fresh named volume from whatever the image has at the
# mount point: the directory's ownership and mode are copied out to the new
# volume, and when the image has no such directory the daemon creates it
# root-owned 0755. The final image runs as `nonroot` (uid 65532) and cannot
# chown anything -- it has no shell and no capabilities -- so an image without
# these two directories hands its own runtime user a pair of unwritable
# volumes. The README's Docker quick start hit exactly that: the server
# refused at first boot with `event=server_key_failed decision=exit
# refusal=io_error` before it could write its key or mint the setup token.
#
# So they are built HERE, in a stage that still has a shell, and copied into
# the final image with the runtime uid. The stage is `server` rather than a
# fifth base image: nothing is downloaded for it, and the mode is decided in
# one place while the COPY below decides the ownership.
#
# NO `VOLUME` DECLARATION, DELIBERATELY. Naming these paths in a `VOLUME`
# instruction would make `docker run` without `-v` succeed by silently
# attaching two ANONYMOUS volumes -- writable even under `--read-only`, since
# a mount is not the root filesystem -- and the operator would mint a setup
# token, sync a vault, and lose all of it to the next `docker rm`. Without the
# declaration that same command refuses out loud on the read-only root
# filesystem, with the same one-line refusal above, which is the behaviour
# requirement 12 asks for. `VOLUME` is also inert on Kubernetes, where the
# volume behind each claim has to arrive owned by uid 65532: the chart sets no
# `fsGroup` on purpose, because a group-writable volume is refused
# (`docs/storage.md`, "Volume posture").
# ---------------------------------------------------------------------------
FROM server AS datadirs
RUN install -d -m 0700 /skeleton/data /skeleton/data/blobs /skeleton/data/journal

# ---------------------------------------------------------------------------
# server-dist -- the same server for a host without a container runtime: the
# binary the image runs, the dashboard and plugin files it serves, a hardened
# systemd unit, and the licence. Per target architecture, from the SAME
# `server` and `bundle` stages the image copies, so the release tarball and
# the image cannot carry different bytes. The publisher exports this stage
# with `docker buildx build --target server-dist --output type=local` and
# `scripts/ci/release_contract.py server-archive` packs it deterministically.
# Never part of the image.
# ---------------------------------------------------------------------------
FROM scratch AS server-dist
COPY --from=server /out/obsyncd /obsyncd
COPY --from=bundle / /plugin/
COPY dashboard/ /dashboard/
COPY deploy/systemd/obsyncd.service /obsyncd.service
COPY LICENSE /LICENSE

# ---------------------------------------------------------------------------
# The shipped image: one static binary, the dashboard it serves, and the plugin
# bundle it hands to devices. No package manager, no source tree, no compiler,
# no shell -- so requirement 5's "the container runs as non-root with a
# read-only root filesystem, no capabilities, and no shell" is a property of
# these bytes rather than of the manifest that runs them.
# ---------------------------------------------------------------------------
FROM gcr.io/distroless/static-debian13:nonroot@sha256:25ac8f0c3b2334a9eb05452266bd4697864a8c8ef0ef71e5e6480d7f92868329
COPY --from=datadirs --chown=65532:65532 /skeleton/ /
COPY --from=server --chown=65532:65532 /out/obsyncd /usr/local/bin/obsyncd
COPY --from=bundle --chown=65532:65532 / /opt/obsync/plugin/
COPY --chown=65532:65532 dashboard/ /opt/obsync/dashboard/
USER nonroot
EXPOSE 8080
ENTRYPOINT ["/usr/local/bin/obsyncd"]
CMD ["serve"]
