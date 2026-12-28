> Esta traducción sigue el [original en inglés](../../README.md). El texto en inglés es el canónico; los comandos, las opciones, las URL y los marcadores de posición no cambian.

# Self Hosted Private Sync

Sincronización en vivo, autoalojada y cifrada de extremo a extremo para
[Obsidian](https://obsidian.md). Tus notas se sincronizan a través de un
servidor que ejecutas tú mismo. Las notas, los adjuntos y los nombres de
archivo se cifran en tu dispositivo, y el servidor nunca recibe la clave. El
plugin funciona en todas las plataformas donde funciona Obsidian, de
escritorio y móviles. No hay suscripción ni cuenta en ningún otro sitio.

**¿Algo no funciona? → [Resolución de problemas](https://snaraj.github.io/obsync/troubleshooting/)**

- [Misma red, paso a paso](../same-network.md)
- [Inicio rápido](../quickstart.md)

## Instalar

> - Haz primero una copia de seguridad de tu bóveda. Guarda fuera de este dispositivo la copia de recuperación completa, con el marcador `obsync-recovery-v2` y las 24 palabras.
> - No lo uses nunca junto a otra sincronización (Obsidian Sync, una carpeta en la nube, otro plugin) en una misma bóveda.

Se sincroniza toda la bóveda de forma predeterminada. Elige las carpetas antes de configurar. Si ya sincronizas la bóveda, revisa la recuperación. Confirma la copia guardada volviendo a pegarla. No envíes el código ni el enlace por correo o chat. Comprueba el dispositivo y la bóveda. [Inicio rápido](../quickstart.md#existing-vaults-and-key-changes)

Instala el plugin desde **Preferencias → Complementos comunitarios → Buscar**.
Busca **Self Hosted Private Sync** (id del plugin `obsync-private-sync`).
Necesita Obsidian 1.13.0 o posterior. Sus ajustes se abren con la guía de
configuración, a un toque.

> - Software joven: lee la entrada del [`CHANGELOG.md`](../../CHANGELOG.md) de tu versión, actualiza todos los dispositivos y ten claro qué cubrió cada [ejecución de validación](../validation-runs/).

![Los ajustes del plugin se abren con Get started: la fila Setup guide y su botón Open the guide, encima del campo Server URL](../assets/settings-get-started.png)

## Empezar a sincronizar

El camino completo más corto es Compose con Caddy en tu propia red, desde una
copia de este repositorio. Te da HTTPS en cualquier red, sin dominio y sin
cuenta en ningún sitio. [Misma red, paso a paso](../same-network.md) lo
recorre con cada pantalla. Sustituye abajo `vX.Y.Z` por la versión que estás
instalando: la etiqueta más reciente de la
[página de Releases](https://github.com/snaraj/obsync/releases/latest).

**1. Verifica la imagen.** Después ejecuta exactamente el digest que imprimió:

```sh
cosign verify ghcr.io/snaraj/obsync:vX.Y.Z \
  --certificate-identity https://github.com/snaraj/obsync/.github/workflows/release-publisher.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

**2.** Sustituye los ejemplos por el digest verificado, el nombre del servidor, la dirección y dos límites que quepan juntos en el disco. [Docker Compose](../server.md#any-network-no-provider-compose-with-caddy)

```sh
OBSYNC_IMAGE=ghcr.io/snaraj/obsync@sha256:<digest> \
  OBSYNC_HOST=sync.example.org \
  OBSYNC_BIND_ADDRESS=192.168.1.10 \
  OBSYNC_BLOBS_CAPACITY=200GiB \
  OBSYNC_JOURNAL_CAPACITY=4GiB \
  docker compose -f deploy/compose/docker-compose.yml up -d
```

`OBSYNC_HOST` es el nombre que escribirán tus dispositivos. Solo tiene que
resolver en tu propia red. `OBSYNC_BIND_ADDRESS` es la dirección en la que se
publican los puertos 80 y 443: una dirección de enlace limita la interfaz de
destino, no el origen, así que es tu cortafuegos el que decide quién llega.
Compose se niega a arrancar hasta que hayas elegido.

**3. Lee el token de configuración.** En el primer arranque el servidor genera
un token de configuración y lo escribe en su volumen de diario, con modo 0600,
sin registrarlo nunca. Crea tu cuenta una vez y sigue siendo el inicio de
sesión de recuperación del panel. Guárdalo como la frase de recuperación:

```sh
docker exec obsync-obsync-1 obsyncd setup-token
```

Con el contenedor detenido (POSIX)

```sh
docker cp obsync-obsync-1:/data/journal/v1/setup-token - | tar -xO
```

**4. Configura cada dispositivo.** Confía en el certificado del servidor una
vez ([cómo](../server.md#trust-the-certificate-authority-once-per-device)).
Instala el plugin y sigue el [Inicio rápido](../quickstart.md): configura el
primer dispositivo y después empareja los demás.

Las eliminaciones también se sincronizan. Vincula el segundo dispositivo en diez minutos y aprueba solo si coinciden las seis cifras. Crea una nota de prueba, edítala en el segundo dispositivo y comprueba el cambio en el primero.

¿Ya tienes HTTPS delante, con un proxy o un túnel en el que confías? Ejecuta
en su lugar el
[servidor a pelo](../server.md#already-have-a-tls-terminator-docker).

## Encuentra lo que necesitas

Todas las páginas están también en el
[sitio de documentación](https://snaraj.github.io/obsync/). Las páginas
enlazadas están en inglés.

[Elige tu configuración](../setup.md) · [Uso diario](../daily-use.md) · [Conflictos](../conflicts.md) · [Recuperación](../recovery.md)

[Ejecutar el servidor](../server.md) · [Kubernetes](../kubernetes.md) · [El panel](../dashboard.md)

[Modelo de amenazas](../threat-model.md) · [`SECURITY.md`](../../SECURITY.md)

[todas las páginas](../README.md)

## A qué accede este plugin

- **Tu servidor y nada más.** Cada petición va a la **Server URL** que escribes; sin telemetría, sin terceros.
- **Una cuenta en ese servidor**, creada con el token de configuración; tu cuenta de Obsidian no interviene.
- **Las Releases de GitHub, a través de Obsidian**, para instalar y actualizar; Obsidian ignora los demás archivos de la Release.
- **La lista de archivos de tu bóveda**, para decidir qué se sincroniza; se omiten las carpetas ocultas (`.obsidian`, `.git`) y las enlazadas simbólicamente.
- **El portapapeles, solo para escribir**, con **Copy code** y **Copy link** en **Pair a new device**; nunca lo lee.
- **Tu navegador, cuando pides la guía de configuración.** Abre allí la guía del proyecto; el plugin en sí no envía nada.

[Privacidad](../privacy.md) · [SECURITY.md](../../SECURITY.md)

## Versiones

[GitHub Releases](https://github.com/snaraj/obsync/releases/latest) · [CHANGELOG](../../CHANGELOG.md) · [LATEST / EDGE](../README.md)

## Preguntas, errores y seguridad

- **Una pregunta, o algo que no estás seguro de que sea un error:** [Discussions](https://github.com/snaraj/obsync/discussions).
- **Un error:** [abre un issue](https://github.com/snaraj/obsync/issues/new/choose) con el informe que describe [Resolución de problemas](../troubleshooting.md#how-to-collect-a-report). Deja fuera cualquier token, frase o dirección que no publicarías.
- **Una posible vulnerabilidad:** en privado, a través de [`SECURITY.md`](../../SECURITY.md); nunca en un issue público.

## Licencia

MIT. Ver [`LICENSE`](../../LICENSE).
