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

    def test_nested_disclosures_keep_all_destinations_and_one_active_link(self):
        public_groups = {
            "Discover": ("Collections", "Viewing Rooms", "Art Finder"),
            "Stories": ("Our Story", "Journal", "Events"),
            "Connect": ("Viewings", "Commission", "Contact"),
        }
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        menu = re.search(r'<nav class="site-nav"[^>]*>(.*?)</nav>', html, re.S).group(1)
        self.assertEqual(
            re.findall(r'<a class="nav-direct"[^>]*>(.*?)</a>', menu, re.S),
            ["Art Gallery", "Shop Art", "My gallery"],
        )
        groups = re.findall(
            r'<details class="([^"]*)" data-nav-group>\s*'
            r'<summary class="nav-parent">\s*([^<]+?)\s*<span[^>]*></span></summary>\s*'
            r'<div class="nav-submenu[^"]*">(.*?)</div>\s*</details>',
            menu, re.S,
        )
        self.assertEqual(len(groups), 3)
        for classes, title, body in groups:
            title = title.strip()
            self.assertIn(title, public_groups)
            actual = re.findall(r'<a\b[^>]*>(.*?)</a>', body, re.S)
            self.assertEqual(tuple(actual), public_groups[title])
            self.assertNotIn("has-active-child", classes)
        self.assertNotIn(">Staff <", menu)
        self.assertIn("css/site-navigation.", html)
        self.assertIn("js/site-navigation.", html)

    def test_active_parent_and_exact_child_for_nested_pages(self):
        cases = (
            ("/collections/", "Discover", "Collections"),
            ("/exhibitions/", "Discover", "Viewing Rooms"),
            ("/art-finder/", "Discover", "Art Finder"),
            ("/about/", "Stories", "Our Story"),
            ("/journal/", "Stories", "Journal"),
            ("/events/", "Stories", "Events"),
            ("/viewing/", "Connect", "Viewings"),
            ("/commission/", "Connect", "Commission"),
            ("/contact/", "Connect", "Contact"),
            ("/shop/", None, "Shop Art"),
            ("/artworks/", None, "Art Gallery"),
        )
        for path, parent, selected in cases:
            with self.subTest(path=path):
                # Wagtail editorial pages are populated on production, not in
                # this isolated SQLite test database. Exercise their mapped
                # section against the real shared header on a known public URL.
                editorial = {"/about/": "about", "/journal/": "journal",
                             "/events/": "events"}
                if path in editorial:
                    from unittest.mock import patch
                    with patch("gallery.navigation.active_section",
                               return_value=editorial[path]):
                        response = self.client.get("/artworks/")
                else:
                    response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                html = response.content.decode()
                self.assertEqual(self.current_link_labels(html, "site-nav"), [selected])
                menu = re.search(r'<nav class="site-nav"[^>]*>(.*?)</nav>', html, re.S).group(1)
                groups = re.findall(
                    r'<details class="([^"]*)" data-nav-group>\s*'
                    r'<summary class="nav-parent">\s*([^<]+?)\s*<span[^>]*></span></summary>',
                    menu, re.S,
                )
                active = [name.strip() for classes, name in groups
                          if "has-active-child" in classes]
                self.assertEqual(active, [parent] if parent else [])

    def test_permission_scoped_staff_dropdown_not_visible_to_collectors(self):
        from django.contrib.auth.models import Permission, User

        anonymous = self.client.get("/")
        self.assertNotContains(anonymous, ">Staff <")
        editor = User.objects.create_user(
            username="padiki-catalogue-nav-test", password="testing-only",
            is_active=True, is_staff=True,
        )
        permission = Permission.objects.get(
            content_type__app_label="gallery", codename="change_artwork",
        )
        editor.user_permissions.add(permission)
        self.client.force_login(editor)
        response = self.client.get("/ops/catalogue/")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        menu = re.search(r'<nav class="site-nav"[^>]*>(.*?)</nav>', html, re.S).group(1)
        self.assertIn(">Staff <", menu)
        self.assertIn("nav-group nav-staff has-active-child", menu)
        self.assertIn('aria-current="page">Catalogue desk', menu)
        self.assertNotIn(">Finance desk", menu)
        self.assertNotIn(">Launch desk", menu)
        self.assertNotIn(">Enquiry desk", menu)
        superuser = User.objects.create_superuser(
            username="padiki-admin-nav-test", email="staff@example.invalid",
            password="testing-only",
        )
        self.client.force_login(superuser)
        admin = self.client.get("/ops/finance/")
        self.assertEqual(admin.status_code, 200)
        html = admin.content.decode()
        menu = re.search(r'<nav class="site-nav"[^>]*>(.*?)</nav>', html, re.S).group(1)
        self.assertIn('aria-current="page">Finance desk', menu)
        self.assertIn(">Launch desk", menu)
        self.assertIn(">Enquiry desk", menu)
        self.assertIn(">Catalogue desk", menu)
        self.assertIn("nav-group nav-staff has-active-child", menu)
