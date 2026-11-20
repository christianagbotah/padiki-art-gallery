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

## Image ownership and reproduction protection (20 November 2026)

- All newly uploaded Wagtail images and imported artwork/photo assets are exposed **only** through `/art-preview/images/…`. This is a Django image gateway that produces server-baked, repeating Padiki watermarks plus ownership attribution, compresses JPEG at quality 75 and never serves more than 1,200 × 1,200 pixels.
- The Nginx `/media/` filesystem URL is closed. Anonymous visitors requesting `/art-preview/original_images/…` receive HTTP 403. Only authenticated CMS staff can inspect originals. Private originals are never embedded on the public site.
- Legacy `/wp-content/uploads/…` image URLs are now rendered through the same protected image gateway; all non-image and unsafe filename requests fail.
- Cached watermarked previews live under `media/_watermarked_public/`. Only an internal Nginx X-Accel location can return the transformed bytes; URLs do not expose original Wagtail or WordPress image bytes. The daily backup job removes protected cache files older than 30 days while preserving original media.
- The interface discourages right-click saving, dragging and browser print/save shortcuts on artwork; print CSS suppresses images. **No website can technically guarantee a block on operating-system screenshots, third-party screenshot software, cameras, developer tools or a person's intentional copying of displayed pixels.** The actual security barrier is that pixels publicly delivered are already watermarked and downscaled.
- Important CDN caveat: **Cloudflare may retain old, previously unwatermarked WordPress images in its edge cache** until they expire. This cannot be purged at the VPS origin. The site's Cloudflare zone must be purged once using Cloudflare dashboard > Caching > Configuration > Purge Everything, or with `scripts/purge_cloudflare_cache.py` using a zone-scoped token supplied through private server environment variables. Do not declare the legacy URLs completely protected until Cloudflare HITs have been verified as refreshed.
- After deployment, verify /art-preview/... returns HTTP 200 with changed, visibly branded pixels, /media/original_images/... returns HTTP 404, unauthenticated /art-preview/original_images/... returns HTTP 403, and /wp-content/uploads/... returns transformed JPEG content.
- Always run `collectstatic` before tests or deploy because production uses hashed static manifests.
