#!/usr/bin/env bash
# =====================================================================
# CHẠY TẠI TRẠM KIỂM TRA / MÁY CHỦ NỘI BỘ: xác thực chữ ký, đối chiếu băm, nạp ảnh container.
#   scripts/import-bundle.sh /mnt/chuyen-giao/bundle [ca-noibo.crt] [thu-muc-mo-hinh]
#   scripts/import-bundle.sh ~/chuyen-giao/bundle ~/chuyen-giao/gguf     # gói không ký: tham số 2 là thư mục mô hình
# =====================================================================
set -euo pipefail
B=$(realpath "$1"); CA=${2:-}; MODELS=${3:-}
# Gói không ký số, tham số 2 là thư mục → hiểu là thư mục mô hình
if [ -n "$CA" ] && [ -d "$CA" ] && [ -z "$MODELS" ]; then MODELS=$CA; CA=""; fi
cd "$(dirname "$0")/.."
. scripts/lib-env.sh; no_root
if [ -f "$B/SHA256SUMS.p7s" ]; then
  [ -n "$CA" ] || { echo "Gói có chữ ký: cần chứng thư CA để xác thực"; exit 1; }
  openssl cms -verify -binary -inform DER -in "$B/SHA256SUMS.p7s" -content "$B/SHA256SUMS" -CAfile "$CA" -out /dev/null
  echo "Chữ ký hợp lệ."
else
  echo "CẢNH BÁO: gói không có chữ ký số."
fi
verify_sums "$B" || { echo "Toàn vẹn tệp: KHÔNG ĐẠT – dừng. Chép lại các tệp báo lỗi ở trên."; exit 1; }
echo "Toàn vẹn tệp: đạt."
if command -v clamscan >/dev/null; then clamscan -r --infected "$B" || { echo "Phát hiện mã độc – dừng."; exit 1; }; fi
for f in "$B"/images/*.tar; do docker load -i "$f"; done
# Trường hợp có Harbor: gắn thẻ và đẩy lên kho ảnh nội bộ
if [ -n "${HARBOR:-}" ]; then
  while IFS='=' read -r img _; do
    docker tag "$img" "$HARBOR/$img" && docker push "$HARBOR/$img"
  done < "$B/images.lock"
fi
if [ -n "$MODELS" ]; then
  verify_sums "$MODELS" || { echo "Mô hình: mã băm KHÔNG ĐẠT – dừng."; exit 1; }
  mkdir -p models && cp -n "$MODELS"/*.gguf models/ && echo "Đã sao chép mô hình vào models/:" && ls -lh models/*.gguf
fi
echo "Hoàn thành. Tiếp theo: scripts/init.sh"
