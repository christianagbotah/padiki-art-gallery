"""Authenticated paid-money / unsafe original allocation regression cases.

No real providers are called; all transaction IDs and actors are synthetic.
An inventory exception is NEVER treated as a failed bank payment.
"""
from decimal import Decimal
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from gallery.certificates import issue_certificate
from gallery.fulfilment import update_fulfilment
from gallery.launch_readiness import readiness_snapshot
from gallery.models import (
    Artwork, ArtworkReservation, Order, OrderLine, PaymentAttempt,
    PaymentStockIncident, TransactionalSMS,
)
from gallery.order_amounts import has_verified_checkout_payment
from gallery.payments import settle_verified_payment
from gallery.reservations import reserve_for_order
from gallery.ops_insights import _metrics


@override_settings(SECURE_SSL_REDIRECT=False, HUBTEL_SMS_ENABLED=False)
class VerifiedPaymentStockIncidentTests(TestCase):
    def setUp(self):
        self.art = Artwork.objects.create(
            title="Unique original", slug="settlement-unique-original",
            medium="Acrylic", dimensions="50 × 60 cm", artist_name="Verified Artist",
            price=Decimal("410.00"), inventory=1, available=True, for_sale=True,
        )
        self.order = Order.objects.create(
            customer_name="Private collector", email="collector@example.invalid",
            phone="0241234567", subtotal=Decimal("410.00"),
            status="confirmed", fulfilment="pickup",
        )
        self.line = OrderLine.objects.create(
            order=self.order, artwork=self.art, artwork_title=self.art.title,
            quantity=1, unit_price=Decimal("410.00"),
        )
        self.attempt = PaymentAttempt.objects.create(
            order=self.order, provider="hubtel", amount=Decimal("410.00"),
            status="initiated",
        )
        self.actor = get_user_model().objects.create_superuser(
            "stock-reviewer", "stock-review@example.invalid", "test-only"
        )
        self.client = Client(
            HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https"
        )
        self.client.force_login(self.actor)
        self.buyer = Client(
            HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https"
        )
        session = self.buyer.session
        session["padiki_last_order"] = self.order.reference
        session.save()

    def reserve(self, order=None):
        target = order or self.order
        valid, reason = reserve_for_order(target)
        self.assertTrue(valid, reason)
        return ArtworkReservation.objects.get(order_line=self.line)

    def settle(self):
        return settle_verified_payment(
            self.attempt,
            provider_transaction_id="verified-stock-test-transaction-0001",
            payment_method="mobilemoney",
        )

    def test_normal_locked_settlement_consumes_hold_and_decrements_once(self):
        reservation = self.reserve()
        self.assertTrue(self.settle())
        self.order.refresh_from_db()
        self.art.refresh_from_db()
        self.attempt.refresh_from_db()
        reservation.refresh_from_db()
        self.assertEqual(self.order.status, "paid")
        self.assertEqual(self.art.inventory, 0)
        self.assertFalse(self.art.available)
        self.assertEqual(reservation.state, "consumed")
        self.assertEqual(PaymentStockIncident.objects.count(), 0)
        self.assertTrue(has_verified_checkout_payment(self.order))
        self.assertTrue(self.settle())
        self.assertEqual(PaymentStockIncident.objects.count(), 0)
        self.art.refresh_from_db()
        self.assertEqual(self.art.inventory, 0)

    def test_valid_paid_legacy_attempt_without_hold_must_be_recorded_not_oversold(self):
        self.assertTrue(self.settle())
        self.order.refresh_from_db()
        self.attempt.refresh_from_db()
        self.art.refresh_from_db()
        self.assertEqual(self.order.status, "paid")
        self.assertEqual(self.attempt.status, "paid")
        self.assertIsNotNone(self.attempt.verified_at)
        self.assertTrue(has_verified_checkout_payment(self.order))
        self.assertEqual(self.art.inventory, 1)
        self.assertEqual(self.art.available, True)
        incident = PaymentStockIncident.objects.get(order=self.order)
        self.assertEqual(incident.reason, "invalid_hold")
        self.assertEqual(incident.attempt_id, self.attempt.pk)
        self.assertEqual(TransactionalSMS.objects.count(), 0)
        self.assertTrue(self.settle())
        self.assertEqual(PaymentStockIncident.objects.count(), 1)

        certificate, error = issue_certificate(self.line, self.actor)
        self.assertIsNone(certificate)
        self.assertIn("allocation", error)
        record, error = update_fulfilment(self.order, self.actor, "preparing", {})
        self.assertIsNone(record)
        self.assertIn("allocation", error)
        public = self.buyer.get(f"/order/{self.order.reference}/confirmed/")
        self.assertContains(public, "Your payment is verified; artwork allocation requires gallery review")
        self.assertNotContains(public, "<strong>Payment verified</strong>", html=False)
        self.assertNotContains(public, "The gallery will prepare and coordinate")

        finance = self.client.get("/ops/finance/")
        self.assertContains(finance, "STOCK ALLOCATION EXCEPTION")
        self.assertContains(finance, self.order.reference)
        self.assertNotContains(finance, "Issue certificate for verified original")
        self.assertNotContains(finance, "Update fulfilment")

        metrics = _metrics(timezone.now() - timedelta(days=2))
        self.assertEqual(metrics["verified_orders"], 0)
        self.assertEqual(metrics["verified_sales"], Decimal("0.00"))
        self.assertEqual(metrics["paid_stock_exceptions"], 1)
        snapshot = readiness_snapshot()
        self.assertEqual(snapshot["verified_sales"], 0)
        self.assertEqual(
            next(row["count"] for row in snapshot["outstanding"]
                 if row["title"] == "Provider-paid stock allocation exceptions"),
            1,
        )

    def test_historical_initiated_payment_after_original_stock_already_zero(self):
        reservation = self.reserve()
        self.art.inventory = 0
        self.art.available = False
        self.art.save(update_fields=["inventory", "available"])
        self.assertTrue(self.settle())
        self.order.refresh_from_db()
        self.art.refresh_from_db()
        reservation.refresh_from_db()
        self.assertEqual(self.order.status, "paid")
        self.assertEqual(self.art.inventory, 0)
        self.assertFalse(self.art.available)
        self.assertEqual(reservation.state, "active")
        self.assertEqual(
            PaymentStockIncident.objects.get(order=self.order).reason,
            "inventory_unavailable",
        )

    def test_competing_live_reservation_creates_incident_not_double_sale(self):
        self.reserve()
        other = Order.objects.create(
            customer_name="Another buyer", email="buyer2@example.invalid",
            phone="0242222222", subtotal=Decimal("410.00"),
            status="confirmed", fulfilment="pickup",
        )
        other_line = OrderLine.objects.create(
            order=other, artwork=self.art, artwork_title=self.art.title,
            quantity=1, unit_price=Decimal("410.00"),
        )
        ArtworkReservation.objects.create(
            order_line=other_line, artwork=self.art, quantity=1,
            state="active", expires_at=timezone.now() + timedelta(hours=5),
        )
        self.assertTrue(self.settle())
        self.art.refresh_from_db()
        self.assertEqual(self.art.inventory, 1)
        self.assertEqual(
            PaymentStockIncident.objects.get(order=self.order).reason,
            "competing_hold",
        )
        self.assertEqual(
            ArtworkReservation.objects.filter(state="consumed").count(), 0
        )

    def test_multi_original_conflict_does_not_partially_allocate_paintings(self):
        self.reserve()
        other_art = Artwork.objects.create(
            title="Second original", slug="settlement-second-original",
            price=Decimal("220.00"), inventory=1, available=True, for_sale=True,
        )
        other_line = OrderLine.objects.create(
            order=self.order, artwork=other_art, artwork_title=other_art.title,
            unit_price=Decimal("220.00"), quantity=1,
        )
        self.order.subtotal = Decimal("630.00")
        self.order.save(update_fields=["subtotal"])
        self.attempt.amount = Decimal("630.00")
        self.attempt.save(update_fields=["amount"])
        ok, reason = reserve_for_order(self.order)
        self.assertTrue(ok, reason)
        other_art.inventory = 0
        other_art.available = False
        other_art.save(update_fields=["inventory", "available"])
        self.assertTrue(self.settle())
        self.art.refresh_from_db()
        other_art.refresh_from_db()
        self.assertEqual(self.art.inventory, 1)
        self.assertEqual(other_art.inventory, 0)
        self.assertEqual(
            ArtworkReservation.objects.filter(order_line__order=self.order,
                                              state="consumed").count(), 0
        )
        self.assertEqual(PaymentStockIncident.objects.count(), 1)

    def test_missing_artwork_link_is_never_a_silent_successful_allocation(self):
        self.reserve()
        self.line.artwork = None
        self.line.save(update_fields=["artwork"])
        self.assertTrue(self.settle())
        self.art.refresh_from_db()
        self.assertEqual(self.art.inventory, 1)
        self.assertEqual(
            PaymentStockIncident.objects.get(order=self.order).reason,
            "invalid_line",
        )
