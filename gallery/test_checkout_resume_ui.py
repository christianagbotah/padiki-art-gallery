"""Checkout resumes its original provider without misleading second-payment choices."""
from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from gallery.checkout_claims import INITIATION_CLAIM
from gallery.models import Artwork, Order, OrderLine, PaymentAttempt
from gallery.order_access import create_link_token
from gallery.reservations import reserve_for_order

GATEWAYS={
    "PAYSTACK_LIVE_ENABLED":True,
    "PAYSTACK_SECRET_KEY":"sk_test_padiki_resume",
    "FLUTTERWAVE_LIVE_ENABLED":True,
    "FLUTTERWAVE_SECRET_KEY":"FLWSECK_TEST_padiki_resume",
    "FLUTTERWAVE_WEBHOOK_HASH":"padiki_resume_test_hash",
    "HUBTEL_LIVE_ENABLED":False,
    "WAGTAILADMIN_BASE_URL":"https://padikiartgallery.com",
    "SECURE_SSL_REDIRECT":False,
}


@override_settings(**GATEWAYS)
class ResumableCheckoutDisplayTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client=Client(HTTP_HOST="padikiartgallery.com",
                           HTTP_X_FORWARDED_PROTO="https")
        self.art=Artwork.objects.create(
            title="Padiki One-Off Original", slug="padiki-one-off-original",
            price=Decimal("390.00"),for_sale=True,available=True,inventory=1,
        )
        self.order=Order.objects.create(
            customer_name="Private Buyer",email="buyer@example.invalid",
            phone="0241112222",status="confirmed",fulfilment="pickup",
            subtotal=Decimal("390.00"),
        )
        OrderLine.objects.create(
            order=self.order,artwork=self.art,artwork_title=self.art.title,
            quantity=1,unit_price=Decimal("390.00"),
        )
        valid,reason=reserve_for_order(self.order)
        self.assertTrue(valid,reason)
        session=self.client.session
        session["padiki_last_order"]=self.order.reference
        session.save()
        self.private_url=f"/order/{self.order.reference}/confirmed/"

    def initiated(self,provider="paystack",url="https://checkout.paystack.com/original-session"):
        return PaymentAttempt.objects.create(
            order=self.order,provider=provider,amount=self.order.subtotal,
            status="initiated",checkout_url=url,
        )

    def test_new_confirmed_order_shows_valid_gateway_choices(self):
        response=self.client.get(self.private_url)
        self.assertEqual(response.status_code,200)
        self.assertContains(response,"Choose a secure payment provider")
        self.assertContains(response,"Pay with Paystack")
        self.assertContains(response,"Pay with Flutterwave")
        self.assertNotContains(response,"Resume Paystack checkout")

    def test_started_checkout_only_offers_resuming_same_provider(self):
        attempt=self.initiated()
        page=self.client.get(self.private_url)
        self.assertContains(page,"Existing Paystack checkout")
        self.assertContains(page,"Resume Paystack checkout")
        self.assertContains(page,"Check payment status")
        self.assertNotContains(page,"Pay with Flutterwave")
        self.assertNotContains(page,"Pay with Paystack")
        self.assertNotContains(page,"Choose a secure payment provider")
        self.assertContains(page,f"/payments/paystack/start/{self.order.reference}/")
        self.assertIn("no-store",page["Cache-Control"])

        with patch("gallery.payment_gateways._api") as paystack, patch(
                "gallery.payments._request") as hubtel:
            response=self.client.post(
                f"/payments/paystack/start/{self.order.reference}/"
            )
        self.assertEqual(response.status_code,302)
        self.assertEqual(response["Location"],attempt.checkout_url)
        paystack.assert_not_called()
        hubtel.assert_not_called()
        self.assertEqual(PaymentAttempt.objects.filter(order=self.order).count(),1)

    def test_cross_provider_post_cannot_redirect_to_wrong_merchant(self):
        attempt=self.initiated()
        with patch("gallery.payment_gateways._api") as provider:
            response=self.client.post(
                f"/payments/flutterwave/start/{self.order.reference}/"
            )
            provider.assert_not_called()
        self.assertEqual(response.status_code,302)
        self.assertEqual(response["Location"],self.private_url)
        self.assertNotEqual(response["Location"],attempt.checkout_url)
        self.assertEqual(PaymentAttempt.objects.filter(order=self.order).count(),1)

    def test_invalid_or_unavailable_existing_session_never_shows_payment_options(self):
        self.initiated(url="https://untrusted.example.invalid/charge")
        page=self.client.get(self.private_url)
        self.assertContains(page,"cannot be reopened safely")
        self.assertContains(page,"Check payment status")
        self.assertNotContains(page,"Pay with Flutterwave")
        self.assertNotContains(page,"Resume Paystack checkout")

    def test_uncertain_initiation_shows_only_status_review(self):
        PaymentAttempt.objects.create(
            order=self.order,provider="paystack",amount=Decimal("390.00"),
            status="pending",provider_checkout_id=INITIATION_CLAIM,
        )
        page=self.client.get(self.private_url)
        self.assertContains(page,"Check payment status")
        self.assertContains(page,"do not create another payment")
        self.assertNotContains(page,"Pay with Flutterwave")
        self.assertNotContains(page,"Resume Paystack checkout")

    def test_signed_collector_order_can_resume_only_existing_checkout(self):
        self.initiated()
        token=create_link_token(self.order.reference)
        outsider=Client(HTTP_HOST="padikiartgallery.com",
                        HTTP_X_FORWARDED_PROTO="https")
        url=f"/order/{self.order.reference}/access/{token}/"
        page=outsider.get(url)
        self.assertEqual(page.status_code,200)
        self.assertContains(page,"Resume Paystack checkout")
        self.assertContains(
            page,f"/payments/paystack/start/{self.order.reference}/{token}/"
        )
        self.assertNotContains(page,"Pay with Flutterwave")
        self.assertEqual(outsider.get(self.private_url).status_code,404)

    def test_verified_paid_order_does_not_offer_checkout(self):
        attempt=self.initiated()
        attempt.status="paid"
        attempt.save(update_fields=["status"])
        self.order.status="paid"
        self.order.save(update_fields=["status"])
        page=self.client.get(self.private_url)
        self.assertContains(page,"Payment verified")
        self.assertNotContains(page,"Resume Paystack checkout")
        self.assertNotContains(page,"Pay with Flutterwave")
        self.assertNotContains(page,"Check payment status")
