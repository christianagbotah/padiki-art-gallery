# Padiki Art Gallery — Persistent Execution Checkpoint

**As of:** 2026-11-27 (Africa/Accra UTC)  
**Authoritative repository:** private `christianagbotah/padiki-art-gallery`  
**Permanent live path:** `/home/lightworld/webapps/padiki-wagtail`  
**Execution queue:** [EXECUTION_BACKLOG.md](EXECUTION_BACKLOG.md)  
**Latest merged work:** [PR #16](https://github.com/christianagbotah/padiki-art-gallery/pull/16) — squash-merged as `9970bba65476584f06e61c8c50d2af72ec18d543`.

## Current evidence, not inferred progress

- Live HTTP `/`, `/shop/`, `/preview-on-wall/sweet-mother/` and `/healthz/` returned **200** on 2026-11-27; `padiki-wagtail.service` was active.
- Last known live Git checkout `a66b8ea80f2294614a0785ae152d86d18b847243` is **behind** current GitHub `master` after PR #16 (`9970bba65476584f06e61c8c50d2af72ec18d543`). Do not pretend that all merged application code has shipped.
- The only manually modified Git-tracked live file remains the earlier social-preview comment hotfix, `gallery/templates/gallery/partials/social_index_image.html`. It matched the previously merged GitHub template exactly. Protect this change when reconciling the checkout; no `git reset --hard`.
- **Latest narrow JS hotfix** is the shipped `static_collected/js/wall-preview.640999e8e129.js`; the staticfiles manifest maps `js/wall-preview.js` to that version. The previous `.3160e3e2a3c0.js` asset has not been removed. Atomic manifest backup at `/tmp/padiki-wall-staticfiles-before-20261127.json`. The new asset SHA256 is `8155400c5fd14f538e0f18298c2d16b9d80f6985554c4b77d3f2761158aea27f`, identical to PR #16 source.
- Real browser check `scripts/check_wall_preview_browser.cjs`: **PASS** Chromium 158 on VPS, 1440×900 desktop and 390×844 mobile, for live wall gradients, all 4 swatches via pointer, `aria-pressed`, protected preview image, in-browser private room image, deliberately delayed image callback, photo-to-preset transition, frame selection, reset and horizontal overflow. Old live JS **failed** the deliberately delayed-photo regression, proving the defect before the hotfix. `scripts/test_wall_preview.cjs` and `node --check` also passed on the new source.
- Most recent Padiki PostgreSQL backup sample: `pg-*.dump` at **2026-11-27 02:48** server-local reported time, ~582,908 bytes. Latest isolated production database restore evidence has not been rechecked this session. No database or media changed in this PR.
- Root filesystem last observed **91% used**, approximately **31 GB free**. Shared VPS belongs to multiple projects; do not delete unverified assets. Preserved Padiki WordPress tree about 1.7 GB. Do not remove until source/content/media parity and rollback independently pass.
- GitHub Actions remains **externally blocked** as previously reported, with runner annotation citing account billing / Actions spending limits. The last fully green `master` packaging pipeline was for commit `84ea04bb1a38a856dded40137d3340d77edc2f03`. Newer PRs were manually verified as scoped hotfixes but this is **not** a substitute for full CI before a full release.
- Last production readiness snapshot: **11 sale-listed artworks needing authentic content, 60 live stories, five historical events, no enabled merchant gateways/refund providers, SMTP not configured and SMS not enabled**. These facts require re-audit before launch; never invent missing content or claim commercial launch.
- Full code/static artifact plus 47 wheelhouse dependency archive was checksum verified, installed offline and booted with a temporary SQLite database and local Gunicorn HTTP 200 on the VPS on 2026-11-26. Production-data restore, media and schema-aware rollback remain separate open gates.

## Next executable tasks (do not wait for repeated "go on")

1. **Latest slice completed:** PR #16 is merged; the JS race fix is live and matches GitHub source exactly. Independent Node + real Chromium 1440×900/390×844 tests passed, and live health/shop/collections/events/sitemap/robots all returned HTTP 200. Image security script passed (originals denied; previews and legacy artwork protected). Continue with the next unblocked task; do not broaden this scoped hotfix into a full deployment.
2. **When GitHub billing/spending limit is repaired:** rerun *both* `verify` and `wheelhouse` on current master and pending [PR #13](https://github.com/christianagbotah/padiki-art-gallery/pull/13). Do not represent blocked runner as test pass.
3. **Recover and promote main application safely:** review exact diff from live `a66b8ea` to latest master; preserve production local template modification, private env, database, artwork media and one recoverable rollback; stage and hash-check GitHub artifact, backup DB, dry-run migration state, record recovery plan; only then deploy to permanent app path and recheck public/collector/staff/privacy routes. Never run dangerous cleanup as part of an unproven rollout.
4. **Continue next unblocked P1:** responsive QA on product detail/collection and checkout, editor tooling and true content vs product classification; log defects/test evidence here.
5. **External owner gates:** Padiki-specific Hubtel Online Checkout / Paystack / Flutterwave and refunds, sender-verified SMTP/SMS, and source-verified descriptions/dimensions/provenance for 11 listed sale artworks. Do not create real charges or synthesize artist facts.

## Release and testing rules

The live gallery is publicly available, **not certified for full merchant commerce**. New features require tests. For templates/static-only urgent user-visible bugs where GitHub CI is externally unavailable, manually test against exact GitHub code with a documented narrow rollback and link the PR, but this is an exception, not approval to bypass CI for finance/data migrations. Maintain a single canonical live app path, GitHub build artifacts and immutable rollback; preserve the older release and private database/media. Keep `docs/EXECUTION_BACKLOG.md` and this checkpoint synchronized every session.
