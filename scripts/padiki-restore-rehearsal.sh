#!/usr/bin/env bash
# Isolated restore rehearsal for Padiki. NEVER restores into production.
# A fresh temporary database is created, validated, then dropped.
set -Eeuo pipefail
umask 077

APP="/home/lightworld/webapps/padiki-wagtail"
BACKUPS="/home/lightworld/backups/padiki-wagtail"
BIN="/usr/local/apps/pgsql18/bin"
SOCKET="$APP/var/pgsocket"
PORT=55452
MODE="${1:---check}"
PREFIX="padiki_restore_check_"
db=""

info() { printf 'PADIKI RESTORE: %s\n' "$*"; }
fail() { info "BLOCKED: $*"; exit 1; }
as_db() { runuser -u lightworld -- "$@"; }

cleanup() {
  if [[ -n "$db" ]]; then
    # This variable is generated within this script, never taken from an argument.
    if [[ "$db" == "$PREFIX"* && "$db" != "padiki_gallery" ]]; then
      as_db "$BIN/dropdb" -h "$SOCKET" -p "$PORT" --if-exists "$db" >/dev/null ||
        info "WARNING: isolated $db could not be dropped; clean up manually"
    fi
  fi
}
trap cleanup EXIT

[[ "$MODE" == "--check" || "$MODE" == "--verify" ]] ||
  fail "Usage: bash scripts/padiki-restore-rehearsal.sh [--check|--verify]"
[[ "$(id -u)" == "0" ]] || fail "Administrator access required"
[[ -d "$APP/.git" && -d "$SOCKET" && ! -L "$BACKUPS" ]] ||
  fail "Unexpected app, database socket or backups path"
[[ -x "$BIN/pg_restore" && -x "$BIN/psql" && -x "$BIN/createdb" && -x "$BIN/dropdb" ]] ||
  fail "PostgreSQL client tools are missing"
runuser -u lightworld -- test -r "$BACKUPS" || fail "Backup storage is unreadable"
backups=()
while IFS= read -r path; do
  [[ -n "$path" ]] && backups+=("$path")
done < <(find "$BACKUPS" -maxdepth 1 -type f -name 'pg-*.dump' -printf '%T@ %p\n' | sort -nr | cut -d' ' -f2-)
(( ${#backups[@]} > 0 )) || fail "No PostgreSQL backup exists"
source="${backups[0]}"
[[ -s "$source" && ! -L "$source" ]] || fail "Selected backup invalid"
as_db "$BIN/pg_restore" -l "$source" >/dev/null || fail "Backup archive is unreadable"
prod_id="$(as_db "$BIN/psql" -h "$SOCKET" -p "$PORT" -d postgres -Atc "SELECT oid FROM pg_database WHERE datname='padiki_gallery'")"
[[ "$prod_id" =~ ^[0-9]+$ ]] || fail "Production database does not exist"
info "latest archive is readable; production identity checked without modifying it"
if [[ "$MODE" == "--check" ]]; then
  info "READ-ONLY preflight passed; --verify restores into and then drops a separate temporary database"
  exit 0
fi

db="${PREFIX}$(date -u +%m%d%H%M%S)_$RANDOM"
[[ "$db" =~ ^padiki_restore_check_[0-9]{10}_[0-9]+$ ]] || fail "Generated database name invalid"
as_db "$BIN/createdb" -h "$SOCKET" -p "$PORT" -T template0 "$db"
info "created isolated temporary database"
# --clean omitted because db is freshly created; never runs against live DB.
as_db "$BIN/pg_restore" --exit-on-error --no-owner --no-privileges -h "$SOCKET" -p "$PORT" -d "$db" "$source" >/dev/null
# Validate meaningful content. Never print personal data in logs.
counts="$(as_db "$BIN/psql" -v ON_ERROR_STOP=1 -h "$SOCKET" -p "$PORT" -d "$db" -Atc "
  SELECT 'artworks=' || count(*) FROM gallery_artwork
  UNION ALL
  SELECT 'pages=' || count(*) FROM wagtailcore_page
  UNION ALL
  SELECT 'journal_entries=' || count(*) FROM home_articlepage
  UNION ALL
  SELECT 'order_rows=' || count(*) FROM gallery_order;
")"
printf '%s\n' "$counts" | sed 's/^/PADIKI RESTORE: verified /'
[[ "$(as_db "$BIN/psql" -h "$SOCKET" -p "$PORT" -d postgres -Atc "SELECT oid FROM pg_database WHERE datname='padiki_gallery'")" == "$prod_id" ]] ||
  fail "Unexpected production database identity change"
# Explicitly drop the isolated database *before* recording a successful rehearsal.
as_db "$BIN/dropdb" -h "$SOCKET" -p "$PORT" "$db"
[[ "$(as_db "$BIN/psql" -h "$SOCKET" -p "$PORT" -d postgres -Atc "SELECT count(*) FROM pg_database WHERE datname='$db'")" == "0" ]] ||
  fail "Temporary database cleanup failed"
db=""
# The status file is private and holds no backup location, customer data, credentials or database contents.
status_tmp="$(mktemp "$APP/var/.padiki-restore-status.XXXXXX")"
printf '{"verified_at":"%s","status":"passed","restored_schema":true,"isolated_database_removed":true}\n' \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$status_tmp"
install -m 0640 -o lightworld -g lightworld "$status_tmp" "$APP/var/restore-rehearsal.json"
rm -f "$status_tmp"
info "RESTORE_REHEARSAL_PASS: isolated restore, schema checks and temporary-database cleanup verified"
