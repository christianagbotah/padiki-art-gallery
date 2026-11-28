# Padiki — Collector privacy and keyboard accessibility acceptance

**Verified:** 28 November 2026 against the live HTTPS storefront in headless Chromium 158.  
**Repeatable tests:** `scripts/check_keyboard_saved_browser.cjs` (Node 22+, native Chromium DevTools, no npm packages) and `scripts/test_site_navigation.cjs` (no-browser DOM regression). Both are safe; they make only anonymous GET/HEAD requests. No gallery, shopping-bag, collector, commission or payment records are created.

## Issues discovered, reproduced and corrected

### Saved artworks: private response semantics

`/collector/saved/` was already rendered with a `noindex` HTML meta tag and `Cache-Control: private, no-store`, but the actual HTTP response did **not** contain `X-Robots-Tag`. The real-browser test independently reproduced the missing header before the change.

The page now returns:
- `Cache-Control: private, no-store, max-age=0`
- `X-Robots-Tag: noindex, nofollow`
- `Pragma: no-cache`

Only safe methods are allowed; **GET and HEAD** continue to return 200, and POST is rejected (403 before the view when the production CSRF middleware rejects it; 405 at the view in the isolated Django client). This preserves HEAD compatibility for crawlers and site monitors while preventing accidental mutation.

`gallery.test_collector_phase2.CollectorMembershipAndCommissionTests.test_anonymous_save_toggle_and_csrf` exercises rendering, no original artwork URLs, both header controls, HEAD support, POST rejection and existing save/remove semantics in an isolated temporary SQLite database.

### Keyboard Enter activation for grouped navigation

A real Chromium keyboard test demonstrated that pressing Enter on a focused desktop `<summary>` generated a trusted `keydown:Enter` but did not synthesize an activation click, leaving the dropdown closed. Native touch/Space and the previous mobile-group focusout fix remained correct.

The narrow JavaScript fix explicitly toggles the group on a non-repeating, unmodified `Enter` keydown and prevents the default action to avoid a double toggle on browsers that do activate native `<summary>`. Space, touch and pointer/hover paths remain browser-native. `scripts/test_site_navigation.cjs` checks a first Enter opens, repeat is ignored, a second Enter closes, default is prevented and Space remains untouched. The original navigation script failed the new regression; the corrected script passed.

## Actual browser results

| Layout | Keyboard navigation | Anonymous saved artwork privacy | Horizontal overflow |
|---|---|---|---|
| Mobile 360×780 | PASS | PASS | None detected |
| Mobile 390×844 | PASS | PASS | None detected |
| Tablet 768×1024 | PASS | PASS | None detected |
| Desktop 1440×900 | PASS | PASS | None detected |

The browser activates the mobile menu using Space, confirms Tab focuses the active Collections submenu link, uses Escape to close the child group and *then* the parent menu while restoring focus, and uses Enter to open the desktop group. It checks saved-artwork empty state and noindex meta, plus **HTTP no-store/noindex headers**. No form is submitted or email/SMS/payment requested.

Run on a machine authorized to access the public site:

```bash
node --check scripts/check_keyboard_saved_browser.cjs
node scripts/test_site_navigation.cjs
node scripts/check_keyboard_saved_browser.cjs
```

## Narrow live hotfix and rollback

- Private saved-page view installed from exact GitHub source to `gallery/collector_accounts.py` and gracefully reloaded Wagtail. Previous file copied to `/tmp/padiki-collector-account-before-20261128.py`. Tested live HEAD and GET 200, private/no-store, `X-Robots-Tag`, Pragma and health HTTP 200.
- The navigation asset was installed as immutable `static_collected/js/site-navigation.2d355dc302af.js`, with only the `js/site-navigation.js` staticfiles manifest mapping atomically changed. SHA256: `da6d5637f1bdfd8bf12d9aa35a5cecc17487d3f44fc34946a6c9e81fb1fa5771`. The previous `site-navigation.0233cd501f76.js` is preserved. Manifest snapshot: `/tmp/padiki-nav-staticfiles-before-enter-20261128.json`. The latest asset was served with HTTP 200 after a graceful reload.
- No live database migration, artwork/media modification, payment, refund, email, SMS or full source promotion was executed.

## Limits still requiring evidence

A passing simulated Chromium keyboard test is not screen-reader certification or actual device UAT. Additional accessibility review of the whole gallery, customer-authenticated saved collections, seller-staff roles and production release rollback remain outstanding. GitHub Actions remains blocked by account budget and is **not** claimed green; this narrow reversible user-facing correction is documented separately from a full application release.
