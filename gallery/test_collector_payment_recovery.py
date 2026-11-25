"""Regression coverage for collectors checking an existing payment safely.

These requests make no live Hubtel calls and never initiate a second charge.
"""
from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from gallery.models import Artwork, Order, OrderLine, PaymentAttempt
from gallery.order_access import create_link_token
from gallery.reservations import reserve_for_order


TEST_MERCHANT = {
    "HUBTEL_API_ID": "collector-test-only-id",
    "HUBTEL_API_KEY": "collector-test-only-key",
    "HUBTEL_COLLECTION_ACCOUNT": "123456",
    "HUBTEL_LIVE_ENABLED": True,
    "PAYSTACK_LIVE_ENABLED": False,
    "FLUTTERWAVE_LIVE_ENABLED": False,
    "HUBTEL_SMS_ENABLED": False,
}


@override_settings(**TEST_MERCHANT, SECURE_SSL_REDIRECT=False)
class CollectorPaymentRecoveryTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client(HTTP_HOST="padikiartgallery.com",
                             HTTP_X_FORWARDED_PROTO="https")
        self.outsider = Client(HTTP_HOST="padikiartgallery.com",
                              HTTP_X_FORWARDED_PROTO="https")
        self.art = Artwork.objects.create(
            title="Collector recovery original", slug="collector-recovery",
            category="culture", price=Decimal("230.00"), inventory=1,
            for_sale=True, available=True,
        )
        self.order = Order.objects.create(
            customer_name="Private Collector", email="collector@example.invalid",
            phone="0241112233", fulfilment="pickup", subtotal=Decimal("230.00"),
            status="confirmed",
        )
        OrderLine.objects.create(order=self.order, artwork=self.art,
                                 artwork_title=self.art.title, quantity=1,
                                 unit_price=Decimal("230.00"))
        valid, reason = reserve_for_order(self.order)
        self.assertTrue(valid, reason)
        self.attempt = PaymentAttempt.objects.create(
            order=self.order, provider="hubtel",
            amount=self.order.subtotal, status="initiated",
            checkout_url="https://pay.hubtel.com/00112233445566778899aabbccddeeff",
        )
        session = self.client.session
        session["padiki_last_order"] = self.order.reference
        session.save()
        self.order_url = reverse("order_complete", kwargs={"reference":self.order.reference})
        self.check_url = reverse("check_order_payment", kwargs={"reference":self.order.reference})
        self.token = create_link_token(self.order.reference)
        self.secure_url = reverse("secure_order", kwargs={
            "reference":self.order.reference, "token":self.token,
        })
        self.secure_check_url = reverse("check_order_payment_token", kwargs={
            "reference":self.order.reference, "token":self.token,
        })

    def paid_status(self):
        return {"responseCode":"0000", "data":{
            "status":"Paid", "clientReference":self.attempt.reference,
            "transactionId":"7fd01221faeb41469daec7b3561bddc5",
            "amount":230.0, "currencyCode":None,
            "paymentMethod":"mobilemoney",
            "date":"2026-11-23T15:05:00Z",
        }}

    def test_private_order_page_is_not_cached_or_polling_the_provider(self):
        with patch("gallery.payments._request") as provider:
            normal = self.client.get(self.order_url)
            signed = self.outsider.get(self.secure_url)
            provider.assert_not_called()
        for response in (normal, signed):
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Cache-Control"], "private, no-store, max-age=0")
            self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
            self.assertContains(response, "Check payment status")
            self.assertContains(response, "does not create a new charge")
        self.assertContains(normal, self.check_url)
        self.assertContains(signed, self.secure_check_url)

    def test_authenticated_post_checks_and_settles_without_a_new_checkout(self):
        with patch("gallery.payments._request", return_value=self.paid_status()) as provider:
            response = self.client.post(self.check_url, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Payment verified")
        self.assertNotContains(response, "Check payment status")
        self.assertEqual(provider.call_count, 1)
        self.assertIn("api-txnstatus.hubtel.com", provider.call_args.args[0])
        self.order.refresh_from_db()
        self.art.refresh_from_db()
        self.assertEqual(self.order.status, "paid")
        self.assertEqual(self.art.inventory, 0)

    def test_unverified_payment_remains_pending_and_reminder_not_to_repay(self):
        with patch("gallery.payments._request", return_value={
            "responseCode":"0000", "data":{
                "status":"Unpaid", "clientReference":self.attempt.reference,
                "amount":230.0
            }
        }) as provider:
            response = self.client.post(self.check_url, follow=True)
        self.assertEqual(provider.call_count, 1)
        self.assertContains(response, "Payment is not yet confirmed")
        self.assertContains(response, "Do not pay again")
        self.order.refresh_from_db()
        self.art.refresh_from_db()
        self.assertEqual(self.order.status, "confirmed")
        self.assertEqual(self.art.inventory, 1)

    def test_rapid_repeat_checks_are_throttled_not_recharged(self):
        with patch("gallery.payments._request", return_value=None) as provider:
            first = self.client.post(self.check_url, follow=True)
            second = self.client.post(self.check_url, follow=True)
        self.assertEqual(first.status_code, 200)
        self.assertContains(second, "A recent status check is still in progress")
        self.assertEqual(provider.call_count, 1)
        self.assertEqual(PaymentAttempt.objects.count(), 1)

    def test_valid_signed_collector_link_can_check_without_session(self):
        with patch("gallery.payments._request", return_value=self.paid_status()):
            response = self.outsider.post(self.secure_check_url)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], self.secure_url)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "paid")

    def test_unauthorised_or_bad_token_never_triggers_payment_api(self):
        fake = reverse("check_order_payment_token", kwargs={
            "reference":self.order.reference, "token":"invalid-signature",
        })
        with patch("gallery.payments._request") as provider:
            self.assertEqual(self.outsider.post(self.check_url).status_code, 404)
            self.assertEqual(self.outsider.post(fake).status_code, 404)
            self.assertEqual(self.outsider.get(self.secure_url).status_code, 200)
            self.assertEqual(self.client.get(self.check_url).status_code, 405)
            provider.assert_not_called()
        self.assertEqual(PaymentAttempt.objects.count(), 1)

    def test_request_needs_csrf_and_is_post_only(self):
        guarded = Client(enforce_csrf_checks=True, HTTP_HOST="padikiartgallery.com",
                         HTTP_X_FORWARDED_PROTO="https")
        session = guarded.session
        session["padiki_last_order"] = self.order.reference
        session.save()
        with patch("gallery.payments._request") as provider:
            self.assertEqual(guarded.post(self.check_url).status_code, 403)
            self.assertEqual(guarded.get(self.check_url).status_code, 405)
            provider.assert_not_called()

    def test_hubtel_webhook_rejects_non_object_json_without_server_error(self):
        for payload in ("[]", "123", "null", '"str"', '{"Data": []}'):
            with self.subTest(payload=payload):
                with patch("gallery.payment_views.reconcile_attempt") as verify:
                    response = self.outsider.post(
                        "/payments/hubtel/callback/",
                        data=payload, content_type="application/json",
                    )
                self.assertEqual(response.status_code, 400)
                verify.assert_not_called()

    def test_paid_label_without_verified_provider_evidence_is_not_a_receipt(self):
        self.order.status = "paid"
        self.order.save(update_fields=["status"])
        self.attempt.status = "paid"
        self.attempt.verified_at = None
        self.attempt.save(update_fields=["status","verified_at"])
        with patch("gallery.payments._request") as provider:
            response = self.client.post(self.check_url, follow=True)
            signed = self.outsider.get(self.secure_url)
            provider.assert_not_called()
        self.assertContains(response, "Payment evidence requires review")
        self.assertContains(response, "not a payment receipt")
        self.assertContains(signed, "Payment evidence under gallery review")
        self.assertNotContains(signed, "<strong>Payment verified</strong>", html=False)
        self.assertNotContains(signed, "Need to request a refund?")
        from gallery.payments import reconcile_attempt
        self.assertFalse(reconcile_attempt(self.attempt.reference))

    def test_verified_paid_order_does_not_issue_further_checks(self):
        self.order.status = "paid"
        self.order.save(update_fields=["status"])
        self.attempt.status = "paid"
        self.attempt.verified_at = timezone.now()
        self.attempt.save(update_fields=["status","verified_at"])
        with patch("gallery.payments._request") as provider:
            response = self.client.post(self.check_url, follow=True)
            provider.assert_not_called()
        self.assertContains(response, "already been verified")
        self.assertContains(response, "<strong>Payment verified</strong>", html=False)
