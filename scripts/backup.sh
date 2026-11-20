#!/bin/bash
set -euo pipefail
APP=/home/lightworld/webapps/padiki-wagtail
PG=/usr/local/apps/pgsql18/bin
TARGET=/home/lightworld/backups/padiki-wagtail
mkdir -p "$TARGET"
chmod 700 "$TARGET"
STAMP="$(date +%Y%m%d-%H%M%S)"
DB="$TARGET/pg-$STAMP.dump"
"$PG/pg_dump" -h "$APP/var/pgsocket" -p 55452 -Fc padiki_gallery -f "$DB"
chmod 600 "$DB"
if [ "$(date +%u)" -eq 7 ]; then
  tar -C "$APP" -czf "$TARGET/media-$STAMP.tar.gz" media
  chmod 600 "$TARGET/media-$STAMP.tar.gz"
fi
find "$TARGET" -maxdepth 1 -name 'pg-*.dump' -mtime +14 -delete
find "$TARGET" -maxdepth 1 -name 'media-*.tar.gz' -mtime +35 -delete
# Only derived, watermarked previews are disposable. Preserve Wagtail originals.
find "$APP/media/_watermarked_public" -maxdepth 1 -type f -name '*.jpg' -mtime +30 -delete 2>/dev/null || true
echo "Padiki backup: $(basename "$DB")"
