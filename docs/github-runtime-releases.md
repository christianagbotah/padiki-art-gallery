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
  reproducible from the same checkout and collected static assets.
- GitHub also downloads **binary-only** Linux x86_64 Python 3.11 wheels and
  proves an installation in a fresh GitHub virtual environment with
  `--no-index --find-links`. The separate
  `padiki-wheels-<SHA>-py311-linux_x86_64.tar.gz` release package includes a
  hash manifest and the exact requirements file. No dependency resolver or
  C/C++ compiler must run on the VPS to build this package.
- A standalone `padiki-verify-<SHA>.py` and its SHA256 are published alongside
  release packages. This tool checks every file hash and archive member before
  optionally extracting into a **new isolated directory only**. Runtime ZIPs,
  wheelhouse archives and verifier scripts must match the same release SHA.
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

1. Require green GitHub CI on the exact tagged release; download the eight
   release assets (runtime, wheels and verifier, with their checksums/manifests)
   into a fresh isolated temporary directory, **not** the application path.
2. Validate all detached checksums using `sha256sum --check`. Run the verified
   standalone script with `python3.11 padiki-verify-<SHA>.py --dir <downloads>
   --commit <SHA> --stage-to <new-empty-staging-path>`. It rejects absolute
   paths, traversal, symlinks, duplicate members, hash differences and
   unexpected persistent paths. Check that both package manifests name the
   exact same source commit and requirements SHA, and validate each wheel hash
   and wheel archive member before any installation. The verifier enforces
   those cross-artifact checks; GitHub CI additionally performs a real offline
   installation **from the verified wheel archive**.
3. Preserve the active application and a known-good rollback, and take a fresh
   restorable PostgreSQL backup (plus separate retained artwork media). Rehearse
   the GitHub-hosted artifact recovery into an isolated staging target before
   changing the production service path.
4. Verify the offline Python 3.11 Linux wheelhouse on the **actual VPS OS**
   in an isolated environment first (ABI/glibc and required libraries may differ
   from GitHub Ubuntu 22.04). Only when compatible, create a new temporary venv
   with `pip install --no-index --find-links <verified-unpacked-wheels>`;
   do not install into or replace the active `.venv` during rehearsal.
   Downloading dependencies or compiling packages on the VPS is not allowed.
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

## Remaining adoption blocker

The offline wheels are prepared on GitHub, but this PR intentionally does **not**
alter the live systemd unit or perform an automatic VPS rollout. Before the
artifact-only release path replaces the existing Git-based production deployment,
we must prove an isolated **end-to-end application service** boot on the actual
VPS OS with the prebuilt wheelhouse, the existing PostgreSQL connection, current
static images and protected customer media, followed by a documented real
rollback drill. The database rollback must be assessed independently of code
rollback (not every Django migration is reversible). Until then, preserve the
current live application and one verified rollback, plus all database/media
backups and the legacy WordPress preservation directory.

## Release-candidate policy until launch certification

GitHub version tags are currently restricted to the format
`vYYYY.MM.DD-rcN` (for example `v2026.11.26-rc1`). GitHub Actions
rejects ordinary/stable `v*` tags at the start of the verification job.
The release job labels every successful tag build **Pre-release**;
publishing it does not deploy the site or switch on payment, refund, email,
or SMS integrations.

The prerequisite to allowing stable production tags is documented
evidence of owner-approved real checkout/callback verification, refund
authorization and settlement, SMTP/SMS receipt delivery, complete
artwork catalogue and editorial release checks, an on-server artifact
service test, and a rehearsed live-code rollback plus independent
database/media restoration. Keep this separate from CI success, which
proves code and packages but not merchant onboarding.

Before any release promotion, verify the exact SHA, retain rollback,
protect `var/` and `media/`, and avoid deleting the preserved legacy
WordPress tree. A release candidate is **not** an instruction to
deploy or activate a merchant provider.
