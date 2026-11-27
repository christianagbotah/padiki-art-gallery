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
  # Preserve original Wagtail images, source WordPress records and private
  # commission references. Derived watermarked renditions can be recreated.
  PATHS=(media/original_images media/images var/legacy)
  if [ -d "$APP/var/private_commissions" ]; then PATHS+=(var/private_commissions); fi
  for source in "${PATHS[@]}"; do
    test -d "$APP/$source"
    if find "$APP/$source" -type l -print -quit | grep -q .; then
      echo "Unsafe media source symlink" >&2
      exit 1
    fi
  done
  archive="media-$STAMP.tar.gz"
  staged="$(mktemp "$TARGET/.media-$STAMP.XXXXXXXX.part")"
  trap 'rm -f -- "$staged"' EXIT
  tar -C "$APP" -czf "$staged" "${PATHS[@]}"
  tar -tzf "$staged" >/dev/null
  chmod 600 "$staged"
  mv -n -- "$staged" "$TARGET/$archive"
  test -f "$TARGET/$archive"
  (cd "$TARGET" && sha256sum "$archive" > "$archive.sha256" &&
   sha256sum --check "$archive.sha256")
  chmod 600 "$TARGET/$archive.sha256"
  trap - EXIT
fi
find "$TARGET" -maxdepth 1 -name 'pg-*.dump' -mtime +14 -delete
find "$TARGET" -maxdepth 1 -name 'media-*.tar.gz' -mtime +35 -delete
# Only derived, watermarked previews are disposable. Preserve Wagtail originals.
find "$APP/media/_watermarked_public" -maxdepth 1 -type f -name '*.jpg' -mtime +30 -delete 2>/dev/null || true
echo "Padiki backup: $(basename "$DB")"
