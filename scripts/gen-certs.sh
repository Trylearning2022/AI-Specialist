#!/usr/bin/env bash
# Sinh CA nội bộ và chứng thư máy chủ cho Nginx (dùng khi chưa có chứng thư do CA của đơn vị cấp).
# Khuyến nghị vận hành: thay bằng chứng thư do hạ tầng PKI của đơn vị cấp (đặt server.crt, server.key, ca.crt vào config/pki).
set -euo pipefail
cd "$(dirname "$0")/.."
# Dùng: gen-certs.sh [tên-chính] [tên-hoặc-IP-bổ-sung ...]   – ví dụ: gen-certs.sh ai.noibo.local 192.168.1.50
# Giữ nguyên CA nội bộ đã có (máy trạm không phải cài lại ca.crt), chỉ cấp lại chứng thư máy chủ.
HOST=${1:-$(grep -E '^AI_HOST=' .env 2>/dev/null | cut -d= -f2 || echo ai.noibo.local)}
shift || true
D=config/pki
mkdir -p "$D"
if [ ! -f "$D/ca.key" ]; then
  openssl req -x509 -newkey rsa:4096 -sha256 -days 3650 -nodes -keyout "$D/ca.key" -out "$D/ca.crt" \
    -subj "/C=VN/O=Don vi/CN=AI Local Internal CA"
fi
openssl req -newkey rsa:3072 -sha256 -nodes -keyout "$D/server.key" -out "$D/server.csr" -subj "/C=VN/O=Don vi/CN=$HOST"
SAN=""
for n in "$HOST" "$@"; do
  [ -n "$n" ] || continue
  if [[ $n =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then e="IP:$n"; else e="DNS:$n"; fi
  case ",$SAN," in *",$e,"*) ;; *) SAN="${SAN:+$SAN,}$e" ;; esac
done
printf "subjectAltName=%s\nextendedKeyUsage=serverAuth\nkeyUsage=digitalSignature,keyEncipherment\n" "$SAN" > "$D/ext.cnf"
openssl x509 -req -in "$D/server.csr" -CA "$D/ca.crt" -CAkey "$D/ca.key" -CAcreateserial -days 825 -sha256 \
  -extfile "$D/ext.cnf" -out "$D/server.crt"
rm -f "$D/server.csr" "$D/ext.cnf"
chmod 600 "$D"/*.key
echo "Đã sinh chứng thư cho $SAN. Cài $D/ca.crt vào kho tin cậy của máy trạm."
