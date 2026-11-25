"""Fail-closed final reservation and hosted redirect checks.

No live credentials, merchant network requests, money, SMS or refunds.
"""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from .checkout_claims import INITIATION_CLAIM, claim_checkout
from .checkout_urls import safe_hosted_checkout_url
from .models import Artwork, ArtworkReservation, Order, OrderLine, PaymentAttempt
from .payment_gateways import initiate_checkout
from .payments import create_checkout
from .reservations import available_quantity, reserve_for_order, check_reservations

HUBTEL = {
    "HUBTEL_API_ID": "test-id", "HUBTEL_API_KEY": "test-key",
    "HUBTEL_COLLECTION_ACCOUNT": "test-account", "HUBTEL_LIVE_ENABLED": True,
    "PAYSTACK_LIVE_ENABLED": False, "FLUTTERWAVE_LIVE_ENABLED": False,
    "HUBTEL_SMS_ENABLED": False,
    "WAGTAILADMIN_BASE_URL": "https://padikiartgallery.com",
}
PAYSTACK = {
    "PAYSTACK_SECRET_KEY": "sk_test_padiki_guard_only",
    "PAYSTACK_LIVE_ENABLED": True, "HUBTEL_LIVE_ENABLED": False,
    "FLUTTERWAVE_LIVE_ENABLED": False,
    "WAGTAILADMIN_BASE_URL": "https://padikiartgallery.com",
}
FLUTTERWAVE = {
    "FLUTTERWAVE_SECRET_KEY": "FLWSECK_TEST_padiki_guard_only",
    "FLUTTERWAVE_WEBHOOK_HASH": "guard-test-secret",
    "FLUTTERWAVE_LIVE_ENABLED": True, "HUBTEL_LIVE_ENABLED": False,
    "PAYSTACK_LIVE_ENABLED": False,
    "WAGTAILADMIN_BASE_URL": "https://padikiartgallery.com",
}


@override_settings(SECURE_SSL_REDIRECT=False)
class FinalCheckoutReservationGuardTests(TestCase):
    def setUp(self):
        cache.clear()
        self.art = Artwork.objects.create(
            title="One protected original", slug="protected-checkout-original",
            inventory=1, available=True, for_sale=True, price=Decimal("500.00"),
        )
        self.order = Order.objects.create(
            customer_name="Collector", email="collector@example.invalid",
            phone="0241234567", subtotal=Decimal("500.00"), status="confirmed",
            fulfilment="pickup",
        )
        self.line = OrderLine.objects.create(
            order=self.order, artwork=self.art, artwork_title=self.art.title,
            quantity=1, unit_price=Decimal("500.00"),
        )

    def attempt(self, provider="paystack"):
        return PaymentAttempt.objects.create(
            order=self.order, provider=provider, amount=Decimal("500.00"),
        )

    def hold(self):
        ok, error = reserve_for_order(self.order)
        self.assertTrue(ok, error)
        return ArtworkReservation.objects.get(order_line=self.line)

    def assert_unclaimed(self, attempt):
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, "pending")
        self.assertFalse(attempt.provider_checkout_id)
        self.assertFalse(attempt.checkout_url)

    @override_settings(**PAYSTACK)
    def test_no_reservation_blocks_direct_gateway_api_before_network_request(self):
        attempt = self.attempt()
        with patch("gallery.payment_gateways._api") as send:
            self.assertIsNone(initiate_checkout(attempt))
            send.assert_not_called()
        self.assert_unclaimed(attempt)
        self.assertFalse(claim_checkout(attempt))

    @override_settings(**HUBTEL)
    def test_no_artwork_lines_block_direct_hubtel_without_external_post(self):
        self.line.delete()
        attempt = self.attempt("hubtel")
        with patch("gallery.payments._request") as send:
            self.assertIsNone(create_checkout(attempt))
            send.assert_not_called()
        self.assert_unclaimed(attempt)

    @override_settings(**PAYSTACK)
    def test_expired_unclaimed_hold_blocks_checkout_post(self):
        reservation = self.hold()
        reservation.expires_at = timezone.now() - timedelta(seconds=3)
        reservation.save(update_fields=["expires_at"])
        attempt = self.attempt()
        with patch("gallery.payment_gateways._api") as send:
            self.assertIsNone(initiate_checkout(attempt))
            send.assert_not_called()
        self.assert_unclaimed(attempt)
        self.assertEqual(self.art.inventory, 1)

    @override_settings(**FLUTTERWAVE)
    def test_released_hold_blocks_provider_request(self):
        reservation = self.hold()
        reservation.state = "released"
        reservation.save(update_fields=["state"])
        attempt = self.attempt("flutterwave")
        with patch("gallery.payment_gateways._api") as send:
            self.assertIsNone(initiate_checkout(attempt))
            send.assert_not_called()
        self.assert_unclaimed(attempt)

    @override_settings(**PAYSTACK)
    def test_expired_original_reassigned_to_other_buyer_blocks_old_checkout(self):
        reservation = self.hold()
        reservation.expires_at = timezone.now() - timedelta(minutes=2)
        reservation.save(update_fields=["expires_at"])
        buyer2 = Order.objects.create(
            customer_name="Second collector", email="second@example.invalid",
            phone="0242222222", subtotal=Decimal("500.00"),
            status="confirmed", fulfilment="pickup",
        )
        OrderLine.objects.create(
            order=buyer2, artwork=self.art, artwork_title=self.art.title,
            quantity=1, unit_price=Decimal("500.00"),
        )
        ok, reason = reserve_for_order(buyer2)
        self.assertTrue(ok, reason)
        old = self.attempt()
        with patch("gallery.payment_gateways._api") as send:
            self.assertIsNone(initiate_checkout(old))
            send.assert_not_called()
        self.assert_unclaimed(old)
        self.assertEqual(available_quantity(self.art), 0)
        self.assertEqual(PaymentAttempt.objects.filter(order=buyer2).count(), 0)

    @override_settings(**HUBTEL)
    def test_overlapping_live_holds_cannot_authorize_another_charge(self):
        self.hold()
        buyer2 = Order.objects.create(
            customer_name="Second collector", email="second@example.invalid",
            phone="0242222222", subtotal=Decimal("500.00"),
            status="confirmed", fulfilment="pickup",
        )
        line2 = OrderLine.objects.create(
            order=buyer2, artwork=self.art, artwork_title=self.art.title,
            quantity=1, unit_price=Decimal("500.00"),
        )
        # Reproduce a corrupted/legacy overlap without bypassing the gate.
        ArtworkReservation.objects.create(
            order_line=line2, artwork=self.art, quantity=1,
            expires_at=timezone.now() + timedelta(hours=4), state="active"
        )
        attempt = self.attempt("hubtel")
        with patch("gallery.payments._request") as send:
            self.assertIsNone(create_checkout(attempt))
            send.assert_not_called()
        self.assert_unclaimed(attempt)

    @override_settings(**PAYSTACK)
    def test_claimed_request_holds_original_after_visible_expiry(self):
        reservation = self.hold()
        attempt = self.attempt()
        self.assertTrue(claim_checkout(attempt))
        attempt.refresh_from_db()
        self.assertEqual(attempt.provider_checkout_id, INITIATION_CLAIM)
        reservation.expires_at = timezone.now() - timedelta(hours=1)
        reservation.save(update_fields=["expires_at"])
        self.assertTrue(check_reservations(self.order)[0])
        self.assertEqual(available_quantity(self.art), 0)
        self.assertFalse(claim_checkout(attempt))
        second = PaymentAttempt.objects.create(
            order=self.order, provider="paystack", amount=Decimal("500.00")
        )
        self.assertFalse(claim_checkout(second))
        self.assert_unclaimed(second)

    @override_settings(**PAYSTACK)
    def test_existing_resume_must_not_use_altered_saved_redirect(self):
        from .multi_gateway_views import _safe_started
        self.hold()
        attempt = self.attempt()
        attempt.status = "initiated"
        attempt.checkout_url = "https://checkout.paystack.com:4443/evil"
        attempt.save(update_fields=["status", "checkout_url"])
        self.assertFalse(_safe_started(attempt))
        client = Client(
            HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https"
        )
        session = client.session
        session["padiki_last_order"] = self.order.reference
        session.save()
        with patch("gallery.payment_gateways._api") as send:
            response = client.post(
                f"/payments/paystack/start/{self.order.reference}/"
            )
            send.assert_not_called()
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("checkout.paystack.com", response["Location"])
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, "initiated")


class HostedProviderURLAllowlistTests(TestCase):
    def test_only_exact_tls_payment_provider_domains_are_allowed(self):
        for provider, valid in (
            ("hubtel", "https://pay.hubtel.com/check/abc?ref=1"),
            ("paystack", "https://checkout.paystack.com/abc"),
            ("flutterwave", "https://checkout.flutterwave.com/v3/pay/abc"),
        ):
            self.assertTrue(safe_hosted_checkout_url(provider, valid))
            self.assertFalse(safe_hosted_checkout_url("unknown", valid))
            host = valid.split("/")[2]
            for url in (
                f"https://{host}:4443/abc", f"https://{host}:443/abc",
                f"https://user@{host}/abc", f"https://{host}.bad.invalid/abc",
                f"http://{host}/abc", f"https://{host}/abc#fragment",
                f"https://{host}\\@evil.invalid/abc",
                f"https://{host}/abc\r\nInjected: x",
                f"https://{host}/has whitespace",
                "https://[bad-ipv6/pay",
                "https://evil.invalid/checkout",
            ):
                with self.subTest(provider=provider, url=url):
                    self.assertFalse(safe_hosted_checkout_url(provider, url))
        self.assertFalse(safe_hosted_checkout_url("hubtel", None))
        self.assertFalse(safe_hosted_checkout_url("hubtel", "x" * 501))
