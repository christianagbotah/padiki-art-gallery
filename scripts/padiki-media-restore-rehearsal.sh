#!/usr/bin/env bash
# Read-only verification / isolated restore rehearsal of Padiki media backups.
# Does not overwrite production originals, payment data, or Wordpress exports.
set -Eeuo pipefail
umask 077

APP=/home/lightworld/webapps/padiki-wagtail
BACKUPS=/home/lightworld/backups/padiki-wagtail
STATUS="$APP/var/media-restore-rehearsal.json"
MODE="${1:---check}"
[[ "$MODE" == "--check" || "$MODE" == "--verify" ]] ||
  { echo "Usage: $0 [--check|--verify]" >&2; exit 2; }
[[ -d "$APP/media/original_images" && -d "$APP/media/images" &&
   -d "$APP/var/legacy" && -d "$BACKUPS" ]] ||
  { echo "Padiki source or backup location missing" >&2; exit 1; }
[[ ! -L "$BACKUPS" && ! -L "$STATUS" ]] ||
  { echo "Unexpected symlink in protected backup/status path" >&2; exit 1; }

latest="$(find "$BACKUPS" -maxdepth 1 -type f -name 'media-*.tar.gz' -printf '%T@ %p\n' |
  sort -nr | head -1 | cut -d' ' -f2-)"
[[ -n "$latest" && -s "$latest" && ! -L "$latest" ]] ||
  { echo "No valid Padiki media backup" >&2; exit 1; }
name="$(basename "$latest")"
[[ "$name" =~ ^media-[0-9]{8}(-[0-9]{6}|T[0-9]{6}Z)\.tar\.gz$ ]] ||
  { echo "Unexpected Padiki media archive name" >&2; exit 1; }
check="$latest.sha256"
[[ -f "$check" && ! -L "$check" ]] ||
  { echo "Media archive lacks a verified SHA256 sidecar" >&2; exit 1; }
expected="$(cut -d' ' -f1 "$check")"
[[ "$expected" =~ ^[0-9a-f]{64}$ ]] ||
  { echo "Invalid media SHA256 manifest" >&2; exit 1; }
[[ "$(sed -E 's/^[0-9a-f]{64} [ *]//' "$check")" == "$name" ]] ||
  { echo "Media SHA256 manifest filename mismatch" >&2; exit 1; }
(cd "$BACKUPS" && sha256sum -c "$(basename "$check")") >/dev/null

# Check every member before isolated extraction. No traversal or file links.
python3 - "$latest" <<'PY'
import pathlib, sys, tarfile
path=sys.argv[1]
with tarfile.open(path,"r:gz") as archive:
    members=archive.getmembers()
    for item in members:
        parts=pathlib.PurePosixPath(item.name).parts
        if not parts or any(x in ("", ".", "..") for x in parts):
            raise SystemExit("Unsafe media member path")
        if parts[0] not in ("media","var"):
            raise SystemExit("Unexpected archive root")
        if parts[0]=="var" and (len(parts)<2 or parts[1] not in ("legacy","private_commissions")):
            raise SystemExit("Unexpected private backup content")
        if not (item.isfile() or item.isdir()):
            raise SystemExit("Media archive contains a link or special file")
    needed=("media/original_images","media/images","var/legacy")
    names={x.name.rstrip("/") for x in members}
    if any(x not in names for x in needed):
        raise SystemExit("Required artwork originals or legacy exports missing")
    print("MEDIA ARCHIVE SAFE:",len(members),"entries, SHA256 verified")
PY

[[ "$MODE" == "--verify" ]] || exit 0
tmp="$(mktemp -d /tmp/padiki-media-restore.XXXXXXXX)"
trap 'rm -rf -- "$tmp"' EXIT
tar -xzf "$latest" -C "$tmp" --no-same-owner --no-same-permissions
# Restore validation compares actual bytes, not just filenames or tar listing.
diff -qr "$APP/media/original_images" "$tmp/media/original_images" >/dev/null
diff -qr "$APP/media/images" "$tmp/media/images" >/dev/null
diff -qr "$APP/var/legacy" "$tmp/var/legacy" >/dev/null
rm -rf -- "$tmp"
trap - EXIT
status_tmp="$(mktemp "$APP/var/.media-restore-status.XXXXXXXX")"
python3 - "$status_tmp" "$name" "$expected" <<'PY'
import datetime,json,sys
with open(sys.argv[1],"w",encoding="utf-8") as f:
    json.dump({
        "verified_at":datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "status":"passed", "archive_name":sys.argv[2],
        "archive_sha256":sys.argv[3], "source_bytes_matched":True,
        "isolated_copy_removed":True,
    },f)
    f.write("\n")
PY
install -m 0640 -o lightworld -g lightworld "$status_tmp" "$STATUS"
rm -f -- "$status_tmp"
echo "MEDIA_RESTORE_REHEARSAL_PASS: originals, legacy exports and isolation confirmed"
