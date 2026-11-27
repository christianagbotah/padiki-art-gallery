# Collector storefront — real browser acceptance

**Checked:** 27 November 2026 against https://padikiartgallery.com/ on the authorized VPS browser.  
**Implementation:** `scripts/check_collector_browser.cjs` (Node 22+ and Chromium with DevTools; zero npm packages).  
**Risk boundary:** This audit creates an *anonymous browser-session shopping bag only*. It does **not** submit a checkout order, call merchant APIs, pay, refund, upload images, send SMS or emails, or touch production catalogue records.

## Run

```bash
node --check scripts/check_collector_browser.cjs
node scripts/check_collector_browser.cjs
# For a targeted repeat:
PADIKI_AUDIT_WIDTH=390 node scripts/check_collector_browser.cjs
```

Set `PADIKI_CHROMIUM_BIN` to the Chromium binary if `chromium-browser` is not on the `PATH`. A temporary dedicated headless profile is created and removed after use. Only approved local browsers should execute the script; do not add automated real purchases.

## Scenarios and results

| Width | Height | Archive | Shop | Artwork/detail lightbox | Bag quantity + subtotal | Checkout choice + address |
| ---: | ---: | :---: | :---: | :---: | :---: | :---: |
| 360 | 780 | PASS | PASS | PASS | PASS | PASS |
| 390 | 844 | PASS | PASS | PASS | PASS | PASS |
| 768 | 1024 | PASS | PASS | PASS | PASS | PASS |
| 1440 | 900 | PASS | PASS | PASS | PASS | PASS |

Additional assertions on the actual browser DOM:

- Artwork detail modal opens and closes; preview image URLs use `/art-preview-v2/` rather than direct original artwork file paths.
- The bag visibly exposes quantity input and Update button (target height at least 40px), a cedi subtotal and checkout request link.
- Checkout remains marked `noindex`, uses a POST-only request form, and explicitly distinguishes a purchase request from a payment.
- Pickup and delivery radio selections use actual pointer events. Delivery makes the address visible, enabled and required; pickup hides/disables it.
- No document-wide horizontal overflow beyond 4px on the tested pages, after page loads.
- Chromium's native cross-document View Transitions can temporarily cover a link or radio after the page reaches `document.readyState=complete`. The test waits until `elementFromPoint` confirms that the target itself (or an associated radio label) can receive pointer input, rather than wrongly reporting a functional defect. This is **test timing**, not evidence of an application bug.

**Limitations:** This is browser-level functionality and horizontal-overflow acceptance, not a designer's screenshot review or full accessibility certification. Actual devices, keyboard-only flow, screen-reader testing, other sale artwork records, out-of-stock/cart quantity adjustment, server-side validation responses, signed guest recovery, merchant callbacks, refunds and order settlement still need their respective gates. Never mark commercial launch ready from this audit alone.

## Deployment and CI

This change adds only a reusable QA script and documentation; no production application code, service configuration, database, media or static file is changed. Last verified live app still ran the older checkout commit with the earlier scoped template and wall-JS hotfixes. GitHub Actions remained blocked by account-level billing/spending restriction as of this check; the actual GitHub job must be rerun and green after access is restored.
