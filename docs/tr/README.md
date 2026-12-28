> Bu çeviri [İngilizce aslını](../../README.md) izler. Esas olan İngilizce metindir; komutlar, seçenekler, URL'ler ve yer tutucular olduğu gibi kalır.

# Self Hosted Private Sync

[Obsidian](https://obsidian.md) için kendi sunucunuzda barındırılan, uçtan uca
şifreli canlı eşitleme. Notlarınız kendi çalıştırdığınız bir sunucu üzerinden
eşitlenir. Notlar, ekler ve dosya adları cihazınızda şifrelenir ve sunucu
anahtarı hiçbir zaman almaz. Eklenti, Obsidian'ın çalıştığı her platformda,
masaüstünde ve mobilde çalışır. Abonelik yok, başka hiçbir yerde hesap yok.

**Bir şey çalışmıyor mu? → [Sorun giderme](https://snaraj.github.io/obsync/troubleshooting/) (İngilizce)**

- [Aynı ağ, adım adım](../same-network.md)
- [Hızlı başlangıç](../quickstart.md)

## Kurulum

> - Önce kasanızı yedekleyin. Biçim işareti `obsync-recovery-v2` ve 24 kelimenin tamamı dahil olmak üzere kurtarma yedeğinin tümünü bu cihazın dışında saklayın.
> - Onu tek bir kasa üzerinde başka bir eşitlemenin (Obsidian Sync, bir bulut klasörü, başka bir eklenti) yanında asla çalıştırmayın.

Varsayılan olarak tüm kasa eşitlenir. Önce klasörleri seçin. Mevcut bir kasa için kurtarma seçeneklerini inceleyin. Kaydettiğiniz yedeği tekrar yapıştırarak doğrulayın. Kodu veya bağlantıyı e-posta ya da sohbetle paylaşmayın. Cihazı ve kasayı kontrol edin. [Hızlı başlangıç](../quickstart.md#existing-vaults-and-key-changes)

Eklentiyi **Ayarlar → Topluluk Eklentileri → Göz at** yolundan kurun.
**Self Hosted Private Sync** adını arayın (eklenti kimliği
`obsync-private-sync`). Obsidian 1.13.0 veya daha yenisi gerekir. Ayarları
kurulum kılavuzuyla başlar; kılavuzu tek bir düğmeyle açarsınız.

> - Genç yazılım: sürümünüzün [`CHANGELOG.md`](../../CHANGELOG.md) girdisini okuyun, her cihazı güncelleyin ve her [doğrulama çalıştırmasının](../validation-runs/) neyi kapsadığını bilin.

![Eklentinin ayarları Get started ile açılıyor: Setup guide satırı ve Open the guide düğmesi, Server URL alanının üstünde](../assets/settings-get-started.png)

## Eşitlemeye başlayın

En kısa eksiksiz yol, bu deponun bir kopyasından, kendi ağınızda Caddy ile
Compose'dur. Size her ağda HTTPS verir; alan adı da, herhangi bir yerde hesap
da gerekmez. [Aynı ağ, adım adım](../same-network.md) bu yolu her ekranıyla
anlatır. Aşağıdaki `vX.Y.Z` değerini kurduğunuz sürümle değiştirin: bu,
[Releases sayfasındaki](https://github.com/snaraj/obsync/releases/latest) en
yeni etikettir.

**1. İmajı doğrulayın.** Sonra tam olarak doğrulamanın yazdırdığı özeti
(digest) çalıştırın:

```sh
cosign verify ghcr.io/snaraj/obsync:vX.Y.Z \
  --certificate-identity https://github.com/snaraj/obsync/.github/workflows/release-publisher.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

**2.** Örnekleri doğrulanmış özet, sunucu adı, adres ve toplamı diske sığan iki depolama sınırıyla değiştirin. [Docker Compose](../server.md#any-network-no-provider-compose-with-caddy)

```sh
OBSYNC_IMAGE=ghcr.io/snaraj/obsync@sha256:<digest> \
  OBSYNC_HOST=sync.example.org \
  OBSYNC_BIND_ADDRESS=192.168.1.10 \
  OBSYNC_BLOBS_CAPACITY=200GiB \
  OBSYNC_JOURNAL_CAPACITY=4GiB \
  docker compose -f deploy/compose/docker-compose.yml up -d
```

`OBSYNC_HOST`, cihazlarınızın yazacağı addır. Yalnızca kendi ağınızda
çözümlenmesi yeterlidir. `OBSYNC_BIND_ADDRESS`, 80 ve 443 portlarının
yayımlandığı adrestir: bir bağlama adresi kaynağı değil hedef arayüzü
sınırlar, bu yüzden ona kimin ulaşacağına güvenlik duvarınız karar verir.
Siz seçim yapana kadar Compose başlamayı reddeder.

**3. Kurulum belirtecini okuyun.** Sunucu ilk açılışta bir kurulum belirteci
üretir ve onu journal birimine 0600 kipiyle yazar; belirteç hiçbir günlüğe
geçmez. Hesabınızı bir kez oluşturur ve panonun kurtarma amaçlı oturum açma
yolu olarak kalır. Onu kurtarma ifadesi kadar özenle koruyun:

```sh
docker exec obsync-obsync-1 obsyncd setup-token
```

Kapsayıcı durduysa (POSIX)

```sh
docker cp obsync-obsync-1:/data/journal/v1/setup-token - | tar -xO
```

**4. Her cihazı kurun.** Sunucunun sertifikasına bir kez güvenin
([nasıl](../server.md#trust-the-certificate-authority-once-per-device)).
Eklentiyi kurun, ardından [Hızlı başlangıç](../quickstart.md) sayfasını
izleyin: ilk cihazı kurun, sonra diğerlerini eşleyin.

Silme işlemleri de eşitlenir. İkinci cihazı on dakika içinde eşleyin ve yalnızca altı rakam da aynıysa onaylayın. Bir deneme notu oluşturun, ikinci cihazda düzenleyin ve ilk cihazda değişikliği kontrol edin.

Önünde zaten güvendiğiniz bir vekil sunucudan ya da tünelden gelen HTTPS mi
var? Bunun yerine
[yalın sunucuyu](../server.md#already-have-a-tls-terminator-docker)
çalıştırın.

## Aradığınızı bulun

Her sayfa [belge sitesinde](https://snaraj.github.io/obsync/) de var (İngilizce).

[Kurulumunuzu seçin](../setup.md) · [Günlük kullanım](../daily-use.md) · [Çakışmalar](../conflicts.md) · [Kurtarma](../recovery.md)

[Sunucuyu çalıştırma](../server.md) · [Kubernetes](../kubernetes.md) · [Pano](../dashboard.md)

[Tehdit modeli](../threat-model.md) · [`SECURITY.md`](../../SECURITY.md)

[tüm sayfalar](../README.md)

## Bu eklenti neye erişir

- **Kendi sunucunuz, başka hiçbir yer.** Her istek, yazdığınız **Server URL** adresine gider; telemetri yok, üçüncü taraf yok.
- **O sunucudaki bir hesap**, kurulum belirtecinden oluşturulur; Obsidian hesabınızın bunda hiçbir rolü yoktur.
- **Kurulum ve güncelleme için, Obsidian üzerinden GitHub Releases**; Obsidian sürümdeki fazladan dosyaları yok sayar.
- **Kasanızın dosya listesi**, neyin eşitleneceğine karar vermek için; gizli (`.obsidian`, `.git`) ve sembolik bağlantılı klasörler atlanır.
- **Kopyalama panosu, yalnızca yazılır**: ona yalnızca **Pair a new device** içindeki **Copy code** ve **Copy link** yazar, asla okunmaz.
- **Kurulum kılavuzunu istediğinizde tarayıcınız.** Projenin kılavuzu orada açılır; eklentinin kendisi hiçbir şey göndermez.

[Gizlilik](../privacy.md) · [SECURITY.md](../../SECURITY.md)

## Sürümler

[GitHub Releases](https://github.com/snaraj/obsync/releases/latest) · [CHANGELOG](../../CHANGELOG.md) · [LATEST / EDGE](../README.md)

## Sorular, hatalar ve güvenlik

- **Bir soru ya da hata olup olmadığından emin değilseniz:** [Discussions](https://github.com/snaraj/obsync/discussions).
- **Bir hata:** [Sorun giderme](../troubleshooting.md#how-to-collect-a-report) sayfasının anlattığı raporla [bir issue açın](https://github.com/snaraj/obsync/issues/new/choose). Yayımlamayacağınız hiçbir belirteci, ifadeyi ya da adresi eklemeyin.
- **Şüphelenilen bir güvenlik açığı:** gizlice, [`SECURITY.md`](../../SECURITY.md) üzerinden; asla herkese açık bir issue ile değil.

## Lisans

MIT. Bkz. [`LICENSE`](../../LICENSE).
