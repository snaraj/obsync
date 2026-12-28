> Esta tradução segue o [original em inglês](../../README.md). O texto em inglês é o canónico; os comandos, as opções, os URL e os marcadores de posição não mudam.

# Self Hosted Private Sync

Sincronização em direto, autoalojada e cifrada de ponta a ponta para o
[Obsidian](https://obsidian.md). As suas notas são sincronizadas através de
um servidor executado por si. As notas, os anexos e os nomes dos ficheiros são
cifrados no seu dispositivo, e o servidor nunca recebe a chave. O plugin
funciona em todas as plataformas onde o Obsidian funciona, no computador e no
telemóvel. Sem subscrição e sem conta em mais lado nenhum.

**Alguma coisa não funciona? → [Resolução de problemas](https://snaraj.github.io/obsync/troubleshooting/)**

- [Mesma rede, passo a passo](../same-network.md)
- [Arranque rápido](../quickstart.md)

## Instalar

> - Faça primeiro uma cópia de segurança do seu vault. Guarde a cópia de recuperação completa fora deste dispositivo, incluindo o marcador de formato `obsync-recovery-v2` e as 24 palavras.
> - Nunca o execute ao lado de outra sincronização (o Obsidian Sync, uma pasta na nuvem, outro plugin) no mesmo vault.

Por predefinição, sincroniza-se todo o cofre. Escolha as pastas antes de configurar. Para um cofre existente, consulte a recuperação. Confirme a cópia guardada voltando a colá-la. Não envie códigos nem ligações por correio eletrónico ou chat. Confirme o dispositivo e o cofre. [Arranque rápido](../quickstart.md#existing-vaults-and-key-changes)

Instale o plugin em **Definições → Plugins não oficiais → Procurar**. Pesquise
**Self Hosted Private Sync** (id do plugin `obsync-private-sync`). Precisa do
Obsidian 1.13.0 ou posterior. As suas definições abrem com o guia de
configuração, a um toque de distância.

> - Software recente: leia a entrada do [`CHANGELOG.md`](../../CHANGELOG.md) correspondente à sua versão, atualize todos os dispositivos e saiba o que cada [sessão de validação](../validation-runs/) cobriu.

![As definições do plugin abrem com Get started: a linha Setup guide e o seu botão Open the guide, acima do campo Server URL](../assets/settings-get-started.png)

## Comece a sincronizar

O caminho completo mais curto é o Compose com o Caddy na sua própria rede, a
partir de uma cópia local deste repositório. Dá-lhe HTTPS em qualquer rede,
sem domínio e sem conta em lado nenhum.
[Mesma rede, passo a passo](../same-network.md) percorre-o com cada ecrã.
Substitua `vX.Y.Z` abaixo pelo lançamento que está a instalar: a etiqueta mais
recente na [página de Releases](https://github.com/snaraj/obsync/releases/latest).

**1. Verifique a imagem.** Depois execute exatamente o digest que a
verificação mostrou:

```sh
cosign verify ghcr.io/snaraj/obsync:vX.Y.Z \
  --certificate-identity https://github.com/snaraj/obsync/.github/workflows/release-publisher.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

**2.** Substitua os exemplos pelo digest verificado, pelo nome do servidor, pelo endereço e por dois limites cuja soma caiba no disco. [Docker Compose](../server.md#any-network-no-provider-compose-with-caddy)

```sh
OBSYNC_IMAGE=ghcr.io/snaraj/obsync@sha256:<digest> \
  OBSYNC_HOST=sync.example.org \
  OBSYNC_BIND_ADDRESS=192.168.1.10 \
  OBSYNC_BLOBS_CAPACITY=200GiB \
  OBSYNC_JOURNAL_CAPACITY=4GiB \
  docker compose -f deploy/compose/docker-compose.yml up -d
```

O `OBSYNC_HOST` é o nome que os seus dispositivos vão escrever. Só tem de
resolver na sua própria rede. O `OBSYNC_BIND_ADDRESS` é o endereço em que as
portas 80 e 443 são publicadas: um endereço de escuta limita a interface de
destino, não a origem, por isso é a sua firewall que decide quem lhe chega. O
Compose recusa-se a arrancar enquanto não tiver escolhido.

**3. Leia o token de configuração.** No primeiro arranque, o servidor gera um
token de configuração e escreve-o no seu volume de diário, com modo 0600, e
nunca o regista. Cria a sua conta uma vez e continua a ser o início de sessão
de recuperação do painel. Guarde-o como a frase de recuperação:

```sh
docker exec obsync-obsync-1 obsyncd setup-token
```

Com o contentor parado (POSIX)

```sh
docker cp obsync-obsync-1:/data/journal/v1/setup-token - | tar -xO
```

**4. Configure cada dispositivo.** Confie no certificado do servidor, uma vez
([como](../server.md#trust-the-certificate-authority-once-per-device)).
Instale o plugin e depois siga o [Arranque rápido](../quickstart.md):
configure o primeiro dispositivo e depois emparelhe os outros.

As eliminações também são sincronizadas. Emparelhe o segundo dispositivo em dez minutos e aprove apenas se os seis algarismos coincidirem. Crie uma nota de teste, edite-a no segundo dispositivo e confirme a alteração no primeiro.

Já tem HTTPS à frente, de um proxy ou de um túnel em que confia? Execute antes
o [servidor isolado](../server.md#already-have-a-tls-terminator-docker).

## Encontre o que precisa

Todas as páginas estão também no
[site da documentação](https://snaraj.github.io/obsync/). As páginas para as
quais as ligações apontam estão em inglês.

[Escolha a sua configuração](../setup.md) · [Utilização diária](../daily-use.md) · [Conflitos](../conflicts.md) · [Recuperação](../recovery.md)

[Executar o servidor](../server.md) · [Kubernetes](../kubernetes.md) · [O painel](../dashboard.md)

[Modelo de ameaças](../threat-model.md) · [`SECURITY.md`](../../SECURITY.md)

[todas as páginas](../README.md)

## A que este plugin acede

- **Ao seu servidor, e a mais nada.** Todos os pedidos vão para o **Server URL** que escreve; sem telemetria, sem terceiros.
- **A uma conta nesse servidor**, criada a partir do token de configuração; a sua conta do Obsidian não tem aqui qualquer papel.
- **Aos lançamentos no GitHub, através do Obsidian**, para instalar e atualizar; o Obsidian ignora os restantes ficheiros do lançamento.
- **À lista de ficheiros do seu vault**, para decidir o que sincronizar; as pastas ocultas (`.obsidian`, `.git`) e as que são ligações simbólicas ficam de fora.
- **À área de transferência, só para escrever**, a partir de **Copy code** e **Copy link** em **Pair a new device**; nunca é lida.
- **Ao seu navegador, quando pede o guia de configuração.** O guia do projeto abre-se lá; o plugin em si não envia nada.

[Privacidade](../privacy.md) · [SECURITY.md](../../SECURITY.md)

## Versões

[GitHub Releases](https://github.com/snaraj/obsync/releases/latest) · [CHANGELOG](../../CHANGELOG.md) · [LATEST / EDGE](../README.md)

## Perguntas, erros e segurança

- **Uma pergunta, ou não tem a certeza de que é um erro:** [Discussions](https://github.com/snaraj/obsync/discussions).
- **Um erro:** [abra um issue](https://github.com/snaraj/obsync/issues/new/choose) com o relatório que a [Resolução de problemas](../troubleshooting.md#how-to-collect-a-report) descreve. Deixe de fora qualquer token, frase ou endereço que não publicaria.
- **Uma suspeita de vulnerabilidade:** em privado, através do [`SECURITY.md`](../../SECURITY.md), nunca num issue público.

## Licença

MIT. Ver [`LICENSE`](../../LICENSE).
