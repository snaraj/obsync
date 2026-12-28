> 本譯文以[英文原文](../../README.md)為準。英文版是正式版本；指令、參數、URL 與預留位置保持英文原樣，未作更動。

# Self Hosted Private Sync

為 [Obsidian](https://obsidian.md) 打造的自架、端對端加密即時同步。你的筆記透過你自己執行的伺服器同步。筆記、附件與檔案名稱都在你的裝置上加密，伺服器永遠拿不到金鑰。外掛程式在 Obsidian 能執行的每個平台上都能運作，桌面與行動裝置皆然。不必訂閱，也不必在別處開帳號。

**遇到問題？→ [疑難排解](https://snaraj.github.io/obsync/troubleshooting/)（英文）**

- [同一網路，逐步操作](../same-network.md)
- [快速入門](../quickstart.md)

## 安裝

> - 請先備份儲存庫。請在此裝置之外妥善保存完整的復原備份，包括格式標記 `obsync-recovery-v2` 及全部 24 個單字。
> - 絕對不要在同一個儲存庫上，讓它和另一套同步方案（Obsidian Sync、雲端資料夾、另一個外掛程式）並行。

預設會同步整個儲存庫。請在設定前選好資料夾。已有儲存庫請先查看復原方式。重新貼上已儲存的備份以確認。不要透過電子郵件或聊天傳送配對碼或連結。請核對裝置及儲存庫。 [快速入門](../quickstart.md#existing-vaults-and-key-changes)

從 **設定 → 第三方外掛程式 → 瀏覽** 安裝外掛程式。搜尋 **Self Hosted Private Sync**（外掛程式 ID `obsync-private-sync`）。需要 Obsidian 1.13.0 或更新的版本。外掛程式的設定以設定指南開頭，按一下就能開啟。

> - 這是年輕的軟體：請讀 [`CHANGELOG.md`](../../CHANGELOG.md) 裡對應你所用版本的條目，更新每一台裝置，並弄清楚每次[驗證](../validation-runs/)涵蓋了哪些範圍。

![外掛程式的設定以 Get started 開頭：Setup guide 一列與它的 Open the guide 按鈕，位在 Server URL 欄位上方](../assets/settings-get-started.png)

## 開始同步

最短的完整路徑，是從本儲存庫的簽出目錄，在你自己的網路裡使用搭配 Caddy 的 Compose。它在任何網路上都能提供 HTTPS，不需要網域，也不必在任何地方開帳號。[同一網路，逐步操作](../same-network.md)會帶著每個畫面走完這條路徑。把下面的 `vX.Y.Z` 換成你要安裝的發行版本，也就是 [Releases 頁面](https://github.com/snaraj/obsync/releases/latest)上最新的標籤。

**1. 驗證映像檔。** 接著原封不動地執行驗證印出的摘要：

```sh
cosign verify ghcr.io/snaraj/obsync:vX.Y.Z \
  --certificate-identity https://github.com/snaraj/obsync/.github/workflows/release-publisher.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

**2.** 請將範例值換成已驗證的摘要、主機名稱、位址和兩個儲存空間上限。兩者總和不可超過磁碟可用空間。 [Docker Compose](../server.md#any-network-no-provider-compose-with-caddy)

```sh
OBSYNC_IMAGE=ghcr.io/snaraj/obsync@sha256:<digest> \
  OBSYNC_HOST=sync.example.org \
  OBSYNC_BIND_ADDRESS=192.168.1.10 \
  OBSYNC_BLOBS_CAPACITY=200GiB \
  OBSYNC_JOURNAL_CAPACITY=4GiB \
  docker compose -f deploy/compose/docker-compose.yml up -d
```

`OBSYNC_HOST` 是你的裝置要填入的名稱。它只需要在你自己的網路裡能解析。`OBSYNC_BIND_ADDRESS` 是發布 80 與 443 連接埠的位址：繫結位址限制的是目的地介面，而不是來源，所以誰能連到它由你的防火牆決定。在你做出選擇之前，Compose 會拒絕啟動。

**3. 讀取設定權杖。** 首次啟動時，伺服器會產生一組設定權杖，以 0600 權限寫入它的 journal 磁碟區，且從不記錄到日誌裡。它只用來建立一次你的帳號，之後仍是儀表板的復原登入方式。請像保管復原詞組一樣保管它：

```sh
docker exec obsync-obsync-1 obsyncd setup-token
```

容器已停止時 (POSIX)

```sh
docker cp obsync-obsync-1:/data/journal/v1/setup-token - | tar -xO
```

**4. 設定每台裝置。** 信任一次伺服器的憑證（[做法](../server.md#trust-the-certificate-authority-once-per-device)）。安裝外掛程式，然後依照[快速入門](../quickstart.md)操作：先設定第一台裝置，再配對其他裝置。

刪除操作也會同步。請在十分鐘內配對第二部裝置，只有兩邊畫面的六位數字完全相符時才核准。建立一則測試筆記，在第二部裝置編輯，再回到第一部裝置確認變更。

前方已經有來自你信任的代理伺服器或通道的 HTTPS？那就改為執行[單純的伺服器](../server.md#already-have-a-tls-terminator-docker)。

## 依需求查找

每一頁也都在[文件網站](https://snaraj.github.io/obsync/)（英文）上。

[選擇你的架設方式](../setup.md) · [日常使用](../daily-use.md) · [衝突](../conflicts.md) · [復原](../recovery.md)

[執行伺服器](../server.md) · [Kubernetes](../kubernetes.md) · [儀表板](../dashboard.md)

[威脅模型](../threat-model.md) · [`SECURITY.md`](../../SECURITY.md)

[所有頁面](../README.md)

## 這個外掛程式會存取什麼

- **只有你的伺服器，沒有別的。** 每個請求都送往你填入的 **Server URL**；沒有遙測，也沒有第三方。
- **那台伺服器上的一個帳號**，由設定權杖建立；你的 Obsidian 帳號在這裡派不上用場。
- **GitHub Releases，透過 Obsidian**，用於安裝與更新；額外附上的發行檔案，Obsidian 會忽略。
- **你儲存庫的檔案清單**，用來決定要同步哪些；隱藏資料夾（`.obsidian`、`.git`）與符號連結的資料夾會略過。
- **剪貼簿，只寫入**，由 **Pair a new device** 裡的 **Copy code** 與 **Copy link** 寫入，從不讀取。
- **你的瀏覽器，在你要求開啟設定指南時。** 專案的指南會在瀏覽器裡開啟；外掛程式本身什麼也不送出。

[隱私](../privacy.md) · [SECURITY.md](../../SECURITY.md)

## 版本

[GitHub Releases](https://github.com/snaraj/obsync/releases/latest) · [CHANGELOG](../../CHANGELOG.md) · [LATEST / EDGE](../README.md)

## 問題、錯誤與安全性

- **有疑問，或不確定是不是錯誤：** [Discussions](https://github.com/snaraj/obsync/discussions)。
- **錯誤：** 附上[疑難排解](../troubleshooting.md#how-to-collect-a-report)所描述的報告，[開一個 issue](https://github.com/snaraj/obsync/issues/new/choose)。不要放入任何你不願公開的權杖、詞組或位址。
- **疑似漏洞：** 透過 [`SECURITY.md`](../../SECURITY.md) 私下回報，不要開公開的 issue。

## 授權

MIT。請參閱 [`LICENSE`](../../LICENSE)。
