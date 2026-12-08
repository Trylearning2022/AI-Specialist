#!/usr/bin/env bash
# Sao lưu: CSDL PostgreSQL, snapshot Qdrant, kho văn bản chuẩn (Git), dữ liệu tài liệu. Đặt lịch bằng cron.
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/lib-env.sh; load_env .env; no_root
D=${1:-./backups}/$(date +%Y%m%d-%H%M%S); mkdir -p "$D"
docker compose exec -T postgres pg_dumpall -U ai | gzip > "$D/postgres.sql.gz"
docker compose exec -T search python - <<PY > "$D/qdrant-snapshot.txt"
import os, httpx
r = httpx.post(f"http://qdrant:6333/collections/tai_lieu/snapshots", headers={"api-key": os.environ["QDRANT_API_KEY"]}, timeout=600)
print(r.text)
PY
docker compose exec -T exact sh -c 'cd /kb && git bundle create - --all' > "$D/kb.bundle"
# Nén dữ liệu tài liệu trong container rồi truyền qua stdout, tệp do shell của máy chủ ghi ra.
# (Container chạy bằng uid 10001 và bỏ mọi đặc quyền – cap_drop: ALL – nên không ghi trực tiếp vào thư mục máy chủ được.)
docker compose run --rm --no-deps -T ingest tar czf - -C /data . > "$D/appdata.tgz"
(cd "$D" && sha256sum * > SHA256SUMS)
echo "Đã sao lưu vào $D. Snapshot Qdrant nằm trong volume qdrant (xem qdrant-snapshot.txt). Mã hóa, chuyển bản sao lưu ra kho lưu trữ theo quy định."
