#!/usr/bin/env bash
# Backup do banco PostgreSQL da SWAY.
# Uso: ./scripts/backup_db.sh [DB_NAME]
# DB_NAME default: sway (ou use variável PGDATABASE).
# Requer: pg_dump no PATH e acesso ao banco.

set -e
DB_NAME="${1:-${PGDATABASE:-sway}}"
DATE=$(date +%Y%m%d)
OUT="backup_${DB_NAME}_${DATE}.sql"

echo "Backing up database: $DB_NAME -> $OUT"
pg_dump "$DB_NAME" > "$OUT"
echo "Done: $OUT"
