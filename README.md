<div align="center">

<img src="brand/obsync-icon-128.png" width="84" alt="">

# Self Hosted Private Sync

Sync an [Obsidian](https://obsidian.md) vault through your own server with end-to-end encryption.

**[Server setup](docs/same-network.md)** · [First sync](#add-the-plugin-to-obsidian) · [Pair devices](docs/quickstart.md) · [Recovery](docs/recovery.md) · [Troubleshooting](docs/troubleshooting.md)

<img src="docs/assets/settings-get-started.png" width="720" alt="Obsidian plugin settings with the setup guide and the Server URL field">

</div>

Your devices encrypt notes, attachments, filenames and folder names before
upload. The server never receives the decryption key.

Read in your language: [English](README.md) • [العربية](docs/ar/README.md) • [Deutsch](docs/de/README.md) • [Español](docs/es/README.md) • [فارسی](docs/fa/README.md) • [Français](docs/fr/README.md) • [Bahasa Indonesia](docs/id/README.md) • [Italiano](docs/it/README.md) • [Nederlands](docs/nl/README.md) • [Polski](docs/pl/README.md) • [Português](docs/pt/README.md) • [Português (Brasil)](docs/pt-br/README.md) • [Русский](docs/ru/README.md) • [ไทย](docs/th/README.md) • [Türkçe](docs/tr/README.md) • [Українська](docs/uk/README.md) • [Tiếng Việt](docs/vi/README.md) • [日本語](docs/ja/README.md) • [한국어](docs/ko/README.md) • [中文简体](docs/zh-cn/README.md) • [中文繁體](docs/zh-tw/README.md)

<a id="install"></a>

## Add the plugin to Obsidian

**Back up your vault first.** Deletions sync too. Use only one sync service
per vault, including cloud folders. For an existing vault,
[check your recovery options](docs/quickstart.md#existing-vaults-and-key-changes)
before setup.

On each device with Obsidian 1.13.0 or newer, open **Settings → Community
plugins → Browse**. Find **Self Hosted Private Sync**, then **Install** and
**Enable**. [Installation and updates](docs/community-plugin.md)

## Sync your first note

1. Use the same final HTTPS **Server URL** on both devices.
   [Trust the certificate](docs/server.md#trust-the-certificate-authority-once-per-device)
   on each device. **Whole vault** is the default. Choose **Selected
   folders only** before setup or pairing to limit what syncs.
2. On a new server, enter the private setup token under **Setup or recover**
   on the first device. Save the entire recovery backup off-device,
   including `obsync-recovery-v2` and all 24 words. Paste it into
   **Read back your saved backup** and confirm. The server can't replace it.
3. Choose **Pair a new device**. Keep the code and link out of email and chat.
   Enter the code under **Pair this device**
   on the second device within ten minutes. Approve on the first only if
   you recognize the device and vault and all six digits match on both screens.
4. Create a note in a selected folder. Edit it on the second device and
   check that the edit returns to the first.

## Help and privacy

- [Status icons](docs/troubleshooting.md#reading-the-status-bar) · [Conflicts](docs/conflicts.md) · [Restore a note](docs/daily-use.md#restore-a-retained-version)
- [Setup options](docs/setup.md) · [Server backups](docs/server.md#back-up-the-two-volumes) · [All guides](docs/README.md) · [Documentation site](https://snaraj.github.io/obsync/)
- [Changes](CHANGELOG.md) · [Device tests](docs/validation-runs/) · [Benchmarks](docs/benchmarks.md)

## What this plugin accesses

The plugin reads your file list and syncs selected folders. It skips hidden
and symlinked folders. Your server sees metadata including sizes, change
times, version relationships and device details. See [privacy](docs/privacy.md)
and the [threat model](docs/threat-model.md).

Copy buttons write to the clipboard without reading it. Links open the
guide or dashboard in your browser. Obsidian uses GitHub Releases for updates.
No telemetry, subscription or third-party sync account is required.

## Get syncing

From a checkout with Docker Compose and Cosign, follow the
[illustrated guide](docs/same-network.md) or use the steps below.
[Already running an HTTPS proxy?](docs/server.md#already-have-a-tls-terminator-docker)

**Verify the image.** Replace `vX.Y.Z` with the [release](https://github.com/snaraj/obsync/releases/latest)
version prefixed with `v`. Stop if verification fails.

```sh
cosign verify ghcr.io/snaraj/obsync:vX.Y.Z \
  --certificate-identity https://github.com/snaraj/obsync/.github/workflows/release-publisher.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

**Start the server.** Replace `<digest>` with the verified hex digest.
Choose a name both devices can resolve, your server's address and
[two capacity limits](docs/server.md#any-network-no-provider-compose-with-caddy)
that fit on disk. Compose refuses to start until you have chosen a bind
address and both limits. A bind address limits the destination interface, not the source.
Restrict access to ports 80 and 443 with your firewall.

```sh
OBSYNC_IMAGE=ghcr.io/snaraj/obsync@sha256:<digest> \
  OBSYNC_HOST=sync.example.org \
  OBSYNC_BIND_ADDRESS=192.168.1.10 \
  OBSYNC_BLOBS_CAPACITY=200GiB \
  OBSYNC_JOURNAL_CAPACITY=4GiB \
  docker compose -f deploy/compose/docker-compose.yml up -d
```

**Read the token privately.** At first boot the server mints a setup token
on its journal volume. It creates your account once and remains the dashboard's recovery sign-in.
Protect it like your recovery backup.

```sh
docker exec obsync-obsync-1 obsyncd setup-token
```

For a stopped container, use a POSIX shell instead.

```sh
docker cp obsync-obsync-1:/data/journal/v1/setup-token - | tar -xO
```

## Questions, bugs, and security

[Ask a question](https://github.com/snaraj/obsync/discussions) or
[file a bug](https://github.com/snaraj/obsync/issues/new/choose) with a
[redacted report](docs/troubleshooting.md#how-to-collect-a-report).
[Report security concerns privately](SECURITY.md). Never post tokens,
recovery backups or private addresses.

[Contributing](CONTRIBUTING.md) · [MIT license](LICENSE)
