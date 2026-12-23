#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ $# -ne 1 ]]; then
  echo "Usage: scripts/restore.sh backups/rescue-YYYY-MM-DD.sql.gz" >&2
  exit 1
fi

DUMP="$1"
if [[ ! -f "$DUMP" ]]; then
  echo "Backup file not found: $DUMP" >&2
  exit 1
fi

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

echo "Restoring ${DUMP} into ${POSTGRES_DB:-promptlayer_rescue}"
gunzip -c "$DUMP" | docker compose exec -T db psql -U "${POSTGRES_USER:-rescue}" -d "${POSTGRES_DB:-promptlayer_rescue}"
echo "Restore finished. Verify with: curl -sS http://127.0.0.1:${APP_PORT:-8080}/healthz"
