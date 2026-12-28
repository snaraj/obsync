> 本译文以[英文原文](../../README.md)为准。英文版是规范版本；命令、参数、URL 和占位符保持英文原样，未作改动。

# Self Hosted Private Sync

为 [Obsidian](https://obsidian.md) 提供的自托管、端到端加密的实时同步。你的笔记通过你自己运行的服务器同步。笔记、附件和文件名都在你的设备上加密，服务器永远拿不到密钥。插件在 Obsidian 能运行的每个平台上都能工作，桌面端和移动端都一样。无需订阅，也不需要在别处开账号。

**遇到问题？→ [故障排查](https://snaraj.github.io/obsync/troubleshooting/)（英文）**

- [同一网络，逐步操作](../same-network.md)
- [快速开始](../quickstart.md)

## 安装

> - 请先备份仓库。在此设备之外妥善保存完整的恢复备份，包括格式标记 `obsync-recovery-v2` 和全部 24 个单词。
> - 绝不要在同一个仓库上让它和另一套同步方案（Obsidian Sync、云盘文件夹、另一个插件）一起运行。

默认同步整个仓库。请在设置前选好文件夹。已有仓库请先查看恢复方法。重新粘贴已保存的备份以确认。不要通过邮件或聊天发送配对码或链接。请核对设备和仓库。 [快速开始](../quickstart.md#existing-vaults-and-key-changes)

从 **设置 → 第三方插件 → 浏览** 安装插件。搜索 **Self Hosted Private Sync**（插件 ID `obsync-private-sync`）。需要 Obsidian 1.13.0 或更新版本。插件设置以设置指南开头，按一下就能打开。

> - 这是年轻的软件：请阅读你所用版本在 [`CHANGELOG.md`](../../CHANGELOG.md) 里对应的条目，更新每一台设备，并弄清每次[验证运行](../validation-runs/)覆盖了什么。

![插件设置以 Get started 开头：Setup guide 一行及其 Open the guide 按钮，位于 Server URL 输入框上方](../assets/settings-get-started.png)

## 开始同步

最短的完整路径，是从本仓库的检出目录，在你自己的网络里使用带 Caddy 的 Compose。它在任何网络上都能提供 HTTPS，不需要域名，也不需要在任何地方开账号。[同一网络，逐步操作](../same-network.md)带着每个界面走完这条路径。把下面的 `vX.Y.Z` 换成你要安装的发布版本，也就是 [Releases 页面](https://github.com/snaraj/obsync/releases/latest)上最新的标签。

**1. 验证镜像。** 然后原样运行验证打印出的摘要：

```sh
cosign verify ghcr.io/snaraj/obsync:vX.Y.Z \
  --certificate-identity https://github.com/snaraj/obsync/.github/workflows/release-publisher.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

**2.** 请将示例值替换为已验证的摘要、主机名、地址和两个存储上限。两个上限之和不能超过磁盘可用空间。 [Docker Compose](../server.md#any-network-no-provider-compose-with-caddy)

```sh
OBSYNC_IMAGE=ghcr.io/snaraj/obsync@sha256:<digest> \
  OBSYNC_HOST=sync.example.org \
  OBSYNC_BIND_ADDRESS=192.168.1.10 \
  OBSYNC_BLOBS_CAPACITY=200GiB \
  OBSYNC_JOURNAL_CAPACITY=4GiB \
  docker compose -f deploy/compose/docker-compose.yml up -d
```

`OBSYNC_HOST` 是你的设备要填写的名称。它只需要在你自己的网络里能解析。`OBSYNC_BIND_ADDRESS` 是发布 80 和 443 端口的地址：绑定地址限制的是目标接口，而不是来源，所以谁能访问它由你的防火墙决定。在你做出选择之前，Compose 会拒绝启动。

**3. 读取设置令牌。** 首次启动时，服务器会生成一个设置令牌，以 0600 权限写入它的 journal 卷，且从不记录到日志里。它只用来创建一次你的账号，之后仍是控制面板的恢复登录方式。请像保管恢复短语一样保管它：

```sh
docker exec obsync-obsync-1 obsyncd setup-token
```

容器已停止时 (POSIX)

```sh
docker cp obsync-obsync-1:/data/journal/v1/setup-token - | tar -xO
```

**4. 设置每台设备。** 信任一次服务器的证书（[方法](../server.md#trust-the-certificate-authority-once-per-device)）。安装插件，然后按[快速开始](../quickstart.md)操作：先设置第一台设备，再配对其他设备。

删除操作也会同步。请在十分钟内配对第二台设备，只有两台设备上的六位数字完全一致时才批准。新建一条测试笔记，在第二台设备上编辑，再回到第一台设备确认修改。

前面已经有来自你信任的代理或隧道的 HTTPS？那就改为运行[裸服务器](../server.md#already-have-a-tls-terminator-docker)。

## 按需查找

每一页也都在[文档站点](https://snaraj.github.io/obsync/)（英文）上。

[选择你的部署方式](../setup.md) · [日常使用](../daily-use.md) · [冲突](../conflicts.md) · [恢复](../recovery.md)

[运行服务器](../server.md) · [Kubernetes](../kubernetes.md) · [控制面板](../dashboard.md)

[威胁模型](../threat-model.md) · [`SECURITY.md`](../../SECURITY.md)

[所有页面](../README.md)

## 这个插件会访问什么

- **只有你自己的服务器，没有别的。** 每个请求都发往你填写的 **Server URL**；没有遥测，没有第三方。
- **那台服务器上的一个账号**，由设置令牌创建；你的 Obsidian 账号在这里不起任何作用。
- **GitHub Releases，经由 Obsidian**，用于安装和更新；发布里多出来的附件 Obsidian 不予理会。
- **你仓库的文件列表**，用来判断同步什么；隐藏文件夹（`.obsidian`、`.git`）和符号链接的文件夹会被跳过。
- **剪贴板，只写入**，只有 **Pair a new device** 里的 **Copy code** 和 **Copy link** 会写，从不读取。
- **你的浏览器，在你要求打开设置指南时。** 项目的指南会在浏览器里打开；插件本身什么也不发送。

[隐私](../privacy.md) · [SECURITY.md](../../SECURITY.md)

## 版本

[GitHub Releases](https://github.com/snaraj/obsync/releases/latest) · [CHANGELOG](../../CHANGELOG.md) · [LATEST / EDGE](../README.md)

## 问题、缺陷与安全

- **有疑问，或者不确定是不是缺陷：** [Discussions](https://github.com/snaraj/obsync/discussions)。
- **缺陷：** 附上[故障排查](../troubleshooting.md#how-to-collect-a-report)里描述的报告，[提交一个 issue](https://github.com/snaraj/obsync/issues/new/choose)。不要写入任何你不愿公开的令牌、短语或地址。
- **疑似漏洞：** 通过 [`SECURITY.md`](../../SECURITY.md) 私下报告，不要提交公开 issue。

## 许可证

MIT。参见 [`LICENSE`](../../LICENSE)。
