> Bản dịch này bám theo [bản gốc tiếng Anh](../../README.md). Văn bản tiếng Anh là bản chuẩn; các lệnh, tùy chọn, URL và chỗ giữ chỗ được giữ nguyên.

# Self Hosted Private Sync

Đồng bộ trực tiếp, tự lưu trữ, mã hóa đầu cuối cho
[Obsidian](https://obsidian.md). Ghi chú của bạn đồng bộ qua một máy chủ do
chính bạn vận hành. Ghi chú, tệp đính kèm và tên tệp được mã hóa trên thiết
bị của bạn, và máy chủ không bao giờ nhận được khóa. Plugin chạy trên mọi nền
tảng mà Obsidian chạy, cả máy tính lẫn điện thoại. Không thuê bao, không tài
khoản ở nơi nào khác.

**Có gì đó không chạy? → [Khắc phục sự cố](https://snaraj.github.io/obsync/troubleshooting/) (bằng tiếng Anh)**

- [Cùng một mạng, từng bước](../same-network.md)
- [Bắt đầu nhanh](../quickstart.md)

## Cài đặt plugin

> - Trước tiên, hãy sao lưu kho ghi chú. Lưu bản sao khôi phục đầy đủ ở nơi khác ngoài thiết bị này, bao gồm dấu định dạng `obsync-recovery-v2` và cả 24 từ.
> - Đừng bao giờ chạy nó bên cạnh một giải pháp đồng bộ khác (Obsidian Sync, một thư mục đám mây, một plugin khác) trên cùng một khối lưu trữ.

Theo mặc định, toàn bộ kho được đồng bộ. Chọn thư mục trước khi thiết lập. Với kho hiện có, hãy xem các cách khôi phục. Dán lại bản sao lưu đã lưu để xác nhận. Đừng gửi mã hay liên kết qua email hoặc tin nhắn. Kiểm tra thiết bị và kho. [Bắt đầu nhanh](../quickstart.md#existing-vaults-and-key-changes)

Cài plugin từ **Cài đặt → Phần mở rộng của bên thứ ba → Duyệt**. Tìm
**Self Hosted Private Sync** (id plugin `obsync-private-sync`). Plugin cần
Obsidian 1.13.0 trở lên. Phần cài đặt của plugin mở ra với hướng dẫn thiết
lập, chỉ cách một lần nhấn.

> - Phần mềm còn non trẻ: hãy đọc mục [`CHANGELOG.md`](../../CHANGELOG.md) dành cho phiên bản của bạn, cập nhật mọi thiết bị, và biết rõ mỗi [đợt kiểm chứng](../validation-runs/) đã bao phủ những gì.

![Phần cài đặt của plugin mở ra với Get started: dòng Setup guide và nút Open the guide của nó, phía trên ô Server URL](../assets/settings-get-started.png)

## Bắt đầu đồng bộ

Con đường ngắn nhất mà vẫn đầy đủ là Compose với Caddy trong mạng của chính
bạn, từ một bản checkout của kho mã này. Nó cho bạn HTTPS trên mọi mạng, không
cần tên miền và không cần tài khoản ở đâu cả.
[Cùng một mạng, từng bước](../same-network.md) đi qua con đường này với từng
màn hình. Thay `vX.Y.Z` bên dưới bằng bản phát hành bạn đang cài, tức là thẻ
mới nhất trên [trang Releases](https://github.com/snaraj/obsync/releases/latest).

**1. Xác minh image.** Sau đó chạy đúng digest mà bước xác minh đã in ra:

```sh
cosign verify ghcr.io/snaraj/obsync:vX.Y.Z \
  --certificate-identity https://github.com/snaraj/obsync/.github/workflows/release-publisher.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

**2.** Thay các giá trị mẫu bằng mã băm đã xác minh, tên máy chủ, địa chỉ và hai mức giới hạn có tổng không vượt quá dung lượng đĩa còn trống. [Docker Compose](../server.md#any-network-no-provider-compose-with-caddy)

```sh
OBSYNC_IMAGE=ghcr.io/snaraj/obsync@sha256:<digest> \
  OBSYNC_HOST=sync.example.org \
  OBSYNC_BIND_ADDRESS=192.168.1.10 \
  OBSYNC_BLOBS_CAPACITY=200GiB \
  OBSYNC_JOURNAL_CAPACITY=4GiB \
  docker compose -f deploy/compose/docker-compose.yml up -d
```

`OBSYNC_HOST` là tên mà các thiết bị của bạn sẽ nhập. Tên này chỉ cần phân
giải được trong mạng của chính bạn. `OBSYNC_BIND_ADDRESS` là địa chỉ mà cổng
80 và 443 được mở trên đó: một địa chỉ bind giới hạn giao diện đích, không
giới hạn nguồn, nên tường lửa của bạn mới là thứ quyết định ai tới được nó.
Compose từ chối khởi động cho tới khi bạn chọn.

**3. Đọc token thiết lập.** Ở lần khởi động đầu tiên, máy chủ tạo một token
thiết lập và ghi nó vào volume journal của mình, với chế độ 0600, không bao
giờ ghi vào log. Token này tạo tài khoản của bạn một lần và vẫn là cách đăng
nhập khôi phục của bảng điều khiển. Hãy giữ nó cẩn thận như cụm từ khôi phục:

```sh
docker exec obsync-obsync-1 obsyncd setup-token
```

Khi vùng chứa đã dừng (POSIX)

```sh
docker cp obsync-obsync-1:/data/journal/v1/setup-token - | tar -xO
```

**4. Thiết lập từng thiết bị.** Tin cậy chứng chỉ của máy chủ một lần
([cách làm](../server.md#trust-the-certificate-authority-once-per-device)).
Cài plugin, rồi làm theo [Bắt đầu nhanh](../quickstart.md): thiết lập thiết bị
đầu tiên, rồi ghép nối các thiết bị còn lại.

Thao tác xóa cũng được đồng bộ. Ghép nối thiết bị thứ hai trong mười phút và chỉ chấp thuận nếu cả sáu chữ số đều khớp. Tạo ghi chú thử, sửa trên thiết bị thứ hai rồi kiểm tra thay đổi trên thiết bị thứ nhất.

Đã có HTTPS phía trước, từ một proxy hoặc tunnel mà bạn tin cậy? Hãy chạy
[máy chủ trần](../server.md#already-have-a-tls-terminator-docker) thay vào đó.

## Tìm thứ bạn cần

Mọi trang cũng có trên [trang tài liệu](https://snaraj.github.io/obsync/) (bằng tiếng Anh).

[Chọn cách thiết lập](../setup.md) · [Sử dụng hằng ngày](../daily-use.md) · [Xung đột](../conflicts.md) · [Khôi phục](../recovery.md)

[Chạy máy chủ](../server.md) · [Kubernetes](../kubernetes.md) · [Bảng điều khiển](../dashboard.md)

[Mô hình mối đe dọa](../threat-model.md) · [`SECURITY.md`](../../SECURITY.md)

[tất cả các trang](../README.md)

## Plugin này truy cập những gì

- **Máy chủ của bạn, không gì khác.** Mọi yêu cầu đều đi tới **Server URL** mà bạn nhập; không đo đạc từ xa, không bên thứ ba.
- **Một tài khoản trên máy chủ đó**, được tạo từ token thiết lập; tài khoản Obsidian của bạn không đóng vai trò gì.
- **GitHub Releases, thông qua Obsidian**, để cài và cập nhật; Obsidian bỏ qua các tệp phát hành phụ thêm.
- **Danh sách tệp trong khối lưu trữ của bạn**, để quyết định đồng bộ những gì; thư mục ẩn (`.obsidian`, `.git`) và thư mục là liên kết tượng trưng được bỏ qua.
- **Clipboard, chỉ được ghi vào** bởi **Copy code** và **Copy link** trong **Pair a new device**, không bao giờ bị đọc.
- **Trình duyệt của bạn, khi bạn mở hướng dẫn thiết lập.** Hướng dẫn của dự án mở ra ở đó; bản thân plugin không gửi gì cả.

[Quyền riêng tư](../privacy.md) · [SECURITY.md](../../SECURITY.md)

## Các phiên bản

[GitHub Releases](https://github.com/snaraj/obsync/releases/latest) · [CHANGELOG](../../CHANGELOG.md) · [LATEST / EDGE](../README.md)

## Câu hỏi, lỗi và bảo mật

- **Một câu hỏi, hoặc chưa chắc đó có phải lỗi không:** [Discussions](https://github.com/snaraj/obsync/discussions).
- **Một lỗi:** [mở một issue](https://github.com/snaraj/obsync/issues/new/choose) kèm báo cáo mà [Khắc phục sự cố](../troubleshooting.md#how-to-collect-a-report) mô tả. Đừng đưa vào token, cụm từ hay địa chỉ nào mà bạn không muốn công khai.
- **Nghi ngờ có lỗ hổng:** báo riêng, qua [`SECURITY.md`](../../SECURITY.md), không bao giờ qua issue công khai.

## Giấy phép

MIT. Xem [`LICENSE`](../../LICENSE).
