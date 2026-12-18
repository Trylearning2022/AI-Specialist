# Hệ thống AI Local nội bộ

Mã nguồn hoàn chỉnh của hệ thống AI cục bộ theo *Phương án tổng thể xây dựng hệ thống AI Local*: tra cứu tài liệu nội bộ có trích dẫn, tra cứu chính xác văn bản chuẩn (trích nguyên văn), hỗ trợ kỹ thuật, phân tích văn bản mới theo bộ tiêu chí ngành, soạn văn bản tham mưu, tổng hợp báo cáo chung, giám định chất lượng dữ liệu và giám sát hệ thống. Hệ thống chạy hoàn toàn trên mạng nội bộ, trên máy chủ chỉ có CPU, và nâng cấp lên GPU mà không phải sửa mã ứng dụng.

**Đơn vị chỉ cần bổ sung tệp mô hình** (GGUF) vào thư mục `models/` – xem [models/README.md](models/README.md).

---

## 1. Kiến trúc

```
Trình duyệt ──HTTPS──> Nginx (biên, TLS) ──> portal (Vue 3)
                                         ├──> Keycloak (SSO, RBAC, đơn vị, cấp độ mật)
                                         └──> gateway (xác thực JWT, giới hạn tần suất, ký ngữ cảnh người dùng, kiểm toán)
                                                 │
     ┌────────────── orchestrator (HARNESS: định tuyến · Context Builder · Verifier · vòng lặp tác tử · MCP) ─┐
     │                  │                     │                      │                    │                 │
 search-svc        exact-svc            agent-svc + agent-worker      support-svc     ingest-svc + worker   audit-svc
 Luồng A           Luồng B              tác vụ dài từng bước: phân    phiếu yêu cầu   chuyển đổi, làm     nhật ký chuỗi băm;
 vector+BM25,RRF   Markdown nguyên văn  tích, soạn thảo, tổng hợp;    hỗ trợ          sạch, kiểm duyệt   giám sát /monitor
 rerank            Git + PostgreSQL FTS giám định dữ liệu (định kỳ)                   2 cấp cho Luồng B   (telemetry Redis)
                                        summary-svc (API tổng hợp cũ, dùng chung lõi services/summary/core.py)
     │                  │                     │                                         │
  Qdrant           kho Git /kb           PostgreSQL · Redis (hàng đợi Celery)       docling-serve (PDF/OCR)
     │
  embed / rerank (llama.cpp)      LiteLLM ──> llm-main (llama.cpp, CPU) │ vLLM (GPU, giai đoạn 4)
```

| Thành phần | Nguồn | Vai trò |
|---|---|---|
| llama.cpp `llama-server` | Mã nguồn mở (MIT), ảnh chính thức | Suy luận LLM, embedding, rerank trên CPU |
| LiteLLM | Mã nguồn mở (MIT), ảnh chính thức | Cổng mô hình: tên logic `chinh`/`nho`, dự phòng, hạn mức |
| vLLM | Mã nguồn mở (Apache 2.0) | Suy luận GPU (giai đoạn 4) |
| Qdrant | Mã nguồn mở (Apache 2.0) | CSDL vector, tìm kiếm lai, lọc theo quyền |
| docling-serve | Mã nguồn mở (MIT, IBM) | Chuyển PDF/ảnh scan sang Markdown, OCR |
| MarkItDown | Mã nguồn mở (MIT, Microsoft) | Chuyển DOCX/XLSX/PPTX/HTML sang Markdown |
| Keycloak | Mã nguồn mở (Apache 2.0) | SSO, vai trò, nhóm đơn vị, MFA |
| PostgreSQL, Redis, Nginx, Gitea, Prometheus | Mã nguồn mở | Dữ liệu, hàng đợi, biên, kho Git, giám sát |
| `backend/` (Python, FastAPI) | Viết mới | 9 dịch vụ nghiệp vụ, harness, verifier, tác vụ dài (agent), giám định dữ liệu, giám sát |
| `frontend/` (Vue 3) | Viết mới | Cổng nghiệp vụ và quản trị |

### Hai luồng tri thức

| | Luồng A – tra cứu tham khảo | Luồng B – tra cứu chính xác |
|---|---|---|
| Dữ liệu | Tài liệu đã chuẩn hóa Markdown | Kho Markdown chuẩn (Git), mỗi mục có mã định danh `<!-- id: ... -->` |
| Truy xuất | Vector dày + BM25 → RRF → rerank (Qdrant) | Mã định danh, tham chiếu “Điều/Khoản/số hiệu”, tìm kiếm toàn văn PostgreSQL (tsvector/GIN, pg_trgm khi gõ sai), mô hình chọn mục **trong danh sách ứng viên** – **không dùng vector** |
| Vai trò mô hình | Viết câu trả lời có trích dẫn `[n]` | Chỉ viết câu dẫn và diễn giải; **khối nguyên văn do chương trình chèn** từ tệp |
| Verifier | Loại trích dẫn không tồn tại; kiểm tra trích dẫn nguyên văn, số liệu; không có trích dẫn hợp lệ → “Không tìm thấy căn cứ” | Mọi số, trích dẫn trong diễn giải phải có trong nguyên văn, nếu không → loại diễn giải; cảnh báo văn bản hết hiệu lực |
| Cập nhật | Duyệt 1 cấp | Duyệt **2 cấp bởi 2 cán bộ khác nhau**, commit Git có tác giả là người duyệt, sinh `INDEX.md` |

### Context engineering và harness engineering (trong `services/orchestrator`)

- **Context Builder** (`context.py`): chỉ thị phân tầng (chính sách cố định đặt đầu để tận dụng cache tiền tố `--cache-reuse`), vai trò theo phân hệ, kỹ năng Markdown, thuật ngữ đơn vị (chỉ chèn thuật ngữ xuất hiện), tóm tắt hội thoại, nguồn theo ngân sách token.
- **Bộ định tuyến** (`pipelines.py`): quy tắc trước, mô hình nhỏ sau (JSON có schema).
- **Verifier** (`verifier.py`): kiểm tra bằng mã chương trình, không dùng LLM cho kiểm tra cứng.
- **Vòng lặp tác tử có giới hạn** (chế độ “Trợ lý nhiều bước”): tối đa `AGENT_MAX_STEPS` bước, `AGENT_TIMEOUT_S` giây; công cụ theo vai trò, mặc định chỉ đọc; công cụ có ghi bắt buộc xác nhận.
- **Tool Registry** (`tools.py`): cùng một danh mục công bố qua API `/api/chat/tools`, máy chủ **MCP** `/api/chat/mcp/` và định dạng tools của OpenAI.
- **Vòng “bánh cóc”**: phản hồi Đúng/Sai của người dùng → màn hình Quản trị › Phản hồi → sửa ở tầng tương ứng (dữ liệu, kỹ năng, thuật ngữ, ngưỡng) → bổ sung ca kiểm thử.
- **Tùy biến không cần lập trình**: `prompts/*.md` (chỉ thị), `skills/*/SKILL.md` (kỹ năng + mẫu báo cáo), `glossary/thuat-ngu.md`, `support/trees/*.yaml` (cây xử lý sự cố).

---

## 2. Cấu trúc thư mục

```
backend/
  aicommon/            thư viện dùng chung: cấu hình, bảo mật, LLM client, Markdown, văn bản tiếng Việt, CSDL, kiểm toán
  services/
    gateway/           API Gateway (OIDC/JWT, chế độ dev, giới hạn tần suất, proxy SSE)
    orchestrator/      harness: định tuyến, Context Builder, Verifier, luồng xử lý, tác tử, MCP, hội thoại, phản hồi
    search/            Luồng A: lập chỉ mục, tìm kiếm lai, rerank, lọc quyền
    exact/             Luồng B: kho Git văn bản chuẩn, chỉ mục toàn văn PostgreSQL, phân giải tham chiếu, lịch sử, so sánh phiên bản
    ingest/            nạp: nhận dạng định dạng, chuyển đổi, làm sạch (Unicode NFC, TCVN3, đầu/chân trang), metadata,
                       chấm điểm chất lượng, phát hiện trùng lặp (MinHash), kiểm duyệt, sổ đăng ký tài liệu, thu hồi
    summary/           tổng hợp Map → tính bằng mã → Reduce → Verifier → DOCX
    support/           cây xử lý sự cố, phiếu yêu cầu, đề xuất bổ sung tri thức
    audit/             nhật ký kiểm toán chuỗi băm, kiểm tra toàn vẹn
  tools/               seed.py (nạp dữ liệu ban đầu), import_archive.py (nạp kho văn bản đã ban hành), reindex.py (lập chỉ mục lại)
  tests/               kiểm thử đơn vị, tích hợp end-to-end, máy chủ mô hình giả lập
frontend/              Vue 3: Hỏi đáp, Tra cứu chính xác, Tổng hợp, Hỗ trợ kỹ thuật, Danh mục, Nạp dữ liệu, Kiểm duyệt, Quản trị
prompts/ skills/ glossary/ support/   tài nguyên Markdown/YAML tùy biến
docs/                  đánh giá kỹ thuật (docs/danh-gia-fts.md: SQLite FTS5 – PostgreSQL)
kb-seed/               dữ liệu mẫu (van-ban/ → Luồng B, tai-lieu/ → Luồng A)
kb-nganh/              văn bản ngành: Luật Cơ yếu 2011, Luật An ninh mạng 2025 (Luồng B) – nạp: tools.seed ../kb-nganh
config/                nginx, keycloak (realm), litellm, postgres, prometheus, tài khoản thử nghiệm
scripts/               init, gen-certs, download-models, export-bundle, import-bundle, backup, smoke-test,
                       download-docker-debs, install-docker-offline, prepare-host (máy chủ không Internet), upgrade (nâng cấp), lib-env
docker-compose.yml     triển khai Giai đoạn 1 (CPU) · docker-compose.gpu.yml: bổ sung vLLM
```

---

## 3. Triển khai trên mạng nội bộ

> **Máy chủ Ubuntu không kết nối Internet** – tải, đóng gói (laptop Windows + WSL + VS Code), chuyển giao, triển khai lần đầu, **nâng cấp** (`scripts/upgrade.sh`), quay lại bản cũ, khôi phục dữ liệu, ý nghĩa từng script: xem **`docs/trien-khai-ubuntu-offline.md`**.

### 3.1. Yêu cầu

- Máy chủ Linux x86_64, Docker Engine 24+ và Docker Compose v2.
- Cấu hình tham chiếu: Cấp 1 – 16 nhân, RAM 64 GB; Cấp 2 – 64 nhân, RAM 192–256 GB (lắp đủ kênh nhớ). Ảnh docling-serve khoảng 4–5 GB.
- Tên miền nội bộ (ví dụ `ai.noibo.local`) trỏ về máy chủ.

### 3.2. Chuẩn bị tại máy tải (vùng Internet)

```bash
# 1) Mô hình (tự lượng tử hóa từ bản gốc – khuyến nghị; hoặc MODE=gguf để tải GGUF dựng sẵn)
CAP=2 MODE=quantize scripts/download-models.sh ./out-models   # máy chủ CPU 20 nhân: CAP=2 MODE=gguf WITH_SMALL=0 (VS Code: tác vụ T0–T4)
# 2) Ảnh container, gói Python, mã nguồn, bộ cài Docker cho Ubuntu đích (noble/jammy); ký số SHA256SUMS
UBUNTU_CODENAME=noble scripts/export-bundle.sh ./bundle canbo.crt canbo.key
```

Chuyển `bundle/` và `out-models/gguf/` vào mạng nội bộ qua phương tiện được cấp phép theo quy trình chuyển giao.

### 3.3. Tại máy chủ nội bộ

```bash
tar xzf bundle/source/ai-local.tar.gz -C /opt/ai-local && cd /opt/ai-local
scripts/prepare-host.sh                                            # kiểm tra phần cứng, phần mềm
sudo scripts/install-docker-offline.sh /duong-dan/bundle/docker-debs/noble   # nếu máy chủ chưa có Docker
sudo scripts/prepare-host.sh --ap-dung                             # tắt ngủ, cập nhật tự động; tham số nhân hệ điều hành
scripts/import-bundle.sh /duong-dan/bundle ca-noibo.crt /duong-dan/out-models/gguf   # xác thực chữ ký, băm; nạp ảnh; chép mô hình
cp .env.example .env && scripts/prepare-host.sh --env .env && vi .env   # tham số CPU/RAM tự tính; sửa AI_HOST, AI_PUBLIC_URL, SYSTEM_MAX_CLEARANCE
scripts/init.sh                      # sinh khóa bí mật, chứng thư (nếu chưa có), kiểm tra mô hình, khởi động, chờ sẵn sàng
scripts/smoke-test.sh                # kiểm tra mô hình, embedding
docker compose --profile tools run --rm tools   # (tùy chọn) nạp dữ liệu mẫu trong kb-seed/
docker compose --profile tools run --rm tools python -m tools.seed /kb-nganh   # nạp Luật Cơ yếu, Luật An ninh mạng 2025
docker compose --profile tools run --rm -v /du-lieu/van-ban-di:/van-ban-di:ro tools python -m tools.import_archive /van-ban-di   # kho văn bản đã ban hành
```

- Đăng nhập lần đầu: tài khoản `quantri`, mật khẩu tạm `KC_INIT_ADMIN_PASSWORD` trong `.env` (bắt buộc đổi mật khẩu và cài OTP).
- Quản lý người dùng tại `https://<AI_HOST>/auth/admin/` (chỉ mở từ dải mạng quản trị – sửa trong `config/nginx/nginx.conf`):
  - vai trò `user`, `reviewer`, `admin`; cấp độ được xem `cap-do-0..3` (bị giới hạn thêm bởi `SYSTEM_MAX_CLEARANCE`);
  - đơn vị qua nhóm `/don-vi/<ma-don-vi>`; nhóm `/don-vi/tat-ca` được xem tài liệu mọi đơn vị.
- Dùng chứng thư do PKI của đơn vị cấp: đặt `server.crt`, `server.key` (và `ca.crt` nếu bật mTLS) vào `config/pki/`.
- Đăng nhập bằng chứng thư số (USB Token): cấu hình luồng xác thực X.509 trong Keycloak và bật `ssl_verify_client` tại Nginx.

### 3.4. Chế độ cấu hình mô hình

| Tình huống | Thiết lập trong `.env` |
|---|---|
| Chỉ có 01 mô hình | `LLM_SMALL_URL=http://llm-main:8080/v1` (mặc định) |
| Có mô hình nhỏ riêng | `LLM_SMALL_URL=http://llm-small:8080/v1`, `init.sh` tự bật profile `mo-hinh-nho` |
| Không dùng reranker | để trống `RERANK_URL` |
| Bật chế độ suy luận dài (thinking) | bỏ `--reasoning-budget 0` khỏi `LLM_MAIN_EXTRA` (chậm hơn đáng kể trên CPU) |
| Có GPU (Giai đoạn 4) | `LLM_MAIN_URL=http://vllm:8000/v1`, `VLLM_MODEL_DIR=...`, chạy `docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d` |

Đổi mô hình embedding (khác số chiều): xóa collection `tai_lieu` trong Qdrant, sau đó `docker compose --profile tools run --rm tools python -m tools.reindex`.

### 3.5. Vận hành

- `make logs`, `docker compose ps`; giám sát: `docker compose --profile giam-sat up -d` (Prometheus tại `127.0.0.1:9090`, mọi dịch vụ có `/metrics`).
- Sao lưu: `scripts/backup.sh` (PostgreSQL, snapshot Qdrant, bundle Git kho văn bản chuẩn, dữ liệu tài liệu) – đặt lịch cron, mã hóa bản sao lưu theo quy định.
- Kho Git văn bản chuẩn đồng bộ lên Gitea: chạy `--profile gitea`, tạo kho, đặt `KB_GIT_REMOTE`.
- Kiểm tra toàn vẹn nhật ký kiểm toán: Quản trị › Nhật ký kiểm toán › “Kiểm tra toàn vẹn chuỗi băm”.

---

## 4. Chạy thử trên máy phát triển (VS Code, Windows/Linux/macOS)

Không cần mô hình thật: `tests/mock_llm.py` giả lập máy chủ LLM, embedding, reranker. Cần: Python 3.12+, Git, Docker Desktop (chỉ để chạy PostgreSQL và Redis), Node.js 20+ (giao diện); pandoc (tùy chọn, để xuất DOCX).

Trong VS Code: **Terminal › Run Task…** chạy lần lượt:

| Tác vụ | Lệnh tương đương |
|---|---|
| 0. Kiểm tra môi trường | `python backend/tests/check_env.py` |
| 1. Tạo môi trường Python (.venv) | `python -m venv .venv` rồi `pip install -r backend/requirements-dev.txt` |
| 2. Bật PostgreSQL + Redis thử nghiệm (Docker) | `docker compose -f docker-compose.test.yml up -d --wait` |
| 2b. Dừng PostgreSQL + Redis thử nghiệm | `docker compose -f docker-compose.test.yml stop` |
| 3. Chạy hệ thống thử nghiệm (3b: xóa dữ liệu cũ) | `cd backend && python tests/run_stack.py [--reset]` |
| 4. Chạy toàn bộ kiểm thử | `cd backend && python -m pytest` |
| 5. Chạy giao diện (Vite) | `cd frontend && npm install && npm run dev` → http://localhost:5173 |

- Sau bước 1, chọn trình thông dịch `.venv` (Ctrl+Shift+P › *Python: Select Interpreter*); bảng **Testing** của VS Code sẽ liệt kê các bài kiểm thử trong `backend/tests`.
- Đăng nhập giao diện bằng tài khoản thử nghiệm `canbo`, `kiemduyet1`, `kiemduyet2`, `quantri`. Dữ liệu mẫu được nạp tự động khi chạy kiểm thử lần đầu (hoặc `python -m tools.seed ../kb-seed` với biến môi trường như `run_stack.py`).
- Hướng dẫn chi tiết từng bước (cấu hình Docker Desktop, lệnh, kết quả mẫu): `docs/huong-dan-chay-thu.md`.
- Nhật ký từng dịch vụ: thư mục `.test-run/logs`. Gỡ lỗi bằng cấu hình trong `.vscode/launch.json`.
- Trên Linux có sẵn PostgreSQL 16 và Redis có thể dùng `tests/run_stack.sh` thay cho Docker.
- Đo so sánh SQLite FTS5 – PostgreSQL: `cd backend && python tests/bench_fts.py --sections 50000`.

Bộ kiểm thử (87 bài) kiểm tra: xác thực, phân quyền vai trò; tra cứu chính xác bằng tham chiếu trực tiếp và bằng FTS; Verifier loại diễn giải chứa số bịa; Luồng A dạng luồng (SSE) với loại trích dẫn không tồn tại; định tuyến tự động; cây xử lý sự cố → phiếu → đề xuất tri thức; tổng hợp với số liệu do chương trình tính, loại số bịa, xuất DOCX; nạp DOCX, chuyển mã TCVN3, chặn độ mật vượt quyền; lọc theo đơn vị; duyệt 2 cấp bắt buộc khác người; vòng lặp tác tử; máy chủ MCP; phản hồi, hội thoại riêng tư; chuỗi băm kiểm toán.

> Máy chủ mô hình giả lập (`tests/mock_llm.py`) chỉ phục vụ kiểm thử luồng xử lý. Chất lượng câu trả lời thực tế phụ thuộc mô hình, cần đánh giá trên bộ câu hỏi (golden set) của đơn vị theo mục 4.5 của phương án.

---

### 4.1. Chạy với mô hình thật trên máy phát triển (32 GB RAM, CPU)

Cấu hình đề xuất: Qwen3.5-9B Q4_K_M (mô hình chính), bge-m3 Q8_0 (embedding), bge-reranker-v2-m3 Q8_0 (reranker), khoảng 7 GB tệp; phương án nhẹ hơn: Qwen3.5-4B.

| Tác vụ VS Code | Lệnh tương đương (thư mục `backend`) |
|---|---|
| (tải mô hình, máy có Internet) | `pip install huggingface_hub` rồi `python -m tools.download_dev_models [--chat 4b]` |
| 6. Chạy mô hình thật (llama-server) | `python tests/run_models.py --llama-dir C:\llama.cpp [--check] [--no-rerank]` |
| 7. Chạy hệ thống với mô hình thật | `python tests/run_stack.py --real --reset --seed [--no-rerank]` |
| 8. Đánh giá với mô hình thật | `python tests/eval_real.py [--show] [--only B1,A1]` |

- Chế độ `--real` dùng CSDL riêng (`<tên>_that`), Redis số 1, thư mục `.test-run-that`; không lẫn dữ liệu với chế độ mô hình giả lập.
- `run_models.py` đặt `-c` = ngữ cảnh mỗi luồng × số luồng (llama-server chia `-c` cho `--parallel`), tắt chế độ suy luận (`--reasoning off` hoặc `--reasoning-budget 0` tùy bản llama.cpp), chỉ mở cổng trên 127.0.0.1.
- Hướng dẫn chi tiết từng bước: tài liệu "Hướng dẫn chạy AI Local với mô hình thật trên máy 32 GB RAM".

## 5. API chính (qua Gateway, tiền tố `/api`)

| Nhóm | Đường dẫn |
|---|---|
| Hỏi đáp | `POST /chat/chat` (SSE: `start`, `status`, `meta`, `delta`, `step`, `final`), `GET/PATCH/DELETE /chat/conversations[/{id}]`, `POST /chat/messages/{id}/interpret` (diễn giải nguyên văn theo yêu cầu), `POST /chat/feedback`, `GET /chat/tools`, `POST /chat/tools/{ten}`, MCP `POST /chat/mcp/` |
| Luồng A | `POST /search/search`, `POST /search/documents` |
| Luồng B | `GET /exact/catalog`, `GET /exact/docs/{id}`, `GET /exact/sections/{ma_muc}`, `POST /exact/search`, `POST /exact/resolve`, `GET /exact/docs/{id}/versions`, `GET /exact/docs/{id}/diff` |
| Nạp dữ liệu | `POST /ingest/jobs`, `GET /ingest/jobs/{id}`, `PUT /ingest/jobs/{id}`, `POST /ingest/jobs/{id}/approve` (`track` A/B), `/reject`, `/retry`, `GET /ingest/documents`, `DELETE /ingest/documents/{id}` (thu hồi), `GET /ingest/reports/quality` |
| Tổng hợp | `GET /summary/templates`, `POST /summary/jobs`, `GET /summary/jobs/{id}`, `GET /summary/jobs/{id}/docx` |
| Hỗ trợ | `GET /support/trees`, `POST /support/sessions`, `POST /support/sessions/{id}/answer`, `GET/POST/PATCH /support/tickets` |
| Kiểm toán | `GET /audit/logs`, `GET /audit/verify` |

Tài liệu OpenAPI: `https://<AI_HOST>/api/docs` (gateway); mỗi dịch vụ có `/docs` nội bộ.

---

## 6. Điểm khác so với văn bản phương án

| Nội dung phương án | Hiện thực trong mã nguồn | Lý do |
|---|---|---|
| Kho tệp gốc SeaweedFS | Volume `appdata` | Giảm thành phần ở giai đoạn 1; có thể thay bằng lưu trữ S3 nội bộ |
| LangGraph cho vòng lặp tác tử | Vòng lặp tự viết có giới hạn bước, thời gian | Ít phụ thuộc, dễ kiểm soát, đủ cho các luồng hiện tại |
| Langfuse | Nhật ký kiểm toán chuỗi băm + Prometheus + vết hội thoại trong CSDL | Langfuse v3 cần thêm ClickHouse, nặng với hạ tầng CPU; có thể bổ sung sau |
| Harbor, Wazuh, OpenBao | Không nằm trong compose | Là hạ tầng dùng chung vùng quản trị; scripts hỗ trợ đẩy ảnh lên Harbor (`HARBOR=...`) |

## 7. Giới hạn đã biết

- Bản 1.3.1 – sửa lỗi kiểm duyệt tài liệu dài: lập chỉ mục và ghi kho văn bản chuẩn chuyển sang tiến trình nền (trạng thái mới "Đang ghi vào kho", trang kiểm duyệt tự cập nhật, lỗi trả tác vụ về trạng thái chờ duyệt kèm nguyên nhân); thời gian chờ lập chỉ mục 3600 giây; lọc thông báo nhiễu `WinError 10054 … _call_connection_lost` của asyncio trên Windows; `tools.seed` chờ duyệt xong.
- Bản 1.3.2 – **thay thế** toàn bộ nội dung bộ kỹ năng theo Luật Cơ yếu 2011 và Luật An ninh mạng 2025 (`docs/bo-ky-nang-nganh-co-yeu.md`): viết lại 10 kỹ năng cũ (bộ tiêu chí ngành đổi tên `phan-tich-co-yeu`, 20 tiêu chí có căn cứ điều, khoản; bộ tiêu chí rút gọn; 4 mẫu soạn thảo – mẫu báo cáo gộp báo cáo sự cố và tự kiểm tra an ninh mạng, mẫu công văn gộp đề nghị triển khai sản phẩm mật mã; 4 mẫu tổng hợp), không thêm mẫu mới; bối cảnh ngành dùng chung `nganh-co-yeu`; chương trình tự phát hiện căn cứ hết hiệu lực; nhận diện số hiệu luật, loại "Luật", "Pháp lệnh"; tra nguyên văn theo tên luật; hai luật dạng Markdown trong `kb-nganh/`.
- Bản 1.4.0 – (1) **Kho văn bản đã ban hành** (`docs/kho-van-ban-va-tham-gia-y-kien.md`): nhóm tài liệu `van_ban_di`; `tools.import_archive` nạp hàng loạt (kể cả `.doc` cũ qua LibreOffice, `INSTALL_LIBREOFFICE=1`); văn bản đã ban hành làm tiền lệ (cách viết, quan điểm – không phải căn cứ) khi soạn văn bản, tham gia ý kiến; nút "Đưa vào kho văn bản đã ban hành". (2) **Tác vụ tham gia ý kiến dự thảo** (`gop_y`): công văn theo kết cấu Căn cứ → Nội dung tham gia ý kiến → Đề xuất, kiến nghị, kèm phụ lục bảng đề xuất chỉnh sửa; rà soát thuật ngữ (danh mục ngành, đối chiếu định nghĩa với kho văn bản chuẩn), căn cứ pháp lý (hết hiệu lực, thiếu căn cứ bắt buộc) bằng chương trình; nhiệm vụ của ngành, kỹ thuật bảo mật – ký số – xác thực bằng mô hình kèm điều luật tra được; màn hình duyệt từng ý kiến; định tuyến từ trò chuyện khi đính kèm dự thảo.
- Bản 1.4.1 – Tích hợp **tham gia ý kiến dự thảo** vào phân hệ **Soạn văn bản tham mưu**, là hình thức của loại văn bản **Công văn** (hình thức: "Trả lời, đề nghị" / "Tham gia ý kiến dự thảo", khai báo bằng `che_do` trong mẫu); bỏ tiện ích riêng; tự chọn hình thức khi Công văn có tệp đính kèm và chủ đề "tham gia ý kiến"; tiêu đề tác vụ theo tên dự thảo; `kind: "gop_y"` và đường dẫn cũ được chuyển tự động.
- Bản 1.4.2 – Triển khai trên **máy chủ Ubuntu không kết nối Internet** (`docs/trien-khai-ubuntu-offline.md`): `download-docker-debs.sh` / `install-docker-offline.sh` (cài Docker Engine + Compose từ gói .deb, không hạ cấp gói hệ điều hành); `prepare-host.sh` (kiểm tra phần cứng, tinh chỉnh Ubuntu Desktop: tắt ngủ, cập nhật tự động, sysctl, CPU hiệu năng; tính tham số luồng/ngữ cảnh theo số nhân vật lý, RAM, NUMA và ghi vào `.env`); `export-bundle.sh` kèm bộ cài Docker (`UBUNTU_CODENAME`) và LibreOffice mặc định; `smoke-test.sh` đo tốc độ xử lý ngữ cảnh, sinh văn bản. Sửa lỗi: `.env` có giá trị chứa dấu cách (`LLM_MAIN_EXTRA`) làm `init.sh` dừng – các script nạp `.env` theo cú pháp Compose (`scripts/lib-env.sh`), không thực thi tệp.
- Bản 1.4.3 – Tác vụ VS Code T0–T4 (chuẩn bị công cụ, tải mô hình, tải bộ cài Docker, đóng gói, kiểm tra băm; chạy trên Linux hoặc Windows qua WSL); bảng câu lệnh trong `docs/trien-khai-ubuntu-offline.md` mục 1.1. Sửa lỗi: `download-models.sh` chế độ `MODE=gguf` tải embedding bge-m3 gốc với tên tệp không khớp `.env` – nay chuyển đổi Vietnamese_Embedding sang `vietnamese-embedding-f16.gguf`; thêm `WITH_SMALL=0`; gói mã nguồn loại trừ `out-models/`, `llama.cpp/`, `.venv-tai/`.
- Bản 1.4.4 – Tài liệu triển khai viết lại theo 4 giai đoạn (tải – đóng gói – chuyển giao – triển khai), bảng ý nghĩa từng script, quy trình nâng cấp, quay lại bản cũ, khôi phục dữ liệu. `scripts/upgrade.sh`: kiểm tra gói, sao lưu, lưu bản mã nguồn cũ, cập nhật mã nguồn giữ nguyên `.env`/chứng thư/mô hình, bổ sung tham số mới, chuyển thẻ ảnh, khởi động lại, kiểm tra. Sửa lỗi: `export-bundle.sh` gắn thẻ ảnh theo `.env` cũ của máy tải khi đóng gói lần sau (nay lấy theo `.env.example`); gói mã nguồn có thể kèm chứng thư, khóa của máy tải (nay loại trừ). Tác vụ VS Code T0 dùng Python 3.12 (`uv`). Sửa lỗi gói mã nguồn cũ: `export-bundle.sh` trước đây dùng `git archive HEAD` nên chỉ lấy commit cuối, bỏ sót các thay đổi chưa commit; nay đóng gói cây thư mục làm việc, chặn cứng `documents/`, `.env*`, khóa, mô hình và tự kiểm tra gói có `upgrade.sh`, `prepare-host.sh`, đúng phiên bản ảnh. `import-bundle.sh`, `upgrade.sh` dừng khi mã băm không đạt (trước đây vẫn chạy tiếp), tự bỏ qua `docker-debs/` khi không chép. Cổng truy cập đặt được qua `AI_HTTPS_PORT`, `AI_HTTP_PORT`; `prepare-host.sh` tự chuyển sang 8443/8080 khi 80/443 đã bị ứng dụng khác chiếm. Thêm `scripts/set-public-url.sh` đổi địa chỉ truy cập (IP trong LAN, tên miền, cổng): chứng thư nhiều tên/IP, cập nhật Keycloak.
- Bản 1.4.5 – Truy cập qua HTTP bằng IP trong mạng nội bộ cách ly: `AI_HTTP_MODE=serve`, `scripts/set-public-url.sh http://<IP>` (đồng bộ Keycloak: bỏ PKCE, `sslRequired=none`). Cổng thông tin tự tắt PKCE khi không ở ngữ cảnh an toàn; sao chép văn bản có cách dự phòng khi không có `navigator.clipboard`. Cấu hình Nginx tách `config/nginx/ai/` (đường dẫn dùng chung, chế độ HTTP), `X-Forwarded-Proto` theo giao thức thực tế. Sửa lỗi: `backup.sh` không ghi được `appdata.tgz` (uid 10001, `cap_drop: ALL`; nay nén qua stdout); kiểm tra gói bỏ qua thư mục không bắt buộc (`wheels/`, `docker-debs/`, `scan/`) khi không chép; các script vận hành từ chối chạy bằng `sudo`; `up -d --no-build` (máy chủ không build khi thiếu ảnh); `set-public-url.sh` khởi động lại và chờ Keycloak trước khi cập nhật client.
- Bản 1.4.6 – Sửa lỗi truy cập HTTP: keycloak-js cần `crypto.randomUUID` (chỉ có trên HTTPS) – bổ sung bằng `crypto.getRandomValues`. Sửa lỗi Keycloak không khởi động (`invalidPasswordMinSpecialCharsMessage`): mật khẩu ban đầu `KC_INIT_ADMIN_PASSWORD` sinh tự động thiếu ký tự đặc biệt theo chính sách mật khẩu của realm; `init.sh` bổ sung và sửa cả `.env` đã có.
- Bản 1.5.0 – **Khai thác kho văn bản tham mưu của đơn vị và tách chế độ tóm tắt** (`docs/kho-van-ban-va-tham-gia-y-kien.md`, `docs/tac-vu-ai-va-giam-sat.md`). (1) **Tóm tắt văn bản** (tác vụ `tom_tat`, tiện ích *Tóm tắt văn bản*; trong trò chuyện: đính kèm tệp + "tóm tắt…" không kèm phân tích, đánh giá): đọc kỹ từng phần, bố cục theo loại văn bản (`prompts/tom-tat-theo-loai.md`), cuối bản tóm tắt một đoạn ngắn về nội dung liên quan đến ngành; không áp bộ tiêu chí nên nhanh hơn nhiều trên CPU. (2) **Nạp kho văn bản tham mưu** (`tools.import_archive`): thư mục `<cơ quan nhận/gửi>/<chủ đề>` thành thuộc tính tìm kiếm; mặc định chỉ `.docx`, `.doc`; thông tin văn bản trích bằng quy tắc theo thể thức Nghị định 30 (số, ký hiệu, V/v, Kính gửi, Nơi nhận, người ký – `services/ingest/hanh_chinh.py`); **chữ "M" đứng riêng một dòng trong khối Nơi nhận → văn bản Mật** (tự nâng độ mật khi nạp, kiểm tra cả khi tóm tắt, phân tích); trong cùng thư mục, các phiên bản gần trùng → giữ bản chính, còn lại là bản nháp (không làm tiền lệ), tệp dự thảo đứng riêng chưa có số vẫn dùng làm tiền lệ; báo cáo CSV, duyệt cả lô. (3) **Thẻ tri thức** (`agent/cards.py`, chạy nền khi rảnh – `CARD_INTERVAL_MIN`, `CARD_BATCH`): vấn đề, quan điểm, kiến nghị của đơn vị kèm câu trích nguyên văn được chương trình đối chiếu; **bộ văn phong** theo loại văn bản (`agent/van_phong.py`). (4) **Dùng luật và tiền lệ**: phân tích có bước *Nhận định, đề xuất* lập luận theo điều luật [L] và tiền lệ [T] (báo cáo bố cục lại: nhận định chung, vấn đề trọng tâm và đề xuất; bảng tiêu chí chuyển xuống phụ lục); tham gia ý kiến tra tiền lệ theo từng đoạn dự thảo, ý kiến khác quan điểm đã nêu phải ghi lý do và được cảnh báo; soạn thảo dùng tiền lệ và mẫu câu của đơn vị; tiền lệ chưa có số công văn được dẫn theo trích yếu, kèm liên kết mở toàn văn và tên tệp gốc. (5) **Giao diện**: tiện ích *Kho văn bản tham mưu* (thẻ tri thức, sửa thẻ, loại khỏi tiền lệ, bộ văn phong), tiền lệ trên màn hình duyệt ý kiến, thẻ *Tiền lệ của đơn vị* trên kết quả tác vụ. Nâng cấp từ 1.4.x: bảng mới (`agt_card`, `agt_style`) tự tạo khi khởi động; tham số mới được `upgrade.sh` tự bổ sung vào `.env`; không cần lập chỉ mục lại – văn bản `van_ban_di` đã nạp trước 1.5.0 vẫn được trích thẻ, dùng làm tiền lệ nhưng không có thuộc tính cơ quan, chủ đề, tên tệp (công cụ nạp bỏ qua tệp trùng mã băm nên không tự nạp lại); chỉ mục payload mới (`ban_nhap`, `co_quan_lien_quan`, `chu_de`) chỉ tạo khi dựng collection mới – lọc vẫn đúng, không cần lập chỉ mục lại.
- Bản 1.6.0 – Giao diện, chức năng: bỏ câu hỏi gợi ý trong trò chuyện; **phân tích lồng sau tóm tắt** (dùng lại kết quả tóm tắt); **tổng hợp báo cáo theo mẫu người dùng tải lên** (`agent/report_tpl.py`); nút quay lại về `/tien-ich`; tiện ích **Kho dữ liệu** (`/du-lieu`) nạp cả thư mục theo lô (`ingest/batch.py`); bỏ phiếu yêu cầu hỗ trợ, thay bằng chế độ trò chuyện **Hỗ trợ kỹ thuật** có hỏi lại làm rõ.
- Bản 1.7.0 – (1) **Tham gia ý kiến dạng đề nghị sửa trực tiếp**: Dự thảo → Đề nghị sửa thành → Lý do, theo thứ tự điều, khoản; một hoặc nhiều dự thảo; tài liệu tham khảo bổ sung; bỏ phụ lục bảng tổng hợp. (2) **Xử lý công văn** (phân hệ soạn văn bản tham mưu chỉ giữ chức năng này): công văn gửi đi theo chủ đề tự xác định từ văn bản đến (`che_do=tra_loi`), tham gia ý kiến dự thảo (`che_do=gop_y`); biểu mẫu tối giản. (3) **Tóm tắt, so sánh nhiều văn bản** (`tom_tat_nhieu`, `agent/compare.py`). (4) Bỏ dịch vụ `support`, `summary` (gộp vào hỏi đáp và `agent`; `init.sh` dùng `--remove-orphans`). (5) **Phân quyền**: phòng ban, vai trò, tài khoản quản lý trên cổng (`aicommon/authz.py`, `gateway/accounts.py`, gọi Keycloak Admin API); quyền chức năng, danh mục dữ liệu, phạm vi phòng ban; **kho Mật** tách riêng (collection `<tên>_mat`, cần `SYSTEM_MAX_CLEARANCE ≥ 1`). (6) Tăng tốc: tác vụ gọi mô hình song song (`ctx.llm_map`, `AGENT_LLM_CONCURRENCY`, tự giới hạn ≤ `LLM_MAIN_PARALLEL − 1`); trình hướng dẫn nạp tài liệu 4 bước. (7) Đóng gói: `export-bundle.sh` tải gói Python trong container Python 3.12 (không dùng `pip` của máy tải – tránh lỗi `pywin32` trên Windows), tự dừng khi tệp chạy trên Linux có xuống dòng CRLF, loại các thư mục `bundle*`; `.gitattributes` ép LF; `upgrade.sh` bỏ `\r` khi đọc phiên bản.
- Bản 1.7.1 – **Quy trình duyệt**: quản trị hệ thống (quyền `quan_tri`) được duyệt tài liệu ở mọi bước (duyệt cấp 2 sau khi tự duyệt cấp 1, chuyển hồ sơ đang chờ cấp 2 sang Luồng A, nút *Duyệt hoàn tất* gộp hai cấp), mọi lượt duyệt vượt quy trình ghi kiểm toán; **công tắc BẬT/TẮT duyệt văn bản chuẩn hai bước** tại Quản trị › Cấu hình hệ thống (`aicommon/sysconf.py`, bảng `sys_cai_dat`, hiệu lực sau tối đa 5 giây, mặc định bật). **Giao diện tài khoản, phân quyền** thiết kế lại: thống kê nhanh, tìm kiếm, lọc, ngăn trượt tạo/sửa có xem trước quyền hiệu lực, quyền vai trò chia nhóm có công tắc, cây phòng ban. Nâng cấp từ 1.7.0: bảng cấu hình tự tạo khi khởi động, không cần sửa `.env`.
- Bản 1.3.0 – tác vụ AI, hỏi lại, bảo vệ ATTT, giám định dữ liệu, giám sát (`docs/tac-vu-ai-va-giam-sat.md`): dịch vụ mới **agent-svc** + **agent-worker** chạy tác vụ dài theo kế hoạch từng bước, có tiến trình trực quan, hủy/chạy lại, nhường máy chủ mô hình cho hỏi đáp trực tiếp: **phân tích văn bản mới** (tóm tắt; trích thời hạn, nhiệm vụ, văn bản viện dẫn bằng chương trình; đối chiếu cơ sở tri thức; áp **bộ tiêu chí ngành bảo mật thông tin, cơ yếu, chứng thực số**; báo cáo có trích dẫn đã kiểm chứng), **soạn văn bản tham mưu** (tờ trình, báo cáo đề xuất, kế hoạch, công văn góp ý; duyệt dàn ý trước khi viết; bản sạch và bản kèm căn cứ; DOCX), **tổng hợp báo cáo chung** từ báo cáo trong kho và tệp tải lên; đính kèm tệp ngay trong trò chuyện. Mọi câu trả lời hiển thị **kế hoạch các bước** trực tiếp. **Hỗ trợ kỹ thuật gộp vào hỏi đáp chung**: bỏ cây xử lý soạn tay, các bước xử lý trích tự động từ tài liệu kỹ thuật, tạo phiếu ngay từ câu trả lời. **Hỏi lại làm rõ** khi câu hỏi chưa rõ thiết bị, triệu chứng hoặc kết quả tìm kiếm phân tán. **Bảo vệ ATTT**: chặn và không lưu mã PIN, mật khẩu, khóa bí mật; chặn yêu cầu vượt bảo mật, nội dung mang dấu độ mật vượt cấp; chỉ thị nghiệp vụ ngành. **Tác tử giám định dữ liệu** chạy định kỳ khi hệ thống rảnh (gần trùng, mâu thuẫn số liệu, hiệu lực, viện dẫn thiếu, lỗ hổng tri thức…; tầng kiểm tra chéo bằng mô hình bật khi tài nguyên cho phép). **Giám sát hệ thống**: chỉ số, biểu đồ, người dùng, hiệu năng mô hình, tài nguyên, nhật ký hệ thống tập trung xem trực tiếp, kiểm toán. `tools.seed` chỉ nạp tài liệu mẫu còn thiếu (chạy lại `--seed` để có tài liệu hướng dẫn kỹ thuật mẫu mới).
- Bản 1.2.0 – truy xuất, chất lượng câu trả lời (Luồng A): tìm kiếm khớp cả khi gõ không dấu, mở rộng chữ viết tắt theo từ điển thuật ngữ; gộp đoạn cùng mục và đưa nguyên mục (hoặc đoạn lân cận) cho mô hình; bảng dài giữ dòng tiêu đề ở mọi đoạn; giới hạn số mục mỗi tài liệu; ngưỡng reranker tương đối; câu hỏi nhắc lại sau nguồn; phát hiện câu trả lời bị cắt do hết token; Verifier kiểm tra bám nguồn từng câu (tự sửa trích dẫn lệch, bổ sung trích dẫn thiếu, đánh dấu câu không có trong nguồn). Tham số và cách tinh chỉnh: `docs/tinh-chinh-truy-xuat.md`; chẩn đoán: `python -m tools.search_debug "<câu hỏi>"`. Dữ liệu đã nạp trước 1.2.0 cần lập chỉ mục lại (`run_stack.py --real --reindex` hoặc `tools.reindex`).

- Bản 1.1.6 – giao diện: trò chuyện là màn hình chính; các phân hệ là tiện ích mở rộng (trang `/tien-ich`, người dùng tự ghim lên thanh bên; lệnh nhanh `/` trong ô nhập); cây xử lý sự cố chạy ngay trong trò chuyện; nguồn và toàn văn mở ở ngăn bên phải; chế độ sáng/tối; logo đơn vị tại `frontend/public/logo.png` (thay tệp để đổi logo). Danh mục tiện ích, chế độ trả lời và câu hỏi gợi ý khai báo tại `frontend/src/extensions.js`.
- Bản 1.1.6 – Luồng B: câu dẫn và vị trí trích dẫn (“Khoản 2 Điều 5 Quyết định số …”) do chương trình tạo từ cấu trúc văn bản, không gọi mô hình; phần diễn giải chỉ sinh khi người dùng bấm “Giải thích ngắn gọn” (đặt `EXACT_LLM_INTERPRET=true` để sinh ngay như trước). Luồng A giới hạn độ dài câu trả lời bằng `ANSWER_MAX_TOKENS` (chế độ `--real`: 450).

- Bản 1.1.4: các điểm cuối nội bộ (`exact/kb/*`, `search/index`, `search/docs/*`) chỉ nhận lời gọi có danh tính dịch vụ ký HMAC (`x-service`) và không được gateway chuyển tiếp; gateway từ chối khởi động với `AUTH_MODE=dev` nếu thiếu `DEV_AUTH_ALLOWED=true`. Khóa HMAC vẫn dùng chung cho mọi dịch vụ (đề xuất AT1 trong báo cáo rà soát).

- Văn bản bảng mã **VNI** được phát hiện và cảnh báo, chưa tự chuyển đổi; **TCVN3** được tự chuyển (chữ hoa có dấu dùng font `.VnTimeH` cần kiểm tra lại khi duyệt).
- Mã định danh mục tự sinh (với tiêu đề chưa gắn `<!-- id -->`) có thể thay đổi khi sửa văn bản – nên dùng “Xem trước mã định danh” khi duyệt Luồng B để chèn mã tường minh.
- Số người dùng đồng thời phụ thuộc phần cứng; cần đo tại Mốc 1 (`LLM_MAIN_PARALLEL`, `LLM_MAIN_CTX`, `LLM_MAIN_THREADS`).
- Các tên/phiên bản ảnh container trong `.env.example` cần được kiểm tra và ghim digest tại thời điểm đóng gói (`bundle/images.lock`).
- Ảnh docling-serve CPU đóng gói sẵn trọng số; cần xác nhận mô hình OCR tiếng Việt (EasyOCR `vi`) có sẵn trong ảnh, nếu không chuyển `DOCLING_OCR_ENGINE=tesseract` với gói `vie`.
