> To tłumaczenie podąża za [angielskim oryginałem](../../README.md). Tekst angielski jest wersją kanoniczną; polecenia, flagi, adresy URL i symbole zastępcze pozostają bez zmian.

# Self Hosted Private Sync

Samodzielnie hostowana, szyfrowana od końca do końca synchronizacja na żywo
dla [Obsidiana](https://obsidian.md). Twoje notatki synchronizują się przez
serwer, który prowadzisz sam. Notatki, załączniki i nazwy plików są
szyfrowane na Twoim urządzeniu, a serwer nigdy nie dostaje klucza. Wtyczka
działa na każdej platformie, na której działa Obsidian, na komputerze i na
telefonie. Bez abonamentu i bez konta gdziekolwiek indziej.

**Coś nie działa? → [Rozwiązywanie problemów](https://snaraj.github.io/obsync/troubleshooting/)**

- [Ta sama sieć, krok po kroku](../same-network.md)
- [Szybki start](../quickstart.md)

## Instalacja

> - Najpierw utwórz kopię zapasową sejfu. Poza tym urządzeniem zachowaj pełną kopię do odzyskiwania danych, w tym oznaczenie formatu `obsync-recovery-v2` i wszystkie 24 słowa.
> - Nigdy nie używaj jej obok innej synchronizacji (Obsidian Sync, folder w chmurze, inna wtyczka) na jednym sejfie.

Domyślnie synchronizuje się cały sejf. Najpierw wybierz foldery. Jeśli sejf już istnieje, sprawdź opcje odzyskiwania. Wklej zapisaną kopię, by ją potwierdzić. Nie wysyłaj kodu ani linku pocztą lub na czacie. Sprawdź urządzenie i sejf. [Szybki start](../quickstart.md#existing-vaults-and-key-changes)

Zainstaluj wtyczkę przez **Ustawienia → Wtyczki społeczności → Przeglądaj**.
Wyszukaj **Self Hosted Private Sync** (identyfikator wtyczki
`obsync-private-sync`). Wymaga Obsidiana 1.13.0 lub nowszego. Jej ustawienia
otwierają się przewodnikiem konfiguracji, jedno kliknięcie dalej.

> - Młode oprogramowanie: przeczytaj wpis [`CHANGELOG.md`](../../CHANGELOG.md) dotyczący Twojej wersji, zaktualizuj każde urządzenie i wiedz, co objął każdy [przebieg walidacyjny](../validation-runs/).

![Ustawienia wtyczki otwierają się sekcją Get started: wiersz Setup guide z przyciskiem Open the guide, nad polem Server URL](../assets/settings-get-started.png)

## Zacznij synchronizować

Najkrótsza pełna droga to Compose z Caddym we własnej sieci, z lokalnej kopii
tego repozytorium. Daje HTTPS w dowolnej sieci, bez domeny i bez konta
gdziekolwiek. [Ta sama sieć, krok po kroku](../same-network.md) prowadzi przez
nią z każdym ekranem. Zastąp poniżej `vX.Y.Z` wydaniem, które instalujesz:
najnowszym tagiem na
[stronie Releases](https://github.com/snaraj/obsync/releases/latest).

**1. Zweryfikuj obraz.** Potem uruchom dokładnie ten digest, który wypisało
polecenie:

```sh
cosign verify ghcr.io/snaraj/obsync:vX.Y.Z \
  --certificate-identity https://github.com/snaraj/obsync/.github/workflows/release-publisher.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

**2.** Podaj zweryfikowany skrót, nazwę serwera, adres i dwa limity, których suma mieści się na dysku. [Docker Compose](../server.md#any-network-no-provider-compose-with-caddy)

```sh
OBSYNC_IMAGE=ghcr.io/snaraj/obsync@sha256:<digest> \
  OBSYNC_HOST=sync.example.org \
  OBSYNC_BIND_ADDRESS=192.168.1.10 \
  OBSYNC_BLOBS_CAPACITY=200GiB \
  OBSYNC_JOURNAL_CAPACITY=4GiB \
  docker compose -f deploy/compose/docker-compose.yml up -d
```

`OBSYNC_HOST` to nazwa, którą będą wpisywać Twoje urządzenia. Musi się
rozwiązywać tylko w Twojej własnej sieci. `OBSYNC_BIND_ADDRESS` to adres, na
którym publikowane są porty 80 i 443: adres nasłuchu ogranicza interfejs
docelowy, a nie źródło, więc o tym, kto go osiągnie, decyduje Twoja zapora.
Compose odmawia startu, dopóki nie dokonasz wyboru.

**3. Odczytaj token konfiguracji.** Przy pierwszym uruchomieniu serwer
generuje token konfiguracji i zapisuje go na swoim wolumenie dziennika, z
uprawnieniami 0600, nigdy do logów. Token zakłada Twoje konto jeden raz i
pozostaje awaryjnym logowaniem do panelu. Strzeż go tak samo jak frazy
odzyskiwania:

```sh
docker exec obsync-obsync-1 obsyncd setup-token
```

Gdy kontener jest zatrzymany (POSIX)

```sh
docker cp obsync-obsync-1:/data/journal/v1/setup-token - | tar -xO
```

**4. Skonfiguruj każde urządzenie.** Zaufaj certyfikatowi serwera, raz na
urządzenie ([jak](../server.md#trust-the-certificate-authority-once-per-device)).
Zainstaluj wtyczkę, a potem postępuj według [Szybkiego startu](../quickstart.md):
skonfiguruj pierwsze urządzenie, a następnie sparuj pozostałe.

Usunięcia też się synchronizują. Sparuj drugie urządzenie w ciągu dziesięciu minut i zatwierdź tylko wtedy, gdy zgadza się wszystkie sześć cyfr. Utwórz notatkę testową, zmień ją na drugim urządzeniu i sprawdź zmianę na pierwszym.

Masz już HTTPS przed serwerem, z proxy albo z tunelu, któremu ufasz? Uruchom
zamiast tego [goły serwer](../server.md#already-have-a-tls-terminator-docker).

## Znajdź to, czego potrzebujesz

Każda strona jest też w [serwisie dokumentacji](https://snaraj.github.io/obsync/).
Strony, do których prowadzą linki, są po angielsku.

[Wybierz konfigurację](../setup.md) · [Codzienne użytkowanie](../daily-use.md) · [Konflikty](../conflicts.md) · [Odzyskiwanie](../recovery.md)

[Uruchamianie serwera](../server.md) · [Kubernetes](../kubernetes.md) · [Panel](../dashboard.md)

[Model zagrożeń](../threat-model.md) · [`SECURITY.md`](../../SECURITY.md)

[wszystkie strony](../README.md)

## Do czego ta wtyczka ma dostęp

- **Twój serwer i nic więcej.** Każde żądanie trafia pod **Server URL**, który wpisujesz; żadnej telemetrii, żadnego podmiotu trzeciego.
- **Konto na tym serwerze**, zakładane z tokenu konfiguracji; Twoje konto Obsidiana nie odgrywa tu żadnej roli.
- **Wydania GitHub, przez Obsidiana**, do instalacji i aktualizacji; dodatkowe zasoby wydania Obsidian ignoruje.
- **Lista plików Twojego sejfu**, aby zdecydować, co synchronizować; pomija foldery ukryte (`.obsidian`, `.git`) i te będące dowiązaniami symbolicznymi.
- **Schowek, wyłącznie do zapisu**, przez **Copy code** i **Copy link** w **Pair a new device**; nigdy nie jest odczytywany.
- **Twoja przeglądarka, gdy poprosisz o przewodnik konfiguracji.** Otwiera się w niej przewodnik projektu; sama wtyczka niczego nie wysyła.

[Prywatność](../privacy.md) · [SECURITY.md](../../SECURITY.md)

## Wersje

[GitHub Releases](https://github.com/snaraj/obsync/releases/latest) · [CHANGELOG](../../CHANGELOG.md) · [LATEST / EDGE](../README.md)

## Pytania, błędy i bezpieczeństwo

- **Pytanie albo coś, przy czym nie masz pewności, czy to błąd:** [Discussions](https://github.com/snaraj/obsync/discussions).
- **Błąd:** [otwórz zgłoszenie](https://github.com/snaraj/obsync/issues/new/choose) z raportem opisanym w [Rozwiązywaniu problemów](../troubleshooting.md#how-to-collect-a-report). Pomiń każdy token, frazę i adres, których nie chcesz publikować.
- **Podejrzenie podatności:** prywatnie, przez [`SECURITY.md`](../../SECURITY.md), nigdy jako publiczne zgłoszenie.

## Licencja

MIT. Zobacz [`LICENSE`](../../LICENSE).
