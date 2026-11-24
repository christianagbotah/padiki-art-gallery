"""No duplicated merchant checkout POSTs after an ambiguous request.

All API responses are mocked; no real charges, providers or SMS are contacted.
The durable claim survives a new request, cache loss and a worker restart.
"""
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from gallery.checkout_claims import INITIATION_CLAIM, is_claimed_pending
from gallery.fulfilment import quote_delivery
from gallery.models import Artwork, Order, OrderLine, PaymentAttempt
from gallery.payment_gateways import initiate_checkout, verify_gateway_attempt
from gallery.payments import create_checkout, reconcile_attempt, settle_verified_payment
from gallery.reservations import (reserve_for_order, release_order_reservations,
                                  check_reservations, available_quantity)

HUBTEL = dict(HUBTEL_API_ID="merchant-test-id", HUBTEL_API_KEY="merchant-test-secret",
              HUBTEL_COLLECTION_ACCOUNT="123456", HUBTEL_LIVE_ENABLED=True,
              PAYSTACK_LIVE_ENABLED=False, FLUTTERWAVE_LIVE_ENABLED=False,
              HUBTEL_SMS_ENABLED=False,
              WAGTAILADMIN_BASE_URL="https://padikiartgallery.com")
PAYSTACK = dict(PAYSTACK_SECRET_KEY="sk_test_padiki_only",
                PAYSTACK_LIVE_ENABLED=True, HUBTEL_LIVE_ENABLED=False,
                FLUTTERWAVE_LIVE_ENABLED=False)
FLUTTERWAVE = dict(FLUTTERWAVE_SECRET_KEY="FLWSECK_TEST_padiki",
                  FLUTTERWAVE_WEBHOOK_HASH="test-only-flw-hash",
                  FLUTTERWAVE_LIVE_ENABLED=True, HUBTEL_LIVE_ENABLED=False,
                  PAYSTACK_LIVE_ENABLED=False)


@override_settings(SECURE_SSL_REDIRECT=False)
class CheckoutInitiationAtMostOnceTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client(HTTP_HOST="padikiartgallery.com",
                             HTTP_X_FORWARDED_PROTO="https")
        self.staff = get_user_model().objects.create_superuser(
            "checkout-reviewer", "reviewer@example.invalid", "test-only-password"
        )
        self.art = Artwork.objects.create(
            title="One original Padiki painting", slug="checkout-init-original",
            for_sale=True, available=True, inventory=1,
            category="culture", price=Decimal("120.00"),
        )
        self.order = Order.objects.create(
            customer_name="Private buyer", email="buyer@example.invalid",
            phone="0241234567", fulfilment="pickup",
            subtotal=Decimal("120.00"), status="confirmed",
        )
        self.line = OrderLine.objects.create(
            order=self.order, artwork=self.art, artwork_title=self.art.title,
            quantity=1, unit_price=Decimal("120.00"),
        )
        valid, reason = reserve_for_order(self.order)
        self.assertTrue(valid, reason)
        session=self.client.session
        session["padiki_last_order"]=self.order.reference
        session.save()

    def hubtel_paid(self, ref):
        return {"responseCode":"0000", "data":{
            "clientReference":ref, "status":"Paid",
            "amount":120.00,"currencyCode":"GHS",
            "transactionId":"0000000000aaaabbbbcccc1111222233",
            "paymentMethod":"mobilemoney",
            "date":timezone.now().isoformat(),
        }}

    @override_settings(**HUBTEL)
    def test_hubtel_network_timeout_does_not_submit_second_checkout_even_after_cache_clear(self):
        url=f"/payments/hubtel/start/{self.order.reference}/"
        with patch("gallery.payments._request",return_value=None) as provider:
            first=self.client.post(url)
            self.assertEqual(first.status_code,302)
            provider.assert_called_once()
            cache.clear()
            second=self.client.post(url)
            self.assertEqual(second.status_code,302)
            provider.assert_called_once()
        attempt=PaymentAttempt.objects.get(order=self.order)
        self.assertTrue(is_claimed_pending(attempt))
        self.assertEqual(attempt.provider_checkout_id,INITIATION_CLAIM)
        self.assertFalse(attempt.checkout_url)
        self.assertContains(self.client.get(
            f"/order/{self.order.reference}/confirmed/"),
            "Check payment status")
        page=self.client.get(f"/order/{self.order.reference}/confirmed/")
        self.assertContains(page,"do not create another payment")
        self.assertNotContains(page,"Pay with Hubtel")

    @override_settings(**HUBTEL)
    def test_independently_verified_uncertain_hubtel_sale_settles_once(self):
        attempt=PaymentAttempt.objects.create(order=self.order, provider="hubtel",
                                               amount=Decimal("120.00"))
        with patch("gallery.payments._request",return_value=None):
            self.assertIsNone(create_checkout(attempt))
        self.assertTrue(is_claimed_pending(attempt))
        with patch("gallery.payments._request",return_value=self.hubtel_paid(attempt.reference)):
            self.assertTrue(reconcile_attempt(attempt.reference))
        attempt.refresh_from_db()
        self.art.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(attempt.status,"paid")
        self.assertEqual(attempt.provider_checkout_id,"")
        self.assertEqual(self.order.status,"paid")
        self.assertEqual(self.art.inventory,0)
        with patch("gallery.payments._request") as provider:
            self.assertTrue(reconcile_attempt(attempt.reference))
            provider.assert_not_called()
        self.art.refresh_from_db()
        self.assertEqual(self.art.inventory,0)

    @override_settings(**HUBTEL)
    def test_reconcile_command_checks_claimed_checkout_older_than_five_minutes(self):
        attempt=PaymentAttempt.objects.create(order=self.order,provider="hubtel",
                                               amount=Decimal("120.00"))
        with patch("gallery.payments._request",return_value=None):
            self.assertIsNone(create_checkout(attempt))
        attempt.created_at=timezone.now()-timedelta(minutes=6)
        attempt.save(update_fields=["created_at"])
        with patch("gallery.payments._request",return_value=self.hubtel_paid(attempt.reference)) as api:
            call_command("reconcile_payments",stdout=StringIO())
            api.assert_called_once()
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"paid")

    @override_settings(**HUBTEL)
    def test_uncertain_checkout_holds_original_even_after_visible_reservation_expiry(self):
        attempt=PaymentAttempt.objects.create(order=self.order,provider="hubtel",
                                               amount=Decimal("120.00"))
        with patch("gallery.payments._request",return_value=None):
            self.assertIsNone(create_checkout(attempt))
        reservation=self.line.reservation
        reservation.expires_at=timezone.now()-timedelta(minutes=1)
        reservation.save(update_fields=["expires_at"])
        self.assertTrue(check_reservations(self.order)[0])
        self.assertEqual(available_quantity(self.art),0)
        self.assertFalse(release_order_reservations(self.order)[0])
        self.client.force_login(self.staff)
        resp=self.client.post(
            f"/ops/cancel/{self.order.reference}/",
            {"confirm":self.order.reference},
        )
        self.assertEqual(resp.status_code,302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"confirmed")
        self.assertEqual(self.line.reservation.state,"active")

    @override_settings(**HUBTEL)
    def test_finance_staff_sees_uncertain_payment_for_review(self):
        attempt=PaymentAttempt.objects.create(order=self.order,provider="hubtel",
                                               amount=Decimal("120.00"))
        with patch("gallery.payments._request",return_value=None):
            create_checkout(attempt)
        self.client.force_login(self.staff)
        result=self.client.get("/ops/finance/")
        self.assertEqual(result.status_code,200)
        self.assertContains(result,"Merchant checkout initiation uncertain")
        self.assertContains(result,attempt.reference)
        self.assertIn("no-store",result["Cache-Control"])

    @override_settings(**PAYSTACK)
    def test_paystack_ambiguous_post_is_claimed_then_can_settle_by_unauthenticated_reference_only_after_api_check(self):
        attempt=PaymentAttempt.objects.create(order=self.order,provider="paystack",
                                               amount=Decimal("120.00"))
        with patch("gallery.payment_gateways._api",return_value=None) as api:
            self.assertIsNone(initiate_checkout(attempt))
            self.assertIsNone(initiate_checkout(attempt))
            api.assert_called_once()
        attempt.refresh_from_db()
        self.assertTrue(is_claimed_pending(attempt))
        paid={"status":True,"data":{
            "status":"success","reference":attempt.reference,"amount":12000,
            "currency":"GHS","id":12345678,"channel":"mobile_money",
            "customer":{"email":self.order.email},
        }}
        with patch("gallery.payment_gateways._api",return_value=paid) as api:
            self.assertTrue(verify_gateway_attempt(attempt))
            self.assertIn("/transaction/verify/",api.call_args.args[1])
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"paid")

    @override_settings(**FLUTTERWAVE)
    def test_flutterwave_ambiguous_post_is_claimed_and_verified_without_second_init(self):
        attempt=PaymentAttempt.objects.create(order=self.order,provider="flutterwave",
                                               amount=Decimal("120.00"))
        with patch("gallery.payment_gateways._api",return_value=None) as api:
            self.assertIsNone(initiate_checkout(attempt))
            self.assertIsNone(initiate_checkout(attempt))
            api.assert_called_once()
        attempt.refresh_from_db()
        self.assertTrue(is_claimed_pending(attempt))
        paid={"status":"success","data":{
            "status":"successful","tx_ref":attempt.reference,"amount":"120.00",
            "currency":"GHS","id":12345678,"payment_type":"card",
            "customer":{"email":self.order.email},
        }}
        with patch("gallery.payment_gateways._api",return_value=paid) as api:
            self.assertTrue(verify_gateway_attempt(attempt))
            self.assertIn("verify_by_reference",api.call_args.args[1])
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"paid")

    @override_settings(**HUBTEL)
    def test_provider_switch_cannot_create_second_checkout_while_first_is_uncertain(self):
        attempt=PaymentAttempt.objects.create(order=self.order,provider="hubtel",
                                               amount=Decimal("120.00"))
        with patch("gallery.payments._request",return_value=None):
            self.assertIsNone(create_checkout(attempt))
        second=PaymentAttempt.objects.create(order=self.order,provider="hubtel",
                                              amount=Decimal("120.00"))
        with patch("gallery.payments._request") as provider:
            self.assertIsNone(create_checkout(second))
            provider.assert_not_called()
        second.refresh_from_db()
        self.assertEqual(second.status,"pending")
        self.assertFalse(second.provider_checkout_id)

    @override_settings(**HUBTEL)
    def test_uncertain_quote_payment_freezes_shipping_total(self):
        self.order.fulfilment="delivery"
        self.order.save(update_fields=["fulfilment"])
        record,error=quote_delivery(self.order,self.staff,"35.00")
        self.assertEqual(error,"")
        attempt=PaymentAttempt.objects.create(order=self.order,provider="hubtel",
                                               amount=Decimal("155.00"))
        with patch("gallery.payments._request",return_value=None):
            create_checkout(attempt)
        rec,message=quote_delivery(self.order,self.staff,"45.00")
        self.assertIsNone(rec)
        self.assertIn("frozen",message)
        record.refresh_from_db()
        self.assertEqual(record.shipping_quote,Decimal("35.00"))

    @override_settings(**HUBTEL)
    def test_early_hubtel_paid_callback_cannot_be_overwritten_by_late_checkout_response(self):
        attempt=PaymentAttempt.objects.create(order=self.order, provider="hubtel",
                                               amount=Decimal("120.00"))
        def provider(url, method="GET", data=None):
            self.assertTrue(is_claimed_pending(
                PaymentAttempt.objects.get(pk=attempt.pk)))
            self.assertTrue(settle_verified_payment(
                attempt, provider_transaction_id="hubtel-early-verified-01",
                payment_method="mobilemoney"))
            return {"responseCode":"0000", "data":{
                "clientReference":attempt.reference,
                "checkoutUrl":"https://pay.hubtel.com/early-response",
                "checkoutId":"checkout-early",
            }}
        with patch("gallery.payments._request",side_effect=provider) as api:
            self.assertIsNone(create_checkout(attempt))
            api.assert_called_once()
        attempt.refresh_from_db()
        self.order.refresh_from_db()
        self.art.refresh_from_db()
        self.assertEqual(attempt.status,"paid")
        self.assertEqual(attempt.provider_transaction_id,"hubtel-early-verified-01")
        self.assertEqual(self.order.status,"paid")
        self.assertEqual(self.art.inventory,0)

    @override_settings(**PAYSTACK)
    def test_early_paystack_paid_callback_cannot_be_overwritten_by_late_checkout_response(self):
        attempt=PaymentAttempt.objects.create(order=self.order, provider="paystack",
                                               amount=Decimal("120.00"))
        def provider(*args):
            self.assertTrue(settle_verified_payment(
                attempt, provider_transaction_id="123456789",
                payment_method="mobile_money"))
            return {"status":True,"data":{
                "reference":attempt.reference,
                "authorization_url":"https://checkout.paystack.com/padiki-early",
                "access_code":"early-access",
            }}
        with patch("gallery.payment_gateways._api",side_effect=provider) as api:
            self.assertIsNone(initiate_checkout(attempt))
            api.assert_called_once()
        attempt.refresh_from_db()
        self.order.refresh_from_db()
        self.art.refresh_from_db()
        self.assertEqual(attempt.status,"paid")
        self.assertEqual(self.order.status,"paid")
        self.assertEqual(self.art.inventory,0)
