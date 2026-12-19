#!/usr/bin/env bash
# =====================================================================
# CHẠY TRÊN MÁY TẢI (vùng Internet): đóng gói toàn bộ phần mềm để chuyển vào mạng nội bộ.
#   scripts/export-bundle.sh ./bundle [chung-thu.crt khoa.key]
#   UBUNTU_CODENAME=noble scripts/export-bundle.sh ./bundle    # kèm bộ cài Docker .deb cho máy chủ Ubuntu 24.04 không Internet
#   TAI_ANH=0 scripts/export-bundle.sh ./bundle                # dùng ảnh mã nguồn mở đã có trên máy, không tải lại
# Kết quả: bundle/images/*.tar (ảnh container), bundle/images.lock (digest), bundle/wheels (gói Python),
#          bundle/source (mã nguồn hệ thống), manifest.yaml, SHA256SUMS, manifest.yaml.p7s (nếu có khóa ký).
# Mô hình được chuẩn bị riêng bằng scripts/download-models.sh.
# =====================================================================
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=$(realpath -m "${1:-./bundle}"); CERT=${2:-}; KEY=${3:-}
mkdir -p "$OUT/images" "$OUT/scan" "$OUT/sbom"
[ -f .env ] || cp .env.example .env
# INSTALL_LIBREOFFICE chỉ lấy từ dòng lệnh (mặc định 1): .env của máy tải (sao từ .env.example, giá trị 0) không được
# ghi đè – trước bản 1.5.0, load_env nạp INSTALL_LIBREOFFICE=0 nên ảnh đóng gói không có LibreOffice, không nạp được .doc
LO_CLI=${INSTALL_LIBREOFFICE:-1}
. scripts/lib-env.sh; load_env .env
# Thẻ ảnh luôn lấy theo .env.example của bản đang đóng gói: .env trên máy tải có thể còn từ lần đóng gói trước
# (thẻ phiên bản cũ) – khi đó ảnh mới bị gắn thẻ cũ, máy chủ sau nâng cấp không tìm thấy ảnh bản mới.
# Biến môi trường của shell được Docker Compose ưu tiên hơn .env.
# Bỏ \r (tệp lưu kiểu Windows CRLF) và ngoặc kép: Docker từ chối thẻ "ai-local/backend:1.7.0\r".
img_tag() { awk -F= -v k="$1" '$1 == k {print $2; exit}' .env.example | tr -d "\r\"'"; }
export IMG_APP=$(img_tag IMG_APP) IMG_PORTAL=$(img_tag IMG_PORTAL)
for t in "$IMG_APP" "$IMG_PORTAL"; do
  [[ $t =~ ^[a-z0-9][a-z0-9._/-]*:[A-Za-z0-9_][A-Za-z0-9_.-]*$ ]] || {
    echo "LỖI: thẻ ảnh không hợp lệ trong .env.example: '$t' (kiểm tra IMG_APP/IMG_PORTAL)" >&2; exit 1; }
done
# Tệp chạy trên máy chủ Linux phải xuống dòng kiểu LF: script .sh có CRLF báo lỗi "$'\r': command not found"
CRLF=$( { git ls-files -co --exclude-standard 2>/dev/null || find . -type f; } \
  | grep -E '(\.sh|\.ya?ml|\.conf|(^|/)Dockerfile|^\.env\.example)$' | grep -Ev '^(bundle[^/]*|documents|node_modules)/' \
  | while IFS= read -r f; do [ -f "$f" ] && ! tr -d '\r' < "$f" | cmp -s - "$f" && echo "$f"; done || true)
if [ -n "$CRLF" ]; then
  echo "LỖI: các tệp sau xuống dòng kiểu Windows (CRLF), cần chuyển sang LF trước khi đóng gói:" >&2
  echo "$CRLF" | sed 's/^/   /' >&2
  echo "Sửa: sed -i 's/\r\$//' <tệp>   (hoặc trong VS Code: góc dưới phải chọn CRLF → LF rồi lưu)" >&2
  exit 1
fi
echo "== Phiên bản đóng gói: ${IMG_APP##*:}"

echo "== Xây dựng ảnh của hệ thống"
# LibreOffice trong ảnh để nạp tệp .doc/.xls cũ (kho văn bản đã ban hành); đặt INSTALL_LIBREOFFICE=0 để bỏ (ảnh nhẹ hơn ~400 MB)
export INSTALL_LIBREOFFICE=$LO_CLI
echo "   LibreOffice trong ảnh backend: $([ "$INSTALL_LIBREOFFICE" = 1 ] && echo có || echo không)"
docker compose build gateway portal
docker image inspect "$IMG_APP" >/dev/null 2>&1 || { echo "LỖI: chưa xây dựng được ảnh $IMG_APP" >&2; exit 1; }
if [ "$INSTALL_LIBREOFFICE" = 1 ] && ! docker run --rm --entrypoint sh "$IMG_APP" -c 'command -v soffice || command -v libreoffice' >/dev/null; then
  echo "LỖI: ảnh $IMG_APP không có LibreOffice (cần để nạp tệp .doc)" >&2; exit 1
fi

echo "== Tải ảnh thành phần mã nguồn mở và ghim digest"
IMAGES="$IMG_POSTGRES $IMG_REDIS $IMG_QDRANT $IMG_KEYCLOAK $IMG_LLAMACPP $IMG_LITELLM $IMG_DOCLING $IMG_NGINX $IMG_GITEA $IMG_PROMETHEUS"
[ "${WITH_GPU:-0}" = "1" ] && IMAGES="$IMAGES $IMG_VLLM ghcr.io/ggml-org/llama.cpp:server-cuda"
: > "$OUT/images.lock"
for img in $IMAGES; do
  # TAI_ANH=0: dùng ảnh đã có trên máy tải, không tải lại (mạng chậm; giữ đúng phiên bản máy chủ đang chạy với
  # các thẻ "latest"); chỉ tải ảnh còn thiếu. Mặc định TAI_ANH=1: luôn tải bản mới nhất của thẻ.
  if [ "${TAI_ANH:-1}" = 0 ] && docker image inspect "$img" >/dev/null 2>&1; then
    echo "   Dùng ảnh có sẵn: $img"
  else
  # mạng chập chờn (đứt giữa chừng: "short read: unexpected EOF") → thử lại tối đa 5 lần, lớp đã tải được giữ lại
  for i in 1 2 3 4 5; do
    docker pull "$img" && break
    [ "$i" = 5 ] && { echo "LỖI: không tải được ảnh $img sau 5 lần thử" >&2; exit 1; }
    echo "   Tải $img lỗi – thử lại lần $((i + 1)) sau 15 giây…"; sleep 15
  done
  fi
  digest=$(docker inspect --format '{{index .RepoDigests 0}}' "$img" 2>/dev/null || echo "$img")
  echo "$img=$digest" >> "$OUT/images.lock"
done
for img in $IMAGES "$IMG_APP" "$IMG_PORTAL"; do
  f="$OUT/images/$(echo "$img" | tr '/:@' '___').tar"
  docker save "$img" -o "$f"
  if command -v trivy >/dev/null; then trivy image --input "$f" --severity HIGH,CRITICAL --format json -o "$OUT/scan/$(basename "$f").json" || true; fi
  if command -v syft >/dev/null; then syft "docker-archive:$f" -o spdx-json > "$OUT/sbom/$(basename "$f").spdx.json" || true; fi
done

echo "== Gói Python (để xây dựng lại ảnh trong mạng nội bộ khi cần)"
# Tải bên trong container dùng đúng ảnh Python của backend/Dockerfile: gói luôn khớp Linux/Python của ảnh,
# dù máy tải chạy WSL, Git Bash hay Linux. (pip download --platform trên Windows vẫn xét điều kiện
# sys_platform == "win32" theo máy tải → đòi pywin32 bản Linux, không tồn tại.) Không gắn thư mục (-v) để
# tránh lỗi đổi đường dẫn của Git Bash: requirements vào qua stdin, gói ra qua luồng tar.
# Mạng chập chờn ("Read timed out" từ files.pythonhosted.org): chờ lâu hơn, pip tự thử lại từng tệp, cả bước thử lại
# tối đa 5 lần; gói đã tải giữ trong volume Docker "ai-local-pipcache" nên lần thử sau chỉ tải phần còn thiếu.
# TAI_GOI_PY=0: bỏ qua bước này (wheels/ chỉ cần khi build lại ảnh trong mạng nội bộ; ảnh đã chứa đủ gói).
PY_IMG=$(awk '/^FROM /{print $2; exit}' backend/Dockerfile | tr -d '\r')
rm -rf "$OUT/wheels"
if [ "${TAI_GOI_PY:-1}" = 0 ]; then
  echo "   Bỏ qua (TAI_GOI_PY=0) – gói chuyển giao không có wheels/"
else
  mkdir -p "$OUT/wheels"
  for i in 1 2 3 4 5; do
    # MSYS_NO_PATHCONV: Git Bash không đổi "ai-local-pipcache:/root/.cache/pip" thành đường dẫn Windows
    if MSYS_NO_PATHCONV=1 docker run --rm -i -e PIP_DISABLE_PIP_VERSION_CHECK=1 -v ai-local-pipcache:/root/.cache/pip \
         --entrypoint sh "$PY_IMG" -c \
         'cat > /tmp/req.txt && pip download -r /tmp/req.txt -d /tmp/wheels --only-binary=:all: --timeout 120 --retries 10 -q >&2 && tar -C /tmp/wheels -cf - .' \
         < backend/requirements.txt > "$OUT/wheels.tar" && tar -xf - -C "$OUT/wheels" < "$OUT/wheels.tar"; then
      rm -f "$OUT/wheels.tar"; break
    fi
    rm -f "$OUT/wheels.tar"
    [ "$i" = 5 ] && { echo "LỖI: không tải được gói Python sau 5 lần thử (mạng?). Chạy lại, hoặc đặt TAI_GOI_PY=0 để bỏ qua" >&2; exit 1; }
    echo "   Tải gói Python lỗi – thử lại lần $((i + 1)) sau 15 giây (giữ các gói đã tải)…"; sleep 15
  done
  [ -n "$(ls -A "$OUT/wheels")" ] || { echo "LỖI: không tải được gói Python" >&2; exit 1; }
  echo "   $(ls "$OUT/wheels" | wc -l) gói (ảnh $PY_IMG)"
fi

if [ -n "${UBUNTU_CODENAME:-}" ]; then
  echo "== Bộ cài Docker Engine cho Ubuntu $UBUNTU_CODENAME (máy chủ không Internet)"
  scripts/download-docker-debs.sh "$UBUNTU_CODENAME" "$OUT/docker-debs"
fi

echo "== Mã nguồn hệ thống (cây thư mục làm việc hiện tại, không phải commit cũ)"
mkdir -p "$OUT/source"
# Đóng gói đúng mã nguồn đang dùng để build ảnh. Không dùng "git archive HEAD": lệnh đó chỉ lấy
# commit cuối, các thay đổi chưa commit (file mới như prepare-host.sh, upgrade.sh...) sẽ bị bỏ sót.
# Danh sách chặn cứng: tài liệu nội bộ, bí mật, khóa, mô hình, bản sao lưu, môi trường ảo.
LIST="$(mktemp)"; trap 'rm -f "$LIST"' EXIT
deny_re='^(documents|bundle[^/]*|models|out-models|llama\.cpp|backups|\.venv[^/]*|\.test-run[^/]*|\.git)(/|$)|(^|/)(node_modules|__pycache__|\.pytest_cache|\.ruff_cache)(/|$)|^config/pki/[^/]*\.(crt|key|csr|srl|cnf|pem|p12|pfx)$|^config/prometheus/llm_key$|^frontend/dist(/|$)|^backend/wheels/[^.]'
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  # File đã theo dõi + file mới chưa bị .gitignore loại; bỏ file đã xóa khỏi đĩa
  git ls-files -z -co --exclude-standard | while IFS= read -r -d '' f; do
    [ -f "$f" ] && printf '%s\0' "$f"
  done > "$LIST.all"
else
  find . -type f -printf '%P\0' > "$LIST.all"
fi
tr '\0' '\n' < "$LIST.all" \
  | grep -Ev "$deny_re" \
  | grep -Ev '(^|/)\.env($|\.)' > "$LIST.txt" || true
grep -qx '.env.example' "$LIST.txt" || echo ".env.example" >> "$LIST.txt"
tr '\n' '\0' < "$LIST.txt" > "$LIST"
rm -f "$LIST.all" "$LIST.txt"
tar --null -T "$LIST" -czf "$OUT/source/ai-local.tar.gz"

# Kiểm tra gói mã nguồn khớp phiên bản ảnh vừa build
SRC_LIST="$(tar tzf "$OUT/source/ai-local.tar.gz")"
for f in scripts/upgrade.sh scripts/prepare-host.sh scripts/lib-env.sh .env.example docker-compose.yml; do
  echo "$SRC_LIST" | grep -qx "$f" || { echo "LỖI: gói mã nguồn thiếu $f" >&2; exit 1; }
done
if echo "$SRC_LIST" | grep -Eq '^(documents/|\.env$|config/pki/.*\.key$)'; then
  echo "LỖI: gói mã nguồn chứa tài liệu nội bộ hoặc khóa bí mật" >&2; exit 1
fi
SRC_IMG="$(tar xzf "$OUT/source/ai-local.tar.gz" -O .env.example | sed -n 's/^IMG_APP=//p' | tr -d '"'"'"'\r')"
[ "$SRC_IMG" = "$IMG_APP" ] || { echo "LỖI: .env.example trong gói ($SRC_IMG) khác ảnh đã build ($IMG_APP)" >&2; exit 1; }
echo "   $(echo "$SRC_LIST" | wc -l) file, $(du -h "$OUT/source/ai-local.tar.gz" | cut -f1), phiên bản $SRC_IMG"

if command -v clamscan >/dev/null; then clamscan -r --infected --log="$OUT/scan/clamav.log" "$OUT/images" "$OUT/wheels" || true; fi

echo "== Manifest, SHA-256, chữ ký"
{
  echo "dot_chuyen_giao: CG-$(date +%Y%m%d-%H%M)"
  echo "ngay_tai: $(date -I)"
  echo "can_bo_tai: ${USER:-}"
  echo "anh_container:"; sed 's/^/  - /' "$OUT/images.lock"
  echo "so_goi_python: $(ls "$OUT/wheels" 2>/dev/null | wc -l)"
} > "$OUT/manifest.yaml"
(cd "$OUT" && find . -type f ! -name SHA256SUMS ! -name '*.p7s' -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
if [ -n "$CERT" ] && [ -n "$KEY" ]; then
  openssl cms -sign -binary -in "$OUT/SHA256SUMS" -signer "$CERT" -inkey "$KEY" -outform DER -out "$OUT/SHA256SUMS.p7s"
  echo "Đã ký SHA256SUMS bằng $CERT"
fi
echo "Hoàn thành: $OUT ($(du -sh "$OUT" | cut -f1))"
