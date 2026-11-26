# Padiki GitHub-built runtime releases

The canonical production application remains at
`/home/lightworld/webapps/padiki-wagtail`. Its current Git-based deployment
method remains authoritative **until an artifact-based recovery rehearsal has
passed**. This change only introduces build and distribution on GitHub. It
does not restart services, deploy files, change payment switches or delete
WordPress/source/backups.

## Supply chain

- Every pull request and `master` commit runs Django checks, migrations
  verification, full gallery/home/search regression tests, static collection
  and the runtime packager tests on GitHub Actions.
- Only after those checks pass does CI upload `padiki-runtime-<40-char SHA>.tar.gz`,
  its SHA256 checksum and the per-file SHA256 JSON manifest. Each archive is
  reproducible from the same checkout and compiled static assets.
- A `v*` tag can create a GitHub Release **only when the tag's exact commit is
  reachable from `origin/master` and the full CI job has passed**. Release
  publishing refuses to overwrite an existing release.
- The runtime archive contains the Wagtail applications, migrations, templates,
  source static files, collected hashed static files, `manage.py`, pinned
  `requirements.txt` and the scheduled PostgreSQL backup script.
- The archive deliberately **never includes** `media/`, `var/`, any
  production `.env`, the database, customer orders, original artwork files,
  virtual environments, test suites, Git checkout, or rollback databases.
  It is a deployable code/assets package, **not a database or media backup**.

## Gate to production adoption

1. Require green GitHub CI on the exact tagged release; download the three
   GitHub Release assets to an isolated temporary directory, not directly into
   the production app path.
2. Validate the `.sha256` using `sha256sum --check`. Inspect archive members
   and embedded `MANIFEST.json` against the detached JSON manifest, rejecting
   absolute paths, `..` traversal, symlinks and any unexpected persistent
   directory member. Verify member SHA256 against the manifest before deploying.
3. Preserve the active application and a known-good rollback, and take a fresh
   restorable PostgreSQL backup (plus separate retained artwork media). Rehearse
   the GitHub-hosted artifact recovery into an isolated staging target before
   changing the production service path.
4. Verify that the existing Python 3.11 environment satisfies the pinned
   requirements. Dependency installation or compilation on production is **not
   part of this packaging workflow**; a prebuilt, platform-compatible wheel
   artifact and offline upgrade procedure are required before upgrading any
   production dependencies.
5. Apply only reviewed code/assets to the single permanent application path.
   Keep `var/`, `media/`, `.venv/` and production configuration untouched.
   Run the existing guarded migration, checksum, restart, health, collector
   privacy, stock and payment checks. Maintain the documented rollback route.
6. Retire redundant VPS development/checkouts only after the immutable
   GitHub Release recovery and database/media restoration rehearsals succeed.

## Payment and operations safeguards

Real payment, refund and SMS provider switches remain disabled in CI. Publishing
a release **never enables merchant credentials, initiates provider transactions
or deploys to production**. Shop/order/payment and financial workflows require
independent live-merchant certification before activation.

Do not use `tar -xzf` unvalidated over the live application. The release
package has no permission to touch other Lightworld projects or the old
WordPress media preservation directory.
