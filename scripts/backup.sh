#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
STAMP="$(date +%F)"
mkdir -p backups

OUT="backups/rescue-${STAMP}.sql.gz"
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip > "$OUT"
find backups -name 'rescue-*.sql.gz' -mtime +"${RETENTION_DAYS}" -delete

echo "Wrote ${OUT}"
echo "Retention: deleted rescue-*.sql.gz older than ${RETENTION_DAYS} days"
echo "Copy ./backups off-host after this job completes."
