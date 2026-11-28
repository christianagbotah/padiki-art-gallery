# Padiki Art Gallery — Continuous Execution Backlog

**Repository:** `christianagbotah/padiki-art-gallery` (private)  
**Canonical app:** `/home/lightworld/webapps/padiki-wagtail`  
**Site:** https://padikiartgallery.com/  
**Last verified checkpoint:** 2026-11-27. Resume from [EXECUTION_CHECKPOINT.md](EXECUTION_CHECKPOINT.md).

## How work is executed

Treat this file as the single prioritized execution queue. Work the highest-priority **unblocked** end-to-end slice (database, backend, Wagtail admin, storefront, responsive view, automated and browser tests, security, deploy verification, docs). After each verified slice, update its state, evidence and checkpoint; continue to the next item during the available session. Do **not** mark a task complete because code exists or because documentation describes it.

Status: `DONE` = tested with evidence, `PARTIAL` = implemented but not fully verified, `TODO` = not yet executed, `BLOCKED` = needs owner/external prerequisite. For each PR, link exact commit, CI run, deploy verification, rollback and any limitations. A failed-to-start GitHub Actions job due to billing is **not** a code failure and **not** a pass.

**Non-negotiable safeguards:** No real payments, refunds, SMS or bulk emails without Padiki-specific merchant authorization and verified callback/settlement; never copy another client's credentials; never invent artist, provenance, artwork or event facts. Only watermark works of art, never people/story photos. Keep originals inaccessible publicly. A website cannot truly prohibit all screenshots; use protected watermarked previews instead. Do not log bearer tokens, customer contacts, secrets or payment details. All live changes must be scoped, reversible and evidence-backed. GitHub is authoritative; do not replace the canonical production directory, delete private media/database/backup files, or disturb other Lightworld apps. Preserve the legacy WordPress tree until its recovery/migration evidence is complete.

## P0 — Restore safe release execution and data protection

| ID | Status | Slice, detailed acceptance requirements | Gate / evidence |
|---|---|---|---|
| REL-01 | BLOCKED | **Restore GitHub Actions:** examine repository/account billing and Actions spending limits, clear external restriction, rerun `verify` and `wheelhouse` for latest `master`, both green. Do not bypass checks for full deployments. | GitHub reported job not started on run `45901658305`; owner billing access needed. |
| REL-02 | PARTIAL | **Resolve full production/source drift:** live checkout still `a66b8ea`, while current GitHub master is newer. Current master SHA `9de942b06eaa31c39c53066456f98dceb5b7f346` was freshly archived, compiled/collected, checksum-verified over 1,160 runtime files, staged in an isolated directory and passed Django check; no private media/env included. Still **not deployed** as full code because account Actions budget blocks green CI; protect four narrow live hotfixes and retained rollback. | 28 Nov 2026 isolated exact-SHA staging PASS, no database migrations since live HEAD, no full production changes. |
| REL-03 | PARTIAL | **Recoverability gate:** isolated live PostgreSQL restore now passed, schema validated, temporary DB removed; fresh protected artwork/media + legacy source backup SHA256 verified and bytewise isolated extraction passed. Remaining: offsite copy and independent recovery, full release/code/static rollback and schema-aware migration rollback. | 2026-11-27 DB marker `var/restore-rehearsal.json`; media `media-20261127T175109Z.tar.gz` with SHA sidecar and `var/media-restore-rehearsal.json` marker. |
| REL-04 | PARTIAL | **Stable release certification:** PR #13 merged a protective `vYYYY.MM.DD-rcN` tag-only release gate and marks successful GitHub-published tags as prereleases. Manual YAML, Bash accepted/rejected tag cases and `gh release --prerelease` flag verified. Stable production release/merchant certification remains **blocked** until full GitHub CI and real provider/content/recovery acceptance. | PR #13 protective policy merged 28 Nov 2026 SHA `9de942b`; GitHub Actions budget still prevents job start. |
| REL-05 | TODO | **Single-path VPS consolidation:** measure Padiki-only footprints, identify active vs redundant copies, keep one permanent path and verified rollback; remove *only* demonstrably obsolete/recoverable Padiki copies after owner-approved backup and restore proof. No changes to other projects. | Shared VPS root disk was 91% used on 2026-11-27; old WordPress tree ~1.7 GB must remain. |
| SEC-01 | PARTIAL | **Artwork security regression:** retest direct originals and new rendition paths, thumbnails, social/OG cards, HTTP headers, historic WP media proxy, cache paths and mobile. Only artwork gets watermarks. Prevent direct delivery of master files; security claims must not promise screenshot prevention. | Protection checks passed on prior audit; repeat after full deployment. |
| SEC-02 | PARTIAL | **Commerce and collector-account threat model:** anonymous private staff and collector route redirects previously verified. Saved artworks now send private/no-store/max-age=0, HTTP noindex/nofollow and no-cache; safe GET/HEAD only. Isolated Django and live HTTP checks passed. Remaining: signed order token expiry/permission boundaries, authenticated staff roles, callback signatures/replay/idempotency, CSRF/rate limits and concurrent checkout/refunds. | `docs/COLLECTOR_KEYBOARD_QA.md`; narrow live hotfix and CI budget restriction recorded 28 Nov 2026. |

## P0 — Collector checkout, money and merchant readiness

| ID | Status | Slice, detailed acceptance requirements | Gate / evidence |
|---|---|---|---|
| PAY-01 | BLOCKED | Configure **Padiki's own** approved Hubtel Online Checkout credentials, independent success/failure callback verification, amount/currency/reference matching, duplicate webhook idempotency, failed/uncertain initiation recovery and stock allocation; verify one authorized small payment and reconciliation. | Merchant approval and controlled real transaction required. |
| PAY-02 | BLOCKED | Configure Padiki Paystack merchant; validate hosted URL, callback signature, amount reference and stock; prove settlement with authorized small transaction. Provider-switch resume must not double-charge. | Padiki merchant credentials and certification required. |
| PAY-03 | BLOCKED | Configure Padiki Flutterwave merchant; verify signed webhooks, amounts, currency and settlement; exclude unverified payments from fulfilled orders. | Padiki merchant credentials and certification required. |
| PAY-04 | PARTIAL | **Refund authorization and accounting:** enforce staff permissions, linked original captured payment, provider-supported partial/full refund checks, duplicate prevention, provider reference, pending/failed/complete reconciliation, stock and finance evidence, and test suite. | Mocked code paths exist; external provider refund certification outstanding. |
| PAY-05 | PARTIAL | **Checkout UI & invoices:** mobile bag quantity/availability, pickup versus delivery address, currency `₵`, checkout recovery/receipt and signed guest order page. Real browser verified bag and request-only checkout interactions at 360/390/768/1440 without submitting an order; still test invalid forms, server error/timeouts, expired signed links and mock provider sessions after full new release deployment. | Prior PRs #7–#10 plus 27 Nov 2026 live Chromium audit; `docs/COLLECTOR_BROWSER_QA.md`. |
| MSG-01 | BLOCKED | **Email:** Padiki SMTP/DNS SPF/DKIM/DMARC, verification and password reset, enquiry and order confirmation, no duplicate sends, unsubscribe/consent where relevant, actual inbox delivery test. | Approved SMTP and domain sender verification required. |
| MSG-02 | BLOCKED | **SMS:** Padiki-approved Hubtel SMS credentials and sender, consent, receipt templates and private transaction-reference handling, retry/idempotency, delivery receipts, actual consented test phone. | Padiki sender approval and delivery test required. |

## P0 — Actual catalogue and editorial release quality

| ID | Status | Slice, detailed acceptance requirements | Gate / evidence |
|---|---|---|---|
| CAT-01 | BLOCKED | Verify **all listed sale artworks** with owner/editor against primary records: title, artist, description/story, technique, measurements, creation period, genuine selling price, inventory, provenance and watermark. Flag incomplete rather than invent data. | Last readiness audit: 11 sale-listed artworks, all 11 needing factual content. |
| CAT-02 | DONE | **WordPress product/post classification:** authenticated read-only source/Wagtail audit confirms 109 original WP posts: 49 art posts, 11 matched shop products, 38 already gallery-only, 60 editorial. Built-in reclassification dry-run reports CREATE_GALLERY_ONLY=0, LEGACY_REDIRECT_PATHS_TO_REPAIR=0, no published portfolio pages still in journal. Originals and redirects preserved. | Live Wagtail/WordPress export parity and `manage.py reclassify_wordpress_artworks` dry-run PASS, 2026-11-27. Separate factual catalogue/artist sign-off still required (CAT-01). |
| EDT-01 | BLOCKED | Curatorial verification of 60 historical journal articles and 5 older event pages; finalize missing summaries/search descriptions using original sources. Do not infer or mislabel undated events as upcoming. | Last audit: 5 missing event SEO descriptions and 5 missing public-page SEO fields. |
| EDT-02 | PARTIAL | Complete Wagtail editor workflows: staff role permissions, evidence-backed catalogue intake/preview, truthful SEO worksheet, schedule and event archive, audit history, bulk review/error feedback and native responsive layouts. | Existing tools must receive user acceptance testing. |

## P1 — Gallery presentation, accessibility and devices

| ID | Status | Slice, detailed acceptance requirements | Gate / evidence |
|---|---|---|---|
| UX-01 | DONE | **Wall colour bug:** bind sidebar swatches outside the stage, update selected state, clear locally uploaded room photo, retain frames/reset and version the shipped JS. | PR #15 merged; on-server Node interaction tests and live hashed JS confirmed, 2026-11-26. |
| UX-02 | DONE | **Real mobile/desktop wall verification:** use actual browser pointer clicks to test all 4 paint colours, frame, private photo, reset, source preview and horizontal overflow on desktop/mobile. Store repeatable no-npm Chrome DevTools test in repo. | Chromium live test passed at 1440x900 and 390x844, 2026-11-27; `scripts/check_wall_preview_browser.cjs`. |
| UX-03 | PARTIAL | **Full gallery responsive review:** real-browser archive, shop, artwork/detail/lightbox/bag/checkout, collections/exhibitions/journal/events, viewing/commission/contact, collector join/sign-in and now anonymous saved page and keyboard navigation pass at 360/390/768/1440 widths without detected page overflow. Remaining screenshot/design, actual touch/screen readers, authenticated collector/staff, and error states. | `docs/COLLECTOR_BROWSER_QA.md`, `docs/PUBLIC_NAV_BROWSER_QA.md`, `docs/COLLECTOR_KEYBOARD_QA.md`. |
| UX-04 | TODO | **Accessible product exploration:** filters/sort/pagination and stock visibility; verify accurate artist/story labels, alternative text, hover/touch parity, responsive image ratios, image focus/zoom and feedback for item unavailable. | Automated and manual keyboard/touch tests. |
| UX-05 | PARTIAL | **Virtual preview hardening:** photo-load cancellation during colour switching/reset implemented and regression-tested; remaining: large-image memory/error cases, dragging and sizing accuracy on actual touch hardware, inaccessible image fallback, and thorough private-photo teardown. | New race fix passed deterministic Node and real Chromium 1440x900/390x844 on 2026-11-27; no network upload of private room photo. |
| UX-06 | PARTIAL | **Navigation and accessibility:** grouped parent/child/active routes, mobile menu/quick dock, touch focusout race fixed. Desktop Enter-key disclosure fallback now makes focused summary activate when Chromium omits native click. Unit regression covers Enter/repeat/default/Space; real browser confirms keyboard Tab, mobile nested Escape, desktop Enter and no horizontal overflow at 360/390/768/1440. Remaining actual screen-reader tests, all direct links and full CI/artifact release. | New hashed navigation JS deployed narrowly with rollback; `scripts/test_site_navigation.cjs` and `scripts/check_keyboard_saved_browser.cjs`, 28 Nov 2026. |
| UX-07 | TODO | **Authenticity and provenance UX:** artwork certificates/QR provenance without exposing signed originals, editorial verification, customer export/print and correct stock/ownership text; support mobile safely. | Signed real art provenance and staff permissions. |

## P1 — Operations, privacy, release processes

| ID | Status | Slice, detailed acceptance requirements | Gate / evidence |
|---|---|---|---|
| OPS-01 | PARTIAL | Wagtail staff dashboard and operational queues: accurate catalogue, editorial, enquiry, viewings, orders, refunds and payment uncertainty counts, permission scoping, record-level actions and responsive list/detail forms. | Existing ops views and tests; full UAT pending. |
| OPS-02 | TODO | Add deploy status readout, latest verified artifact SHA, migration state and backup freshness to a **private** staff/system readiness surface (not public). No secrets, internal paths or identifiers in public HTML. | Access control and observability tests. |
| OPS-03 | TODO | End-to-end reconciliation drill for pending, paid, cancelled, fulfilled, refunded, disputed and uncertain payment stock. Record audit events and compare order/subtotals, reservations and refund totals under concurrency. | Use synthetic data, never initiate real merchant calls without sign-off. |
| OPS-04 | PARTIAL | **Backup/service/disk monitoring:** live PostgreSQL isolated restore passed; new original-media/legacy archive SHA256-verified and bytewise restored; upgraded weekly source backup script installed exactly from master and scheduled job produced a successful new DB dump. Shared disk 92% used. Remaining: **independent encrypted offsite copy**, offsite restore, monitoring/alert certification and full source-release recovery. | PR #19 merged, file SHA and status in `docs/EXECUTION_CHECKPOINT.md`; 27 Nov 2026. |
| OPS-07 | PARTIAL | **Staff-only artwork-media restore readiness:** nine-card private staff dashboard is now live and confirms a fresh checksum-paired archive plus isolated bytewise restore marker. Media gate regression 12/12 passed. Remaining: deploy latest application as one verified artifact with green GitHub CI, test historical failure/recovery and offsite DR. | PR #19 merged, exact GitHub source hotfixed, live `readiness_snapshot()` media ready and `/healthz/` HTTP 200. |
| OPS-05 | TODO | Finish migration redirects (apex and www), canonical links, OG brand artwork exclusion, XML sitemaps, robots, structured data, Search Console submit plan; check real visitor URLs and Cloudflare/origin 301 consistency. | Staff-approved canonical URLs; no false event facts. |
| OPS-06 | PARTIAL | **Runtime/code release preparation:** latest exact GitHub master runtime archive passed 1,160 per-file SHA256 safety checks and isolated staging/Django check; private `var/`, `media/`, env, DB were excluded. Existing public HTTP, watermark protection and targeted browser tests passed; rollout, service rollback and migration-aware restore require CI budget restoration and exact-SHA GitHub artifacts. | Manual staging 28 Nov 2026 SHA `9de942b06eaa31c39c53066456f98dceb5b7f346`; not a full GitHub-hosted Actions job. |

## P2 — Enhancements after launch gates

| ID | Status | Slice and acceptance |
|---|---|---|
| P2-01 | TODO | Curated exhibitions, grouped artist profiles and genuine editorial storytelling with verified images, labels, responsive presentations and no unwatermarked artwork masters. |
| P2-02 | TODO | Saved collections, staff-approved bespoke commission and private-viewing workflows, reminders and verified customer communications. |
| P2-03 | TODO | Performance budgets for mobile images/CSS/JS, caching, Core Web Vitals, graceful fallback on unstable networks. |
| P2-04 | TODO | Inventory and enquiry analytics with privacy-safe export, refund and payment audit trail, staff roles and evidence-driven reporting. |
| P2-05 | TODO | PWA enhancements only where beneficial; current requirement is a highly responsive web storefront, not an assumed native app. |

## Immediate next actions

1. **When GitHub billing unblocks:** rerun the current `master` pipeline and PR #13; require both full green CI jobs, then stage/verify a release candidate, rehearse rollback, reconcile uncommitted live hotfix and deploy code/hashed static with a backup.
2. **While CI is externally blocked:** continue safe, bounded P1 improvements with independent tests in private PRs; no unsupervised mass production changes. Validate snapshots, mobile behaviour and potential wall-photo loading race.
3. Request independent original-source catalogue facts and Padiki-specific merchant, sender and refund approval only when necessary; do not infer them.
4. Keep the latest checkpoint and this file synchronized after each verified slice; report exact deployment status and open blocker honestly.
