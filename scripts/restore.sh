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

DB_USER="${POSTGRES_USER:-rescue}"
DB_NAME="${POSTGRES_DB:-promptlayer_rescue}"

echo "Restoring ${DUMP} into ${DB_NAME}"

# A plain pg_dump cannot reload into a live database: CREATE TABLE fails and
# COPY hits duplicate keys. Recreate the public schema, then load the dump
# with ON_ERROR_STOP so a partial restore cannot exit successfully.
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U "$DB_USER" -d "$DB_NAME" <<SQL
SELECT pg_terminate_backend(pid)
FROM pg_stat_activity
WHERE datname = current_database()
  AND pid <> pg_backend_pid();
DROP SCHEMA IF EXISTS public CASCADE;
CREATE SCHEMA public;
GRANT ALL ON SCHEMA public TO CURRENT_USER;
GRANT ALL ON SCHEMA public TO public;
SQL

gunzip -c "$DUMP" | docker compose exec -T db psql -v ON_ERROR_STOP=1 -U "$DB_USER" -d "$DB_NAME"
echo "Restore finished. Verify with: curl -sS http://127.0.0.1:${APP_PORT:-8080}/healthz"
