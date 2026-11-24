"""Shipping quotes are precise, staff-only and never themselves charge collectors."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings

from gallery.fulfilment import quote_delivery
from gallery.models import Order, OrderFulfilment, PaymentAttempt


class ShippingQuotePrecisionTests(TestCase):
    def setUp(self):
        user = get_user_model()
        self.staff = user.objects.create_superuser(
            "quote-manager", "manager@example.invalid", "testing-only"
        )
        self.visitor = user.objects.create_user(
            "quote-visitor", "visitor@example.invalid", "testing-only"
        )
        self.order = Order.objects.create(
            customer_name="Private collector", email="collector@example.invalid",
            phone="0241112233", fulfilment="delivery", status="confirmed",
            delivery_address="Accra, Ghana", subtotal=Decimal("490.00"),
        )

    def test_staff_can_quote_exactly_and_artwork_checkout_subtotal_is_unchanged(self):
        record, error = quote_delivery(self.order, self.staff, "35.25")
        self.assertEqual(error, "")
        self.assertEqual(record.shipping_quote, Decimal("35.25"))
        self.assertEqual(record.updated_by, self.staff)
        self.order.refresh_from_db()
        self.assertEqual(self.order.subtotal, Decimal("490.00"))
        self.assertEqual(PaymentAttempt.objects.count(), 0)
        record, error = quote_delivery(self.order, self.staff, "0")
        self.assertEqual(error, "")
        self.assertEqual(record.shipping_quote, Decimal("0.00"))

    def test_invalid_shipping_quote_cannot_be_silently_rounded_or_stored(self):
        invalid = ("NaN", "Infinity", "-Infinity", "-0.01", "100000.01",
                   "15.004", "23.999", "not-an-amount", "1e999999",
                   float("nan"), float("inf"))
        for proposed in invalid:
            with self.subTest(proposed=proposed):
                record, error = quote_delivery(self.order, self.staff, proposed)
                self.assertIsNone(record)
                self.assertTrue(error)
                self.assertFalse(OrderFulfilment.objects.filter(order=self.order).exists())

    def test_quote_cannot_be_changed_after_order_finished_or_refund_started(self):
        record, error = quote_delivery(self.order, self.staff, "49.00")
        self.assertEqual(error, "")
        for status in ("fulfilled", "cancelled", "refunded", "refund_pending"):
            with self.subTest(status=status):
                self.order.status = status
                self.order.save(update_fields=["status"])
                refused, message = quote_delivery(self.order, self.staff, "9.00")
                self.assertIsNone(refused)
                self.assertIn("cannot be requoted", message)
                record.refresh_from_db()
                self.assertEqual(record.shipping_quote, Decimal("49.00"))

    def test_dispatched_delivery_cannot_be_requoted(self):
        record, error = quote_delivery(self.order, self.staff, "70.00")
        self.assertEqual(error, "")
        record.status = "shipped"
        record.save(update_fields=["status"])
        refused, message = quote_delivery(self.order, self.staff, "35.00")
        self.assertIsNone(refused)
        self.assertIn("cannot be requoted", message)
        record.refresh_from_db()
        self.assertEqual(record.shipping_quote, Decimal("70.00"))

    def test_paid_delivery_quote_remains_explicitly_separate_from_artwork_payment(self):
        self.order.status = "paid"
        self.order.save(update_fields=["status"])
        record, error = quote_delivery(self.order, self.staff, "48.75")
        self.assertEqual(error, "")
        self.assertEqual(record.shipping_quote, Decimal("48.75"))
        self.order.refresh_from_db()
        self.assertEqual(self.order.subtotal, Decimal("490.00"))

    def test_collection_orders_and_nonstaff_cannot_create_shipping_quote(self):
        result, message = quote_delivery(self.order, self.visitor, "30.00")
        self.assertIsNone(result)
        self.assertIn("permissions", message.lower())
        self.order.fulfilment = "pickup"
        self.order.save(update_fields=["fulfilment"])
        result, message = quote_delivery(self.order, self.staff, "30.00")
        self.assertIsNone(result)
        self.assertIn("gallery collection", message)
        self.assertFalse(OrderFulfilment.objects.exists())

    @override_settings(PAYSTACK_LIVE_ENABLED=True,
                       PAYSTACK_SECRET_KEY="testing-only-merchant-key")
    def test_quoted_delivery_order_displays_approved_total_before_checkout(self):
        record, error = quote_delivery(self.order, self.staff, "42.50")
        self.assertEqual(error, "")
        collector = Client(HTTP_HOST="padikiartgallery.com",
                           HTTP_X_FORWARDED_PROTO="https")
        session = collector.session
        session["padiki_last_order"] = self.order.reference
        session.save()
        response = collector.get("/order/" + self.order.reference + "/confirmed/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "approved this delivery quotation")
        self.assertContains(response, "₵42.50")
        self.assertContains(response, "₵532.50")
        self.assertContains(response, "Pay with Paystack")
