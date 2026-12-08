# KHAI THÁC KHO VĂN BẢN ĐÃ BAN HÀNH VÀ THAM GIA Ý KIẾN DỰ THẢO (phiên bản 1.5.0)

## Danh mục chữ viết tắt

| Viết tắt | Nội dung |
|---|---|
| BMNN | Bí mật nhà nước |
| CPU | Bộ xử lý trung tâm |
| LANM | Luật An ninh mạng số 116/2025/QH15 |
| LCY | Luật Cơ yếu số 05/2011/QH13 |
| VBD | Văn bản đơn vị đã ban hành (nhóm `van_ban_di`) |

## Danh mục hình

- Hình 1. Vòng khai thác kho văn bản đã ban hành
- Hình 2. Quy trình tác vụ tham gia ý kiến dự thảo

## Danh mục bảng

- Bảng 1. Cách AI Local sử dụng văn bản đã ban hành
- Bảng 2. Khía cạnh rà soát và phần việc của chương trình, mô hình
- Bảng 3. Tham số, tệp điều chỉnh

---

## 1. Kho văn bản đã ban hành

### 1.1. Nạp kho văn bản cũ (bản 1.5.0)

Văn bản đơn vị đã ký ban hành (tờ trình, công văn tham gia ý kiến, công văn đề nghị, báo cáo…) được nạp vào Luồng A
với nhóm `van_ban_di`. Kho được tổ chức theo thư mục:

```
<thư mục gốc>/<cơ quan nhận/gửi>/<chủ đề>/…/<tệp .docx, .doc>
```

Thư mục cấp 1 được ghi thành `co_quan_lien_quan`, cấp 2 trở xuống thành `chu_de`: AI Local lọc được "đơn vị đã gửi gì
cho cơ quan X về chủ đề Y".

```bash
# Kiểm tra danh sách tệp sẽ nạp (đánh dấu tệp có tên kiểu bản nháp)
docker compose --profile tools run --rm -v /du-lieu/kho-van-ban:/kho:ro tools python -m tools.import_archive /kho --thu
# Nạp cả kho, đánh dấu bản nháp, duyệt cả lô; báo cáo CSV ghi vào volume dữ liệu (/data/bao-cao-nap-kho/)
docker compose --profile tools run --rm -v /du-lieu/kho-van-ban:/kho:ro tools \
    python -m tools.import_archive /kho --duyet
# Lấy báo cáo ra máy chủ (tên tệp in ở cuối lần chạy trên)
docker compose --profile tools run --rm tools cat /data/bao-cao-nap-kho/<thời-điểm>.csv > bao-cao-nap-kho.csv
```

Container `tools` chạy hệ tệp chỉ đọc, người dùng không đặc quyền nên không ghi trực tiếp ra thư mục máy chủ; thư mục kho
chỉ cần quyền đọc cho mọi người dùng (`chmod -R a+rX /du-lieu/kho-van-ban`).

| Nội dung | Cách xử lý |
|---|---|
| Định dạng | Mặc định chỉ `.docx`, `.doc` (`.doc` chuyển bằng LibreOffice cục bộ – ảnh cần `INSTALL_LIBREOFFICE=1`); `--tat-ca` thêm `.pdf .odt .rtf .md .txt`. Bỏ qua tệp tạm `~$…`, tệp ẩn, tệp rỗng |
| Trùng lặp | Tệp trùng mã băm (kể cả cùng một tệp chép ở hai thư mục) bỏ qua; chạy lại nhiều lần an toàn |
| Thông tin văn bản | Trích bằng **quy tắc**, không gọi mô hình (nhanh trên CPU): số, ký hiệu, ngày, loại (theo dòng tên loại, ký hiệu `/TTr-`, `/BC-`…, hoặc trích yếu `V/v`), trích yếu, Kính gửi, Nơi nhận, dòng Lưu, chức vụ và họ tên người ký (`services/ingest/hanh_chinh.py`) |
| **Độ mật – ký hiệu "M"** | Chữ **M đứng riêng một dòng trong khối Nơi nhận** (góc dưới bên trái) → văn bản **Mật**: độ mật được tự nâng (ghi cảnh báo), chỉ người có cấp độ Mật trở lên tìm thấy. Dòng M ở chỗ khác hoặc chữ M trong dòng "Lưu: …" không tính. Văn bản vượt `SYSTEM_MAX_CLEARANCE` bị từ chối, ghi trong báo cáo |
| **Bản nháp** | Trong cùng một thư mục, các tệp nội dung gần trùng (MinHash ≥ `--nguong-nhap`, mặc định 0,8) là các phiên bản của một văn bản → giữ **bản chính** (có số hiệu → sửa sau cùng → tên tệp không kiểu "nháp, v2, (1)…" → dài hơn); các bản còn lại vẫn nạp nhưng gắn `ban_nhap` và **không dùng làm tiền lệ**. Tệp **đứng riêng** luôn dùng làm tiền lệ, kể cả tệp dự thảo chưa có số công văn – kho của đơn vị thường chỉ lưu bản dự thảo của văn bản đã gửi |
| Dẫn tiền lệ | Có số hiệu: "Công văn số … ngày … gửi …"; **chưa có số** (tệp dự thảo): "Công văn V/v <trích yếu> gửi <Kính gửi hoặc thư mục cơ quan>". Báo cáo, bản kèm nguồn ghi kèm **liên kết mở toàn văn** (`/tai-lieu?xem=<mã tài liệu>`, trang Danh mục tài liệu) và **tên tệp gốc, thư mục** trong kho; nội dung tiền lệ dẫn bằng câu trích nguyên văn |
| Duyệt | `--duyet`: duyệt Luồng A cả lô bằng tài khoản hệ thống (ghi vết kiểm toán); không có `--duyet`: vào hàng chờ kiểm duyệt |
| Báo cáo | CSV mở bằng Excel: từng tệp – trạng thái, cơ quan, chủ đề, loại, số hiệu, ngày, trích yếu, Kính gửi, người ký, độ mật, bản nháp (bản chính tương ứng), lý do, cảnh báo |

- Kết quả trích thông tin, độ mật, bản nháp cần được cán bộ rà trên báo cáo CSV trước khi dùng rộng rãi; sửa từng văn bản tại **Danh mục tài liệu** hoặc nạp lại.
- Ký hiệu "M" được nhận cả khi tải tệp lên trong trò chuyện, tóm tắt, phân tích: văn bản Mật vượt quyền người dùng bị từ chối xử lý.
- Trên giao diện **Nạp dữ liệu**: chọn **Nhóm = Văn bản đơn vị đã ban hành**.
- Văn bản có độ mật vượt cấp độ hệ thống được phép xử lý bị phân hệ nạp từ chối; `--do-mat` phải khai đúng.

### 1.2. Cách sử dụng

**Bảng 1. Cách AI Local sử dụng văn bản đã ban hành**

| Mục đích | Cách làm | Giới hạn |
|---|---|---|
| Giữ nhất quán quan điểm (1.5.0) | **Tham gia ý kiến:** mỗi đoạn dự thảo được tra tiền lệ riêng – thẻ tri thức của văn bản đơn vị đã ban hành gần nhất (quan điểm, kiến nghị kèm câu trích nguyên văn). Mô hình ưu tiên ý kiến nhất quán; ý kiến **khác quan điểm đã nêu** phải ghi lý do (`lech_tien_le`) → cảnh báo cho cán bộ, bản kèm nguồn liệt kê "nhất quán / khác quan điểm" từng ý | Chỉ tham khảo, không thay căn cứ pháp lý |
| Đánh giá văn bản mới (1.5.0) | **Phân tích văn bản:** bước *Nhận định, đề xuất* – chương trình tra điều, khoản [L] trong kho văn bản chuẩn và tiền lệ [T] (thẻ tri thức), mô hình lập luận một lượt: văn bản yêu cầu gì → luật quy định gì → đơn vị đã xử lý thế nào → nhận định, đề xuất. Nhãn [L], [T] không có thật bị loại; nguyên văn điều luật, tiền lệ ở Phụ lục B của báo cáo | Thẻ tri thức chưa trích → dùng đoạn văn gần nhất |
| Học cách viết của đơn vị | **Soạn thảo:** tiền lệ (thẻ tri thức) cùng chủ đề đưa vào nguồn; mẫu câu đơn vị hay dùng cho loại văn bản (bộ văn phong) đưa vào chỉ thị viết từng phần; kiến nghị của công văn tham gia ý kiến cũng dùng bộ văn phong công văn | Không chép số liệu, thời hạn, tên người của văn bản cũ |
| Hiển thị cho cán bộ | Màn hình duyệt ý kiến có mục "Ý kiến đơn vị đã tham gia trước đây"; phụ lục làm việc liệt kê tiền lệ | — |
| Bổ sung kho liên tục | Nút **Đưa vào kho văn bản đã ban hành** trên tác vụ đã hoàn thành (sau khi ký) | Qua hàng chờ kiểm duyệt như mọi tài liệu |

Hỏi đáp và thu thập căn cứ thông thường **loại trừ** nhóm `van_ban_di` (bộ lọc `bo_nhom`), để văn bản cũ không bị dùng làm căn cứ pháp lý.

```mermaid
flowchart LR
    A[Kho văn bản cũ<br/>.doc .docx .pdf] -->|tools.import_archive| B[Nạp, làm sạch,<br/>kiểm duyệt]
    B --> C[(Luồng A<br/>nhom = van_ban_di)]
    C -->|tiền lệ| D[Soạn văn bản /<br/>Tham gia ý kiến]
    D --> E[Cán bộ sửa, ký ban hành]
    E -->|Đưa vào kho| B
```

*Hình 1. Vòng khai thác kho văn bản đã ban hành*

### 1.3. Thẻ tri thức và bộ văn phong (bản 1.5.0)

Sau khi nạp, mỗi văn bản trong kho (trừ bản nháp) được đọc để lập một **thẻ tri thức** – đơn vị đã xử lý vấn đề gì,
nêu quan điểm gì, kiến nghị gì – thay vì chỉ là các đoạn văn để tìm kiếm (`services/agent/cards.py`).

| Thành phần thẻ | Cách lấy |
|---|---|
| Cơ quan nhận/gửi, chủ đề, số hiệu, ngày, loại, Kính gửi, người ký, độ mật | Chương trình (khi nạp) |
| Tóm tắt 1–2 câu; vấn đề được xử lý (≤ 5) | Mô hình (`prompts/the-tri-thuc.md`) |
| Quan điểm, ý kiến (≤ 8); đề xuất, kiến nghị (≤ 6) – mỗi ý kèm **câu trích nguyên văn** | Mô hình đề xuất; **chương trình kiểm chứng**: câu trích không có nguyên văn trong văn bản → bỏ câu trích, ý gắn "chưa kiểm chứng"; ý có số liệu không có trong văn bản → loại |
| Căn cứ đã viện dẫn | Chương trình (biểu thức số hiệu) |

**Chạy nền khi rảnh:** mỗi `CARD_INTERVAL_MIN` phút (mặc định 10), nếu không ai đang hỏi đáp, không có tác vụ dài
đang chạy hoặc chờ, không có lượt giám định → một lượt tối đa `CARD_BATCH` văn bản (mặc định 10), văn bản mới ban hành
trước; trước mỗi lượt gọi mô hình vẫn nhường hỏi đáp trực tiếp; có tác vụ của người dùng thì dừng sớm. Trên CPU khoảng
30–60 giây/văn bản: 1.000 văn bản ≈ 10–17 giờ chạy rải rác. Văn bản dài hơn `CARD_MAX_TOKENS` (6.000) chỉ đọc phần đầu.
Văn bản có phiên bản mới → thẻ tự trích lại (trừ thẻ cán bộ đã sửa); văn bản bị thu hồi → thẻ bị xóa.

**Màn hình Kho văn bản tham mưu** (tiện ích *Kho văn bản tham mưu*, `/kho-van-ban`): mọi người dùng xem thẻ trong phạm vi
quyền (lọc theo cơ quan, chủ đề, loại, trạng thái, từ khóa; mở toàn văn, xem tệp gốc); cán bộ kiểm duyệt, quản trị thấy
tiến độ trích thẻ, bấm **Trích thẻ ngay**, **Sửa thẻ** (câu trích được đối chiếu nguyên văn khi lưu), **Không dùng làm
tiền lệ**, **Trích lại**; thẻ **Bộ văn phong**: xem mẫu câu theo loại văn bản, bỏ chọn để ẩn mẫu không phù hợp, ghi chú,
thống kê lại. Màn hình **duyệt ý kiến** tham gia dự thảo hiển thị tiền lệ của từng ý (liên kết mở toàn văn, quan điểm,
kiến nghị kèm nguyên văn), đánh dấu **Nhất quán / Khác quan điểm đã nêu** kèm lý do; kết quả phân tích, tham gia ý kiến
có thẻ **Tiền lệ của đơn vị**.

API tương ứng (`/api/agent/…`):

| Thao tác | API |
|---|---|
| Danh sách, lọc theo cơ quan, chủ đề, loại, trạng thái, từ khóa | `GET /cards?co_quan=&chu_de=&loai=&status=&q=` |
| Tiến độ theo trạng thái, theo cơ quan | `GET /cards/stats` |
| Xem; sửa tóm tắt, vấn đề, quan điểm, kiến nghị; **loại khỏi tiền lệ** (`khong_dung`) | `GET`, `PUT /cards/{doc_id}` |
| Trích lại; chạy ngay một lượt | `POST /cards/{doc_id}/redo`, `POST /cards/run` |

Thẻ theo độ mật, đơn vị của văn bản: người không đủ cấp độ không thấy thẻ văn bản Mật.

**Bộ văn phong** (`services/agent/van_phong.py`, chương trình, không gọi mô hình): từ phần thân các văn bản đã có thẻ,
thống kê theo loại văn bản các mẫu câu đơn vị hay dùng – **câu mở đầu**, **câu dẫn ý kiến** ("… có ý kiến như sau:"),
**câu đề nghị, kiến nghị**, **câu kết** – khái quát số hiệu, ngày, con số, tên trong ngoặc kép thành "…", gộp mẫu
giống nhau và đếm số lần. Cập nhật sau mỗi lượt trích thẻ; xem `GET /style`, ẩn mẫu không phù hợp, ghi chú
`PUT /style/{loai}`, thống kê lại `POST /style/rebuild`. Giai đoạn 3 đưa vài mẫu phổ biến vào chỉ thị soạn thảo,
tham gia ý kiến.

## 2. Tham gia ý kiến dự thảo

### 2.1. Kết cấu công văn

1. **Căn cứ** – văn bản đề nghị tham gia ý kiến (cơ quan, số hiệu, ngày) và tên dự thảo; câu dẫn do chương trình ghép.
2. **Nội dung tham gia ý kiến** – 2.1. Ý kiến chung; 2.2–2.5. Ý kiến cụ thể theo khía cạnh. Mỗi ý gồm: vị trí (điều, khoản) → nhận xét → đề nghị sửa thành → căn cứ.
3. **Đề xuất, kiến nghị** – chỉ có khi cần; không có thì bỏ hẳn mục này.

Kèm theo là **Phụ lục: Bảng tổng hợp đề xuất chỉnh sửa** (vị trí | nội dung dự thảo | đề nghị chỉnh sửa | lý do, căn cứ). Ngoài bản sạch, hệ thống tạo **bản kèm nguồn tra cứu** để cán bộ rà soát.

### 2.2. Khía cạnh rà soát

**Bảng 2. Khía cạnh rà soát và phần việc của chương trình, mô hình**

| Khía cạnh | Đảm nhiệm | Nội dung |
|---|---|---|
| Thuật ngữ chuyên môn | Chương trình | (1) Danh mục "dùng đúng ↔ cần tránh" trong kỹ năng (mật mã dân sự, sản phẩm mật mã, mạng liên lạc cơ yếu, Ban Cơ yếu Chính phủ…); bỏ qua tên luật được viện dẫn. (2) Định nghĩa trong điều "Giải thích từ ngữ" của dự thảo được so với định nghĩa trong kho văn bản chuẩn; khác nhiều thì đề nghị thống nhất, kèm **nguyên văn** định nghĩa của luật |
| Căn cứ pháp lý | Chương trình | Căn cứ hết hiệu lực (danh mục trong `nganh-co-yeu`); trạng thái trong kho; thiếu căn cứ bắt buộc theo nội dung (mật mã → Luật Cơ yếu; an ninh mạng → LANM; chữ ký số → Luật Giao dịch điện tử) |
| Nhiệm vụ của ngành | Mô hình | Đoạn có chủ thể ngành (Ban Cơ yếu Chính phủ, tổ chức cơ yếu, Bộ Quốc phòng, Bộ Công an…) + điều luật tra từ kho → đúng chủ thể, đúng thẩm quyền chưa |
| Kỹ thuật (bảo mật, ký số, xác thực) | Mô hình | Đoạn về mã hóa, khóa, chữ ký số, chứng thư số, xác thực… + quy định, tài liệu kỹ thuật nội bộ |

Kiểm soát kết quả của mô hình:
- Vị trí (điều, khoản, điểm) do chương trình xác định từ cấu trúc dự thảo, không do mô hình viết.
- Căn cứ mô hình nêu phải có trong quy định đã tra được; nếu không, chương trình gắn "(cần đối chiếu)".
- Đề nghị sửa có số liệu không có trong dự thảo hoặc quy định được đánh dấu "(số liệu cần đối chiếu)".
- Ý kiến trùng giữa các khía cạnh (cùng vị trí, nội dung gần giống) được gộp.

```mermaid
flowchart TB
    A[Dự thảo + công văn đề nghị] --> B[Tiếp nhận: chuẩn hóa Điều/Khoản,<br/>số hiệu, ngày, cơ quan]
    B --> C[Thuật ngữ<br/>chương trình]
    B --> D[Căn cứ pháp lý<br/>chương trình]
    B --> E[Nhiệm vụ của ngành<br/>mô hình + điều luật tra được]
    B --> F[Kỹ thuật<br/>mô hình + quy định, tài liệu]
    C & D & E & F --> G[Ý kiến chung, kiến nghị<br/>+ tiền lệ của đơn vị]
    G --> H{Cán bộ duyệt:<br/>chọn, sửa từng ý}
    H --> I[Công văn: Căn cứ → Nội dung → Kiến nghị<br/>+ Phụ lục bảng đề xuất chỉnh sửa]
```

*Hình 2. Quy trình tác vụ tham gia ý kiến dự thảo*

### 2.3. Sử dụng

Từ bản 1.4.1, tham gia ý kiến dự thảo là một **hình thức của loại văn bản Công văn** trong phân hệ **Soạn văn bản tham mưu** (không còn tiện ích riêng):

| Bước | Thao tác |
|---|---|
| 1 | Soạn văn bản tham mưu → Loại văn bản: **Công văn** |
| 2 | Hình thức công văn: **Trả lời, đề nghị** (soạn theo chủ đề, duyệt dàn ý) hoặc **Tham gia ý kiến dự thảo** |
| 3 | Với hình thức tham gia ý kiến: tải dự thảo (bắt buộc), công văn đề nghị (tùy chọn – hệ thống tự lấy số hiệu, ngày, cơ quan; có thể nhập tay); điền thể thức |
| 4 | Duyệt danh sách ý kiến → công văn hoàn chỉnh, xuất DOCX, đưa vào kho văn bản đã ban hành sau khi ký |

- Hình thức được khai báo trong mẫu (`che_do` của `skills/soan-cong-van-gop-y`); chỉ mẫu có cấu hình `gop_y` mới hiện lựa chọn Tham gia ý kiến.
- Nếu chọn Công văn, đính kèm tệp và chủ đề có cụm "tham gia ý kiến/góp ý", hệ thống tự chuyển sang hình thức Tham gia ý kiến; biểu mẫu cũng gợi ý chuyển khi chủ đề có các cụm này.
- Tác vụ thuộc loại **Soạn văn bản tham mưu**; tiêu đề cập nhật theo tên dự thảo sau bước tiếp nhận. Liên kết, API cũ (`/tac-vu/moi/gop_y`, `kind: "gop_y"`) được chuyển tự động.
- Hoặc trong trò chuyện: đính kèm dự thảo (và công văn đề nghị), gửi "tham gia ý kiến dự thảo này". Khi có hai tệp, tệp có chữ "dự thảo" ở tên hoặc đầu văn bản (hoặc dài hơn) được nhận là dự thảo.
- Màn hình duyệt: chọn/bỏ từng ý kiến, sửa nhận xét, đề nghị sửa, căn cứ; thêm ý kiến; sửa ý kiến chung, kiến nghị.

## 3. Điều chỉnh

**Bảng 3. Tham số, tệp điều chỉnh**

| Nội dung | Vị trí |
|---|---|
| Kết cấu, câu dẫn, ý kiến chung mẫu, thứ tự và bật/tắt khía cạnh | `skills/soan-cong-van-gop-y/SKILL.md` → `gop_y` |
| Danh mục thuật ngữ dùng đúng ↔ cần tránh | `gop_y.thuat_ngu` (`tranh` hoặc `tranh_regex`, `can_cu`, `ghi_chu`) |
| Căn cứ bắt buộc theo nội dung | `gop_y.can_cu_bat_buoc` |
| Từ khóa chọn đoạn cho khía cạnh nhiệm vụ, kỹ thuật | `gop_y.khia_canh[].tu_khoa` |
| Chỉ thị nhận xét từng đoạn | `prompts/gop-y-khia-canh.md` |
| Số đoạn tối đa mỗi khía cạnh gửi mô hình (CPU) | `AGENT_GOPY_MAX_PASSAGES` (mặc định 8) |
| Ngưỡng khác biệt định nghĩa | `AGENT_GOPY_DEF_SIMILARITY` (mặc định 0,5) |
| Số văn bản đã ban hành đưa vào khi soạn, góp ý | `AGENT_PRECEDENTS` (mặc định 2) |
| Chuyển đổi `.doc` cũ | `INSTALL_LIBREOFFICE=1` khi xây dựng ảnh; `OFFICE_CONVERT_TIMEOUT` |

## 4. Giới hạn

1. Đối chiếu định nghĩa và tra điều luật chỉ có tác dụng với văn bản đã nạp vào kho văn bản chuẩn. Cần nạp Luật Giao dịch điện tử, các nghị định, thông tư hướng dẫn và quy định về chữ ký số chuyên dùng để khía cạnh kỹ thuật có căn cứ đầy đủ.
2. Trên CPU, mỗi đoạn được mô hình nhận xét mất khoảng 20–60 giây. Với 8 đoạn cho mỗi khía cạnh mô hình, một dự thảo mất khoảng 5–15 phút.
3. Dự thảo dạng ảnh quét đi qua nhận dạng ký tự; vị trí điều, khoản phụ thuộc chất lượng nhận dạng.
