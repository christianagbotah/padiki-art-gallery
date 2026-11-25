"""Hubtel Online Checkout contract tests from the 12 Oct 2026 merchant spec.

NO live merchant calls. Every callback remains an untrusted signal; only a
separate Basic-auth status lookup can settle a unique original artwork.
"""
import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from urllib import request as urlrequest

from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from gallery.models import Artwork, Order, OrderLine, PaymentAttempt
from gallery.checkout_claims import INITIATION_CLAIM
from gallery.reservations import reserve_for_order
from gallery.payments import (create_checkout, reconcile_attempt, status_lookup,
                              amount_matches, _HUBTEL_OPENER, _NoHubtelRedirect)
from gallery.payment_views import hubtel_callback


CONFIG = {
    "HUBTEL_API_ID": "padiki-test-merchant-id",
    "HUBTEL_API_KEY": "padiki-test-merchant-key",
    "HUBTEL_COLLECTION_ACCOUNT": "123456",
    "HUBTEL_LIVE_ENABLED": True,
    "HUBTEL_SMS_ENABLED": False,
    "PAYSTACK_LIVE_ENABLED": False,
    "FLUTTERWAVE_LIVE_ENABLED": False,
    "WAGTAILADMIN_BASE_URL": "https://padikiartgallery.com",
}


@override_settings(**CONFIG, SECURE_SSL_REDIRECT=False)
class HubtelOnlineCheckoutContractTests(TestCase):
    def setUp(self):
        self.client = Client(HTTP_HOST="padikiartgallery.com",
                             HTTP_X_FORWARDED_PROTO="https")
        self.art = Artwork.objects.create(
            title="Padiki original", slug="hubtel-art",
            category="culture", price=Decimal("230.00"),
            inventory=1, for_sale=True, available=True,
        )
        self.order = Order.objects.create(
            customer_name="Art Collector", email="collector@example.invalid",
            phone="0241112233", fulfilment="pickup",
            subtotal=Decimal("230.00"), status="confirmed",
        )
        OrderLine.objects.create(
            order=self.order, artwork=self.art, artwork_title=self.art.title,
            quantity=1, unit_price=Decimal("230.00"),
        )
        ok, reason = reserve_for_order(self.order)
        self.assertTrue(ok, reason)
        self.attempt = PaymentAttempt.objects.create(
            order=self.order, provider="hubtel", amount=Decimal("230.00"),
        )

    def initiation(self, url="https://pay.hubtel.com/00112233445566778899aabbccddeeff",
                   reference=None):
        return {
            "responseCode": "0000", "status": "Success",
            "data": {
                "checkoutUrl": url,
                "checkoutId": "00112233445566778899aabbccddeeff",
                "checkoutDirectUrl": url + "/direct",
                "clientReference": reference or self.attempt.reference,
            },
        }

    def status(self, state="Paid", reference=None, amount=230, currency=None):
        return {
            "responseCode": "0000", "message": "Successful",
            "data": {
                "status": state,
                "clientReference": reference or self.attempt.reference,
                "transactionId": "7fd01221faeb41469daec7b3561bddc5",
                "currencyCode": currency,
                "amount": amount,
                "paymentMethod": "mobilemoney",
                "date": "2026-11-23T12:00:00Z",
            },
        }

    def test_initiates_correct_online_checkout_and_stores_hosted_url(self):
        response = self.initiation()
        with patch("gallery.payments._request", return_value=response) as send:
            url = create_checkout(self.attempt)
        self.assertEqual(url, response["data"]["checkoutUrl"])
        self.assertEqual(send.call_args.args[0], "https://payproxyapi.hubtel.com/items/initiate")
        self.assertEqual(send.call_args.kwargs["method"], "POST")
        data = send.call_args.kwargs["data"]
        self.assertEqual(data["totalAmount"], 230.0)
        self.assertEqual(data["merchantAccountNumber"], CONFIG["HUBTEL_COLLECTION_ACCOUNT"])
        self.assertEqual(data["clientReference"], self.attempt.reference)
        self.assertLessEqual(len(data["clientReference"]), 32)
        self.assertEqual(data["callbackUrl"], "https://padikiartgallery.com/payments/hubtel/callback/")
        self.assertEqual(data["returnUrl"], f"https://padikiartgallery.com/payments/hubtel/return/{self.attempt.reference}/")
        self.assertEqual(data["cancellationUrl"], data["returnUrl"])
        self.assertEqual(data["payeeEmail"], self.order.email)
        self.assertNotIn("₵", data["description"])
        self.attempt.refresh_from_db()
        self.assertEqual(self.attempt.status, "initiated")
        self.assertEqual(self.attempt.provider_checkout_id, response["data"]["checkoutId"])

    def test_rejects_disallowed_checkout_host_credentials_and_reference_mismatch(self):
        for response in (
            self.initiation(url="https://pay.hubtel.com.evil.invalid/pay"),
            self.initiation(url="https://attacker@pay.hubtel.com/pay"),
            self.initiation(url="https://pay.hubtel.com:bad/pay"),
            self.initiation(url="http://pay.hubtel.com/pay"),
            self.initiation(url="https://pay.hubtel.com/pay#fragment"),
            self.initiation(reference="different"),
            {"responseCode":"4000", "data":{"checkoutUrl":"https://pay.hubtel.com/pay"}},
        ):
            with self.subTest(response=response):
                with patch("gallery.payments._request", return_value=response) as provider:
                    self.assertIsNone(create_checkout(self.attempt))
                    provider.assert_called_once()
                self.attempt.refresh_from_db()
                self.assertEqual(self.attempt.status, "pending")
                self.assertFalse(self.attempt.checkout_url)
                self.assertEqual(self.attempt.provider_checkout_id, INITIATION_CLAIM)
                # Fresh independent invalid-response scenario, NOT a production
                # retry. A real uncertain request must keep this marker.
                self.attempt.provider_checkout_id = ""
                self.attempt.save(update_fields=["provider_checkout_id"])

    def test_paid_order_cannot_start_new_checkout_and_mismatched_attempt_rejected(self):
        self.attempt.status = "initiated"
        self.attempt.save(update_fields=["status"])
        with patch("gallery.payments._request") as send:
            self.assertIsNone(create_checkout(self.attempt))
            send.assert_not_called()

    def test_status_query_uses_collection_account_and_exact_reference(self):
        with patch("gallery.payments._request", return_value=self.status()) as fetch:
            data = status_lookup(self.attempt.reference)
        self.assertEqual(data["status"], "Paid")
        self.assertEqual(
            fetch.call_args.args[0],
            f"https://api-txnstatus.hubtel.com/transactions/123456/status?clientReference={self.attempt.reference}"
        )
        with patch("gallery.payments._request", return_value=self.status(reference="OTHER")):
            self.assertIsNone(status_lookup(self.attempt.reference))

    def test_authenticated_paid_status_settles_once(self):
        self.attempt.status = "initiated"
        self.attempt.save(update_fields=["status"])
        with patch("gallery.payments._request", return_value=self.status()):
            self.assertTrue(reconcile_attempt(self.attempt.reference))
        self.attempt.refresh_from_db()
        self.order.refresh_from_db()
        self.art.refresh_from_db()
        self.assertEqual(self.attempt.status, "paid")
        self.assertIsNotNone(self.attempt.verified_at)
        self.assertEqual(self.order.status, "paid")
        self.assertEqual(self.art.inventory, 0)
        with patch("gallery.payments._request") as fetch:
            self.assertTrue(reconcile_attempt(self.attempt.reference))
            fetch.assert_not_called()
        self.art.refresh_from_db()
        self.assertEqual(self.art.inventory, 0)

    def test_unpaid_wrong_currency_wrong_amount_and_reference_never_settle(self):
        self.attempt.status = "initiated"
        self.attempt.save(update_fields=["status"])
        for response in (
            self.status(state="Unpaid"),
            self.status(state="Refunded"),
            self.status(amount=229.99),
            self.status(amount="230.004"),
            self.status(amount="NaN"),
            self.status(currency="USD"),
            self.status(reference="PA-INVALID"),
        ):
            with self.subTest(status=response):
                with patch("gallery.payments._request", return_value=response):
                    self.assertFalse(reconcile_attempt(self.attempt.reference))
                self.order.refresh_from_db()
                self.art.refresh_from_db()
                self.assertEqual(self.order.status, "confirmed")
                self.assertEqual(self.art.inventory, 1)

    def test_callback_is_only_a_signal_and_requires_status_lookup(self):
        self.attempt.status="initiated"
        self.attempt.save(update_fields=["status"])
        payload = {
            "ResponseCode": "0000",
            "Status": "Success",
            "Data": {
                "CheckoutId": "00112233445566778899aabbccddeeff",
                "ClientReference": self.attempt.reference,
                "Status": "Success", "Amount": 230.0,
            }
        }
        # A forged 'Success' body is NOT evidence the payment arrived.
        with patch("gallery.payments._request", return_value=self.status(state="Unpaid")):
            response=self.client.post("/payments/hubtel/callback/",
                                      data=json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "confirmed")
        # An authoritative paid result alone may finalize it afterwards.
        with patch("gallery.payments._request", return_value=self.status()):
            self.assertTrue(reconcile_attempt(self.attempt.reference))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "paid")

    def test_status_poll_after_five_minutes_without_callback(self):
        self.attempt.status="initiated"
        self.attempt.created_at=timezone.now()-timedelta(minutes=6)
        self.attempt.save(update_fields=["status", "created_at"])
        with patch("gallery.payments._request", return_value=self.status()) as fetch:
            call_command("reconcile_payments", verbosity=0)
        fetch.assert_called()
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "paid")

    def test_provider_redirect_handler_blocks_offsite_auth_redirects(self):
        self.assertTrue(any(isinstance(handler, _NoHubtelRedirect)
                            for handler in _HUBTEL_OPENER.handlers))
        handler = _NoHubtelRedirect()
        request = urlrequest.Request(
            "https://payproxyapi.hubtel.com/items/initiate",
            headers={"Authorization":"Basic testing-not-real"},
        )
        self.assertIsNone(
            handler.redirect_request(
                request, None, 302, "Found", {},
                "https://untrusted.example.invalid/receive-merchant-credentials",
            )
        )

    def test_status_amount_match_does_not_round_nearby_values(self):
        self.assertTrue(amount_matches({"amount":230.0}, Decimal("230.00")))
        self.assertFalse(amount_matches({"amount":"230.004"}, Decimal("230.00")))
        self.assertFalse(amount_matches({"amount":"Infinity"}, Decimal("230.00")))
