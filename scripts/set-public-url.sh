#!/usr/bin/env bash
# =====================================================================
# Đổi địa chỉ truy cập hệ thống (tên miền hoặc địa chỉ IP trong mạng LAN).
#   bash scripts/set-public-url.sh https://192.168.1.50                    # truy cập bằng IP
#   bash scripts/set-public-url.sh https://192.168.1.50 ai.noibo.local     # IP là địa chỉ chính, cho phép thêm tên miền
#   bash scripts/set-public-url.sh https://192.168.1.50:8443               # khi dùng cổng 8443
#   bash scripts/set-public-url.sh http://192.168.1.50                     # HTTP không mã hóa (chỉ mạng cách ly)
# Thực hiện: (1) ghi AI_PUBLIC_URL vào .env; (2) cấp lại chứng thư máy chủ có đủ tên/IP, GIỮ NGUYÊN CA nội bộ;
# (3) khởi động lại các dịch vụ theo địa chỉ mới (chỉ dùng ảnh đã nạp, không build); (4) cập nhật client "portal" trong Keycloak.
# =====================================================================
set -euo pipefail
cd "$(dirname "$0")/.."
URL=${1:?Thiếu địa chỉ, ví dụ: https://192.168.1.50}; shift || true
URL=${URL%/}
[[ $URL =~ ^(https?)://([^/:]+)(:([0-9]+))?$ ]] || { echo "Địa chỉ phải có dạng http(s)://<tên-hoặc-IP>[:cổng]"; exit 1; }
SCHEME=${BASH_REMATCH[1]}; HOST=${BASH_REMATCH[2]}; PORT=${BASH_REMATCH[4]:-}
[ -f .env ] || { echo "Không thấy .env – chạy init.sh trước"; exit 1; }
. scripts/lib-env.sh; load_env .env
EXTRA=("$@")

set_kv() { if grep -q "^$1=" .env; then sed -i "s#^$1=.*#$1=$2#" .env; else echo "$1=$2" >> .env; fi; }
echo "== 1. Ghi AI_PUBLIC_URL=$URL vào .env (bản cũ: .env.truoc-doi-dia-chi)"
cp .env .env.truoc-doi-dia-chi
set_kv AI_PUBLIC_URL "$URL"
if [ "$SCHEME" = http ]; then
  set_kv AI_HTTP_MODE serve; set_kv AI_HTTP_PORT "${PORT:-80}"
  PKCE=""; SSLREQ=none
  echo "  [CẢNH BÁO] HTTP không mã hóa: mật khẩu, token, nội dung văn bản truyền dạng rõ trên mạng LAN."
else
  set_kv AI_HTTP_MODE redirect; [ -n "$PORT" ] && set_kv AI_HTTPS_PORT "$PORT"
  PKCE=S256; SSLREQ=external
fi

echo "== 2. Chứng thư máy chủ (giữ CA nội bộ)"
if [ "$SCHEME" = https ]; then
  bash scripts/gen-certs.sh "$HOST" "${AI_HOST:-}" "${EXTRA[@]}"
else
  echo "  Truy cập HTTP: giữ nguyên chứng thư hiện có (cổng HTTPS vẫn hoạt động song song)."
fi

echo "== 3. Khởi động lại theo địa chỉ mới"
missing=$(docker compose config --images 2>/dev/null | while read -r img; do docker image inspect "$img" >/dev/null 2>&1 || echo "$img"; done)
if [ -n "$missing" ]; then
  echo "  Thiếu ảnh container trên máy chủ (chưa nạp gói):"; echo "$missing" | sed 's/^/    /'
  echo "  Nạp ảnh trước: bash scripts/import-bundle.sh <thư mục bundle>; sau đó chạy lại script này."
  exit 1
fi
docker compose up -d --no-build
docker compose restart nginx >/dev/null
echo "  Chờ Keycloak sẵn sàng..."
for i in $(seq 1 60); do
  docker compose exec -T keycloak bash -c 'exec 3<>/dev/tcp/localhost/8080' 2>/dev/null && break
  sleep 5
done

echo "== 4. Cập nhật client 'portal' trong Keycloak"
ORIGINS=("$URL")
for n in "${AI_HOST:-}" "${EXTRA[@]}"; do
  [ -n "$n" ] && [ "$n" != "$HOST" ] && ORIGINS+=("$SCHEME://$n${PORT:+:$PORT}")
done
REDIR=$(printf '"%s/*",' "${ORIGINS[@]}"); REDIR="[${REDIR%,}]"
WEBO=$(printf '"%s",' "${ORIGINS[@]}"); WEBO="[${WEBO%,}]"
LOGOUT=$(printf '%s/*##' "${ORIGINS[@]}"); LOGOUT=${LOGOUT%\#\#}
if docker compose exec -T \
     -e REDIR="$REDIR" -e WEBO="$WEBO" -e LOGOUT="$LOGOUT" -e ROOT="$URL" -e PKCE="$PKCE" -e SSLREQ="$SSLREQ" keycloak bash -c '
  set -e
  K=/opt/keycloak/bin/kcadm.sh
  $K config credentials --server http://localhost:8080/auth --realm master \
     --user "$KC_BOOTSTRAP_ADMIN_USERNAME" --password "$KC_BOOTSTRAP_ADMIN_PASSWORD" >/dev/null
  ID=$($K get clients -r ai -q clientId=portal --fields id --format csv --noquotes)
  $K update clients/$ID -r ai -s "rootUrl=$ROOT" -s "redirectUris=$REDIR" -s "webOrigins=$WEBO" \
     -s "attributes.\"post.logout.redirect.uris\"=$LOGOUT" -s "attributes.\"pkce.code.challenge.method\"=$PKCE"
  # sslRequired: external (HTTPS bắt buộc với địa chỉ ngoài dải riêng) | none (cho phép HTTP)
  $K update realms/ai -s "sslRequired=$SSLREQ"
  echo "  Đã cập nhật: $REDIR"'; then :
else
  echo "  [LƯU Ý] Không cập nhật được Keycloak tự động (dịch vụ chưa chạy hoặc đã đổi mật khẩu kcadmin)."
  echo "  Cập nhật tay tại https://<máy chủ>/auth/admin → realm ai → Clients → portal:"
  echo "  Valid redirect URIs: ${ORIGINS[*]/%//*}; Web origins: ${ORIGINS[*]}"
fi

for i in $(seq 1 60); do
  docker compose exec -T gateway curl -fsS http://localhost:8000/api/health 2>/dev/null | grep -q '"status":"ok"' && break
  sleep 5
done
echo
echo "Hoàn thành. Truy cập: $URL"
[ "$SCHEME" = https ] && echo "Máy trạm: cài config/pki/ca.crt vào kho tin cậy (nếu đã cài trước đó thì không cần cài lại)."
[ -n "$PORT" ] || { [ "$SCHEME" = http ] && PORT=80 || PORT=443; }
echo "Tường lửa máy chủ (nếu bật): sudo ufw allow $PORT/tcp"
