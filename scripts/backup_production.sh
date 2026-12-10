#!/bin/sh
set -eu

BACKUP_DIR="${BACKUP_DIR:-./backups}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

docker compose --env-file .env -f docker-compose.production.yml exec -T db \
  sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom' \
  > "$BACKUP_DIR/postgres-$STAMP.dump"

docker compose --env-file .env -f docker-compose.production.yml run --rm --no-deps \
  --entrypoint sh backend -c 'tar -czf - -C /app/uploads .' \
  > "$BACKUP_DIR/uploads-$STAMP.tar.gz"

echo "Backup created in $BACKUP_DIR:"
echo "  postgres-$STAMP.dump"
echo "  uploads-$STAMP.tar.gz"
echo "Copy backups to storage outside this server."
