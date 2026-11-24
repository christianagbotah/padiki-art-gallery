"""Regression tests for active desktop menu and responsive quick navigation.

Active status must be server-rendered, stable on nested Wagtail articles and
gallery detail routes, with one current primary item at most.
"""
import re
from types import SimpleNamespace

from django.test import Client, SimpleTestCase, TestCase, override_settings

from gallery.navigation import (active_section, mobile_dock_section,
                                navigation_context)


class ActiveSectionRouteTests(SimpleTestCase):
    def test_every_primary_section_and_nested_page(self):
        cases = {
            "/": "home",
            "/artworks/": "artworks",
            "/artwork/the-painted-song/": "artworks",
            "/preview-on-wall/the-painted-song/": "artworks",
            "/art-finder/": "artworks",
            "/shop/": "shop",
            "/collections/": "collections",
            "/exhibitions/": "exhibitions",
            "/exhibitions/heritage-and-light/": "exhibitions",
            "/about/": "about",
            "/journal/": "journal",
            "/journal/a-wonderful-exhibition/": "journal",
            "/events/": "events",
            "/events/an-evening-in-accra/": "events",
            "/viewing/": "viewings",
            "/viewing/request/PDK-123/": "viewings",
            "/commission/": "commission",
            "/commission/case/CASE-1/": "commission",
            "/contact/": "contact",
            "/collector/": "collector",
            "/collector/saved/": "collector",
            "/collector/settings/": "collector",
            "/collector/sign-in/": "collector",
            "/ops/catalogue/": "catalogue",
            "/ops/catalogue/intake/": "catalogue",
            "/ops/certificate/issue/test/1/": "catalogue",
            "/ops/enquiries/": "enquiries",
            "/ops/readiness/": "launch",
            "/ops/editorial/": "launch",
            "/ops/finance/": "finance",
            "/ops/insights/": "finance",
            "/ops/commissions/": "commission",
            "/ops/viewings/": "viewings",
            "/cart/": "bag",
            "/checkout/": "bag",
            "/order/ORDER-TEST/confirmed/": "bag",
            "/payments/hubtel/return/PA-TEST/": "bag",
            "/privacy-policy/": "",
            "/shoplifting/": "",
            "/journalism/": "",
        }
        for path, section in cases.items():
            with self.subTest(path=path):
                self.assertEqual(active_section(path), section)
                state = navigation_context(SimpleNamespace(path_info=path))
                self.assertEqual(state["nav_section"], section)

    def test_mobile_dock_matches_exactly_one_relevant_shortcut(self):
        cases = {
            "/": "home",
            "/artworks/": "explore",
            "/artwork/original/": "explore",
            "/shop/": "explore",
            "/collections/": "explore",
            "/exhibitions/detail/": "explore",
            "/collector/saved/": "saved",
            "/collector/saved": "saved",
            "/collector/settings/": "",
            "/viewing/": "visit",
            "/viewing/request/ONE/": "visit",
            "/cart/": "bag",
            "/checkout/": "bag",
            "/order/ORDER/confirmed/": "bag",
            "/journal/": "",
            "/events/": "",
            "/about/": "",
            "/privacy-policy/": "",
        }
        for path, dock in cases.items():
            with self.subTest(path=path):
                self.assertEqual(mobile_dock_section(path), dock)


@override_settings(SECURE_SSL_REDIRECT=False)
class ActiveNavigationRenderingTests(TestCase):
    def setUp(self):
        self.client = Client(HTTP_HOST="padikiartgallery.com",
                             HTTP_X_FORWARDED_PROTO="https")

    @staticmethod
    def current_link_labels(html, nav_class):
        section = re.search(
            r'<nav class="' + re.escape(nav_class) + r'"[^>]*>(.*?)</nav>',
            html, flags=re.DOTALL,
        )
        assert section, "Expected navigation region missing"
        links = re.findall(
            r'<a\b([^>]*)>(.*?)</a>', section.group(1), flags=re.DOTALL,
        )
        return [
            re.sub(r"<[^>]+>", "", label).strip()
            for attrs, label in links if 'aria-current="page"' in attrs
        ]

    def test_server_highlights_current_menu_and_mobile_dock(self):
        cases = (
            ("/artworks/", "Art Gallery", "Explore"),
            ("/shop/", "Shop Art", "Explore"),
            ("/collections/", "Collections", "Explore"),
            ("/exhibitions/", "Viewing Rooms", "Explore"),
            ("/contact/", "Contact", None),
            ("/commission/", "Commission", None),
            ("/viewing/", "Viewings", "Visit"),
            ("/collector/saved/", "My gallery", "Saved"),
        )
        for path, main, dock in cases:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                html = response.content.decode("utf-8")
                self.assertEqual(self.current_link_labels(html, "site-nav"), [main])
                self.assertEqual(self.current_link_labels(html, "mobile-dock"),
                                 [dock] if dock else [])

    def test_cart_active_state_on_cart_page_and_header_bag(self):
        response = self.client.get("/cart/")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode("utf-8")
        self.assertEqual(self.current_link_labels(html, "mobile-dock"), ["Bag"])
        self.assertIn('class="cart-link"', html)
        self.assertRegex(html, r'<a href="/cart/" class="cart-link"[^>]+aria-current="page"')
        self.assertEqual(self.current_link_labels(html, "site-nav"), [])
