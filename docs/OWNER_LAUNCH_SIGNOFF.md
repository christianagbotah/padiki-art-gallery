# Padiki Art Gallery — Owner-supplied launch sign-offs

**Evidence date:** 2026-11-27; current published catalogue checked read-only against Padiki Wagtail and the preserved WordPress exports.  
**Purpose:** Give the curatorial and merchant owners a precise list of **facts and credentials that software cannot safely invent or acquire**. Never send API secrets in a chat, ticket, CSV export, screenshot, or repository. Use server secret management and approved merchant accounts only.

## 1. Eleven sale-listed original paintings

Each public item below has an artwork image and asking price, but the four required *factual* fields are currently missing: the artist's own story, medium/technique, physical dimensions, and creation date/period. A sale price on the website is **not** proof of owner-approved current pricing. Confirm inventory, sale status, source rights and prices as part of each review.

| Artwork | Public slug | Owner story | Medium/technique | Physical dimensions | Year/period | Price and inventory approval |
|---|---|---|---|---|---|---|
| Batakari | `batakari` | Needs source | Needs source | Needs measurement | Needs source | Needs sign-off |
| Beauty in a Vase | `beauty-in-a-vase` | Needs source | Needs source | Needs measurement | Needs source | Needs sign-off |
| Beauty of Sunset | `beauty-of-sunset` | Needs source | Needs source | Needs measurement | Needs source | Needs sign-off |
| Dagomba Horseman | `dagomba-horseman` | Needs source | Needs source | Needs measurement | Needs source | Needs sign-off |
| Hidden Expressions | `hidden-expressions` | Needs source | Needs source | Needs measurement | Needs source | Needs sign-off |
| Saving the Star | `saving-the-star` | Needs source | Needs source | Needs measurement | Needs source | Needs sign-off |
| Shades of Skin | `shades-of-skin` | Needs source | Needs source | Needs measurement | Needs source | Needs sign-off |
| Sweet Mother | `sweet-mother` | Needs source | Needs source | Needs measurement | Needs source | Needs sign-off |
| The Breaking Fist (Freedom 2) | `the-breaking-fist-freedom-2` | Needs source | Needs source | Needs measurement | Needs source | Needs sign-off |
| The Journey to Freedom | `the-journey-to-freedom` | Needs source | Needs source | Needs measurement | Needs source | Needs sign-off |
| The Royal Atakpame Hut | `the-royal-atakpame-hut` | Needs source | Needs source | Needs measurement | Needs source | Needs sign-off |

**Fastest safe workflow:** An authorized Padiki editor signs in at `/ops/catalogue/?status=for_sale`, opens each artwork's Wagtail editor, enters only source-confirmed facts, and reviews the result on mobile and desktop. Use the existing `/ops/catalogue/export/?status=for_sale` CSV checklist to conduct approvals. Never auto-generate a painting's history, dimensions, year, technique or provenance.

## 2. Historical posts and editorial SEO

The original WordPress export contains 109 posts. The verified dry-run classified **49 as artwork/portfolio** (11 existing shop products and 38 already converted gallery-only) and **60 as editorial**. The command reported **zero unconverted gallery pieces**, **zero redirect normalization repairs**, and no writes.

Of the 60 live journal stories, **32 have no public summary**. All 32 have no meaningful text in the migrated Wagtail body; cross-checking the preserved original WordPress export yielded source prose of at least 50 characters for **only 4**. At least 28 are therefore photo-led archive entries with insufficient original words for a responsibly specific new summary. Obtain a short owner-approved caption/context or use a transparent, title-based *visual archive* label instead of inventing attendance, outcomes, exhibition history or artwork identity.

Five event records lack SEO descriptions: `book-launch-2023-reflexions`, `gawbo-fest-2023`, `paint-a-thon`, `3fm-drive-show`, and `chalewote-festival-2023`. Confirm historical dates/status and a truthful description from Padiki records. Five public pages also lack search descriptions. Review using the existing `/ops/editorial/` desk.

## 3. Merchant and communication prerequisites

**Live launch is not certified.** The staff readiness desk reported 0/3 payment gateways, 0/3 refund routes, SMTP not configured, and SMS not enabled on 2026-11-27. These are independent account/provider gates. Each provider must belong to **Padiki**, not another Lightworld client or test merchant.

- **Hubtel Online Checkout:** approved Padiki merchant account, permitted collection ID/API key and checkout settings, explicit `PADIKI_HUBTEL_LIVE_ENABLED` authorization, signed callback verification, authorized small real payment, matched amount/currency/reference, refund rights and independent settlement receipt.
- **Paystack:** Padiki secret key, provider-domain callback/webhook setup, `PADIKI_PAYSTACK_LIVE_ENABLED` explicitly approved, paid/rejected/duplicate webhook and independent settlement tests; `PADIKI_PAYSTACK_REFUND_ENABLED` only after merchant refund authorization.
- **Flutterwave:** Padiki secret key, provider webhook hash, `PADIKI_FLUTTERWAVE_LIVE_ENABLED` explicitly approved, amount/currency/callback/refund checks, and verified settlement; `PADIKI_FLUTTERWAVE_REFUND_ENABLED` only after refund approval.
- **Email:** Padiki verified outbound sender and SMTP credentials, SPF/DKIM/DMARC alignment, `PADIKI_SMTP_HOST`, transport configuration, consented real inbox delivery of account activation and order messages; never label an email delivered simply because the send function ran.
- **SMS:** Padiki Hubtel SMS client ID/secret and approved sender, explicit `PADIKI_HUBTEL_SMS_ENABLED` authorization, consent and delivery receipts for one test destination.

All merchant keys and customer contacts must be stored in protected server secrets; never commit or print them. **Do not activate checkout or issue refunds until external merchant acceptance tests are complete.**

## 4. Recovery and release

- Current approved original-media snapshot: `media-20261127T175109Z.tar.gz` in the restricted Padiki backup directory. It has a matching SHA256 sidecar and passed isolated extraction/bytewise verification. Old media archive remains.
- Padiki PostgreSQL recovery rehearsal passed on 2026-11-27, including isolated temporary-database cleanup. Maintain both database and private original-artwork-media snapshots.
- On-server backups are a recovery control but **not offsite protection**. Configure a separately authorized encrypted offsite destination, verify a restored copy and ensure only staff/recovery operators can access original images.
- The canonical Wagtail production checkout is still behind `master` until a complete, tested artifact-based deployment. Restore GitHub Actions billing/spending permissions; rerun `verify` and `wheelhouse`; rehearse rollout and rollback; certify source-data compatibility.
- Staff readiness must show no unresolved critical gates and the artwork owner/merchant approvals must be documented before declaring full ecommerce launch.

These are the exact owner and third-party dependencies. All other implementation work should continue against `docs/EXECUTION_BACKLOG.md` and `docs/EXECUTION_CHECKPOINT.md` without fabricating sign-offs.
