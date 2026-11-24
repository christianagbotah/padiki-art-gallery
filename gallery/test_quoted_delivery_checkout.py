"""Quoted delivery: no incomplete charge; exact artwork+packing+shipping total.

Every provider is mocked. Tests never initiate real payments or refunds.
"""
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from gallery.fulfilment import quote_delivery
from gallery.models import Artwork, Order, OrderLine, PaymentAttempt
from gallery.order_amounts import approved_checkout_total
from gallery.payment_gateways import initiate_checkout
from gallery.payments import reconcile_attempt
from gallery.refunds import refund_eligibility
from gallery.reservations import reserve_for_order


HUBTEL = {
    "HUBTEL_API_ID": "padiki-delivery-test-id",
    "HUBTEL_API_KEY": "padiki-delivery-test-secret",
    "HUBTEL_COLLECTION_ACCOUNT": "123456",
    "HUBTEL_LIVE_ENABLED": True,
    "PAYSTACK_LIVE_ENABLED": False,
    "FLUTTERWAVE_LIVE_ENABLED": False,
    "HUBTEL_SMS_ENABLED": False,
    "WAGTAILADMIN_BASE_URL": "https://padikiartgallery.com",
}
PAYSTACK = {
    "PAYSTACK_SECRET_KEY": "sk_test_for_padiki_delivery",
    "PAYSTACK_LIVE_ENABLED": True,
    "HUBTEL_LIVE_ENABLED": False,
    "FLUTTERWAVE_LIVE_ENABLED": False,
    "WAGTAILADMIN_BASE_URL": "https://padikiartgallery.com",
}
FLUTTERWAVE = {
    "FLUTTERWAVE_SECRET_KEY": "FLWSECK_TEST_for_padiki_delivery",
    "FLUTTERWAVE_WEBHOOK_HASH": "test_only_hash",
    "FLUTTERWAVE_LIVE_ENABLED": True,
    "HUBTEL_LIVE_ENABLED": False,
    "PAYSTACK_LIVE_ENABLED": False,
    "WAGTAILADMIN_BASE_URL": "https://padikiartgallery.com",
}


@override_settings(SECURE_SSL_REDIRECT=False)
class QuotedDeliveryCheckoutTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client(HTTP_HOST="padikiartgallery.com",
                             HTTP_X_FORWARDED_PROTO="https")
        self.art = Artwork.objects.create(
            title="Original framed painting", slug="original-framed-delivery",
            category="culture", price=Decimal("350.00"), inventory=1,
            available=True, for_sale=True,
        )
        self.order = Order.objects.create(
            customer_name="Private buyer", email="collector@example.invalid",
            phone="0241234567", fulfilment="delivery",
            delivery_address="Accra, Ghana",
            subtotal=Decimal("350.00"), status="confirmed",
        )
        OrderLine.objects.create(
            order=self.order, artwork=self.art, quantity=1,
            artwork_title=self.art.title, unit_price=Decimal("350.00"),
        )
        valid, reason = reserve_for_order(self.order)
        self.assertTrue(valid, reason)
        self.staff = get_user_model().objects.create_superuser(
            "shipping-admin", "admin@example.invalid", "testing-not-real"
        )
        session = self.client.session
        session["padiki_last_order"] = self.order.reference
        session.save()
        self.pay_url = "/payments/hubtel/start/" + self.order.reference + "/"
        self.order_url = "/order/" + self.order.reference + "/confirmed/"

    def approve_quote(self, price="35.75"):
        record, error = quote_delivery(self.order, self.staff, price)
        self.assertEqual(error, "")
        self.assertEqual(record.shipping_quote, Decimal(price))
        return record

    def hubtel_checkout(self, url, method="GET", data=None):
        if url == "https://payproxyapi.hubtel.com/items/initiate":
            return {"responseCode":"0000","status":"Success","data":{
                "checkoutUrl":"https://pay.hubtel.com/abcdef1234567890",
                "checkoutId":"abcdef1234567890",
                "clientReference":data["clientReference"],
            }}
        if url.startswith("https://api-txnstatus.hubtel.com/"):
            return {"responseCode":"0000","data":{
                "clientReference":url.split("clientReference=")[1],
                "status":"Paid",
                "transactionId":"0123456789abcdef0123456789abcdef",
                "amount":385.75,"currencyCode":None,
                "paymentMethod":"mobilemoney",
                "date":timezone.now().isoformat(),
            }}
        raise AssertionError("Unexpected Hubtel endpoint: " + url)

    @override_settings(**HUBTEL)
    def test_no_quote_blocks_payment_and_provider_is_not_contacted(self):
        self.assertIsNone(approved_checkout_total(self.order))
        response = self.client.get(self.order_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response,"delivery quotation is being prepared")
        self.assertNotContains(response,"Pay with Hubtel")
        with patch("gallery.payments._request") as provider:
            attempt=self.client.post(self.pay_url)
            provider.assert_not_called()
        self.assertEqual(attempt.status_code, 302)
        self.assertEqual(PaymentAttempt.objects.count(), 0)

    @override_settings(**HUBTEL)
    def test_hubtel_delivery_checkout_uses_exact_approved_total(self):
        self.approve_quote()
        self.assertEqual(approved_checkout_total(self.order),Decimal("385.75"))
        page=self.client.get(self.order_url)
        self.assertContains(page,"Pay with Hubtel")
        self.assertContains(page,"₵350.00")
        self.assertContains(page,"₵35.75")
        self.assertContains(page,"₵385.75")
        with patch("gallery.payments._request",side_effect=self.hubtel_checkout) as provider:
            redirect=self.client.post(self.pay_url)
        self.assertEqual(redirect.status_code,302)
        self.assertEqual(redirect["Location"],"https://pay.hubtel.com/abcdef1234567890")
        self.assertEqual(provider.call_count,1)
        body=provider.call_args.kwargs["data"]
        self.assertEqual(body["totalAmount"],385.75)
        self.assertEqual(body["merchantAccountNumber"],"123456")
        attempt=PaymentAttempt.objects.get()
        self.assertEqual(attempt.amount,Decimal("385.75"))
        self.assertEqual(attempt.status,"initiated")
        self.order.refresh_from_db()
        self.assertEqual(self.order.subtotal,Decimal("350.00"))

    @override_settings(**HUBTEL)
    def test_verified_full_total_settles_once_and_wrong_amount_is_never_accepted(self):
        self.approve_quote()
        attempt=PaymentAttempt.objects.create(
            order=self.order,provider="hubtel",amount=Decimal("385.75"),
            status="initiated",
        )
        def wrong(url, method="GET", data=None):
            payload=self.hubtel_checkout(url,method,data)
            payload["data"]["amount"]=350.0
            return payload
        with patch("gallery.payments._request",side_effect=wrong):
            self.assertFalse(reconcile_attempt(attempt.reference))
        self.art.refresh_from_db()
        self.assertEqual(self.art.inventory,1)
        with patch("gallery.payments._request",side_effect=self.hubtel_checkout):
            self.assertTrue(reconcile_attempt(attempt.reference))
        self.order.refresh_from_db()
        self.art.refresh_from_db()
        self.assertEqual(self.order.status,"paid")
        self.assertEqual(self.art.inventory,0)
        with patch("gallery.payments._request") as provider:
            self.assertTrue(reconcile_attempt(attempt.reference))
            provider.assert_not_called()
        self.art.refresh_from_db()
        self.assertEqual(self.art.inventory,0)

    @override_settings(**HUBTEL)
    def test_quote_is_frozen_after_checkout_creation(self):
        record=self.approve_quote()
        PaymentAttempt.objects.create(
            order=self.order,provider="hubtel",amount=Decimal("385.75"),
            status="pending",
        )
        changed,error=quote_delivery(self.order,self.staff,"29.00")
        self.assertIsNone(changed)
        self.assertIn("frozen",error)
        record.refresh_from_db()
        self.assertEqual(record.shipping_quote,Decimal("35.75"))

    @override_settings(**HUBTEL)
    def test_out_of_band_quote_change_refuses_provider_settlement(self):
        record=self.approve_quote()
        attempt=PaymentAttempt.objects.create(
            order=self.order,provider="hubtel",amount=Decimal("385.75"),
            status="initiated",
        )
        # An accidental direct DB edit cannot authorize an outdated payment.
        record.shipping_quote=Decimal("45.75")
        record.save(update_fields=["shipping_quote"])
        with patch("gallery.payments._request",side_effect=self.hubtel_checkout):
            self.assertFalse(reconcile_attempt(attempt.reference))
        self.order.refresh_from_db()
        self.art.refresh_from_db()
        self.assertEqual(self.order.status,"confirmed")
        self.assertEqual(self.art.inventory,1)

    @override_settings(**PAYSTACK)
    def test_paystack_delivery_checkout_sends_total_in_integer_pesewas(self):
        self.approve_quote()
        attempt=PaymentAttempt.objects.create(order=self.order,provider="paystack",
                                               amount=Decimal("385.75"))
        with patch("gallery.payment_gateways._api",return_value={
            "status":True,"data":{
                "authorization_url":"https://checkout.paystack.com/padiki",
                "access_code":"delivery-access-code",
                "reference":attempt.reference,
            }
        }) as api:
            url=initiate_checkout(attempt)
        self.assertEqual(url,"https://checkout.paystack.com/padiki")
        self.assertEqual(api.call_args.args[2]["amount"],38575)
        self.assertEqual(api.call_args.args[2]["currency"],"GHS")

    @override_settings(**FLUTTERWAVE)
    def test_flutterwave_delivery_checkout_sends_quoted_total(self):
        self.approve_quote()
        attempt=PaymentAttempt.objects.create(order=self.order,provider="flutterwave",
                                               amount=Decimal("385.75"))
        with patch("gallery.payment_gateways._api",return_value={
            "status":"success","data":{
                "link":"https://checkout.flutterwave.com/v3/hosted/pay/delivery",
            }
        }) as api:
            url=initiate_checkout(attempt)
        self.assertEqual(url,"https://checkout.flutterwave.com/v3/hosted/pay/delivery")
        self.assertEqual(api.call_args.args[2]["amount"],"385.75")
        self.assertEqual(api.call_args.args[2]["currency"],"GHS")

    @override_settings(**HUBTEL)
    def test_verified_delivery_sale_refund_eligibility_uses_full_checkout_total(self):
        self.approve_quote()
        attempt=PaymentAttempt.objects.create(
            order=self.order,provider="hubtel",amount=Decimal("385.75"),
            status="initiated",
        )
        with patch("gallery.payments._request",side_effect=self.hubtel_checkout):
            self.assertTrue(reconcile_attempt(attempt.reference))
        attempt.refresh_from_db()
        allowed,reason=refund_eligibility(attempt)
        self.assertTrue(allowed,reason)
        attempt.amount=Decimal("350.00")
        attempt.save(update_fields=["amount"])
        self.assertFalse(refund_eligibility(attempt)[0])

    @override_settings(**HUBTEL, EMAIL_HOST="smtp.example.invalid")
    def test_gallery_approved_quote_notifies_collector_with_full_total(self):
        self.client.force_login(self.staff)
        with patch("gallery.collector_views.send_mail",return_value=1) as sent:
            response=self.client.post(
                "/ops/delivery-quote/" + self.order.reference + "/",
                {"confirm":self.order.reference,"shipping_quote":"35.75"},
            )
        self.assertEqual(response.status_code,302)
        sent.assert_called_once()
        body=sent.call_args.args[1]
        self.assertIn("₵35.75",body)
        self.assertIn("₵385.75",body)
        self.assertIn("/order/"+self.order.reference+"/access/",body)
        self.assertIn("not a payment receipt",body)

    @override_settings(**{**HUBTEL, "HUBTEL_SMS_CLIENT_ID":"sms-test-client",
                       "HUBTEL_SMS_CLIENT_SECRET":"sms-test-secret",
                       "HUBTEL_SMS_SENDER":"PadikiArt", "HUBTEL_SMS_ENABLED":True})
    def test_verified_delivery_sale_sms_uses_complete_checkout_total(self):
        import json
        from gallery.transactional_sms import send_verified_order_sms
        self.approve_quote()
        attempt=PaymentAttempt.objects.create(
            order=self.order,provider="hubtel",amount=Decimal("385.75"),status="initiated")
        with patch("gallery.payments._request",side_effect=self.hubtel_checkout):
            self.assertTrue(reconcile_attempt(attempt.reference))
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self,n): return b'{"status":0,"messageId":"delivery-sms"}'
        with patch("gallery.transactional_sms.urlrequest.urlopen",
                   return_value=FakeResponse()) as send:
            self.assertTrue(send_verified_order_sms(self.order.pk))
        sent=json.loads(send.call_args.args[0].data)
        self.assertIn("₵385.75",sent["Content"])
        self.assertNotIn("₵350.00",sent["Content"])

    @override_settings(**HUBTEL)
    def test_finance_metrics_and_csv_separate_artwork_shipping_and_total_collections(self):
        from django.urls import reverse
        self.approve_quote()
        attempt=PaymentAttempt.objects.create(
            order=self.order,provider="hubtel",amount=Decimal("385.75"),status="initiated")
        with patch("gallery.payments._request",side_effect=self.hubtel_checkout):
            self.assertTrue(reconcile_attempt(attempt.reference))
        self.client.force_login(self.staff)
        response=self.client.get(reverse("sales_insights"))
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.context["verified_sales"],Decimal("385.75"))
        exported=self.client.get(reverse("sales_csv")+"?days=30")
        self.assertEqual(exported.status_code,200)
        raw=exported.content.decode("utf-8-sig")
        self.assertIn("Artwork subtotal (cedis)",raw)
        self.assertIn("Approved delivery (cedis)",raw)
        self.assertIn("Verified collection (cedis)",raw)
        self.assertIn("350.00,35.75,385.75",raw)

    @override_settings(**HUBTEL, EMAIL_HOST="smtp.example.invalid")
    def test_confirmation_email_never_requests_payment_without_delivery_quote(self):
        self.client.force_login(self.staff)
        confirmation="/ops/confirm/" + self.order.reference + "/"
        with patch("gallery.refund_views.send_mail",return_value=1) as sent:
            response=self.client.post(confirmation,{"confirm":self.order.reference})
        self.assertEqual(response.status_code,302)
        sent.assert_called_once()
        text=sent.call_args.args[1]
        self.assertIn("No payment is due",text)
        self.assertIn("protective packing and shipping",text)
        self.assertNotIn("₵350.00",text)

        self.approve_quote()
        with patch("gallery.refund_views.send_mail",return_value=1) as sent:
            response=self.client.post(confirmation,{"confirm":self.order.reference})
        self.assertEqual(response.status_code,302)
        sent.assert_called_once()
        self.assertIn("₵385.75",sent.call_args.args[1])
