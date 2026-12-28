> この翻訳は[英語版の原文](../../README.md)に従います。正本は英語版です。コマンド、フラグ、URL、プレースホルダーは英語のまま変更していません。

# Self Hosted Private Sync

[Obsidian](https://obsidian.md) のための、自己ホスト型でエンドツーエンド暗号化されたライブ同期です。ノートは、あなた自身が動かすサーバーを通じて同期されます。ノート、添付ファイル、ファイル名はデバイス上で暗号化され、サーバーが鍵を受け取ることはありません。プラグインは、デスクトップでもモバイルでも、Obsidian が動くすべてのプラットフォームで動作します。サブスクリプションも、ほかのどこかのアカウントもありません。

**うまく動かないときは → [トラブルシューティング](https://snaraj.github.io/obsync/troubleshooting/)（英語）**

- [同じネットワークで、手順ごとに](../same-network.md)
- [クイックスタート](../quickstart.md)

## インストール

> - まず保管庫をバックアップします。形式を示す `obsync-recovery-v2` と 24 語すべてを含む復旧用バックアップ全体を、このデバイス以外の場所に保管してください。
> - 一つの保管庫で、ほかの同期手段（Obsidian Sync、クラウドフォルダー、ほかのプラグイン）と並べて動かさないでください。

初期設定では保管庫全体が同期されます。先にフォルダを選んでください。既存の保管庫では復旧方法を確認します。保存したバックアップを貼り直して確認します。コードやリンクをメールやチャットで送らず、端末と保管庫を確認してください。 [クイックスタート](../quickstart.md#existing-vaults-and-key-changes)

**設定 → コミュニティプラグイン → 閲覧** からプラグインをインストールします。**Self Hosted Private Sync**（プラグイン ID `obsync-private-sync`）を検索してください。Obsidian 1.13.0 以降が必要です。プラグインの設定はセットアップガイドから始まり、ボタン一つで開けます。

> - 生まれて間もないソフトウェアです。自分のバージョンの [`CHANGELOG.md`](../../CHANGELOG.md) の項目を読み、すべてのデバイスを更新し、各[検証実行](../validation-runs/)が何をカバーしたかを把握してください。

![プラグインの設定が Get started から始まっている様子。Setup guide の行とその Open the guide ボタンが、Server URL 欄の上にある](../assets/settings-get-started.png)

## 同期を始める

完全な手順のうち最短なのは、このリポジトリのチェックアウトから、自分のネットワーク上で Caddy 付きの Compose を使う方法です。どのネットワークでも HTTPS が使え、ドメインも、どこのアカウントも要りません。[同じネットワークで、手順ごとに](../same-network.md)が、この手順をすべての画面とともに説明しています。以下の `vX.Y.Z` は、インストールするリリース、つまり[リリースページ](https://github.com/snaraj/obsync/releases/latest)の最新タグに置き換えてください。

**1. イメージを検証する。** そのうえで、検証が出力したダイジェストをそのまま実行します。

```sh
cosign verify ghcr.io/snaraj/obsync:vX.Y.Z \
  --certificate-identity https://github.com/snaraj/obsync/.github/workflows/release-publisher.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

**2.** 例の値を検証済みのダイジェスト、ホスト名、アドレス、2 つの容量上限に置き換えます。上限の合計がディスクの空き容量を超えないようにしてください。 [Docker Compose](../server.md#any-network-no-provider-compose-with-caddy)

```sh
OBSYNC_IMAGE=ghcr.io/snaraj/obsync@sha256:<digest> \
  OBSYNC_HOST=sync.example.org \
  OBSYNC_BIND_ADDRESS=192.168.1.10 \
  OBSYNC_BLOBS_CAPACITY=200GiB \
  OBSYNC_JOURNAL_CAPACITY=4GiB \
  docker compose -f deploy/compose/docker-compose.yml up -d
```

`OBSYNC_HOST` は、デバイスに入力する名前です。自分のネットワーク内で名前解決できれば十分です。`OBSYNC_BIND_ADDRESS` は、ポート 80 と 443 を公開するアドレスです。バインドアドレスが制限するのは宛先のインターフェースであって送信元ではないので、誰が到達できるかを決めるのはファイアウォールです。選ぶまで Compose は起動しません。

**3. セットアップトークンを読む。** 初回起動時に、サーバーはセットアップトークンを発行し、ジャーナルのボリュームにモード 0600 で書き出します。ログには決して出ません。このトークンはアカウントを一度だけ作り、その後もダッシュボードの復旧用サインインとして使えます。リカバリーフレーズと同じように大切に保管してください。

```sh
docker exec obsync-obsync-1 obsyncd setup-token
```

コンテナが停止している場合 (POSIX)

```sh
docker cp obsync-obsync-1:/data/journal/v1/setup-token - | tar -xO
```

**4. 各デバイスを設定する。** サーバーの証明書を一度だけ信頼します（[方法](../server.md#trust-the-certificate-authority-once-per-device)）。プラグインをインストールし、[クイックスタート](../quickstart.md)に従って、最初のデバイスを設定してからほかのデバイスをペアリングします。

削除も同期されます。10 分以内に 2 台目をペアリングし、両画面の 6 桁がすべて一致した場合だけ承認します。テスト用ノートを作成し、2 台目で編集して、1 台目に反映されることを確認します。

信頼しているプロキシやトンネルによって、すでに前段に HTTPS がありますか。その場合は、代わりに[素のサーバー](../server.md#already-have-a-tls-terminator-docker)を動かします。

## 目的別の案内

すべてのページは[ドキュメントサイト](https://snaraj.github.io/obsync/)（英語）にもあります。

[構成を選ぶ](../setup.md) · [日々の使い方](../daily-use.md) · [競合](../conflicts.md) · [復旧](../recovery.md)

[サーバーを動かす](../server.md) · [Kubernetes](../kubernetes.md) · [ダッシュボード](../dashboard.md)

[脅威モデル](../threat-model.md) · [`SECURITY.md`](../../SECURITY.md)

[すべてのページ](../README.md)

## このプラグインがアクセスするもの

- **自分のサーバーだけ。** すべてのリクエストは、入力した **Server URL** に送られます。テレメトリーも第三者もありません。
- **そのサーバー上のアカウント**。セットアップトークンから作成され、Obsidian のアカウントは一切関係しません。
- **Obsidian を通じた GitHub Releases**。インストールと更新のために使い、Obsidian は追加のリリース資材を無視します。
- **保管庫のファイル一覧**。何を同期するか判断するために使い、隠しフォルダー（`.obsidian`、`.git`）とシンボリックリンクのフォルダーは対象外です。
- **クリップボードへの書き込みだけ。** 書き込むのは **Pair a new device** の **Copy code** と **Copy link** だけで、読むことは決してありません。
- **セットアップガイドを求めたときのブラウザー。** プロジェクトのガイドがブラウザーで開きます。プラグイン自身は何も送信しません。

[プライバシー](../privacy.md) · [SECURITY.md](../../SECURITY.md)

## バージョン

[GitHub Releases](https://github.com/snaraj/obsync/releases/latest) · [CHANGELOG](../../CHANGELOG.md) · [LATEST / EDGE](../README.md)

## 質問、バグ、セキュリティ

- **質問、あるいはバグかどうか自信がないとき：** [Discussions](https://github.com/snaraj/obsync/discussions)。
- **バグ：** [トラブルシューティング](../troubleshooting.md#how-to-collect-a-report)に書かれているレポートを添えて、[イシューを作成してください](https://github.com/snaraj/obsync/issues/new/choose)。公開したくないトークン、フレーズ、アドレスは含めないでください。
- **脆弱性の疑い：** 公開のイシューにはせず、[`SECURITY.md`](../../SECURITY.md) を通じて非公開で報告してください。

## ライセンス

MIT。[`LICENSE`](../../LICENSE) を参照してください。
