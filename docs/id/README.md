> Terjemahan ini mengikuti [teks asli berbahasa Inggris](../../README.md). Teks bahasa Inggris adalah acuan resminya; perintah, opsi, URL, dan placeholder tidak diubah.

# Self Hosted Private Sync

Sinkronisasi langsung yang Anda hosting sendiri dan terenkripsi ujung ke
ujung untuk [Obsidian](https://obsidian.md). Catatan Anda disinkronkan lewat
server yang Anda jalankan sendiri. Catatan, lampiran, dan nama berkas
dienkripsi di perangkat Anda, dan server tidak pernah menerima kuncinya.
Plugin ini berjalan di setiap platform tempat Obsidian berjalan, desktop
maupun seluler. Tanpa langganan dan tanpa akun di tempat lain.

**Ada yang tidak berfungsi? → [Pemecahan masalah](https://snaraj.github.io/obsync/troubleshooting/)**

- [Jaringan yang sama, langkah demi langkah](../same-network.md)
- [Panduan cepat](../quickstart.md)

## Pasang

> - Cadangkan vault Anda terlebih dahulu. Simpan seluruh cadangan pemulihan di luar perangkat ini, termasuk penanda format `obsync-recovery-v2` dan semua 24 kata.
> - Jangan pernah menjalankannya berdampingan dengan sinkronisasi lain (Obsidian Sync, folder cloud, plugin lain) pada satu vault.

Secara bawaan seluruh brankas disinkronkan. Pilih folder sebelum menyiapkan perangkat. Untuk brankas yang sudah ada, periksa opsi pemulihan. Tempel kembali cadangan tersimpan untuk konfirmasi. Jangan kirim kode atau tautan lewat surel atau obrolan. Periksa perangkat dan brankas. [Panduan cepat](../quickstart.md#existing-vaults-and-key-changes)

Pasang plugin lewat **Pengaturan → Plugin komunitas → Telusuri**. Cari
**Self Hosted Private Sync** (id plugin `obsync-private-sync`). Plugin ini
memerlukan Obsidian 1.13.0 atau yang lebih baru. Pengaturannya terbuka dengan
panduan penyiapan, cukup sekali ketuk.

> - Perangkat lunak yang masih muda: baca entri [`CHANGELOG.md`](../../CHANGELOG.md) untuk versi Anda, perbarui setiap perangkat, dan ketahui apa yang dicakup setiap [sesi validasi](../validation-runs/).

![Pengaturan plugin terbuka dengan Get started: baris Setup guide dan tombol Open the guide miliknya, di atas kolom Server URL](../assets/settings-get-started.png)

## Mulai menyinkronkan

Jalur lengkap yang paling singkat adalah Compose dengan Caddy di jaringan Anda
sendiri, dari hasil checkout repositori ini. Jalur ini memberi Anda HTTPS di
jaringan mana pun, tanpa domain dan tanpa akun di mana pun.
[Jaringan yang sama, langkah demi langkah](../same-network.md) memandu Anda
melewatinya dengan setiap layar. Ganti `vX.Y.Z` di bawah dengan rilis yang
sedang Anda pasang, yaitu tag terbaru di
[halaman Releases](https://github.com/snaraj/obsync/releases/latest).

**1. Verifikasi image-nya.** Lalu jalankan persis digest yang dicetaknya:

```sh
cosign verify ghcr.io/snaraj/obsync:vX.Y.Z \
  --certificate-identity https://github.com/snaraj/obsync/.github/workflows/release-publisher.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

**2.** Ganti contoh dengan digest terverifikasi, nama server, alamat, dan dua batas penyimpanan yang jika dijumlahkan tidak melebihi ruang kosong. [Docker Compose](../server.md#any-network-no-provider-compose-with-caddy)

```sh
OBSYNC_IMAGE=ghcr.io/snaraj/obsync@sha256:<digest> \
  OBSYNC_HOST=sync.example.org \
  OBSYNC_BIND_ADDRESS=192.168.1.10 \
  OBSYNC_BLOBS_CAPACITY=200GiB \
  OBSYNC_JOURNAL_CAPACITY=4GiB \
  docker compose -f deploy/compose/docker-compose.yml up -d
```

`OBSYNC_HOST` adalah nama yang akan diketik perangkat Anda. Nama itu cukup
bisa diselesaikan di jaringan Anda sendiri. `OBSYNC_BIND_ADDRESS` adalah
alamat tempat port 80 dan 443 dipublikasikan: alamat bind membatasi antarmuka
tujuan, bukan sumbernya, jadi firewall Andalah yang menentukan siapa yang bisa
menjangkaunya. Compose menolak berjalan sebelum Anda memilih.

**3. Baca token penyiapan.** Saat pertama kali dijalankan, server membuat
token penyiapan dan menuliskannya ke volume jurnalnya, mode 0600, tidak
pernah masuk log. Token itu membuat akun Anda satu kali dan tetap menjadi
cara masuk pemulihan bagi dasbor. Jagalah seperti frasa pemulihan:

```sh
docker exec obsync-obsync-1 obsyncd setup-token
```

Jika kontainer berhenti (POSIX)

```sh
docker cp obsync-obsync-1:/data/journal/v1/setup-token - | tar -xO
```

**4. Siapkan setiap perangkat.** Percayai sertifikat server satu kali
([caranya](../server.md#trust-the-certificate-authority-once-per-device)).
Pasang plugin, lalu ikuti [Panduan cepat](../quickstart.md): siapkan
perangkat pertama, lalu sandingkan perangkat lainnya.

Penghapusan juga disinkronkan. Pasangkan perangkat kedua dalam sepuluh menit dan setujui hanya jika keenam angka cocok. Buat catatan uji, sunting di perangkat kedua, lalu periksa perubahan di perangkat pertama.

Sudah punya HTTPS di depan, dari proksi atau tunnel yang Anda percayai?
Jalankan [server polos](../server.md#already-have-a-tls-terminator-docker)
sebagai gantinya.

## Temukan yang Anda perlukan

Setiap halaman juga ada di [situs dokumentasi](https://snaraj.github.io/obsync/).
Halaman yang ditautkan berbahasa Inggris.

[Pilih penyiapan Anda](../setup.md) · [Penggunaan sehari-hari](../daily-use.md) · [Konflik](../conflicts.md) · [Pemulihan](../recovery.md)

[Menjalankan server](../server.md) · [Kubernetes](../kubernetes.md) · [Dasbor](../dashboard.md)

[Model ancaman](../threat-model.md) · [`SECURITY.md`](../../SECURITY.md)

[semua halaman](../README.md)

## Apa yang diakses plugin ini

- **Server Anda sendiri, tidak ada yang lain.** Setiap permintaan menuju **Server URL** yang Anda ketik; tanpa telemetri, tanpa pihak ketiga.
- **Sebuah akun di server itu**, dibuat dari token penyiapan; akun Obsidian Anda tidak berperan sama sekali.
- **GitHub Releases, lewat Obsidian**, untuk pemasangan dan pembaruan; Obsidian mengabaikan aset rilis tambahannya.
- **Daftar berkas vault Anda**, untuk memutuskan apa yang disinkronkan; folder tersembunyi (`.obsidian`, `.git`) dan folder tautan simbolik dilewati.
- **Papan klip, hanya untuk ditulisi**, oleh **Copy code** dan **Copy link** di **Pair a new device**; tidak pernah dibaca.
- **Peramban Anda, saat Anda meminta panduan penyiapan.** Panduan proyek dibuka di sana; plugin itu sendiri tidak mengirim apa pun.

[Privasi](../privacy.md) · [SECURITY.md](../../SECURITY.md)

## Versi

[GitHub Releases](https://github.com/snaraj/obsync/releases/latest) · [CHANGELOG](../../CHANGELOG.md) · [LATEST / EDGE](../README.md)

## Pertanyaan, bug, dan keamanan

- **Sebuah pertanyaan, atau Anda tidak yakin apakah itu bug:** [Discussions](https://github.com/snaraj/obsync/discussions).
- **Sebuah bug:** [buka issue](https://github.com/snaraj/obsync/issues/new/choose) dengan laporan seperti yang dijelaskan [Pemecahan masalah](../troubleshooting.md#how-to-collect-a-report). Jangan sertakan token, frasa, atau alamat apa pun yang tidak ingin Anda publikasikan.
- **Dugaan kerentanan:** secara privat, lewat [`SECURITY.md`](../../SECURITY.md), jangan pernah sebagai issue publik.

## Lisensi

MIT. Lihat [`LICENSE`](../../LICENSE).
