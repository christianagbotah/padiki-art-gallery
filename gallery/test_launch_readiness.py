"""Launch readiness desk: access control, no external actions, truthful data."""
from unittest.mock import patch
from decimal import Decimal
from datetime import timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from wagtail.models import Page

from .launch_readiness import (
    readiness_snapshot, latest_restore_status, latest_media_recovery_status,
)
from .models import Artwork, Enquiry, Order, PaymentAttempt, OrderFulfilment


class LaunchReadinessTests(TestCase):
    def setUp(self):
        self.client = Client(HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https")
        self.admin = get_user_model().objects.create_superuser(
            username="padiki-launch-admin", email="admin@example.invalid",
            password="testing-only-not-for-production"
        )
        self.url = "/ops/readiness/"

    def test_public_is_not_allowed_to_view_operational_metrics(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response["Location"])

    def test_logged_in_non_staff_is_rejected(self):
        visitor = get_user_model().objects.create_user(
            username="visitor", email="visitor@example.invalid", password="testing-only"
        )
        self.client.force_login(visitor)
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_staff_without_finance_permission_is_rejected(self):
        staff = get_user_model().objects.create_user(
            username="other-editor", email="other@example.invalid", password="testing-only",
            is_staff=True
        )
        self.client.force_login(staff)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    @override_settings(EMAIL_HOST="", HUBTEL_LIVE_ENABLED=False,
                       PAYSTACK_LIVE_ENABLED=False, FLUTTERWAVE_LIVE_ENABLED=False,
                       HUBTEL_SMS_ENABLED=False)
    def test_launch_dashboard_shows_truthful_gaps_and_no_sensitive_secrets(self):
        Artwork.objects.create(
            title="Uncatalogued original", slug="uncatalogued-original",
            for_sale=True, available=True, inventory=1, category="abstract",
            price=Decimal("750.00"), description="", medium="", dimensions="", year=""
        )
        Order.objects.create(
            customer_name="Test collector", email="collector@example.invalid",
            phone="0241234567", subtotal=Decimal("750.00"), status="pending"
        )
        Enquiry.objects.create(
            name="Test lead", email="lead@example.invalid", message="I wish to visit.",
            subject="Inquiry", status="new"
        )
        self.client.force_login(self.admin)
        with patch("gallery.launch_readiness.latest_backup_status",
                   return_value={"ok":True,"label":"Recent database backup found"}):
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Unconfirmed gallery orders")
        self.assertContains(response, "Physical dimensions")
        self.assertContains(response, "Customer email")
        self.assertContains(response, "SMTP delivery not configured")
        self.assertContains(response, "Never lose a collector")
        self.assertEqual(response.context["incomplete_artworks"], 1)
        self.assertEqual(response.context["missing_fields"]["Medium / technique"], 1)
        self.assertEqual(response.context["missing_fields"]["Main artwork image"], 1)
        outstanding = {
            item["title"]: item["count"]
            for item in response.context["outstanding"]
        }
        self.assertEqual(outstanding["Unconfirmed gallery orders"], 1)
        self.assertEqual(outstanding["New collector enquiries"], 1)
        self.assertEqual(outstanding["Provider-paid stock allocation exceptions"], 0)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertNotContains(response, "testing-only-not-for-production")

    @override_settings(EMAIL_HOST="smtp.example.invalid",
                       EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend",
                       PAYSTACK_SECRET_KEY="dummy-padiki-only",
                       PAYSTACK_LIVE_ENABLED=True, PAYSTACK_REFUND_ENABLED=False,
                       HUBTEL_LIVE_ENABLED=False, FLUTTERWAVE_LIVE_ENABLED=False)
    def test_provider_configuration_independent_of_refund_and_email(self):
        with patch("gallery.launch_readiness.latest_backup_status",
                   return_value={"ok":False, "label":"No readable backup found"}):
            snapshot = readiness_snapshot()
        self.assertEqual(snapshot["cards"][2]["status"], "configured")
        self.assertIn("live transaction certification outstanding", snapshot["cards"][2]["result"])
        self.assertEqual(snapshot["cards"][3]["status"], "blocked")
        self.assertEqual(snapshot["cards"][4]["status"], "configured")
        self.assertIn("delivery certification outstanding", snapshot["cards"][4]["result"])
        self.assertEqual(snapshot["cards"][6]["status"], "needs_work")
        self.assertEqual(snapshot["configured_count"], 2)
        self.assertEqual(snapshot["ready_count"], sum(
            row["status"]=="ready" for row in snapshot["cards"]
        ))

    def test_catalogue_whitespace_and_invalid_sale_price_are_not_marked_complete(self):
        Artwork.objects.create(
            title="Missing actual facts", slug="missing-factual-descriptions",
            for_sale=True, available=True, inventory=1,
            description=" \t ", medium="  ", dimensions=" ",
            year="   ", price=Decimal("150.00"), sale_price=Decimal("150.00")
        )
        snapshot=readiness_snapshot()
        self.assertEqual(snapshot["incomplete_artworks"],1)
        self.assertEqual(snapshot["missing_fields"]["Artwork story"],1)
        self.assertEqual(snapshot["missing_fields"]["Medium / technique"],1)
        self.assertEqual(snapshot["missing_fields"]["Physical dimensions"],1)
        self.assertEqual(snapshot["missing_fields"]["Creation year / period"],1)
        self.assertEqual(snapshot["missing_fields"]["Special price invalid"],1)

    def test_paid_label_or_wrong_shipping_total_never_counts_as_verified_sale(self):
        first=Order.objects.create(
            customer_name="Collector", email="collector@example.invalid",
            phone="0241234567", status="paid", subtotal=Decimal("100.00")
        )
        attempt=PaymentAttempt.objects.create(
            order=first, status="paid", amount=Decimal("100.00")
        )
        snapshot=readiness_snapshot()
        self.assertEqual(snapshot["verified_sales"],0)
        attempt.verified_at=timezone.now()
        attempt.amount=Decimal("99.99")
        attempt.save(update_fields=["verified_at","amount"])
        self.assertEqual(readiness_snapshot()["verified_sales"],0)
        attempt.amount=Decimal("100.00")
        attempt.save(update_fields=["amount"])
        self.assertEqual(readiness_snapshot()["verified_sales"],1)
        delivery=Order.objects.create(
            customer_name="Collector 2", email="collector2@example.invalid",
            phone="0241234567", status="paid", subtotal=Decimal("100.00"),
            fulfilment="delivery"
        )
        OrderFulfilment.objects.create(order=delivery,shipping_quote=Decimal("25.25"))
        paid=PaymentAttempt.objects.create(
            order=delivery, amount=Decimal("100.00"),
            status="paid",verified_at=timezone.now(),
        )
        self.assertEqual(readiness_snapshot()["verified_sales"],1)
        paid.amount=Decimal("125.25")
        paid.save(update_fields=["amount"])
        self.assertEqual(readiness_snapshot()["verified_sales"],2)
        delivery.status="refunded"
        delivery.save(update_fields=["status"])
        self.assertEqual(readiness_snapshot()["verified_sales"],1)

    @override_settings(EMAIL_HOST="smtp.test.invalid",
                       EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_test_email_backend_is_not_certified_as_smtp(self):
        snapshot=readiness_snapshot()
        self.assertEqual(snapshot["cards"][4]["status"],"blocked")

    def test_internal_wagtail_root_not_counted_as_public_seo_gap(self):
        all_missing = Page.objects.live().public().filter(search_description="").count()
        internal_missing = Page.objects.live().public().filter(
            depth=1, search_description="").count()
        snapshot = readiness_snapshot()
        self.assertEqual(snapshot["pages_missing_seo"], all_missing - internal_missing)
        self.assertEqual(snapshot["live_pages"], Page.objects.live().public().exclude(depth=1).count())


    def test_restore_rehearsal_needs_a_recent_real_success_marker(self):
        with TemporaryDirectory() as folder:
            marker = Path(folder) / "restore-rehearsal.json"
            with patch("gallery.launch_readiness.RESTORE_STATUS_FILE", marker):
                self.assertFalse(latest_restore_status()["ok"])
                marker.write_text("not-json")
                self.assertFalse(latest_restore_status()["ok"])
                marker.write_text(json.dumps({
                    "verified_at": timezone.now().isoformat(),
                    "status": "passed", "restored_schema": True,
                    "isolated_database_removed": False,
                }))
                self.assertFalse(latest_restore_status()["ok"])
                marker.write_text(json.dumps({
                    "verified_at": (timezone.now() - timedelta(days=32)).isoformat(),
                    "status": "passed", "restored_schema": True,
                    "isolated_database_removed": True,
                }))
                self.assertFalse(latest_restore_status()["ok"])
                marker.write_text(json.dumps({
                    "verified_at": timezone.now().isoformat(),
                    "status": "passed", "restored_schema": True,
                    "isolated_database_removed": True,
                }))
                self.assertTrue(latest_restore_status()["ok"])
                snapshot = readiness_snapshot()
                self.assertEqual(snapshot["cards"][7]["status"], "ready")
                self.assertIn("Isolated database restore", snapshot["cards"][7]["result"])
                self.assertEqual(len(snapshot["cards"]), 9)

    def test_media_restore_recovery_card_requires_fresh_matching_archive(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "media-20261127T000000Z.tar.gz"
            archive.write_bytes(b"fixture for metadata tests")
            sidecar = root / (archive.name + ".sha256")
            digest = "a" * 64
            sidecar.write_text(digest + "  " + archive.name + "\\n")
            marker = root / "media-restore-rehearsal.json"
            data = {
                "verified_at": timezone.now().isoformat(), "status": "passed",
                "archive_name": archive.name, "archive_sha256": digest,
                "source_bytes_matched": True,
                "isolated_copy_removed": True,
            }
            with patch("gallery.launch_readiness.BACKUP_DIRECTORY", root), patch(
                "gallery.launch_readiness.MEDIA_RESTORE_STATUS_FILE", marker
            ):
                self.assertFalse(latest_media_recovery_status()["ok"])
                marker.write_text(json.dumps(data))
                self.assertTrue(latest_media_recovery_status()["ok"])
                self.assertEqual(readiness_snapshot()["cards"][8]["status"], "ready")
                data["archive_name"] = "media-unrelated.tar.gz"
                marker.write_text(json.dumps(data))
                self.assertFalse(latest_media_recovery_status()["ok"])
                data["archive_name"] = archive.name
                data["isolated_copy_removed"] = False
                marker.write_text(json.dumps(data))
                self.assertFalse(latest_media_recovery_status()["ok"])
                data["isolated_copy_removed"] = True
                data["verified_at"] = (
                    timezone.now() - timedelta(days=9)
                ).isoformat()
                marker.write_text(json.dumps(data))
                self.assertFalse(latest_media_recovery_status()["ok"])
                data["verified_at"] = timezone.now().isoformat()
                marker.write_text(json.dumps(data))
                sidecar.unlink()
                self.assertFalse(latest_media_recovery_status()["ok"])
                sidecar.write_text(digest + "  " + archive.name + "\\n")
                marker.write_text("invalid json")
                self.assertFalse(latest_media_recovery_status()["ok"])

    def test_post_does_not_trigger_actions(self):
        self.client.force_login(self.admin)
        with patch("gallery.launch_readiness.readiness_snapshot") as checked:
            response = self.client.post(self.url, {"payment": "yes"})
            self.assertEqual(response.status_code, 405)
            checked.assert_not_called()
