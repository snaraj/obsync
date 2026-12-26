> Cette traduction suit [l'original en anglais](../../README.md). Le texte anglais fait foi ; les commandes, options, URL et espaces réservés restent inchangés.

# Self Hosted Private Sync

Synchronisation en direct, auto-hébergée et chiffrée de bout en bout pour
[Obsidian](https://obsidian.md). Vos notes se synchronisent via un serveur que
vous faites tourner vous-même. Les notes, les pièces jointes et les noms de
fichiers sont chiffrés sur votre appareil, et le serveur ne reçoit jamais la
clé. Le module fonctionne sur toutes les plateformes où tourne Obsidian, sur
ordinateur comme sur mobile. Aucun abonnement, aucun compte ailleurs.

**Quelque chose ne marche pas ? → [Dépannage](https://snaraj.github.io/obsync/troubleshooting/)**

- [Même réseau, pas à pas](../same-network.md)
- [Démarrage rapide](../quickstart.md)

## Installer

Installez le module depuis **Paramètres → Modules complémentaires →
Parcourir**. Cherchez **Self Hosted Private Sync** (identifiant du module
`obsync-private-sync`). Il faut Obsidian 1.13.0 ou plus récent. Ses paramètres
s'ouvrent sur le guide d'installation, à un clic.

> - Il se synchronise avec un serveur que **vous** faites tourner : aucun service hébergé, aucun compte ailleurs.
> - Sauvegardez d’abord votre coffre. Conservez sur un autre support la sauvegarde de récupération complète, avec le marqueur de format `obsync-recovery-v2` et les 24 mots.
> - Ne l'utilisez jamais à côté d'une autre synchronisation (Obsidian Sync, un dossier cloud, un autre module) sur un même coffre.
> - Logiciel jeune : lisez l'entrée de [`CHANGELOG.md`](../../CHANGELOG.md) pour votre version, mettez à jour chaque appareil, et sachez ce que chaque [campagne de validation](../validation-runs/) a couvert.

![Les paramètres du module s'ouvrent sur Get started : la ligne Setup guide et son bouton Open the guide, au-dessus du champ Server URL](../assets/settings-get-started.png)

## Trouver ce qu'il vous faut

Toutes les pages sont aussi sur le
[site de documentation](https://snaraj.github.io/obsync/). Les pages liées
sont en anglais.

**Utiliser obsync**

[Choisir votre installation](../setup.md) · [Usage quotidien](../daily-use.md) · [Conflits](../conflicts.md) · [Récupération](../recovery.md)

**Faire tourner un serveur**

[Faire tourner le serveur](../server.md) · [Kubernetes](../kubernetes.md) · [Le tableau de bord](../dashboard.md)

**Confiance et vie privée**

[Modèle de menace](../threat-model.md) · [`SECURITY.md`](../../SECURITY.md)

[toutes les pages](../README.md)

## Ce à quoi ce module accède

- **Votre serveur, et rien d'autre.** Chaque requête va à la **Server URL** que vous saisissez ; aucune télémétrie, aucun tiers.
- **Un compte sur ce serveur**, créé à partir du jeton d'installation ; votre compte Obsidian n'y joue aucun rôle.
- **Les GitHub Releases, via Obsidian**, pour installer et mettre à jour ; Obsidian ignore les autres fichiers publiés avec la Release.
- **La liste des fichiers de votre coffre**, pour décider quoi synchroniser ; les dossiers cachés (`.obsidian`, `.git`) et ceux qui sont des liens symboliques sont ignorés.
- **Le presse-papiers, en écriture seulement**, par **Copy code** et **Copy link** dans **Pair a new device** ; jamais lu.
- **Votre navigateur, quand vous demandez le guide d'installation.** Le guide du projet s'y ouvre ; le module lui-même n'envoie rien.

Ce que le serveur peut voir et ce qu'il ne peut pas voir : [`SECURITY.md`](../../SECURITY.md) et le [modèle de menace](../threat-model.md).

## Commencer à synchroniser

Le chemin complet le plus court est Compose avec Caddy sur votre propre
réseau, depuis une copie de travail de ce dépôt. Il vous donne du HTTPS sur
n'importe quel réseau, sans domaine et sans compte nulle part.
[Même réseau, pas à pas](../same-network.md) le parcourt avec chaque écran.
Remplacez `vX.Y.Z` ci-dessous par la version que vous installez, le tag le
plus récent de la [page Releases](https://github.com/snaraj/obsync/releases/latest).

**1. Vérifiez l'image.** Puis exécutez exactement l'empreinte que la
commande a affichée :

```sh
cosign verify ghcr.io/snaraj/obsync:vX.Y.Z \
  --certificate-identity https://github.com/snaraj/obsync/.github/workflows/release-publisher.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

**2. Démarrez le serveur :**

```sh
OBSYNC_IMAGE=ghcr.io/snaraj/obsync@sha256:<digest> \
  OBSYNC_HOST=sync.example.org \
  OBSYNC_BIND_ADDRESS=192.168.1.10 \
  docker compose -f deploy/compose/docker-compose.yml up -d
```

`OBSYNC_HOST` est le nom que vos appareils saisiront. Il n'a besoin de
résoudre que sur votre propre réseau. `OBSYNC_BIND_ADDRESS` est l'adresse sur
laquelle les ports 80 et 443 sont publiés : une adresse de liaison limite
l'interface de destination, pas la source, c'est donc votre pare-feu qui
décide qui l'atteint. Compose refuse de démarrer tant que vous n'avez pas
choisi.

**3. Lisez le jeton d'installation.** Au premier démarrage, le serveur émet un
jeton d'installation et l'écrit sur son volume de journal, en mode 0600, sans
jamais le journaliser. Il crée votre compte une seule fois et reste la
connexion de secours au tableau de bord. Gardez-le comme la phrase de
récupération :

```sh
docker exec obsync-obsync-1 obsyncd setup-token
```

```sh
docker cp obsync-obsync-1:/data/journal/v1/setup-token - | tar -xO
```

**4. Configurez chaque appareil.** Faites confiance au certificat du serveur,
une fois ([comment](../server.md#trust-the-certificate-authority-once-per-device)).
Installez le module, puis suivez le [démarrage rapide](../quickstart.md) :
configurez le premier appareil, puis associez les autres.

Vous avez déjà du HTTPS devant, par un proxy ou un tunnel auquel vous faites
confiance ? Lancez plutôt le
[serveur nu](../server.md#already-have-a-tls-terminator-docker).

## Versions

La version LATEST est le tag le plus récent de la
[page Releases](https://github.com/snaraj/obsync/releases/latest). C'est elle
qu'Obsidian installe et vers laquelle il met à jour. `main` est la version
EDGE : du travail fusionné mais pas encore publié, pour qui compile depuis les
sources. Il n'y a ni canal bêta ni tag de préversion. La section
« Unreleased » du journal des modifications consigne ce que contient EDGE.

## Questions, bogues et sécurité

- **Une question, ou pas sûr que ce soit un bogue :** [Discussions](https://github.com/snaraj/obsync/discussions).
- **Un bogue :** [ouvrez un ticket](https://github.com/snaraj/obsync/issues/new/choose) avec le rapport que décrit le [dépannage](../troubleshooting.md#how-to-collect-a-report). Laissez de côté tout jeton, toute phrase et toute adresse que vous ne publieriez pas.
- **Une vulnérabilité soupçonnée :** en privé, via [`SECURITY.md`](../../SECURITY.md), jamais dans un ticket public.

## Licence

MIT. Voir [`LICENSE`](../../LICENSE).
