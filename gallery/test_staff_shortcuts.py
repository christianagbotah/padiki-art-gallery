"""Wagtail staff shortcut visibility and privilege separation."""
from types import SimpleNamespace
from django.test import RequestFactory, SimpleTestCase
from unittest.mock import patch
from gallery.wagtail_hooks import gallery_desks_menu, ProtectedShortcut


class GallerySidebarTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def request(self, is_staff=True, is_authenticated=True, perms=(), is_superuser=False):
        user = SimpleNamespace(
            is_staff=is_staff, is_authenticated=is_authenticated,
            is_superuser=is_superuser,
            has_perm=lambda permission: permission in perms,
        )
        request = self.factory.get("/admin/")
        request.user = user
        return request

    def test_shortcuts_are_private_and_use_named_protected_routes(self):
        shortcut = ProtectedShortcut(
            "Artwork content", "catalogue_quality",
            lambda user: user.has_perm("gallery.change_artwork"), order=100,
        )
        self.assertEqual(shortcut.url, "/ops/catalogue/")
        self.assertFalse(shortcut.is_shown(self.request(is_authenticated=False)))
        self.assertFalse(shortcut.is_shown(self.request(is_staff=False, perms=("gallery.change_artwork",))))
        self.assertFalse(shortcut.is_shown(self.request()))
        self.assertTrue(shortcut.is_shown(self.request(perms=("gallery.change_artwork",))))

    def test_finance_shortcuts_do_not_leak_to_content_editors(self):
        shortcut = ProtectedShortcut(
            "Orders & refunds", "finance_ops",
            lambda user: user.is_superuser or user.has_perm("gallery.change_order"),
            order=130,
        )
        self.assertFalse(shortcut.is_shown(self.request(perms=("gallery.change_artwork",))))
        self.assertTrue(shortcut.is_shown(self.request(perms=("gallery.change_order",))))
        self.assertTrue(shortcut.is_shown(self.request(is_superuser=True)))

    def test_gallery_menu_uses_private_operations_destinations(self):
        item = gallery_desks_menu()
        self.assertEqual(item.label, "Gallery operations")
        menu = item.menu
        urls = [shortcut.url for shortcut in menu.items]
        self.assertEqual(
            urls,
            ["/ops/catalogue/", "/ops/editorial/", "/ops/enquiries/",
             "/ops/finance/", "/ops/readiness/"],
        )
