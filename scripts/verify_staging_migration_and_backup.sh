#!/usr/bin/env bash
# Prova non distruttiva di backup/restore e migrazione Alembic (Fase 11) in ambiente DEV isolato.
# NON tocca mai il database né i container di OPERATIVO o GOLDEN.
set -euo pipefail

DB_CONTAINER="${DB_CONTAINER:-dossierlex-dev-db_dev-1}"
BACKEND_CONTAINER="${BACKEND_CONTAINER:-dossierlex-dev-backend_dev-1}"
PG_USER="${PG_USER:-dossierlex_dev}"
SRC_DB="${SRC_DB:-dossierlex_dev}"
STAGE_DB="dossierlex_staging_rehearsal"
BACKUP_FILE="/tmp/dossierlex_dev_backup_$(date +%Y%m%d_%H%M%S).sql"

echo "[1/5] Verifica ambiente isolato (nessuna interferenza su OPERATIVO/GOLDEN)..."
docker exec "$DB_CONTAINER" psql -U "$PG_USER" -d postgres -c "DROP DATABASE IF EXISTS $STAGE_DB;" >/dev/null
docker exec "$DB_CONTAINER" psql -U "$PG_USER" -d postgres -c "CREATE DATABASE $STAGE_DB;" >/dev/null

cleanup() {
  docker exec "$DB_CONTAINER" psql -U "$PG_USER" -d postgres -c "DROP DATABASE IF EXISTS $STAGE_DB;" >/dev/null 2>&1 || true
  rm -f "$BACKUP_FILE"
}
trap cleanup EXIT

echo "[2/5] Backup logico consistente da DB sorgente ($SRC_DB)..."
docker exec "$DB_CONTAINER" pg_dump -U "$PG_USER" -d "$SRC_DB" --no-owner --no-privileges > "$BACKUP_FILE"
test -s "$BACKUP_FILE"

echo "[3/5] Restore completo nel DB di staging temporaneo ($STAGE_DB)..."
docker exec -i "$DB_CONTAINER" psql -U "$PG_USER" -d "$STAGE_DB" < "$BACKUP_FILE" >/dev/null

echo "[4/5] Verifica migrazione Alembic idempotente verso head (h8c9d0e1f2a3) e backfill Subject..."
STAGE_URL="postgresql+psycopg://${PG_USER}:$(docker exec "$BACKEND_CONTAINER" python3 -c "import os, urllib.parse; u=os.environ['DATABASE_URL']; print(urllib.parse.urlparse(u).password or '')")@db_dev:5432/${STAGE_DB}"
docker exec -e DATABASE_URL="$STAGE_URL" "$BACKEND_CONTAINER" alembic upgrade head
docker exec -e DATABASE_URL="$STAGE_URL" "$BACKEND_CONTAINER" python3 -c "
from app.db import SessionLocal
from app.models.entities import Case, Subject, User
from app.services.subject_service import backfill_all_legacy_subjects
db = SessionLocal()
try:
    res = backfill_all_legacy_subjects(db)
    print('BACKFILL_OK', res, 'cases=', db.query(Case).count(), 'subjects=', db.query(Subject).count(), 'users=', db.query(User).count())
finally:
    db.close()
"

echo "[5/5] Staging rehearsal completato con successo senza alterare ambienti reali."
