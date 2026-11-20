#!/bin/bash
# Public image acceptance gate. Returns nonzero until Cloudflare old cache is purged.
set -euo pipefail
DOMAIN="padikiartgallery.com"
ORIGIN="163.245.212.15"
LEGACY="/wp-content/uploads/2023/06/BATAKARI.jpg"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
status() { curl -sS --max-time 18 -o /dev/null -w '%{http_code}' "https://$DOMAIN$1"; }
origin() { curl -ksS --max-time 18 --resolve "$DOMAIN:443:$ORIGIN" "$@"; }
[ "$(status /)" = 200 ] || { echo "FAIL: homepage not healthy"; exit 1; }
[ "$(status /art-preview/original_images/BATAKARI.jpg)" = 403 ] || { echo "FAIL: original files publicly readable"; exit 1; }
[ "$(status /media/original_images/BATAKARI.jpg)" = 404 ] || { echo "FAIL: old originals path publicly readable"; exit 1; }
[ "$(status /art-preview/images/BATAKARI.width-1200.jpg)" = 200 ] || { echo "FAIL: protected image preview unavailable"; exit 1; }
origin -o "$WORK/origin.jpg" "https://$DOMAIN$LEGACY"
curl -sS --max-time 18 -o "$WORK/cdn.jpg" "https://$DOMAIN$LEGACY"
if cmp -s "$WORK/origin.jpg" "$WORK/cdn.jpg"; then
    echo "PASS: originals denied, previews protected, Cloudflare serves current watermarked legacy image."
else
    echo "ACTION REQUIRED: Cloudflare is serving an old cached legacy image. Purge the Padiki zone cache."
    exit 2
fi
