"""Permission-scoped in-CMS queue, with accurate live counts and no PII leaks."""
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, RequestFactory, TestCase, override_settings
from django.utils import timezone

from gallery.models import Artwork, Enquiry, Order
from gallery.staff_action_queue import (
    GalleryActionQueuePanel, action_items, permitted_sections,
)
from gallery.wagtail_hooks import gallery_action_queue_home


@override_settings(SECURE_SSL_REDIRECT=False)
class StaffGalleryActionQueueTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(
            username="padiki-action-admin",
            email="action@example.invalid",
            password="NotForProduction123!",
        )
        self.editor = User.objects.create_user(
            username="art-content-user", password="NotForProduction123!",
            is_staff=True,
        )
        self.editor.user_permissions.add(Permission.objects.get(
            content_type__app_label="gallery", codename="change_artwork",
        ))
        self.finance = User.objects.create_user(
            username="finance-user", password="NotForProduction123!",
            is_staff=True,
        )
        self.finance.user_permissions.add(Permission.objects.get(
            content_type__app_label="gallery", codename="change_order",
        ))
        self.enquiry_staff = User.objects.create_user(
            username="enquiry-user", password="NotForProduction123!",
            is_staff=True,
        )
        self.enquiry_staff.user_permissions.add(Permission.objects.get(
            content_type__app_label="gallery", codename="change_enquiry",
        ))
        self.order = Order.objects.create(
            customer_name="Private Collector",
            email="privatecollector@example.invalid",
            phone="0240000000", subtotal=Decimal("450.00"), status="pending",
        )
        self.enquiry = Enquiry.objects.create(
            name="Gallery Visitor", email="visitor@example.invalid",
            subject="Purchase enquiry", message="A private viewing request",
            status="new", next_follow_up=timezone.localdate()-timedelta(days=1),
        )
        self.art = Artwork.objects.create(
            title="Untitled Work", slug="untitled-work-action", category="abstract",
            price=Decimal("450.00"), inventory=1, available=True, for_sale=True,
            description="", medium="", dimensions="", year="",
        )

    def test_order_count_visible_to_finance_but_not_editor(self):
        finance_rows = action_items(self.finance)
        self.assertEqual(finance_rows[0]["count"], 1)
        self.assertEqual(finance_rows[0]["url"], "/ops/finance/")
        finance_names = " ".join(row["name"] for row in finance_rows)
        self.assertNotIn("New collector enquiries", finance_names)
        self.assertNotIn("Sale-listed artworks", finance_names)
        editor_rows = action_items(self.editor)
        self.assertTrue(any("Sale-listed artworks" in row["name"] for row in editor_rows))
        self.assertNotIn("Purchase requests", str(editor_rows))
        self.assertNotIn("privatecollector@example.invalid", str(editor_rows))
        self.assertNotIn("0240000000", str(editor_rows))

    def test_catalogue_content_and_sale_setup_link_to_matching_worklists(self):
        rows = action_items(self.editor)
        content = next(row for row in rows if row["name"].startswith("Sale-listed artworks"))
        concerns = next(row for row in rows if row["name"] == "Artwork sale setup concerns")
        self.assertEqual(content["count"], 1)
        self.assertEqual(content["url"], "/ops/catalogue/?status=needs_details")
        # This test original has no main image, which is also a sale setup issue.
        self.assertEqual(concerns["count"], 1)
        self.assertEqual(concerns["url"], "/ops/catalogue/?status=commerce_issues")

    def test_enquiry_user_only_sees_inbox_and_due_followups(self):
        rows = action_items(self.enquiry_staff)
        self.assertEqual(len(rows), 2)
        self.assertEqual([row["count"] for row in rows], [1, 1])
        self.assertEqual(rows[0]["url"], "/ops/enquiries/?status=new")
        self.assertEqual(rows[1]["url"], "/ops/enquiries/?due=due")

    def test_counts_change_when_order_and_lead_progress(self):
        self.assertEqual(action_items(self.finance)[0]["count"], 1)
        self.order.status = "confirmed"
        self.order.save(update_fields=["status"])
        self.assertEqual(action_items(self.finance)[0]["count"], 0)
        self.enquiry.status = "closed"
        self.enquiry.save(update_fields=["status"])
        self.assertEqual([item["count"] for item in action_items(self.enquiry_staff)], [0, 0])

    def test_queue_hook_does_not_render_to_unprivileged_users(self):
        factory = RequestFactory()
        request = factory.get("/admin/")
        for user in (SimpleNamespace(
            is_authenticated=False, is_staff=False, is_active=False,
        ), UserAnonymous(),):
            request.user = user
            panels = []
            gallery_action_queue_home(request, panels)
            self.assertEqual(panels, [])
        plain = get_user_model().objects.create_user(
            "staff-no-gallery-perms", password="NotForProduction123!", is_staff=True,
        )
        request.user = plain
        panels = []
        gallery_action_queue_home(request, panels)
        self.assertEqual(panels, [])
        request.user = self.admin
        gallery_action_queue_home(request, panels)
        self.assertEqual(len(panels), 1)
        self.assertIsInstance(panels[0], GalleryActionQueuePanel)

    def test_panel_html_contains_only_permitted_counts_not_customer_details(self):
        html = GalleryActionQueuePanel(self.finance).render_html({})
        self.assertIn("Your gallery action queue.", html)
        self.assertIn("Purchase requests awaiting gallery confirmation", html)
        self.assertNotIn("New collector enquiries", html)
        self.assertNotIn("privatecollector@example.invalid", html)
        self.assertNotIn("Gallery Visitor", html)
        self.assertNotIn("<form", html)

    def test_superuser_wagtail_home_renders_panel_and_styles(self):
        client = Client(
            HTTP_HOST="padikiartgallery.com",
            HTTP_X_FORWARDED_PROTO="https",
        )
        client.force_login(self.admin)
        response = client.get("/admin/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your gallery action queue.")
        self.assertContains(response, "Purchase requests awaiting gallery confirmation")
        self.assertContains(response, "Sale-listed artworks requiring factual content")
        self.assertContains(response, "css/wagtail-ops-queue.")
        self.assertNotContains(response, "privatecollector@example.invalid")
        self.assertNotContains(response, "0240000000")


class UserAnonymous:
    is_authenticated = False
    is_staff = False
    is_active = False
