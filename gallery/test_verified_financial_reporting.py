"""Financial reporting must never invent a verified acquisition from a paid label.

The same exact approved checkout total is used by fulfillment, acquisition
conversion, and the private sales dashboard/CSV. Test all three finance views
against incorrect or duplicate provider-attempt data.
"""
import csv
import io
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from gallery.models import Artwork, Enquiry, Order, OrderLine, OrderFulfilment, PaymentAttempt
from gallery.ops_insights import _metrics


@override_settings(SECURE_SSL_REDIRECT=False)
class VerifiedFinancialReportingTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_superuser(
            username="padiki-finance-qa", email="staff@example.invalid", password="not-in-use",
        )
        self.client = Client(
            HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https",
        )
        self.client.force_login(self.staff)
        self.art = Artwork.objects.create(
            title="Original Test Painting", slug="original-test-painting",
            for_sale=True, available=True, inventory=5, price=Decimal("850.00"),
        )

    def order(self, *, amount="850.00", payment_amount=None, verified=True,
              fulfilment="pickup", shipping=None, status="paid"):
        row = Order.objects.create(
            customer_name="Collector", email="buyer@example.invalid",
            phone="0241234567", fulfilment=fulfilment, status=status,
            subtotal=Decimal(amount),
        )
        OrderLine.objects.create(
            order=row, artwork=self.art, artwork_title=self.art.title,
            unit_price=Decimal(amount), quantity=1,
        )
        if shipping is not None:
            OrderFulfilment.objects.create(order=row, shipping_quote=Decimal(shipping))
        if payment_amount is not None:
            PaymentAttempt.objects.create(
                order=row, provider="hubtel", status="paid",
                amount=Decimal(payment_amount),
                verified_at=timezone.now() if verified else None,
            )
        return row

    def stats(self):
        return _metrics(timezone.now() - timedelta(days=30))

    def export(self):
        result = self.client.get("/ops/insights/export/?days=30")
        self.assertEqual(result.status_code, 200)
        self.assertIn("no-store", result["Cache-Control"])
        self.assertEqual(result["X-Robots-Tag"], "noindex, nofollow")
        return list(csv.DictReader(io.StringIO(result.content.decode("utf-8-sig"))))

    def test_paid_label_with_wrong_or_unverified_amount_is_not_revenue(self):
        short = self.order(payment_amount="849.99")
        unverified = self.order(payment_amount="850.00", verified=False)
        wrong_quote = self.order(
            payment_amount="900.00", fulfilment="delivery", shipping="75.00",
        )
        no_quote = self.order(
            payment_amount="900.00", fulfilment="delivery",
        )
        stats = self.stats()
        self.assertEqual(stats["verified_orders"], 0)
        self.assertEqual(stats["verified_sales"], Decimal("0.00"))
        self.assertFalse(stats["top_sales"])
        self.assertEqual(stats["enquiries_verified_conversions"], 0)
        self.assertFalse(stats["has_sales"])
        csv_rows = self.export()
        self.assertEqual(len(csv_rows), 4)
        self.assertEqual({r["Order reference"] for r in csv_rows},
                         {x.reference for x in [short, unverified, wrong_quote, no_quote]})
        self.assertTrue(all(r["Verified provider payment"] == "NO" for r in csv_rows))
        self.assertTrue(all(r["Verified collection (cedis)"] == "0.00" for r in csv_rows))

    def test_shipping_inclusive_verified_delivery_matches_across_dashboard_csv(self):
        row = self.order(
            payment_amount="925.25", fulfilment="delivery", shipping="75.25",
        )
        Enquiry.objects.create(
            name="Collector", email=row.email, subject="Interested in painting",
            message="I would like this artwork", status="converted", related_order=row,
        )
        stats = self.stats()
        self.assertEqual(stats["verified_orders"], 1)
        self.assertEqual(stats["verified_sales"], Decimal("925.25"))
        self.assertEqual(stats["top_sales"][0]["qty"], 1)
        self.assertEqual(stats["enquiries_verified_conversions"], 1)
        self.assertEqual(sum(p["value"] for p in stats["bars"]), Decimal("925.25"))
        self.assertTrue(stats["has_sales"])
        row_data = self.export()[0]
        self.assertEqual(row_data["Verified provider payment"], "YES")
        self.assertEqual(row_data["Artwork subtotal (cedis)"], "850.00")
        self.assertEqual(row_data["Approved delivery (cedis)"], "75.25")
        self.assertEqual(row_data["Verified collection (cedis)"], "925.25")
        self.assertNotIn(row.email, self.client.get(
            "/ops/insights/export/?days=30").content.decode())

    def test_duplicate_paid_attempt_does_not_double_count_one_acquisition(self):
        row = self.order(payment_amount="850.00")
        PaymentAttempt.objects.create(
            order=row, provider="paystack", status="paid",
            amount=Decimal("850.00"), verified_at=timezone.now(),
        )
        stats = self.stats()
        self.assertEqual(stats["verified_orders"], 1)
        self.assertEqual(stats["verified_sales"], Decimal("850.00"))
        self.assertEqual(sum(p["value"] for p in stats["bars"]), Decimal("850.00"))
        self.assertEqual(len(self.export()), 1)
        self.assertEqual(self.export()[0]["Verified collection (cedis)"], "850.00")

    def test_refunded_and_unpaid_orders_are_not_active_sales(self):
        self.order(payment_amount="850.00", status="refunded")
        self.order(payment_amount="850.00", status="pending")
        pending_refund = self.order(payment_amount="850.00", status="refund_pending")
        stats = self.stats()
        self.assertEqual(stats["verified_orders"], 1)
        self.assertEqual(stats["verified_sales"], Decimal("850.00"))
        exports = {r["Order reference"]: r for r in self.export()}
        self.assertEqual(exports[pending_refund.reference]["Verified provider payment"], "YES")
        self.assertEqual(sum(r["Verified provider payment"] == "YES"
                             for r in exports.values()), 1)

    def test_finance_data_remains_permission_scoped(self):
        anon = Client(
            HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https",
        )
        for url in ("/ops/insights/", "/ops/insights/export/"):
            self.assertIn(anon.get(url).status_code, (302, 403))
        outsider = User.objects.create_user(
            username="padiki-outsider", email="outsider@example.invalid",
            password="not-in-use",
        )
        anon.force_login(outsider)
        for url in ("/ops/insights/", "/ops/insights/export/"):
            self.assertIn(anon.get(url).status_code, (302, 403))
