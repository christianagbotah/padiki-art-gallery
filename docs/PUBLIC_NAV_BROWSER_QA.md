# Padiki public navigation and enquiry — real browser acceptance

**Verified:** 27 November 2026, Chromium 158 on the authorized VPS against the live https://padikiartgallery.com/ site.  
**Scripts:** `scripts/check_public_navigation_browser.cjs` (real browser, Node 22+), `scripts/test_site_navigation.cjs` (deterministic no-dependency regression).  
**No writes:** The browser test only opens public pages and interacts with the navigation. It never submits an enquiry, creates an account, uploads an artwork, creates an order, sends communications or calls payment/refund providers.

## Regression fixed

**Previous mobile bug:** An open `<details>` menu group was closed immediately by its `focusout` handler when the visitor started touching the next group. Collapsing the old group during the `pointerdown` caused the newly tapped summary to move before `touchend`, cancelling the click. “Discover” could close while “Stories” stayed closed.

**Fix:** Only close dropdowns on `focusout` for **wide/desktop navigation**. On touch/narrow navigation (`max-width: 1024px`), preserve the current accordion until the next native `<details>` click finishes; the existing `toggle` handler then closes siblings without disrupting the tap. Desktop focus and escape handling remain intact.

The original script **failed** `scripts/test_site_navigation.cjs`; the candidate **passed**. In real Chromium, the old deployed script reproduced “Discover closed / Stories not opened” at 360px, including captured `pointerdown` on “Stories” followed by loss of the click. The new script produced a real click, opened “Stories”, and then closed “Discover”. This verifies the user-visible cause rather than merely changing a CSS class.

## Checks and devices

| Page or interaction | 360×780 | 390×844 | 768×1024 | 1440×900 |
| --- | :---: | :---: | :---: | :---: |
| Collections; Discover/Stories/Connect, active current page | PASS | PASS | PASS | PASS |
| Viewing rooms | PASS | PASS | PASS | PASS |
| Journal | PASS | PASS | PASS | PASS |
| Events | PASS | PASS | PASS | PASS |
| Private viewing request | PASS | PASS | PASS | PASS |
| Commission enquiry | PASS | PASS | PASS | PASS |
| Contact form | PASS | PASS | PASS | PASS |
| Collector signup | PASS | PASS | PASS | PASS |
| Collector sign-in | PASS | PASS | PASS | PASS |

Real browser checks assert the presence of a page `h1`, no document-wide horizontal overflow, and actual mobile navigation input using Chrome DevTools **touchStart/touchEnd**. All tested enquiry forms render a POST submit control and CSRF token; they were **not submitted**. Desktop uses the real native `<details>` markup; the narrow header uses an accessible menu-toggle and has one expanded child group at a time.

### Repeat

```bash
node --check scripts/check_public_navigation_browser.cjs
node scripts/test_site_navigation.cjs
node scripts/check_public_navigation_browser.cjs
PADIKI_AUDIT_WIDTH=360 node scripts/check_public_navigation_browser.cjs
```

Use `PADIKI_CHROMIUM_BIN` for custom Chromium location. This test requires a browser installed on an authorized machine and has no npm dependencies. It should not be run as an automated live order or contact-form submission.

## Live runtime and rollback

The reviewed JS-only emergency hotfix was installed to `static_collected/js/site-navigation.0233cd501f76.js` and the collected staticfiles manifest **only** changed the `js/site-navigation.js` mapping. The original versioned file `site-navigation.dcf493b0636f.js` remains available. Manifest backup: `/tmp/padiki-nav-staticfiles-before-20261127.json`. The fixed JS SHA-256 is `d7e4923574b14961aec11600ae2afcb3e81abdcd45e5b6036ffaa463162ddf57`. Wagtail Gunicorn was gracefully reloaded; live nav JS and `/healthz/` returned HTTP 200.

This was not a full source deployment, migration, image modification, payment change or commercial launch. Full screenshot/design review, real-device screen readers, keyboard navigation across *every* child link, authenticated collector/staff interfaces, actual user-submitted forms, delivery receipts, live merchant checkout and full code/database rollback remain separate verification gates.

As of this audit, GitHub Actions jobs were failing to **start** due to GitHub account payment/spending-limit restrictions, not code test errors. Manual deterministic and real-browser tests form a documented **narrow scoped exception**, not authorization to bypass full CI for application/database/payment releases.
