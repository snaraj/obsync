> Diese Übersetzung folgt dem [englischen Original](../../README.md). Der englische Text ist maßgeblich; Befehle, Flags, URLs und Platzhalter bleiben unverändert.

# Self Hosted Private Sync

Selbst gehostete, Ende-zu-Ende-verschlüsselte Live-Synchronisation für
[Obsidian](https://obsidian.md). Deine Notizen werden über einen Server
synchronisiert, den du selbst betreibst. Notizen, Anhänge und Dateinamen werden auf
deinem Gerät verschlüsselt, und der Server bekommt den Schlüssel nie. Das
Plugin läuft auf jeder Plattform, auf der Obsidian läuft, am Computer wie auf
dem Handy. Es gibt kein Abo und kein Konto irgendwo anders.

**Funktioniert etwas nicht? → [Fehlersuche](https://snaraj.github.io/obsync/troubleshooting/)**

- [Gleiches Netz, Schritt für Schritt](../same-network.md)
- [Schnellstart](../quickstart.md)

## Installieren

> - Sichere zuerst deinen Vault. Bewahre die vollständige Wiederherstellungssicherung mit der Formatkennung `obsync-recovery-v2` und allen 24 Wörtern außerhalb dieses Geräts auf.
> - Betreibe es nie neben einer anderen Synchronisation (Obsidian Sync, einem Cloud-Ordner, einem anderen Plugin) auf demselben Vault.

Standardmäßig wird der ganze Vault synchronisiert. Wähle die Ordner vor der Einrichtung aus. Prüfe bei einem vorhandenen Vault die Wiederherstellung. Lies die gespeicherte Sicherung zur Bestätigung wieder ein. Teile weder Code noch Link per E-Mail oder Chat. Prüfe Gerät und Vault. [Schnellstart](../quickstart.md#existing-vaults-and-key-changes)

Installiere das Plugin über **Einstellungen → Externe Erweiterungen →
Durchsuchen**. Suche nach **Self Hosted Private Sync** (Plugin-ID
`obsync-private-sync`). Es braucht Obsidian 1.13.0 oder neuer. Seine
Einstellungen öffnen mit der Einrichtungsanleitung, nur einen Klick entfernt.

> - Junge Software: Lies den Eintrag zu deiner Version in [`CHANGELOG.md`](../../CHANGELOG.md), aktualisiere jedes Gerät und mach dir klar, was jeder [Validierungslauf](../validation-runs/) abgedeckt hat.

![Die Einstellungen des Plugins öffnen mit Get started: die Zeile Setup guide mit ihrer Schaltfläche Open the guide, über dem Feld Server URL](../assets/settings-get-started.png)

## Synchronisation einrichten

Der kürzeste vollständige Weg ist Compose mit Caddy in deinem eigenen Netz,
aus einem Checkout dieses Repositories. Er gibt dir HTTPS in jedem Netz, ohne
Domain und ohne Konto irgendwo. [Gleiches Netz, Schritt für Schritt](../same-network.md)
führt mit jedem Bildschirm hindurch. Ersetze unten `vX.Y.Z` durch das Release,
das du installierst: das neueste Tag auf der
[Releases-Seite](https://github.com/snaraj/obsync/releases/latest).

**1. Das Image prüfen.** Führe danach genau den Digest aus, den der Befehl
ausgegeben hat:

```sh
cosign verify ghcr.io/snaraj/obsync:vX.Y.Z \
  --certificate-identity https://github.com/snaraj/obsync/.github/workflows/release-publisher.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

**2.** Ersetze die Beispiele durch den geprüften Digest, Hostnamen, die Adresse und zwei Speichergrenzen, die zusammen auf den Datenträger passen. [Docker Compose](../server.md#any-network-no-provider-compose-with-caddy)

```sh
OBSYNC_IMAGE=ghcr.io/snaraj/obsync@sha256:<digest> \
  OBSYNC_HOST=sync.example.org \
  OBSYNC_BIND_ADDRESS=192.168.1.10 \
  OBSYNC_BLOBS_CAPACITY=200GiB \
  OBSYNC_JOURNAL_CAPACITY=4GiB \
  docker compose -f deploy/compose/docker-compose.yml up -d
```

`OBSYNC_HOST` ist der Name, den deine Geräte eintippen werden. Er muss nur in
deinem eigenen Netz auflösbar sein. `OBSYNC_BIND_ADDRESS` ist die Adresse, auf
der die Ports 80 und 443 veröffentlicht werden: Eine Bind-Adresse begrenzt die
Zielschnittstelle, nicht die Quelle, also entscheidet deine Firewall, wer ihn
erreicht. Compose startet erst, wenn du gewählt hast.

**3. Das Setup-Token lesen.** Beim ersten Start erzeugt der Server ein
Setup-Token und schreibt es auf sein Journal-Volume, Modus 0600, nie
protokolliert. Es legt dein Konto einmal an und bleibt die
Wiederherstellungsanmeldung des Dashboards. Hüte es wie die
Wiederherstellungsphrase:

```sh
docker exec obsync-obsync-1 obsyncd setup-token
```

Bei gestopptem Container (POSIX)

```sh
docker cp obsync-obsync-1:/data/journal/v1/setup-token - | tar -xO
```

**4. Jedes Gerät einrichten.** Vertraue dem Zertifikat des Servers einmal
([so geht's](../server.md#trust-the-certificate-authority-once-per-device)).
Installiere das Plugin und folge dann dem [Schnellstart](../quickstart.md):
Richte das erste Gerät ein und kopple danach die anderen.

Löschungen werden synchronisiert. Kopple das zweite Gerät innerhalb von zehn Minuten und bestätige nur bei sechs übereinstimmenden Ziffern. Erstelle eine Testnotiz und bearbeite sie auf dem zweiten Gerät. Prüfe die Änderung auf dem ersten.

Hast du schon HTTPS davor, durch einen Proxy oder Tunnel, dem du vertraust?
Starte stattdessen den
[nackten Server](../server.md#already-have-a-tls-terminator-docker).

## Finde, was du brauchst

Jede Seite steht auch auf der
[Dokumentations-Website](https://snaraj.github.io/obsync/). Die verlinkten
Seiten sind auf Englisch.

[Einrichtung wählen](../setup.md) · [Täglicher Gebrauch](../daily-use.md) · [Konflikte](../conflicts.md) · [Wiederherstellung](../recovery.md)

[Server betreiben](../server.md) · [Kubernetes](../kubernetes.md) · [Das Dashboard](../dashboard.md)

[Bedrohungsmodell](../threat-model.md) · [`SECURITY.md`](../../SECURITY.md)

[alle Seiten](../README.md)

## Worauf dieses Plugin zugreift

- **Dein Server, sonst nichts.** Jede Anfrage geht an die **Server URL**, die du einträgst; keine Telemetrie, kein Dritter.
- **Ein Konto auf diesem Server**, aus dem Setup-Token angelegt; dein Obsidian-Konto spielt keine Rolle.
- **GitHub-Releases, über Obsidian**, für Installation und Update; Obsidian ignoriert die zusätzlichen Release-Dateien.
- **Die Dateiliste deines Vaults**, um zu entscheiden, was synchronisiert wird; versteckte (`.obsidian`, `.git`) und symbolisch verlinkte Ordner werden übersprungen.
- **Die Zwischenablage, nur schreibend**, durch **Copy code** und **Copy link** in **Pair a new device**, nie lesend.
- **Dein Browser, wenn du die Einrichtungsanleitung aufrufst.** Dort öffnet sich die Anleitung des Projekts; das Plugin selbst sendet nichts.

[Datenschutz](../privacy.md) · [SECURITY.md](../../SECURITY.md)

## Versionen

[GitHub Releases](https://github.com/snaraj/obsync/releases/latest) · [CHANGELOG](../../CHANGELOG.md) · [LATEST / EDGE](../README.md)

## Fragen, Fehler und Sicherheit

- **Eine Frage, oder du bist nicht sicher, ob es ein Fehler ist:** [Discussions](https://github.com/snaraj/obsync/discussions).
- **Ein Fehler:** [Eröffne ein Issue](https://github.com/snaraj/obsync/issues/new/choose) mit dem Bericht, den die [Fehlersuche](../troubleshooting.md#how-to-collect-a-report) beschreibt. Lass jedes Token, jede Phrase und jede Adresse weg, die du nicht veröffentlichen würdest.
- **Eine vermutete Schwachstelle:** vertraulich, über [`SECURITY.md`](../../SECURITY.md), nie als öffentliches Issue.

## Lizenz

MIT. Siehe [`LICENSE`](../../LICENSE).
