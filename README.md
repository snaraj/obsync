# Self Hosted Private Sync

Sync an [Obsidian](https://obsidian.md) vault between computers and phones
through a server you run. Your devices encrypt notes, attachments, filenames
and folder names before upload. The server never receives the decryption key.

- [Set up a server on your home network](docs/same-network.md)
- [Connect two devices to an existing server](docs/quickstart.md)
- [Troubleshoot a sync problem](docs/troubleshooting.md)

Read in your language: [English](README.md) • [العربية](docs/ar/README.md) • [Deutsch](docs/de/README.md) • [Español](docs/es/README.md) • [فارسی](docs/fa/README.md) • [Français](docs/fr/README.md) • [Bahasa Indonesia](docs/id/README.md) • [Italiano](docs/it/README.md) • [Nederlands](docs/nl/README.md) • [Polski](docs/pl/README.md) • [Português](docs/pt/README.md) • [Português (Brasil)](docs/pt-br/README.md) • [Русский](docs/ru/README.md) • [ไทย](docs/th/README.md) • [Türkçe](docs/tr/README.md) • [Українська](docs/uk/README.md) • [Tiếng Việt](docs/vi/README.md) • [日本語](docs/ja/README.md) • [한국어](docs/ko/README.md) • [中文简体](docs/zh-cn/README.md) • [中文繁體](docs/zh-tw/README.md)

## Install

Back up your vault first. Deletions sync too. Never use two sync services
on the same vault, including Obsidian Sync or a cloud folder.

In Obsidian 1.13.0 or later, open **Settings → Community plugins → Browse**.
Search for **Self Hosted Private Sync**, then select **Install** and **Enable**
on each device. [Installation and updates](docs/community-plugin.md)

## Sync your first note

Already have a synced vault? [Check your options before setup or recovery](docs/quickstart.md#existing-vaults-and-key-changes).

1. **Connect.** In the plugin settings, enter the same HTTPS **Server URL** on
   both devices. [Trust the server certificate](docs/server.md#trust-the-certificate-authority-once-per-device)
   on each one and choose the folders to sync.
2. **Set up the first device.** For a new server, enter the private setup
   token under **Setup or recover**. Save the **entire recovery backup**
   off this device, including `obsync-recovery-v2` and all 24 words.
   Paste it into **Read back your saved backup** to confirm. Keep both the token and the backup private.
3. **[Pair the second device](docs/quickstart.md#pair-your-phone).** Choose
   **Pair a new device** on the first. Enter its one-time code under
   **Pair this device** on the second within ten minutes. Approve on the
   first device only if the six digits match on both screens and you
   recognize the device and vault.
4. **Check both directions.** Create a test note in a selected folder.
   Wait for it to appear on the second device, edit it there, and check
   that the edit arrives back on the first.

![The plugin's settings opening with Get started: the Setup guide row and its Open the guide button, above the Server URL field](docs/assets/settings-get-started.png)

## Help and privacy

- [Status icons](docs/troubleshooting.md#reading-the-status-bar) · [Conflicts](docs/conflicts.md) · [Restore a note](docs/daily-use.md#restore-a-retained-version) · [Recover access](docs/recovery.md)
- [Choose a setup](docs/setup.md) · [Server guide](docs/server.md) · [Backups](docs/server.md#back-up-the-two-volumes) · [All guides](docs/README.md)
- [Latest release](https://github.com/snaraj/obsync/releases/latest) · [Changes](CHANGELOG.md) · [Device tests](docs/validation-runs/) · [Documentation site](https://snaraj.github.io/obsync/)

## What this plugin accesses

- **Your vault.** The plugin reads the file list and syncs selected folders.
  It skips hidden folders such as `.obsidian` and `.git`, and symlinked folders.
- **Your server.** Sync uses an account on your server. No subscription or
  external account is required. The server sees metadata such as file sizes,
  change times, version relationships and device details. See [Privacy](docs/privacy.md)
  and the [threat model](docs/threat-model.md).
- **Your clipboard.** The copy buttons write pairing codes, links or recovery
  backups. The plugin never reads the clipboard.
- **Your browser.** You can open the setup guide or your server dashboard.
  Obsidian uses GitHub Releases for plugin installation and updates.
  There is no telemetry.

## Get syncing

Start the server with Docker Compose. Use [the illustrated home network guide](docs/same-network.md) for the full
setup, or follow these commands from a checkout of the repository with
Docker Compose and Cosign installed. For release `X.Y.Z`, the image tag is
`vX.Y.Z`. Check the [latest release](https://github.com/snaraj/obsync/releases/latest)
and substitute its version and your own network settings below.

**1. Verify the image.** Stop if verification fails.

```sh
cosign verify ghcr.io/snaraj/obsync:vX.Y.Z \
  --certificate-identity https://github.com/snaraj/obsync/.github/workflows/release-publisher.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

**2. Start the server.** Replace `<digest>` with the verified hex value.

```sh
OBSYNC_IMAGE=ghcr.io/snaraj/obsync@sha256:<digest> \
  OBSYNC_HOST=sync.example.org \
  OBSYNC_BIND_ADDRESS=192.168.1.10 \
  docker compose -f deploy/compose/docker-compose.yml up -d
```

`OBSYNC_HOST` is the name your devices will type. It only has to resolve on
your own network. `OBSYNC_BIND_ADDRESS` is the address ports 80 and 443 are
published on. A bind address limits the destination interface, not the source.
Use your firewall to restrict who can connect. Compose refuses to start until you have chosen a bind address.

**3. Read the setup token.** At first boot the server mints a setup token and
writes it to its journal volume, mode 0600, never logged. It creates your
account once and remains the dashboard's recovery sign-in. Guard it like the
recovery backup. Run this command in a private terminal.

```sh
docker exec obsync-obsync-1 obsyncd setup-token
```

If the container is stopped, read the file off it instead from a POSIX shell
(macOS, Linux, or WSL on Windows).

```sh
docker cp obsync-obsync-1:/data/journal/v1/setup-token - | tar -xO
```

For an existing HTTPS proxy, use the [bare server instructions](docs/server.md#already-have-a-tls-terminator-docker).

## Questions, bugs, and security

Ask a [question](https://github.com/snaraj/obsync/discussions) or
[file a bug](https://github.com/snaraj/obsync/issues/new/choose) with a
[redacted report](docs/troubleshooting.md#how-to-collect-a-report).
[Report security concerns privately](SECURITY.md). Never post a token,
recovery backup or private address.

[Contributing](CONTRIBUTING.md) · [MIT license](LICENSE)
