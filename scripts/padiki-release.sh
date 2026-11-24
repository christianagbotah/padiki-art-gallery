#!/usr/bin/env bash
# Guarded deployment of an already-reviewed master commit.
# Default --check only. Never pulls, stashes, resets or discards source changes.
set -Eeuo pipefail
umask 077

APP="/home/lightworld/webapps/padiki-wagtail"
BACKUPS="/home/lightworld/backups/padiki-wagtail"
REPO="christianagbotah/padiki-art-gallery"
MODE="--check"
if [[ $# -gt 0 ]]; then MODE="$1"; fi
fail() { printf 'RELEASE BLOCKED: %s\n' "$*" >&2; exit 1; }
info() { printf 'PADIKI RELEASE: %s\n' "$*"; }
trap 'printf "PADIKI RELEASE: failure at line %s; inspect log and database backup before retry.\n" "$LINENO" >&2' ERR

case "$MODE" in
  --check|--deploy) ;;
  *) printf 'Usage: bash scripts/padiki-release.sh [--check|--deploy]\n' >&2; exit 2 ;;
esac

[[ -d "$APP/.git" ]] || fail "canonical app repository not found"
cd "$APP"
[[ -x .venv/bin/python && -r var/production.env ]] || fail "production app/env missing"
[[ "$(git branch --show-current)" == "master" ]] || fail "working branch must be master"
[[ -z "$(git status --porcelain --untracked-files=normal)" ]] || fail "uncommitted or untracked files exist: reconcile them; NEVER reset or stash blindly"
local_sha="$(git rev-parse HEAD)"
remote_sha="$(git ls-remote origin refs/heads/master | awk '{print $1}')"
[[ -n "$remote_sha" && "$remote_sha" == "$local_sha" ]] || fail "local master differs from origin/master; reconcile and deploy only a verified commit"
info "clean master matches origin: $local_sha"

command -v gh >/dev/null || fail "GitHub CLI unavailable"
pass_count="$(gh api "repos/$REPO/commits/$local_sha/check-runs" \
  --jq '[.check_runs[] | select(.name=="verify" and .conclusion=="success")] | length')"
[[ "$pass_count" =~ ^[0-9]+$ ]] || fail "unable to read GitHub CI status"
(( pass_count > 0 )) || fail "successful verify GitHub Actions check missing on this exact commit"
info "full application CI confirmed for this release commit"

if [[ "$MODE" == "--check" ]]; then
  info "READ-ONLY check passed. To deploy the verified clean release run --deploy."
  exit 0
fi

[[ "$(id -u)" == "0" ]] || fail "deployment requires the authorized VPS administrator"
command -v runuser >/dev/null || fail "runuser unavailable"
[[ -x /usr/local/apps/pgsql18/bin/pg_dump ]] || fail "PostgreSQL client unavailable"
[[ -x /usr/local/apps/pgsql18/bin/pg_restore ]] || fail "PostgreSQL restore verifier unavailable"
[[ -d "$APP/var/pgsocket" ]] || fail "PostgreSQL local socket path missing"

db_name="$("$APP/.venv/bin/python" - <<'PY'
from pathlib import Path
for line in Path("var/production.env").read_text().splitlines():
    if line.lstrip().startswith("#") or "=" not in line:
        continue
    key, value = line.split("=", 1)
    if key.strip() == "PADIKI_DB_NAME":
        print(value.strip().strip('"').strip("'"))
        break
PY
)"
[[ "$db_name" == "padiki_gallery" ]] || fail "unexpected database target; review configuration before backup"

# The privileged deployer must not leave a root-owned 0700 backup
# directory that the unprivileged PostgreSQL backup user cannot enter.
[[ ! -L "$BACKUPS" ]] || fail "backup directory must not be a symlink"
id -u lightworld >/dev/null 2>&1 || fail "database backup user missing"
command -v install >/dev/null || fail "install command unavailable"
install -d -m 0700 -o lightworld -g lightworld "$BACKUPS"
runuser -u lightworld -- test -w "$BACKUPS" || fail "backup folder not writable by database backup user"
backup="$BACKUPS/pg-before-release-$(date -u +%Y%m%d-%H%M%S).dump"
[[ ! -e "$backup" ]] || fail "backup filename collision"
info "taking verified pre-release PostgreSQL backup"
runuser -u lightworld -- /usr/local/apps/pgsql18/bin/pg_dump \
  -h "$APP/var/pgsocket" -p 55452 -Fc "$db_name" -f "$backup"
chmod 600 "$backup"
[[ -s "$backup" ]] || fail "backup is empty"
runuser -u lightworld -- /usr/local/apps/pgsql18/bin/pg_restore -l "$backup" >/dev/null
info "database backup verified in private backup directory"

info "checking, migrating and collecting immutable assets"
"$APP/.venv/bin/python" - <<'PY'
from pathlib import Path
import os
import subprocess
root = Path.cwd()
env = os.environ.copy()
for line in (root / "var/production.env").read_text().splitlines():
    if line.lstrip().startswith("#") or "=" not in line:
        continue
    key, value = line.split("=", 1)
    value = value.strip()
    if value[:1] in ("'", '"') and value[-1:] == value[:1]:
        value = value[1:-1]
    env[key.strip()] = value
env["DJANGO_SETTINGS_MODULE"] = "padiki.settings.production"
for args in (
    ["check"],
    ["migrate", "--noinput"],
    ["collectstatic", "--noinput", "--verbosity=0"],
):
    print("DJANGO", args[0], flush=True)
    subprocess.run([str(root / ".venv/bin/python"), "manage.py", *args],
                   cwd=root, env=env, check=True)
PY

info "restarting Wagtail"
systemctl restart padiki-wagtail.service
for unit in padiki-wagtail.service padiki-wagtail-pg.service \
  padiki-wagtail-reconcile.timer padiki-wagtail-backup.timer; do
  systemctl is-active --quiet "$unit" || fail "$unit inactive after deployment"
done

# systemctl marks gunicorn active before its Python workers finish booting.
# Avoid a false release failure from Cloudflare's transient 502 in that window.
info "waiting for local Wagtail health before public smoke checks"
ready=0
for attempt in {1..20}; do
  health_code="$(curl --silent --max-time 3 -o /dev/null -w '%{http_code}' \
      -H 'Host: padikiartgallery.com' \
      -H 'X-Forwarded-Proto: https' \
      http://127.0.0.1:8146/healthz/ || true)"
  if [[ "$health_code" == "200" ]]; then
    ready=1
    break
  fi
  sleep 2
done
(( ready == 1 )) || fail "local Wagtail health did not become ready after restart"

# DNS/CDN or upstream transition can briefly outlive the local readiness check.
# Bounded retries only: sustained failures must still block release sign-off.
check_public_status() {
  local path="$1" expected="$2" follow="$3" status="" attempt
  local -a redirect_args=()
  [[ "$follow" == "yes" ]] && redirect_args=(-L)
  for attempt in {1..5}; do
    status="$(curl --proto '=https' --tlsv1.2 "${redirect_args[@]}" \
      --silent --show-error -o /dev/null --max-time 25 \
      -w '%{http_code}' "https://padikiartgallery.com$path" || true)"
    if [[ "$status" == "$expected" ]]; then
      printf '  %-36s %s\n' "$path" "$status"
      return 0
    fi
    sleep 2
  done
  fail "$path returned HTTP ${status:-000} after 5 checks; expected $expected"
}

info "smoke-testing canonical HTTPS pages"
for path in / /journal/ /events/ /artworks/ /shop/ \
  /collections/ /sitemap.xml /healthz/ \
  "/journal/?section=gallery" "/journal/?section=events"; do
  check_public_status "$path" 200 yes
done
check_public_status "/ops/editorial/" 302 no
info "all health and private-access smoke checks passed"
info "verified release deployed: $local_sha; backup preserved"
