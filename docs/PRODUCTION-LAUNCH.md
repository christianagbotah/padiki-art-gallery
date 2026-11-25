# Padiki Art Gallery — final production launch checklist

This checklist applies to https://padikiartgallery.com/ (Django 5.2 / Wagtail 8.1). It is not evidence that missing merchant accounts, artwork facts, or real-money transactions are complete.

## 1. Safe release from one canonical directory

- Repository: christianagbotah/padiki-art-gallery, release branch: master.
- Canonical VPS directory: /home/lightworld/webapps/padiki-wagtail.
- Review all local uncommitted files before any merge or deployment. Never discard or stash blindly.
- Read-only preflight: bash scripts/padiki-release.sh --check. This verifies clean master, exact origin commit and green GitHub CI.
- Following approved PR merge and reconciliation: bash scripts/padiki-release.sh --deploy, executed by the authorized VPS administrator. This backs up PostgreSQL, verifies the backup contents, runs Django checks/migrations/static files, restarts Wagtail and tests live HTTPS pages.
- No automatic rollback after schema migration. If smoke checks fail, preserve backup and coordinate a schema-aware recovery.
- Required services: padiki-wagtail.service, padiki-wagtail-pg.service, padiki-wagtail-reconcile.timer, padiki-wagtail-backup.timer.
- Required public health: /healthz/ and /sitemap.xml return 200.
- **Canonical-host migration gate:** Check both https://padikiartgallery.com/ and https://www.padikiartgallery.com/ in a real browser and via HTTPS HEAD/GET. The www host must permanently redirect (301) to the apex, preserving path/query where appropriate. Google-indexed WordPress snippets for www may be stale; they are not proof of present routing. Check Cloudflare DNS/redirect rules, origin routing and TLS. Django middleware can redirect a www request only if that request reaches Wagtail; it cannot replace a redirect on an unrelated legacy WordPress server. Avoid redirect loops.
- Check all legacy WordPress post URLs under www as well as apex after routing changes, including 301 to their corresponding new journal or artwork page. Submit the canonical sitemap to Search Console after verified redirects; never delete old content solely because of stale snippets.

## 2. Original artwork records and honest archives

- Staff readiness dashboard: /ops/readiness/.
- Artwork content checklist: /ops/catalogue/; verified metadata intake: /ops/catalogue/intake/.
- Journal and event quality desk: /ops/editorial/ after approved release.
- Last audited inventory: 49 image-backed works, 11 listed for sale, 38 for display only. Validate artist attribution, creation date, description, media, measurements, prices, inventory and provenance from primary records; do not infer from photographs.
- There are 60 published Journal articles, including 32 photo-only historic posts. Do not invent historical text, quotes, dates or captions.
- Five legacy EventPages have no verified date. Older appearances must stay in the historical archive and never be promoted as upcoming.
- Authorized editors can use Wagtail's front-end edit bar and Gallery Operations menu after release.

## 3. Payment credentials — Padiki's own merchant

Never copy Hubtel, Paystack or Flutterwave credentials from another Lightworld client. Store gallery-approved secrets privately in the existing protected production environment, not in GitHub, HTML, screenshots or tickets.

| Gateway | Existing production settings when enabled |
| --- | --- |
| Hubtel | PADIKI_HUBTEL_API_ID, PADIKI_HUBTEL_API_KEY, PADIKI_HUBTEL_COLLECTION_ACCOUNT, PADIKI_HUBTEL_LIVE_ENABLED |
| Paystack | PADIKI_PAYSTACK_SECRET_KEY, PADIKI_PAYSTACK_WEBHOOK_SECRET, PADIKI_PAYSTACK_LIVE_ENABLED |
| Flutterwave | PADIKI_FLUTTERWAVE_SECRET_KEY, PADIKI_FLUTTERWAVE_WEBHOOK_HASH, PADIKI_FLUTTERWAVE_LIVE_ENABLED |
| Refund approval | PADIKI_HUBTEL_REFUND_ENABLED, PADIKI_PAYSTACK_REFUND_ENABLED, PADIKI_FLUTTERWAVE_REFUND_ENABLED (separate switches) |

Known routes in padiki/urls.py include:
- Hubtel callback: https://padikiartgallery.com/payments/hubtel/callback/
- Paystack webhook: https://padikiartgallery.com/payments/paystack/webhook/
- Flutterwave webhook: https://padikiartgallery.com/payments/flutterwave/webhook/

Validate currently implemented signature, webhook and callback requirements against the specific merchant account before external registration. Activate one verified gateway at a time, and leave other switches off until tested.

**Real-money sign-off:** explicitly approved small transaction; payment status verified independently from the provider; order and line reference matching; stock decremented only after verified settlement; duplicate callbacks safely idempotent; correct status shown to customer and staff; refunds tested separately with staff authorization and reconciliation. Automated unit tests alone do not certify live commerce.

## 4. Email and transactional SMS

SMTP settings: PADIKI_SMTP_HOST, PADIKI_SMTP_PORT, PADIKI_SMTP_TLS, PADIKI_SMTP_USER, PADIKI_SMTP_PASSWORD, PADIKI_FROM_EMAIL. Verify sender domain authentication and actual delivery for account verification, password reset, checkout, and enquiries.

Hubtel SMS settings: PADIKI_HUBTEL_SMS_CLIENT_ID, PADIKI_HUBTEL_SMS_CLIENT_SECRET, PADIKI_HUBTEL_SMS_SENDER, PADIKI_HUBTEL_SMS_ENABLED. Verify sender registration and delivery to a consented Ghana recipient. Many SMS gateways fail to preserve the Ghana cedi glyph; use GHS or GHC **in SMS only** if required by provider encoding. Website prices stay formatted with **₵**.

If SMTP, SMS or merchant credentials are missing, keep the related feature disabled; never claim messages or payments succeeded without independent confirmation.

## 5. Mobile, SEO and privacy acceptance

Check public pages on actual phones and desktops: /, /artworks/, /shop/, /collections/, /journal/, /events/, /exhibitions/, /contact/, and sample product/story pages. Check touch targets, responsive filters, checkout inputs, focus states, and forms. Validate sitemap and canonical URLs.

All original artwork previews must remain watermarked, including Paint-A-Thon painting photos. Portraits and genuine event/news photographs remain unwatermarked. Public originals must not bypass the protected image gateway.

Anonymous visitors must be redirected to login for /ops/readiness/, /ops/catalogue/, and /ops/editorial/. Staff permissions must prevent unauthorized access to collector enquiries, payment details, and refund operations.

## 6. Commercial launch declaration

Commercial readiness requires recorded staff-approved catalogue facts, signed merchant credentials, live checkout/refund validation, email and SMS delivery, backup freshness, successful GitHub CI, a clean release, and production smoke tests. A functioning public gallery is **not** equivalent to fully activated commercial checkout.

## Editorial SEO completion workflow (24 November 2026)

The staff-only `/ops/editorial/?focus=no_seo` filter now lists published Journal and Event pages missing a Wagtail `search_description`. Its CSV export includes a **Has SEO description** column, with a direct Wagtail edit link for each record. The launch desk excludes the internal Wagtail tree root from counts of public pages missing SEO content and links directly to this filter.

Review historical archives against original source records before writing search descriptions. Do not infer event dates, venues, artist statements, painting provenance or other facts from titles alone. The filter never edits records, sends messages or initiates payments; a default public meta-description is not the same as a curator-approved Wagtail SEO description.

## Mobile collector-request UX and privacy (24 November 2026)

The five mobile quick-navigation links (Home, Explore, Saved, Visit, Bag) now occupy five equal columns rather than overflowing a four-column grid. The artwork request form displays two accessible collection/delivery choices; JavaScript progressively reveals the delivery address only when delivery is selected, while the server always validates it independently. A pickup request clears any leftover address before persistence. Checkout responses include private, no-store and noindex headers to protect collector details and validation errors. Client-side submit feedback is informational; no money is collected until staff confirmation and explicitly enabled hosted checkout.

Regression coverage: `gallery.test_checkout_experience`, `gallery.test_collector_bag`, and `gallery.test_navigation_active`. Neither merchant credentials nor unverified catalogue details are altered by these changes.

## Native CMS action queue for staff (24 November 2026)

The Wagtail `/admin/` homepage displays a permission-scoped, read-only **Your gallery action queue** panel. Authorized finance staff see pending purchase requests, refunds awaiting review/provider confirmation, and uncertain hosted checkout initiations older than one hour. Enquiry staff see new collector enquiries and follow-ups due. Catalogue editors see sale-listed artworks with missing recorded facts; Wagtail editorial editors see missing published journal summaries and editorial SEO descriptions. Every count links to the corresponding already-protected operations worklist. Only sections permitted by the server-side role checks are computed and shown; no customer names, contact details, transaction IDs or secrets are embedded. Counts are live per page request and represent tasks, not sales, income or distinct collectors. This is useful while customer email/SMS gateways await Padiki-specific configuration.

Code and regression coverage: `gallery/staff_action_queue.py`, Wagtail hook `construct_homepage_panels`, `gallery/test_staff_action_queue.py`; no schema changes or merchant activation. The panel never sends notifications, changes orders, captures payments, or authorizes refunds.

## Sale-price validation and safe public availability (24 November 2026)

The gallery has verified positive regular prices, primary artwork images and stock counts across the current 11 sale-listed works; no such invalid offer was present at this check. Future negative/zero asking prices or promotional prices now fail closed: the `Artwork.selling_price` property returns no purchasable offer, `can_buy` is false, Wagtail model validation reports the affected field, and the public artwork card/detail labels communicate that the gallery must confirm pricing instead of falsely claiming a collector reservation. The shop price range and `Available to acquire` filters exclude invalid offers using the same effective price rules. The private catalogue desk flags non-positive prices, and the Wagtail staff homepage separates factual content tasks from sale setup concerns with links to the respective protected filtered worklists. Existing verified positive regular and special prices, reservation rules, and payment verification are not changed.

Regression coverage: `gallery/test_artwork_pricing_safety.py`, catalogue/cart/readiness tests, and `gallery/test_staff_action_queue.py`. These changes require no database migration and do not activate payment gateways or alter product records.

## Private guest order recovery (24 November 2026)

Guest checkout confirmation now offers a private **Save your order link** control with an accessible Copy button, selectable text fallback, and clear warnings to keep the link confidential. This reuses the existing HMAC/timestamp-signed 30-day order-access URLs; it never creates a new payment, extends a link from the signed-access page, or writes tokens to the database. The original order reference alone still cannot fetch order details without the authorized checkout session. The signed URL supports order status, and only an approved order may later expose hosted provider payment options. When Padiki-specific SMTP is enabled, the customer acknowledgment email includes their private link and expressly says the request is not a payment confirmation; gallery notification remains separate. Both session and signed order responses are private/no-store, noindex and `Referrer-Policy: no-referrer`; canonical/OG URL tags do not replicate the bearer token. Mobile and keyboard flows use custom inline copy feedback, never native alert boxes.

Regression coverage: `gallery/test_order_link_keeper.py` alongside customer payment recovery and checkout experience tests. No merchant credentials, new payment, schema migration or production customer record changes are required.

## Curated parent-child primary navigation (24 November 2026)

The site header now keeps **Art Gallery**, **Shop Art**, and **My Gallery** directly visible and groups the remaining public destinations into native, accessible disclosure controls: **Discover** (Collections, Viewing Rooms, Art Finder), **Stories** (Our Story, Journal, Events), and **Connect** (Viewings, Commission, Contact). A separate **Staff** dropdown only renders for the matching authorized catalogue, enquiry, or finance users, maintaining the existing per-link permission restrictions. The desktop menu supports pointer hover, click, keyboard focus, Tab and Escape; on mobile the same disclosures become full-width accordions with touch-sized child links and scrollable navigation. The five-item bottom navigation remains unchanged. Each route displays only one `aria-current="page"` link and highlights its parent. No content URLs or database records changed.

Source: `padiki/templates/base.html`, `padiki/static/css/site-navigation.css`, `padiki/static/js/site-navigation.js`. Regression tests in `gallery/test_navigation_active.py` include active nested links, category grouping, public/private permission visibility and prior desktop/mobile navigation behavior.

## Verified editorial metadata worksheet (25 November 2026)

The private editorial worklist now links to **Prepare verified metadata drafts** at `/ops/editorial/worksheet/`. A role-restricted CSV template includes current published journal/event records, stable page IDs, Wagtail version markers, short original-source excerpts, existing summaries and existing SEO descriptions. Editors may fill **only missing summaries (30–600 characters)** and **missing search descriptions (50–160 characters)** with content independently checked against original sources. This does not invent historical dates, artist biographies, artwork descriptions, product data, or payment information.

The uploaded UTF-8 CSV is bounded (180 KB / 150 rows), accepts only the exact headers, protects exported spreadsheet values against formula injection, verifies every editor's actual Wagtail page permissions, rejects existing copy overwrites and pages with unpublished drafts, and previews the proposed content without saving it. A **15-minute timestamp-signed preview** belongs to its authenticated editor; changes are checked again inside an atomic transaction under page locks before an explicit source attestation and typed **SAVE EDITORIAL DRAFTS** confirmation. The operation creates native **Wagtail revision drafts**, not public publications. Each page must be independently checked and published in Wagtail; reusing a token fails once a draft or revised page makes the version stale. Private responses are no-store/noindex; no migration or merchant keys are needed.

See `home/editorial_intake.py`, `home/templates/home/editorial_intake.html`, `padiki/static/css/editorial-intake.css` and regression tests `home/test_editorial_intake.py`.

## Recovery, public-image and responsive acceptance hardening (25 November 2026)

- The production database was successfully restored into a **separate, temporary PostgreSQL database** from the newest archive, verified for the artwork/page/journal/order tables, and dropped. The database was not overwritten; follow-up confirmation found no remaining rehearsal database. Re-run `bash scripts/padiki-restore-rehearsal.sh --check` for read-only preflight or `--verify` for a controlled isolated restore rehearsal. Only after successful restore, schema checks and verified cleanup is a private, non-secret status marker written to `var/restore-rehearsal.json`. The protected `/ops/readiness/` dashboard includes an independent disaster recovery card, which expires after 30 days. Do not imply a backup is restorable based only on file presence.
- A read-only, reproducible Chromium accessibility/layout smoke tool lives in `scripts/padiki-browser-acceptance.mjs`. It verifies desktop/tablet/mobile 1440/900/390/360px widths, canonical links, basic page structure, visible eager-image failures, and mobile group navigation across public pages and representative artwork/journal details. It does **not** conduct purchases, send enquiries, alter data or claim full accessibility certification.
- Real-browser testing identified a 900px tablet overflow on the **Shop Art** page caused by an artwork card price stretching past its card grid cell. The narrow tablet card now stacks title and price, allows a natural wrap for long values, and preserves full-price readability without clipping. The responsive QA suite must pass after deployment.
- The existing public image security acceptance check confirms original files remain denied, protected watermarked previews render, and the Cloudflare legacy image matches the protected origin; screenshots cannot be blocked reliably by browsers and are not claimed as such.
- Outstanding requirements that still need real-world verification: the owner must provide truthful artwork measurements/mediums/dates/descriptions (11 sale-listed works), validate missing photo-only journal summaries (32), and approve event SEO text (five public pages). Gallery SMTP and merchant-specific SMS/payment/refund keys and independently observed provider deliveries, settlements and refund confirmations are still required. Never generate personal facts or enable payment switches just to clear a dashboard card.

## Purchase-request quantity and independent-payment verification hardening (25 November 2026)

- Shopping bag rows may show an **adjusted** quantity when the available stock falls below the original request. The public bag now blocks the purchase-request button until the collector explicitly confirms the smaller quantity using the existing per-artwork **Update** form. Both `GET /checkout/` and `POST /checkout/` fail closed if any saved quantity remains higher than current stock. No partial order is silently created, no selection is lost, and stock changes are rechecked under row locks at actual order creation. The existing clearly disclosed exclusion of **entirely unavailable/held artwork** from the purchasable subtotal is preserved.
- The lead/acquisition desk, packing/dispatch state transitions, and financial reporting no longer treat a payment status string alone as verified settlement. The shared payment-evidence check requires a `paid` attempt, a non-null independent `verified_at` marker, and **exactly the gallery-approved checkout total**. For delivery this is the original artwork subtotal **plus the staff-approved shipping quote**; an empty/missing quote, underpayment or overpayment does not qualify.
- Fulfilment also checks that persisted order lines sum exactly to the order's recorded artwork subtotal. A collection or delivery dispatch may not be authorised solely by an unverified status field, and a valid paid-delivery enquiry can be linked to a verified acquisition without incorrectly rejecting shipping-inclusive payments. Finance dashboard counting requires independent payment verification.
- Dedicated regression tests cover changing stock, explicit confirmation, stale checkout prevention, reserved art exclusions, unverified finance amounts, exact paid totals for pickup and delivery, and staff conversion/dispatch permissions. These changes **do not** activate payment providers or process live money; remaining owner requirements stay documented.

## Strict financial dashboard and export reconciliation (25 November 2026)

- The private sales insights dashboard and finance CSV now use the same **exact approved checkout total** verifier as fulfilment and enquiry acquisition conversion. A manually labelled `paid` payment with no independent `verified_at`, an underpayment or overpayment, or a delivery payment lacking an approved shipping quote does **not** count as verified revenue.
- Each order is counted at most once as an artwork acquisition even if erroneous duplicate `paid` attempts are present. The verified total, daily 14-day sales bars, top-acquired artworks, converted enquiry counts, and finance CSV all share the same eligible order set. Refunds remain a separate financial metric; already-refunded orders are excluded from active acquisition totals.
- Queries prefetch payment attempts and select the optional fulfilment record to avoid per-order database queries on the private dashboard and CSV. CSV exports stay staff-permission-restricted, private/no-store and do not disclose customer email addresses.
- Regression tests: `gallery.test_verified_financial_reporting`. Synthetic test payment attempts are created only in an isolated test database; no production financial records are amended, no providers are enabled and no sales are fabricated.

## Collector payment-evidence consistency hardening (25 November 2026)

- Authenticity certificate **issuance** and private **PDF download** now require a paid/fulfilled order backed by a provider-verified paid attempt for the exact approved total, including shipping where applicable. A manually set payment status, missing verification timestamp, or amount mismatch must not issue or release authenticity documentation. An already signed certificate's public provenance verification remains independently verifiable, but it is not proof of payment.
- SMS settlement receipts are only queued and dispatched when the same exact, independently verified total is present. The SMS's displayed amount comes from that matching attempt, never from an arbitrary latest paid-looking row. No SMS is sent on simulated wrong-amount/unverified states.
- The private collector order page shows **payment evidence under review** instead of a payment receipt whenever a paid/fulfilled order lacks corresponding independent settlement proof; private certificate links, refund-request controls and recorded fulfilment display are withheld in that state. The authenticated payment-status POST does not claim a manually labelled paid order was verified. No customer data is disclosed by provider-reference-only access.
- Hubtel/Paystack/Flutterwave reconciliation idempotency checks no longer accept an already-paid row lacking verified exact-amount evidence. No duplicate provider initiation or automatic live provider activation has been added.
- The collector, payment-recovery and SMS regressions test these negative paths and the valid evidence path using isolated test records and mocked provider calls. Never treat an in-memory provider response as real-world merchant certification.

## Live-certification distinction and public social-sharing previews (25 November 2026)

- Staff-only `/ops/readiness/` now distinguishes **enabled/configured** gateway, refund, SMTP and SMS integration from independently verified commercial operation. A setting or API credential alone cannot turn an integration green: configured integrations display **Configured · test pending** and retain the explicit real provider-transaction/delivery sign-off requirement. Nothing here sends money, SMS or email.
- Verified acquisition count in launch readiness uses the exact same approved-order-total and independent verification predicate as the private finance dashboard. A forged `paid` status, underpayment, mismatched delivery total or refunded order no longer increases that count.
- The sale-listed artwork checklist treats whitespace-only descriptions, medium, dimensions and creation periods as missing and rejects zero, negative, or non-discounted special prices. This changes no original catalogue data, images, dates or artists.
- The seven primary public discovery indexes (shop, full artwork archive, collections, viewing rooms, art finder, journal and events) now include a 1200×630 social preview and social-image metadata. The card is built exclusively from Padiki's official logo, not original artwork images, visitor photos or private assets. Artwork detail pages retain separately protected artwork rendition previews.
- The social card source can be rebuilt after a brand-mark change with `.venv/bin/python scripts/build_social_card.py`. `gallery.test_launch_readiness` and `gallery.test_social_discovery_preview` cover the permission gates, factual counts, noindex retention, image dimensions and seven index routes.

- Journal summaries, event SEO descriptions and site-wide Wagtail SEO descriptions now also count whitespace-only migrated content as missing; a space or tab does not qualify as a verified publication summary. The source records remain unchanged for staff to approve.

## Browser-first artist-verified catalogue completion (25 November 2026)

- Authenticated staff with `gallery.change_artwork` may now complete missing factual details on individual sale-listed artworks without downloading and re-uploading a CSV. The `/ops/catalogue/intake/` page lists only incomplete sale-listed works, with protected thumbnails and collapsible, responsive forms for their genuinely missing description, medium, measured dimensions, and creation year.
- **Preview then confirm** remains mandatory. Browser entry uses the exact same field validator, 15-minute user-bound signed preview, optimistic row version checks, database row lock, idempotent batch UUID, explicit checkbox and confirmation phrase, and permanent actor-attributed audit as existing CSV intake. Preview makes no writes; only the explicit apply step changes content.
- Fields already on record remain immutable through intake; corrections to existing artist facts still require Wagtail editing. Browser POST values for price, artist, image, edition, inventory or fulfilment are never accepted as editable data, so this workflow cannot change commerce or provenance.
- Legacy whitespace-only missing facts now become fillable after a verified human review, matching the readiness audit. Existing nonblank information cannot be silently overwritten.
- The spreadsheet bulk workflow, source attestation, and history page remain available without changes to their URLs or permissions. Tests cover private access, real preview/no-write, apply, replay, version conflict, another user, fake price payload, invalid measured dimensions/year, and whitespace migration.

## Browser-first verified journal and event drafts (25 November 2026)

- The private editorial worksheet at `/ops/editorial/worksheet/#quick-editorial` now supports direct, one-page-at-a-time browser editing of missing journal summaries (30–600 characters) and SEO descriptions (50–160 characters). No CSV export/import is necessary for these entries, although the original signed bulk worksheet remains available.
- Staff can review a sanitized excerpt of the **existing published source** where it exists, or a warning that no written source is available. This excerpt is context, **not independently authenticated evidence**; an editor must confirm facts before submission. The interface neither fills missing details with AI nor fabricates dates, places, artist statements, quotations or metadata.
- Browser POSTs use server-authoritative page IDs, page kinds and titles; the only accepted editable fields are missing `summary` and `search_description`. All proposals are passed into the existing field validator, page permission checks, no-unpublished-work guard, signed 15-minute preview, Wagtail version checks and atomic draft-save pipeline. Arbitrary posted venue, dates, titles, images and body content are ignored.
- A preview has no database-writing effects. After explicit verification and typed confirmation, Wagtail creates **draft revisions only**, retaining the public page, its body, existing text, media, event details and publication state. A second editorial action in Wagtail is necessary to publish. Stale revisions, already drafted pages, other editors, restricted pages, and existing copy overwrites fail closed.
- The list excludes records lacking editing permission, with unfinished Wagtail drafts, and with complete metadata. The editorial desk links directly to this mobile-responsive browser intake. Regression tests cover queue visibility, public data immutability, signed preview, draft-only save, event SEO, existing-copy preservation, arbitrary fields, stale and cross-editor submission and input sanitization.

## Atomic artwork-hold gate and hosted checkout URL validation (25 November 2026)

- Every new Hubtel Online Checkout, Paystack, or Flutterwave initiation now obtains an order/attempt lock, then checks the physical artworks under consistently ordered row locks **before** the durable external-post claim can commit. New provider sessions are refused when artwork lines, their active reserved quantities, the original's sale state, the current stock, or competing hold capacity are no longer valid. This closes the expiry race between preliminary public order-page checks and actual merchant initiation. An expired order can be reserved by a different collector, but the first order cannot then submit payment for the reassigned original.
- Previously initiated or uncertain provider checkout claims deliberately retain the same protective reservation across its visible expiry, until independent reconciliation or manual review. The system never retries an ambiguous merchant initiation automatically, nor calls the provider after a final invalid reservation gate.
- Hosted checkout redirects are validated through one shared, exact HTTPS hostname allowlist for Hubtel, Paystack and Flutterwave; disallowed explicit ports (including non-standard and explicit :443), user-info credentials, CR/LF/control characters, backslashes, fragments, malformed URLs and unrecognised hosts are blocked. The same validation applies when resuming a stored initiated checkout, not just when accepting the initial provider response.
- A source-authoritative provider verification is still the only basis for an actual paid order. This guard is pre-payment prevention, not a claim that post-payment inventory incidents can never occur. Provider credentials remain disabled until Padiki-specific merchant sign-off and test charges/refunds.
- Regression cases simulate expired/unreserved/released holds, an original reassigned to another buyer, overlapping legacy holds, claimed payment expiry preservation, altered saved redirects, malformed hosted URLs, and payment initiation that must never send an external API request on failed prerequisites. All merchant APIs are mocked; no real charge, refund or SMS is sent.

## Authenticated payment with unavailable original — manual review controls (25 November 2026)

The last checkout-initiation claim verifies reservations *before* contacting an external provider. A previously submitted, already initiated payment may nevertheless be independently confirmed after an older/unreserved/corrupted artwork allocation or a stock change. **Provider-paid is a financial fact, not proof that the physical original is safely available to dispatch.**

- On independently verified settlement, lock the order and payment attempt, then lock every original in ascending artwork ID order. Validate all order lines, live reservation ownership/quantity/state, actual stock and competing reservations before decrementing **any** painting. Valid orders consume each hold and decrement exact stock once; repeated callbacks remain idempotent.
- When any allocation fails, record the verified full payment and create one durable `PaymentStockIncident` pointing to the specific order and provider payment. Keep physical inventory and existing holds unchanged across *all* lines; do not use `max(0, inventory-quantity)` to conceal an oversale. Log the incident code (not customer details). The record is intentionally not silently erasable or automatically resolved.
- **Finance Desk:** shows a prominent stock allocation exception with the original order and staff-only reason. The collector's private order page acknowledges that the payment is provider-verified but allocation, collection, shipping and ownership documentation require personal gallery review. Contact the collector directly. Verify the merchant statement and physical original, then determine an authorised provider refund if the painting cannot be supplied. Refund requests and provider status checks remain separate, audited workflows. Do not initiate a second checkout.
- Block all automatic normal-sale SMS receipts, certificate issuance / certificate PDF access, and fulfilment transitions for incident orders. Never convert a related enquiry to a completed artwork acquisition or count the order as verified artwork revenue. Continue to record the genuine provider payment in the finance desk for reconciliation and refund accountability.
- Real provider credentials are still disabled pending Padiki-specific merchant approval and supervised end-to-end certification. Tests simulate verified money without contacting actual payment, SMS or refund providers; cover normal settlement, retries, missing/released holds, oversold stock, concurrent reserved originals, missing art, all-or-nothing multi-art orders, customer disclosure and finance controls.
