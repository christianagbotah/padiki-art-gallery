# Padiki Art Gallery — Wagtail CMS

Public URL: https://padikiartgallery.com/
Admin: https://padikiartgallery.com/admin/
Project path on VPS: `/home/lightworld/webapps/padiki-wagtail`.

## Architecture

- Python 3.11, Django 5.2, Wagtail 8.1, Gunicorn, PostgreSQL 18 (dedicated port 55452)
- Gunicorn: `padiki-wagtail.service`, upstream `127.0.0.1:8146`
- Database: `padiki-wagtail-pg.service`
- Webuzo-managed nginx domain custom configuration: `/var/webuzo-data/nginx/custom/domains/padikiartgallery.com.conf`.
- `var/production.env` stores application secret, database credentials, and optional mail/Hubtel keys. Never commit or expose the file.
- Public WordPress installation remains in `/home/lightworld/websites/padikiartgallery`, preserved for rollback and legacy media.

## Content editing

Log in at `/admin/`. Use:

1. **Artworks** (Snippets) — add/edit original paintings, category, cover and detail photos, SKU, price/sale price in ₵, availability, quantity, and featured selection.
2. **Pages → Journal → Add Child Page → Article** — compose and publish posts, upload images, edit titles and search descriptions.
3. **Pages → Events → Add Child Page → Event** — add exhibition and workshop news.
4. **Settings → Gallery Settings** — edit the hero copy, hero image, contact information, social accounts and footer.
5. **Orders / Order Lines / Payment Attempts** (Snippets) — review order requests, line items and payment confirmations. The gallery must confirm availability before initiating payment.
6. **Enquiries** (Snippets) — messages from the public contact form.

Existing WordPress content was imported read-only from `lightworld_padiki_db`. Existing historical WooCommerce orders have **not** been migrated into the new order system.

## Payments

Checkout is currently a purchase request flow. It **does not charge customers** until the merchant's own Hubtel credentials and collection account are configured. The Hubtel Online Checkout adapter is built but needs **merchant-side integration and live end-to-end verification** before it can be treated as a production payment facility.

Set these variables **only in private** `var/production.env`:

- `PADIKI_HUBTEL_API_ID`
- `PADIKI_HUBTEL_API_KEY`
- `PADIKI_HUBTEL_COLLECTION_ACCOUNT`

Do not reuse another client's merchant credentials. Payment callbacks signal a server-to-server status lookup. Verified status and exact amounts are required before marking an order paid; never manually trust callback payloads.

Email notifications require `PADIKI_SMTP_HOST`, `PADIKI_SMTP_PORT`, `PADIKI_SMTP_TLS`, `PADIKI_SMTP_USER`, `PADIKI_SMTP_PASSWORD`, `PADIKI_FROM_EMAIL` and optionally `PADIKI_SHOP_EMAIL`.

## Backup & rollback

- Original WP database SQL backup: `/home/lightworld/backups/padiki-prewagtail-20261120/wordpress.sql.gz`
- Original WP Nginx custom vhost backup: `/home/lightworld/backups/padiki-prewagtail-20261120/nginx-webuzo-custom.conf`
- Wagtail daily PostgreSQL backups: `/home/lightworld/backups/padiki-wagtail/pg-*.dump`; weekly media.
- Services: `padiki-wagtail-backup.timer`, `padiki-wagtail-reconcile.timer`.

To roll back safely, first inspect current domain config and take an up-to-date new database backup. Restore the saved Webuzo Nginx custom domain configuration to the same path, verify `nginx -t` and execute `nginx -s reload`. Re-enable the legacy PHP worker using `systemctl enable --now padiki-php83-fpm.service` (disabled after Wagtail cutover to save memory). Restore WordPress only after verifying compatibility (original WP files/database still in place).

## Verification

- `systemctl is-active padiki-wagtail padiki-wagtail-pg`
- `nginx -t`
- `set -a; . var/production.env; set +a; DJANGO_SETTINGS_MODULE=padiki.settings.production .venv/bin/python manage.py check`
- `PADIKI_SECRET_KEY=isolated-testing DJANGO_SETTINGS_MODULE=padiki.settings.production .venv/bin/python manage.py test gallery.tests --noinput`
- Smoke check `/ `, `/shop/`, `/journal/`, `/events/`, `/admin/login/`, `/sitemap.xml`, image files and mobile widths.

## Artwork-only copyright protection (updated 20 November 2026)

- Wagtail gallery artworks and detail images, plus recognized legacy WordPress artwork files, receive **server-embedded repeating watermarks** and a copyright strip. Art previews are downscaled to no more than 1,200 × 1,200 and compressed.
- **People, the founder Sharon Dede Padi's portrait, gallery interior, news, article and event photographs do not get watermarked** (unless an image is also linked as a catalogued original artwork). Clean editorial previews are displayed up to 1,600 × 1,600. The currently published homepage section “Art with roots. Stories without borders.” displays the founder portrait cleanly.
- New Wagtail preview URLs use `/art-preview-v2/images/...`; old `/media` direct static access is denied, anonymous original Wagtail images are forbidden, and private original files remain available only to authenticated CMS staff. Legacy WordPress image URLs now use the classification gateway too.
- Print CSS and JS only restrict artwork captures, not people/journal/event photographs; no browser can reliably prevent operating system screenshots or photography of a screen. The critical copyright control is the watermarked public artwork pixels.
- Protected derived cache under `media/_watermarked_public` is disposable; do not delete Wagtail originals. Only an internal Nginx X-Accel endpoint can serve this cache.
- **Cloudflare edge validation (20 November 2026):** The former stale image was refreshed. `scripts/verify_public_image_security.sh` now passes. A follow-up `scripts/audit_legacy_art_cdn.py` compared all 11 recognised historical painting-image files: 11 matched VPS-origin watermarked bytes, 0 stale. If an old unwatermarked edge copy reappears, purge Padiki's Cloudflare zone cache and rerun both checks; do not assume older cache assets are permanently eliminated.

## Hubtel hosted checkout and refunds (merchant activation required)

The following implementation follows the owner-provided Hubtel documentation dated 12 October 2026. **Never reuse Variety Groceries merchant credentials** for Padiki. Transactions, refunds, SMS and notification email must use Padiki-approved credentials.

### Hosted sales

1. Buyer selects painting, adds it to the collection bag and submits a purchase request (no charge).
2. Gallery staff sign into Wagtail and open `/ops/finance/` to confirm available artwork; payment links are only offered after explicit confirmation.
3. Once activated and configured, Hubtel hosted checkout initiates at `https://payproxyapi.hubtel.com/items/initiate`, returns hosted `https://pay.hubtel.com/...` destination, using `clientReference`, `checkoutUrl`, `checkoutId`, `callbackUrl`, `returnUrl`, `cancellationUrl`, etc.
4. Neither callbacks nor browser success URLs mark an order paid. The app independently queries `https://api-txnstatus.hubtel.com/transactions/{Collection_Account_Number}/status?clientReference=...` and verifies amount, currency, reference and status before marking paid or changing stock, idempotently. Five-minute reconciliation timer exists. The collection account's status-check API must whitelist the VPS public IP first.
5. Signed, expiring customer payment links allow confirmed customers to reach their order and payment button without sharing user accounts; page prevents public indexing and caching. Email dispatch requires Padiki SMTP configuration.

### Refunds

- Restricted authenticated staff finance desk: `/ops/finance/`. One full Mobile Money refund only, tied to the verified payment and original Hubtel **OrderId**. CheckoutId, TransactionId and OrderId are different fields; don't invent a substitute OrderId. The verified status payload may not include `orderId`: in that case staff must enter the exact merchant OrderId after verifying it in Hubtel.
- Automatically block refunds below ₵1, after the documented 45-day MoMo refund period, for unverified payments, or for non-Mobile Money payment methods. Card refunds require merchant/provider manual handling.
- Initiation uses `POST https://refund-api.hubtel.com/refund/{Collection_Account_Number}/order/{orderId}` with a Padiki-specific callback URL. Hubtel may respond `0001` pending (not refunded yet), `4515` already processing, or error codes. Unknown outcomes are never blindly retried.
- The refund is only marked verified once the authenticated Hubtel status API confirms `Refunded` for the original payment and amount. Audit events and state changes are idempotent. Art stock is **never automatically restocked** until the gallery inspects a returned original.
- Customers submit refund enquiries from their signed order page; the gallery reviews them, and the enquiry itself does not move money.

### Credentials and activation

Set **only in the secured VPS `var/production.env`** (never in source control):

- `PADIKI_HUBTEL_API_ID` — merchant-specific sales API ID
- `PADIKI_HUBTEL_API_KEY` — merchant-specific API key
- `PADIKI_HUBTEL_COLLECTION_ACCOUNT` — Padiki collection account
- `PADIKI_HUBTEL_LIVE_ENABLED=1` — explicit opt-in **after a real charge and status-check validation**
- `PADIKI_HUBTEL_REFUND_ENABLED=1` — separate opt-in **after validating refund permissions, original Hubtel OrderId and provider callbacks**

**The flags remain off by default, and neither live charge nor refund is activated.** Hubtel status and refund endpoints require a whitelisted VPS IP. Confirm payment account ownership and obtain merchant approval before allowing the money-moving operations. Use a small, expressly authorised live payment and refund test. Online payment pages must never expose merchant API keys.

## Premium responsive experience, mobile install and SEO

- Full mobile-responsive homepage, shop, category browsing, individual artwork pages, artist bio, journal/events, contact, cart and status. Touch-friendly fixed bottom dock on phones and sticky main nav; smooth image/section transitions respect `prefers-reduced-motion`.
- Installable PWA manifest and offline information page; service worker does **not** cache checkout, cart, account, payment, order, CMS or images. This is an **app-like installable website**, not a compiled Android/iOS native mobile package.
- SEO covers editorial metadata, canonicals, OG/social images, sitemap with artwork pages, ArtGallery/LocalBusiness identity, Product and BreadcrumbList schema, plus BlogPosting/event schema where factual data exists. Existing published articles have migrated descriptions improved in the Wagtail CMS.
- Static files use hashed Django ManifestStaticFilesStorage and require `manage.py collectstatic` **before running tests**; 23 isolated tests passed across orders, checkout verification, refunds, signed links, image protection and collector services.

## Production maintenance

- VPS: `systemctl is-active padiki-wagtail.service padiki-wagtail-pg.service`
- Code: `/home/lightworld/webapps/padiki-wagtail`
- Wagtail admin: `https://padikiartgallery.com/admin/login/`
- Finance desk: `https://padikiartgallery.com/ops/finance/` (staff with `gallery.change_order` permission)
- Run `PADIKI_DB_NAME='' PADIKI_SECRET_KEY='temporary-testing-key' DJANGO_SETTINGS_MODULE=padiki.settings.production .venv/bin/python manage.py test gallery.tests gallery.test_protection gallery.test_hubtel_refunds --noinput` from repo root; tests operate on isolated SQLite test database.
- `nginx -t` and `systemctl restart padiki-wagtail.service` after deployment. Do not alter unrelated VPS hosted applications or WordPress backups.

## Collector enhancements — 20 November 2026

### Digital wall preview
- Each artwork page links to `/preview-on-wall/<slug>/`. The viewer uses the existing protected, watermarked artwork rendition, never the original file.
- Responsive studio: draggable artwork; keyboard arrow-key positioning; artwork size and tilt controls; natural/black/no frame; cream/sand/grey/dark example walls; client-side JPEG/PNG/WebP photo chooser (12 MB limit).
- Personal wall photos use local browser object URLs and are never uploaded to Padiki. There is no generated high-resolution clean image or downloadable artwork. Visual scale is illustrative; buyers must check actual published artwork dimensions before purchasing.
- Native Android/iOS binaries and camera-based AR tracking are **not** included. The installable PWA remains the supported mobile platform.

### Artwork reservations
- Wagtail finance team confirms pending artwork requests. That creates a 48-hour per-order-line inventory reservation under an atomic database transaction with consistent artwork locks.
- Catalogues display available quantity after subtracting active reservations. The same original can no longer be confirmed for two buyers while one hold is active.
- If a Hubtel hosted checkout is initiated, the artwork remains held even after the timer expires, until payment is reconciled or staff review. This prevents accidentally offering the same original to another customer while a charge may be underway.
- Unpaid order cancellation releases reservations only after confirming there is no initiated or verified payment attempt. A refunded original is not automatically restocked.
- Gallery staff can renew a hold in the finance desk. These are order-level operational safeguards, not an automatic charge or guarantee of delivery.

### Provenance & authenticity
- Each artwork in Wagtail now includes editable artist name and edition details. A **Provenance** snippet permits staff to record dated creation/exhibition/condition entries. Only explicitly published provenance entries appear on public artwork detail pages.
- For a paid, independently verified one-of-one painting, finance staff can issue one `AuthenticityCertificate` per purchased artwork line. Issuance requires an image, artist name, medium, dimensions and signed-in staff permission; drafts, unpaid orders and refunds cannot self-issue certificates.
- On issue, the artwork metadata is snapshotted with a tamper-evident HMAC, a UUID verification address and an immutable-looking reference. Authorised staff can revoke with a reason; the public verification page shows any revocation.
- `/verify-artwork/<uuid>/` is a public, privacy-preserving status page: title, artist, medium, dimensions, year, gallery code and certificate validity. **Never display private buyer names, payment amounts, addresses, email or phone.**
- Customers retrieve premium one-page PDF certificates from their existing signed order page. PDF contains only a WATERMARKED painting preview and a QR code to verification. The document records the gallery's declaration and does not imply that the artist physically signed it, nor grant copyright or printing rights.
- Original image files remain private; QR verification uses the existing publicly accessible watermarked image route. Certificates are not automatically issued on checkout or from Wagtail editing.

### Fulfilment & shipping
- One `OrderFulfilment` record per paid order, with audited staff updates: preparing, ready for gallery pickup/collected OR dispatched/delivered. Invalid transitions are blocked.
- Delivery records may store courier, tracking code, HTTPS link, dispatch time, and a separate gallery quote. Delivery quotes are **not added to Hubtel's artwork subtotal** and are explicitly marked informational; real international shipping integration, insurance and separately charged shipping still require an approved carrier workflow.
- Order status becomes `fulfilled` only after documented collection or delivery, not merely when packed. Buyer receives status and tracking from a signed order page that is not indexed or cached.
- Commission requests, private collector accounts, automatic courier integration, multi-currency billing and live carrier rates remain future phases.

### Verification and safe deployment
- New tests: `gallery.test_collector`. Existing security, checkout, Hubtel and refund tests continue in the full suite.
- Production migration `gallery/migrations/0004_*.py` adds four related models without deleting existing records.
- Always run the dedicated Padiki PostgreSQL backup before migrating. Collect static files BEFORE Gunicorn reload because `CompressedManifestStaticFilesStorage` uses hashed manifests.
- Public image CDN verification is currently passing for all 11 known legacy artwork images (20 November 2026). Recheck after any CDN changes; purge the Padiki zone if mismatches appear.

## Collector membership, commissions and insights — 20 November 2026

- Public **My Gallery** and mobile **Saved** navigation; save or remove paintings using secure POST + CSRF. Anonymous favourites remain in session (50 max); logged-in favourites are stored uniquely per collector.
- Private collector dashboard: /collector/ with saved works, account-owned artwork orders, signed order-status links, commission history and status. Logged-in checkout must use the registered email.
- Registration /collector/join/, sign in /collector/sign-in/, verification /collector/activate/..., resend /collector/resend-verification/ and password reset /collector/reset-password/. Passwords are validated and email verification is mandatory. New accounts stay inactive until verified. Authentication is rate-limited by hashed visitor identifiers.
- **SMTP is currently not configured. Registration, resend and recovery fail closed**, rather than creating unusable accounts or logging live verification tokens. Configure Padiki's own SMTP in production.env, test real delivery, then verify the onboarding sequence. Never use another client's email credentials.
- Public /commission/ includes original paintings, portraits, murals and corporate/hospitality art, dimensions, colours, budgets, completion date, brief, secure reference URL and one optional image. Validated reference photos are resized and re-encoded to remove metadata; saved outside the public media directory at var/private_commissions with 0700 directory and 0600 file permissions.
- Staff use restricted /ops/commissions/ for review, stage approvals and recorded status transitions; /ops/commission-photo/... is staff-only. Wagtail direct status editing is read-only to preserve transition history. Enquiries do not initiate charges or guarantees. Submission attempts are rate-limited.
- Weekly secure media backups also include the private commission reference-photo directory when present. No uploads are served from public /media.
- Restricted /ops/insights/ financial dashboard: 7, 30, 90 or 365 days; verified payment value, verified refunds, order requests, collector accounts, custom commissions and popular saved or purchased works. Unpaid or pending orders are not recognised as revenue. Staff CSV export is available at /ops/insights/export/.
- Public /commission/ appears in sitemap with factual Service structured data. Private collector, finance, checkout and commission management URLs are noindex and bypass offline service-worker caching.
- Full isolated regression suite: **34/34 tests passed** across pre-existing checkout, Hubtel refund, image security, certificates, reservations and the new collector, commission and analytics features.
- Live Hubtel charging and refunds are still disabled pending Padiki merchant credentials, whitelisted VPS IP and explicitly authorised real-money acceptance testing. The mobile experience is an installable PWA, not a native app store binary.

## Collector profile and private commission follow-up (20 November 2026)

- Authenticated collectors can update their name, telephone, country, preferred contact channel and separately opt in to occasional marketing emails at `/collector/settings/`. Their verified email is read-only; any change of address will need separate secure email verification in a future phase. Phone/WhatsApp preferences require a telephone number. Marketing consent defaults to OFF and no mailing campaign is sent automatically.
- Collectors can update their account password from `/collector/change-password/`; the current password and Django password validators are required, and the authenticated session is retained after success.
- `/collector/export.json` provides an authenticated, private, no-store download of the owner's profile, wishlist, account-linked order summary and commission conversation history. It excludes payment-provider secrets and does not expose another customer's data. User-initiated deletion/retention decisions remain subject to the gallery's legal/privacy review, not automated deletion of financial records.
- Every commission now has a protected `/commission/case/<reference>/` timeline, original brief, stage and two-way conversation. Registered users only see their own cases. Anonymous clients can view a case **only while using the exact browser session that submitted it**; knowing the reference number alone is insufficient. After guest-to-account sign-in, a guest enquiry is linked to that collector only when the enquiry email matches their verified account email.
- Staff respond from `/ops/commissions/`, with internal gallery notes always separate from the collector-visible message thread. Case messages are plain-text, 10–2,000 characters, rate-limited, and stop once a commission is declined or completed. No third-party chat service or added recurring fee is required.
- Gallery staff may publish a non-binding **quotation** when a case moves from reviewing to quoted. It must have a positive amount in ₵, detailed scope and a 1–90 day validity date; each status transition remains audited. Quotation figures are **never recognised as sales and no Hubtel payment is initiated**. Separate client agreement, insurance, logistics and payments remain manual until approved.
- Commission update emails and new-message notifications are optional and sent only if Padiki SMTP is configured. They contain generic notices rather than the private message text. **SMTP is not configured at present, so customer email notifications, new account registration and recovery remain unavailable.** The client can still access a guest case from its original browser, or later from a verified collector account.
- Private profiles, case conversations, authentication and finance URLs are not indexed by search engines and are excluded from offline service-worker caching. Staff roles and logged-in customer ownership are checked on the server.

## Private gallery viewing appointments — 20 November 2026

### Visitor experience
- Public `/viewing/` offers **request-only** in-person appointments in Accra and private virtual artwork conversations. Visitors choose a preferred local Ghana date/time, optional artwork, 1–6 visitors and a short message. Minimum notice: from tomorrow; maximum: 120 days ahead. This is NOT a confirmed reservation or a declaration of gallery opening hours.
- Artwork detail pages link to a preselected viewing request. The header has **Viewings**, the footer offers a private-visit CTA, and the responsive mobile dock adds a fifth **Visit** tab.
- `/viewing/received/` displays a reference once in the submitting browser session and explicitly states the appointment awaits review. `/viewing/request/<reference>/` shows request status and permits session-authorised cancellation. No payments, deposits or stock reservations occur on viewing requests.
- Private appointment status is accessible to the logged-in owner or to a guest only in the same browser session that submitted the request. Reference numbers alone are not proof of identity. Upon collector login, guest viewing requests are linked to the verified owner only when the submitted email matches the collector email.
- A confirmed virtual viewing includes a staff-provided private HTTPS meeting URL; this is visible only to the authorised visitor and can also be included in an optional SMTP confirmation. In-person confirmations display the gallery address and any staff-provided visit instructions. Virtual viewings CANNOT be confirmed without a valid HTTPS meeting link.
- Phone is required so the gallery can contact visitors while SMTP remains unconfigured. Account and payment secrets are never present in public booking pages.

### Gallery operations
- Restricted `/ops/viewings/` is staff-only and checks `gallery.change_galleryviewingrequest`. Sort/filter by requested date and status; view contact information and selected painting; confirm/decline, mark completed or cancel with a reason.
- Appointments use independent audit event records. Approval changes the status only after a staff member confirms. A **single PostgreSQL row lock** serialises simultaneous approvals. A 90-minute exclusion window around already-confirmed starts prevents competing private appointments, including virtual vs in-person.
- Staff cannot approve past dates, complete future visits, or reopen closed appointments. Wagtail snippet status, date, link and customer fields are read-only, preventing accidental edits that bypass the audited workflow.
- The gallery controls actual availability; the public site does not invent or promise opening hours or immediate confirmation. Future improvements may add staff rota, room capacity and calendar integration with client approval.
- Gallery finance and sales intelligence link to the viewing operations desk; insights count requested viewings and those awaiting review.

### Privacy, notifications and testing
- Browser GET viewing pages are excluded from service-worker caching and public status endpoints are noindex; search sitemap contains only the public enquiry page. POST endpoints use Django CSRF; public form submissions are rate-limited per hashed visitor identifier.
- If SMTP is configured, the visitor and gallery may receive viewing notices. Without SMTP, staff must review the desk and contact the visitor using the provided phone number; appointments still work in the CMS.
- Art remains watermarked; people, gallery interiors and ordinary journal images remain unwatermarked. Artwork copyright protection is not bypassed by the viewing feature.
- Isolated test module `gallery.test_viewing` covers requests, anonymous and account access, invalid dates, rate limits, CSRF, calendar conflicts, approvals, cancellation, visit completion and virtual join URLs. The existing checkout, refunds, art security, collector and commission tests remain part of the full regression suite.
- Production changes introduce additive Django migrations `gallery.0010` and `gallery.0011`; preserve existing artworks, orders, stories and customer data. Take a fresh Padiki PostgreSQL backup BEFORE deploying.

### Cloudflare robots cache note — November 20, 2026
- Origin `/robots.txt` now sends `Cache-Control: no-store, max-age=0, must-revalidate` and includes `Disallow: /viewing/request/` and `Disallow: /viewing/received/`.
- Cloudflare edge was still serving an earlier cache HIT of `/robots.txt` with `max-age=14400`, so the newest disallow rules may not appear immediately on the unmodified public URL. A cache-busting query showed the updated origin content. **Purge specifically `/robots.txt` in Padiki's Cloudflare cache**, or let the earlier TTL expire. Only Padiki's Cloudflare zone should be affected, not other sites.
- This edge-cache mismatch does not change the actual Django authentication controls, private noindex and no-store page headers, or physical blocking of original artwork files.

## Gallery-managed appointment hours, closures and secure calendar export — 20 Nov 2026

- Wagtail CMS > **Snippets > Viewing weekly windows** allows gallery managers to configure one or more eligible start/end periods for each weekday, independently for in-person and virtual viewings. These are *request windows*, not guaranteed available bookings. The visitor page displays only windows that staff have actually configured.
- Wagtail CMS > **Snippets > Viewing closures** blocks either format or both on a date, for a whole day or a partial time interval. Internal closure reasons are never displayed to visitors.
- With NO active weekly windows configured for a mode, requests are accepted as tentative preferences (the original behavior); existing accounts and bookings are preserved. Closures take priority even when weekly windows are not configured.
- All viewing requests represent a 90-minute period and must fit fully inside a configured window when one exists. The server checks closure and weekly rules at both public form validation and *again* during staff approval, inside the calendar approval transaction. Staff cannot accidentally confirm an appointment that has become blocked since submission.
- Staff use the same restricted `/ops/viewings/` dashboard to inspect published request windows and upcoming closures and to navigate directly to their Wagtail editors. Snippet editing requires the relevant Wagtail/Django model permissions.
- Only visitors who own a **confirmed** appointment (via account identity or original guest browser session) can download its one-time `.ics` calendar file through `/viewing/request/<reference>/calendar.ics`. ICS dates are in Ghana time converted to UTC. No name, phone, email, private video-conference URL or access credential is embedded; the appointment status page holds join details after authenticating the visitor. No public or unauthenticated calendar feed is created.
- All bookings still require gallery approval; no guessed opening hours, automatic confirmation, deposits or Hubtel charges. New models are added through additive migration `gallery.0012_galleryviewingblackout_galleryviewingwindow`, without changing existing reservations or orders.

## Catalogue discovery & structured search — 21 November 2026

### Collector-facing catalogue
- The public shop remains a curated overview backed by the existing Wagtail artwork catalogue. Visitors can search titles, subtitles, descriptions, artist names, materials and gallery codes.
- Refined filters include collection, artist, medium, a price range in ₵, effective availability and multiple ordering options.
- Price ranges and sorting use the actual selling price, including valid discounted prices, not just the artwork list price.
- Available-to-acquire checks inventory and active original-artwork reservations, including payment attempts still pending Hubtel verification after a hold expires. Never advertise a reserved unique original as available.
- Mobile search uses a compact search row and collapsible advanced filters. Selections remain in pagination and collection links; resetting returns to the full curated catalogue.
- Invalid categories, sorting and price ranges fail visibly. Django escapes all visitor-supplied content.
- No change to live payment, stock mutation, original artwork files, watermarks or gallery content.

### SEO
- Curated main shop canonical: https://padikiartgallery.com/shop/
- Indexable main catalogue includes factual schema.org CollectionPage and BreadcrumbList structured metadata with public artwork detail links.
- Search, price, sort, filter and paginated results use noindex, follow to avoid duplicate URLs in search listings.
- Product detail priceCurrency remains ISO GHS for external structured-data standards; customer-facing prices are still shown in ₵.
- No fabricated ratings, reviews, sales, opening hours or availability claims.

### Deployment and verification
- Gallery catalogue filtering lives in gallery/catalogue.py, with isolated tests in gallery/test_catalogue.py covering search, effective pricing, reservation holds, in-flight payments, pagination and structured data.
- Collect Padiki static files as the app owner before restarting Gunicorn due to the hashed static-file manifest; back up the standalone Padiki PostgreSQL database before any deployment.

## Collector Enquiry Desk / Sales Follow-up (21 November 2026)

### Objective
Help Padiki convert meaningful visitor interest into real relationships and independently verified acquisitions, without pretending that enquiries, estimates, checkout attempts or unverified orders are sales.

### Reception and attribution
- General contact messages remain at /contact/ and are recorded in the gallery database even when SMTP is unavailable.
- Artwork detail enquiries that arrive through /contact/?artwork=<slug> store a validated reference to the specific artwork and are tagged as artwork-related, not as standalone orders. Submitted artwork slugs are resolved against real catalogue records; forged/nonexistent slugs do not create fake artworks.
- Verified paid order refund enquiries are categorised separately as refund/service requests and are excluded from newly acquired art conversions. Older lead records are preserved via a data migration, with existing manually handled enquiries marked closed.
- Contact form keeps anti-bot honeypot and a 20-second duplicate throttle, and adds a database-backed daily abuse limit. Names, messages and source are never broadcast to public pages.
- New leads receive a unique private staff reference of the form PAD-LEAD-... . It is not an authentication credential or a public viewing link.

### Staff workflow
- Restricted /ops/enquiries/ is accessible to staff who have gallery.change_enquiry. The staff screen supports searching by reference/name/email/subject; filtering by source, priority, status and due/unscheduled follow-ups; and 20-item pagination with filters retained.
- Staff can assign a suitably authorised colleague, set priority, record a contact method and notes, and schedule the next follow-up. Follow-up dates are operational reminders shown in the staff desk: they do not automatically send a message or make a payment. Phone/WhatsApp/email contact must be carried out by gallery staff.
- Recorded changes create immutable EnquiryActivity rows with actor, timestamp, prior and new stage, contact channel and a note. Wagtail snippet panels for status/owner/payment linkage are read-only so edits follow the auditable desk.
- Allowed workflow stages: New, Contacted, Qualified, Awaiting collector, Verified acquisition linked, Closed without acquisition. Terminal cases cannot be reopened through the normal workflow. Manual status changes require the exact enquiry reference.
- The workflow is separate from custom commissioned artwork, gallery-viewing appointments and finance operations; all are linked from the gallery dashboards.
- No customer-facing email is automatically sent from this desk. SMTP and Padiki merchant credentials remain disabled/unconfigured until approved.

### Financial truth and privacy
- A lead is marked Converted ONLY when an existing paid or fulfilled order belongs to the same email, has an independently verified provider-paid attempt for the exact subtotal, has artwork lines adding to that subtotal, includes the specifically enquired-about artwork if one was linked, and is not already used for another converted lead. A conditional unique database constraint prevents duplicate links even under concurrent staff actions.
- Refund or service requests cannot be converted to new artwork acquisitions. Leads do not affect stock or create transactions.
- Sales insights show new enquiries, staff follow-ups due and verified order-linked lead conversions separately from genuine provider-verified sales; finance statistics do not recognise potential or estimated enquiry value as revenue.
- Collector contact info, assigned staff, internal notes and activity logs are staff only, returned with private/no-store/noindex headers. All actions require Django CSRF tokens, authenticated staff identity and explicit permission.
- Existing public artwork-only watermarking and private high-resolution image controls are unaffected.

### Deployment procedure
- Back up Padiki PostgreSQL first. Run additive gallery migrations 0013, 0014 (legacy lead backfill), 0015 (unique verified conversion constraint) as the Padiki service owner.
- Collect static files BEFORE restarting the Padiki Django service because the production hashed manifest contains the new enquiry-ops stylesheet.
- Run the isolated enquiry tests and full existing commerce, refund, artwork protection, accounts, commission, viewing and catalogue regression suite. Verify the staff route denies unauthorised users and public shop/contact still respond normally.

## Online viewing rooms — gallery editorial experience (21 November 2026)

### Purpose
Padiki can offer a curated digital exhibition experience: visitors explore original paintings in the gallery's intended order with an introduction, the curator's own text, context for each artwork and a route into private viewing and acquisitions. This complements the existing category collections and journal instead of replacing them.

### Publishing content in Wagtail
- Sign in at https://padikiartgallery.com/admin/login/ and open **Snippets → Online viewing rooms**. Add a new record and provide an exhibition title, unique URL slug (such as `the-stories-we-carry`), a truthful introduction, optional narrative and curator credit, and optional SEO description.
- Use **Artwork in viewing room → Add artwork** to select real entries from the existing artwork inventory. Drag to set the viewing order and add an optional **curator note** for each painting; do not invent certificates, provenance, publications, prices or artist claims.
- Optionally select a **Cover artwork** from the catalogue. This is always a protected artwork rendition, not an unwatermarked original.
- `is_published` is OFF by default. Save a draft safely while adding artworks. Enable it only after reviewing the story and selecting at least one artwork. `published_on` may be set to a future date for a scheduled reveal; otherwise the room may appear immediately after publishing.
- Draft, empty and future-scheduled rooms remain inaccessible by public URL and are excluded from the sitemap and homepage. Unpublishing removes them from public discovery without deleting the editorial content.
- Publishing a room **does not** schedule an in-person exhibition or invent event dates, nor does it move artwork stock, place orders or enable Hubtel payments.

### Public experience
- /exhibitions/ is the themed online viewing room index. It displays only real published editorial rooms, with their protected artwork covers and published curator copy. If none are ready, the page truthfully explains that new curations are being prepared, while still offering the existing category collections and private viewing.
- /exhibitions/<slug>/ is a full narrative viewing room. It displays the paintings and curator's notes in editorial order, with links to the real item pages and enquiry/appointment actions. All painting renditions still use the artwork-only watermark policy.
- The site header, footer and existing Collections page link to the viewing rooms. The homepage shows a featured-room feature section only when a room is actually published. Mobile layouts collapse into readable single-column artwork stories; reduced-motion settings are respected.
- Public index/detail schema.org CollectionPage, ItemList and BreadcrumbList metadata are built from real published content and actual artwork URLs; content is safely JSON-escaped. The sitemap includes the index and only those room details that have been published and contain real artworks.
- No fake current exhibitions, visitor numbers, social proof, sold prices or unverified event schedules are created.

### Testing, operations and deployment
- Models: `gallery.CuratedExhibition` (editable Wagtail snippet) and `gallery.ExhibitionArtwork` (ordered children).
- Public views: `gallery.exhibitions.exhibition_index`, `exhibition_detail`.
- Migration: `gallery.0016_curatedexhibition_exhibitionartwork` (additive; does not modify catalogue content). All current curator rooms begin as drafts; the production deployment must not automatically publish fabricated exhibitions.
- Tests: `gallery.test_exhibitions` confirms draft privacy, empty/scheduled hiding, actual category fallback, ordered art display, SEO metadata, safety of HTML/JSON rendering, publication validation and no sale creation. Run the entire existing commerce, protection, refund, collector, appointment and enquiry suite before deploying.
- Production requires a Padiki-only PostgreSQL backup first; collect static CSS assets as the app owner before restarting Gunicorn. Other VPS apps and databases must remain untouched.

## Collector Art Finder — 21 November 2026

### Visitor-facing experience
- `/art-finder/` is a privacy-friendly, guided discovery experience based only on actual Padiki artwork category, real selling prices and live reservation-aware availability. It does **not** claim to be artificial intelligence, a professional appraisal, colour recognition or personalised behavioural tracking.
- Themes: Roots & Heritage (Culture & Heritage, Freedom & Heritage), Identity & Expression (Feminism, Abstract), Nature & Living Forms (Plants & Nature, Animal Abstracts), or Explore Everything.
- Price selections: Any, up to ₵1,500, ₵1,500.01–₵2,500, and over ₵2,500. The guide uses the actual discounted price if that is below list price.
- By default, only actual original paintings that can be acquired are shown, using the exact shop reservation hold and initiated-Hubtel-verification safeguards. Visitors may untick to explore unavailable original works for inspiration, which are always marked unavailable; unpublished/non-selling catalogue placeholders are excluded.
- Search results do not create purchases, email campaigns, account records, visitor profiles, analytics cookies or background jobs. Preference selections exist only in the shareable URL, without personal information.
- The mobile-first interface includes visual theme choices using only protected artwork previews, a compact price selection, transparent availability filter and links to actual artwork pages, saved works, commissioned art and private viewing requests.
- The landing page, shop and footer connect to the Art Finder, as does the public sitemap. Unfiltered `/art-finder/` is indexable; parameterised selection URLs are `noindex, follow` to prevent duplicate SEO entries.
- The artwork-only watermark policy remains intact; founder's portrait, blogs and editorial photos are not accidentally watermarked.
- As Padiki has relatively few currently priced paintings, the experience makes no promises about finding an exact match. It offers meaningful no-match guidance and the option to enquire about commissions.

### Engineering, QA and release
- View: `gallery/art_finder.py` and responsive template `gallery/templates/gallery/art_finder.html`.
- Styles: `padiki/static/css/art-finder.css`, collected into Django's hashed static manifest before restarting the Padiki server.
- Inventory filtering calls `gallery.catalogue.filtered_catalogue()` so prices, available stock and held items remain consistent with the actual shop.
- Test module `gallery.test_art_finder` checks indexability, theme and price choices, discounted prices, sold-item inspiration, active holds/pending payment verification, invalid parameters, no personal-data storage and empty-match guidance.
- Before production release: run focused tests and full gallery regression suite, back up Padiki's PostgreSQL instance, confirm Django checks, commit source, then restart only Padiki, verify public URLs, protected original images and responsive layout.

## Artwork Catalogue Quality Desk — 21 November 2026

### Purpose and current factual audit
- Access: **https://padikiartgallery.com/ops/catalogue/**. Staff must be authenticated, active and permitted with **gallery.change_artwork**. The dashboard and its CSV export explicitly send `Cache-Control: private, no-store` and `X-Robots-Tag: noindex, nofollow`.
- At implementation, the eleven priced sellable original paintings had **zero missing main images, zero missing inventory codes, zero missing asking prices**, but **all eleven lacked published artwork descriptions, medium/materials, physical dimensions and creation year or period**. Do not fabricate these facts; the artist or authorised gallery must confirm them.
- The dashboard shows counts across the **sellable catalogue only**, so category placeholders and non-selling gallery records do not distort the public sales content audit. The worklist offers filters across sale/galleries, missing fields, sale setup concerns, and all records; pagination and search are supported.
- Each record has a **presence-only** score (seven recommended fields: primary image, story, materials, physical measurements, creation date, inventory code, artist attribution), explicit missing-field tags, transparent sale-setup warnings and a verified Wagtail edit URL. **Presence does not mean provenance, authenticity, quality or factual accuracy has been confirmed.**
- A UTF-8 Excel-compatible CSV export supports the same staff filters, so the gallery can collect actual artist statements, dimensions and media and distribute work internally. CSV text is protected against common spreadsheet-formula injection patterns. The file contains no customer details.
- Public artwork detail pages with missing descriptions now say that the artist's statement is being documented; missing material/size values are explicitly marked as awaiting gallery confirmation. They do not invent promotional descriptions or estimate painting dimensions from uploaded images.
- The existing Wagtail **Snippets → Artworks** editor is the source of truth. Updating a record's description, medium, dimensions or year in Wagtail updates public artwork detail pages and the private content checklist without additional staff automation.
- Sale setup warnings highlight missing original image, missing/nonpositive price, stock quantity zero, or an incorrect sale price. These are prompts for humans, not payment authorisations; the dashboard does **not** modify inventory, order states, refunds, certificate records or Hubtel configuration.

### Recommended gallery intake workflow
1. Open the Catalogue Quality Desk and filter **Missing information**. Download the checklist if coordinating content with the artist.
2. For each painting, inspect the **physical original**, confirm the catalogue code/title and verify the painting's artist.
3. Request artist-approved wording about the inspiration and background. Record actual technique/materials, measured **height × width × depth where relevant** with units, and an artist-confirmed creation year or documented period. If unknown, **leave blank**.
4. Click **Edit artwork in Wagtail**, update the confirmed information, save and inspect the linked public artwork detail page. Do not paste unverifiable provenance, fake reviews or copyrighted outside biographies.
5. Confirm actual inventory, current selling price, collection and licence restrictions. Do not mark an unavailable artwork as purchasable merely to improve its checklist score.

### Engineering and testing
- Implementation: `gallery/catalogue_quality.py`, `gallery/templates/gallery/catalogue_quality.html`, `padiki/static/css/catalogue-quality.css`; URLs `catalogue_quality` and `catalogue_quality_export`.
- Dedicated tests: `gallery.test_catalogue_quality` for authorised-only operations, safe CSV export, accurate counts and filters, no fabricated quality assurance, Wagtail update reflection, public disclosure of missing details, HTML escaping and safe GET-only views.
- This change does **not** add or modify database fields or require migrations; it audits existing catalogue records without modifying their content.
- Keep cross-VPS operations limited to the Padiki service and its PostgreSQL backup. Collect static files using Padiki's production Python environment before the app restart.

## Verified artwork content bulk intake — 21 November 2026

The private Catalogue Quality Desk now includes a **two-step, staff-attested CSV intake** for missing factual catalogue information.

### How gallery staff use it
1. Open **https://padikiartgallery.com/ops/catalogue/** and choose **Bulk update verified details**. Only an authenticated active staff member with `gallery.change_artwork` can enter.
2. At the intake desk, download the **Verified artwork intake CSV**. It contains real artwork slugs, titles, inventory codes and a non-secret version marker. Do not rename any column or remove the version markers.
3. Ask the artist or authorised gallery manager to verify the painting's statement, material/technique, **physically measured dimensions with cm/mm/inches**, and creation year or period. Enter those values only into the permitted four columns: `description`, `medium`, `dimensions`, `year`. Leave unknown fields blank. Files must be UTF-8 CSV and smaller than 180 KB, with at most 200 artwork rows.
4. Upload for **Preview**, which does not write data. The preview lists precisely the previously blank fields that would be filled. If the record changed since the template was exported, upload fails safely and asks for a new CSV.
5. Read the preview. Tick the factual-verification declaration, type **APPLY VERIFIED CONTENT** and confirm. Previews expire after 15 minutes and are bound to the initiating staff account.
6. After applying, revisit the public artwork page, gallery catalogue completeness checklist and **View permanent change history**.

### Protections and accuracy
- **Only four content fields can be filled**: description, medium, dimensions, year. This process cannot overwrite existing nonblank values; correct existing values manually in Wagtail.
- No updates to artwork image/source or protected originals; artist identity, title, pricing, discounts, sale status, inventory, provenance, certificates, order records, payments or refunds are in scope.
- Whole-file validation happens before the preview. On final submission, all affected artwork records are revalidated under database row locks, and the changes plus audit entries are committed within one transaction. A stale row aborts the entire batch, without a partial update.
- A signed, compressed, **15-minute** preview belongs to the staff account that created it. A unique batch UUID prevents replays and duplicate audit entries.
- The database records the responsible staff user and time and a per-artwork, per-field before/after snapshot. Auditing a change documents that it was entered, **not** that authenticity, provenance or correctness have been independently certified.
- Staff-only URLs send `Cache-Control: private, no-store` and `X-Robots-Tag: noindex, nofollow`, and every POST requires Django CSRF protection. The audit is not exposed in public website URLs.
- CSV exports escape common spreadsheet-formula prefixes. No external AI, paid service, automated communications, new payment flow or user-profile tracking is involved.

### Operational scope and QA
- View/controller: `gallery/catalogue_intake.py`
- Templates: `gallery/catalogue_intake.html`, `gallery/catalogue_intake_history.html`
- CSS: `padiki/static/css/catalogue-intake.css`
- Persistence: additive `gallery.ArtworkContentImport` and `gallery.ArtworkContentChange` models, migration `gallery.0017`. These logs must be retained in normal backup/restore procedures.
- Dedicated regression: `gallery.test_catalogue_intake`; rerun the existing gallery commerce, image protection, refund, collector, appointment, enquiry, artwork quality and exhibition tests before release.
- Before deploying: confirm recent Padiki-only PostgreSQL backup; apply migration as the Padiki service owner; collect static files; validate Nginx; restart only `padiki-wagtail.service`; confirm existing public URLs and artwork protection, plus anonymous redirects from the intake desk and audit-history pages.

## Three hosted payment gateways and Hubtel transactional SMS (21 November 2026)

Payment adapters for **Hubtel Online Checkout**, **Paystack** and **Flutterwave** share the existing Padiki artwork-order confirmation and guarded stock settlement workflow. Only explicitly configured/enabled providers are shown on private collector orders. Paystack uses pesewa minor units; Flutterwave uses decimal cedi; all settlement verifications insist on ISO GHS, exact amount and a matching attempt reference.

Provider redirects/webhooks are **not proof of payment**. Signatures are verified (Paystack modern and legacy, Flutterwave webhook hash); original status is independently queried over HTTPS; paid order marking, reservation consumption and stock decrement happen atomically once. The existing payment reconciliation timer also checks pending sessions. A newly started checkout cannot silently double-charge an order with an active provider session. Hubtel MoMo refunds remain separately gated; other provider refunds are manual until their own distinct refund implementations are reviewed.

Hubtel **business** SMS uses POST `https://sms.hubtel.com/v1/messages/send` with separate Client ID and Secret, uppercase `From`, `To`, `Content`, and a required provider acceptance status of integer 0. One idempotent ASCII/GHC payment-confirmation SMS may be sent per independently verified paid order. API acceptance is **not** handset delivery. SMS and payments stay disabled unless Padiki-specific credentials and explicit enable flags are provided. No SMS marketing or messages on unconfirmed orders.

The restricted Finance Desk displays which providers/SMS are enabled without exposing secrets. See **`docs/merchant-integrations.md`** for environment variable names, live webhook URLs, payment verification rules, sandbox activation checklist and Hubtel sender prerequisites. Do not copy credentials from another Lightworld client.

## Production launch readiness dashboard and database health (22 November 2026)

A private, **read-only** staff launch dashboard is available at `/ops/readiness/` for users with Wagtail staff access and the `gallery.change_order` permission. It is linked in the authenticated navigation. It reports live facts from Padiki's own database: number of listed art originals, missing descriptions/medium/dimensions/years/images/prices, journal summaries, event search descriptions, payment and refund opt-in flags, SMTP sender readiness, Hubtel SMS enablement, unread sales enquiries, pending refunds and old checkout attempts. The backup freshness indicator checks only whether a recent database dump is present; it does not prove restores. The report is noindex/no-store, does not expose keys, and performs no money or message operations. Use the Catalogue Desk for human verification of historical artwork details rather than making up provenance, medium, year, or size.

An intentionally minimal GET/HEAD `/healthz/` endpoint returns HTTP 200 with `{"status":"ok"}` only if PostgreSQL responds to a simple `SELECT 1`, otherwise HTTP 503 with `{"status":"unavailable"}`. It exposes no app internals. Configure an external uptime provider to monitor this endpoint and the public storefront separately; it does not replace transaction, backup restore, or image-protection checks. POST is rejected; responses are no-store/noindex.

The site's published privacy policy is linked from the public footer. Delivery charges, returns policy, fulfilment conditions, intellectual-property usage terms and international shipping must be confirmed by the actual gallery owner before any claims are published or payment switches are enabled.

Test checks: `DJANGO_SETTINGS_MODULE=padiki.settings.production PADIKI_SECRET_KEY=CI_ONLY PADIKI_DB_NAME= .venv/bin/python manage.py collectstatic --noinput` then `manage.py test gallery.test_launch_readiness gallery.test_health` with the same CI-only settings. All external payment, refund and SMS operations are disabled in CI. No database schema migration is required for this dashboard release.

## Original WordPress painting posts vs real Journal stories — 22 November 2026

The original private WordPress exports (under `var/legacy/`, deliberately excluded from GitHub) contain **109 records imported as Journal posts**. An audit of the actual source category, artwork title and original featured image identified **49 painting/portfolio posts** and **60 editorial news, interviews, events and gallery-activity entries**. Of the 49 paintings, **11 independently match existing WooCommerce products by both title and exact source image**. They must NOT be duplicated or have their verified store price/stock overwritten. **38 are distinct artwork displays** without source WooCommerce prices; they are to be imported as non-sale `Artwork` records, with `for_sale=False`, `price=None`, and an associated watermarked original image. No medium, date-of-creation, size, price or artist story is invented. WordPress publication date is not a painting creation date.

A private, repeatable management command: `manage.py reclassify_wordpress_artworks` is dry-run by default. It validates source records, images and existing product identity, then prints an exact conversion plan. After making a checked PostgreSQL backup, run `manage.py reclassify_wordpress_artworks --apply`. It creates non-sale artwork records only when missing, unpublishes classified historical painting pages from the Journal (keeps the page and its revisions in Wagtail), and sets permanent normalized redirects for `/journal/<painting-slug>/` and the original WordPress `/<painting-slug>/` to `/artwork/<slug>/`. The command is idempotent and runs in one database transaction. The previous 60 editorial records are not altered; historical event reports are not automatically relabelled upcoming events. The authoritative raw exports remain in the private VPS runtime and WordPress remains read-only.

The separate public `/artworks/` route is the full art archive, including paintings displayed without pricing. `/shop/` continues showing sale-listed items only. The category tiles on `/collections/` now lead to the full archive, and all painting detail pages link back to that archive. Newly recognized WordPress painting photographs are watermarked under original legacy image paths as well as their Wagtail renditions; human subjects and true news/event photos stay unwatermarked. The public sitemap includes the full art archive. The extra `Realism` and `Child Art` categories preserve historically sourced classification. Editorial and painting links must be tested before signing off SEO. Full-size artwork originals must never become public.

The migration requires category/schema migration `gallery.0020`. Safe procedure: tests and GitHub CI green, PostgreSQL dump verified with `pg_restore -l`, `manage.py migrate --noinput`, read-only import dry run, `--apply`, check 49 live artwork images and exactly 60 remaining live legacy Journal posts, check 301 redirect samples and preexisting product prices. Finish with restart, storefront, collections and watermark checks. If interrupted, inspect the DB and rerun the dry run rather than guessing; do not restore production unless diagnosing actual corruption.

**WordPress SEO redirect repair:** The audited conversion additionally scans the Wagtail Redirect table for the Padiki site and normalizes old WordPress link paths (for example, a trailing slash in the stored path) without changing targets or removing conflicts. This repairs historical news links that previously returned 404 because the first migration stored a trailing slash in the database old_path field. It runs inside the same transaction, is safe to repeat, and reports the number corrected. The dry run reports how many redirect paths need correction before executing.

## Gallery editorial worklist after WordPress separation (22 Nov 2026)

The original WordPress painting import now yields **49 artworks with photographs**, comprising **11 sale-listed items** and **38 gallery-only displays**. A separate set of **six historic WordPress records without a photograph** may represent taxonomy headings or actual works pending verification. Those six are not automatically sold, published in the full Art Gallery, or deleted.

The private `/ops/catalogue/` content desk now defaults to the *active artwork* worklist: every item with a real image, **plus** any sale-listed item that lacks an image (so a missing main photo can never disappear from the staff audit). The desk shows a protected preview, missing verified story/materials/dimensions/year, and links to the Wagtail editor and public artwork page. A dedicated `Old WordPress placeholders` filter isolates the six image-less non-sale source records for curator review; `All records` remains available when the gallery needs to audit everything. The primary summary and missing-field totals cover the active works, not only the eleven commercial items. Public `/shop/` remains restricted to sale-listed items and `/artworks/` shows all image-backed artworks.

Public homepage hero, main gallery CTA and category spotlights now link to the full `/artworks/` gallery, not `/shop/`, so the non-sale paintings become discoverable. The `/shop/` navigation remains available for purchase-intent collectors. The public XML sitemap lists only artworks with a primary image; historical image-less placeholder detail pages carry `noindex` until the gallery verifies them. **Do not substitute guessed creative writing for the artist's description, or invent medium, measurements or creation year.** The correct next curator action is opening the private Content Desk, selecting a painting and recording confirmed facts in the Wagtail editor.

## Editorial Journal separation and historic WordPress taxonomy

The 60 still-published Wagtail Journal articles (after the 49 painting posts were separated into the `/artworks/` gallery) include news, coverage of past events, gallery activities, press appearances and cultural writing. Every original WordPress editorial post has a conservative editable `ArticlePage.editorial_kind` selection in Wagtail, with 5 sections: **News & updates**, **Past events & appearances**, **Gallery life & visits**, **Press & media**, and **Stories & culture**. A dedicated historical mapping for the 60 known IDs is checked into `home/editorial_taxonomy.py` and applied by migration `home.0005` (using a migration-local copy of the mapping for reproducibility). On reimport, the WP importer uses the same mapping. New Journal entries default to News and editors can choose another category when creating them.

The public Journal has accessible section chips with exact counts, publication dates, pagination that preserves the selected section, and editorial type labels. Individual story pages show the same classification, and related stories prefer the same section. Filter URLs are marked `noindex, follow` to avoid SEO duplicate-content conflicts; the unfiltered Journal remains indexable. Importantly, WordPress's old `Upcoming Events` category is **historical coverage**, not proof an event remains upcoming. These articles remain in the Journal, never in the future Events index; `published_on` remains the post publication date, not an invented event date. Original article and WordPress redirects are preserved. Neither media photos nor personal portraits receive a new art watermark merely from the editorial category.

Data integrity: Do not create fake article details, event dates, locations, price, provenance, artist quotes, editorial summaries or media links from absent WordPress fields. Curators should review the classification in Wagtail, edit real factual details, and confirm release policies and payment/SMS credentials before commercial certification. `manage.py test home.test_editorial_sections` exercises filtering, historic events, pagination, editor changes and source taxonomy.

## WordPress Journal photo preservation / source-only reconciliation

Thirty-three historical WordPress Journal posts reference **466 photographs** in the original WordPress uploads directory, including Elementor photo albums and a 119-image Guinness World Record painting collection. Four Elementor pages had imported CSS rather than text in their article body, summary and SEO description. Twenty-eight published articles have no human-authored text in the original export; these are photo or image-only updates and must not be padded with fictional descriptions.

The source-backed repair command, gallery/management/commands/repair_wordpress_journal.py, is **dry-run by default**:

- Run python manage.py repair_wordpress_journal to inspect matching legacy WP IDs and planned changes without modifying records or files.
- After verified backup and Django migration, run python manage.py repair_wordpress_journal --apply to copy only verified local WordPress media into Wagtail, create idempotent per-article photo records exclusively for live editorial stories (never the 49 retired painting posts), repair Elementor CSS where present, and replace generic SEO boilerplate only for photo-only posts. Each changed article gets a published Wagtail revision. It never rewrites legitimate edited article prose or dates.
- The editorial frontend shows 18 responsive photos per page, with photo-page navigation and noindex on paginated variants. Photographs have no download links and originals are accessible only to authorised CMS editors; public renditions go through the Padiki protected-media gateway.
- **Artwork-only protection:** The 119-image Paint-A-Thon painting album (legacy post 2685) is marked for watermark protection on both original WordPress media paths and Wagtail photo renditions. Other portraits, events and news photos remain unwatermarked unless reused by a known artwork.
- Original WordPress uploads remain untouched. Schema changes are home.0006 and home.0007; the media cache in var/legacy/import-images.json updates atomically. Filenames must not be treated as verified painting titles, provenance, prices or stories.

Check journal sections, paginated historical photo albums, visibly watermarked painting previews, unwatermarked portrait/event previews, legacy redirects, /healthz/ and repeat-safe re-runs. Live payments/refunds/SMS are independent merchant-approval tasks.
