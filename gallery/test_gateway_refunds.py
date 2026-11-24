"""Read-only mocked provider integration regression tests; no live transfers."""
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from gallery.models import Artwork, Order, OrderLine, PaymentAttempt, RefundRequest, RefundEvent
from gallery.refunds import refund_eligibility, start_refund, reconcile_refund
from gallery.gateway_refunds import gateway_refund_ready

PS = dict(PAYSTACK_SECRET_KEY="sk_test_padiki",
          PAYSTACK_LIVE_ENABLED=True, PAYSTACK_REFUND_ENABLED=True,
          FLUTTERWAVE_LIVE_ENABLED=False, FLUTTERWAVE_REFUND_ENABLED=False)
FW = dict(FLUTTERWAVE_SECRET_KEY="FLWSECK_TEST_PADIKI",
          FLUTTERWAVE_WEBHOOK_HASH="fake_secret",
          FLUTTERWAVE_LIVE_ENABLED=True, FLUTTERWAVE_REFUND_ENABLED=True,
          PAYSTACK_LIVE_ENABLED=False, PAYSTACK_REFUND_ENABLED=False)

class GatewayRefundTests(TestCase):
    def setUp(self):
        self.art = Artwork.objects.create(
            title="Original for return", slug="original-for-return", category="culture",
            price=Decimal("250.00"), available=False, for_sale=True, inventory=0)
        self.order = Order.objects.create(
            customer_name="Collector", email="collector@example.invalid",
            phone="0241234567", status="paid", subtotal=Decimal("250.00"))
        OrderLine.objects.create(order=self.order, artwork=self.art,
            artwork_title=self.art.title, unit_price=Decimal("250.00"), quantity=1)
        self.admin = get_user_model().objects.create_superuser(
            username="refundtest", email="refund@example.invalid", password="no-live-password")
        self.client = Client(HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https")
        self.client.force_login(self.admin)

    def attempt(self, provider):
        return PaymentAttempt.objects.create(
            order=self.order, amount=self.order.subtotal, provider=provider,
            provider_transaction_id="123456", status="paid",
            paid_at=timezone.now(), verified_at=timezone.now(), payment_method="card")

    def paystack_post(self, refund_ref):
        return {"status": True, "data": {
            "reference": refund_ref, "id": 98765, "currency": "GHS",
            "amount": 25000, "status": "pending",
            "transaction": {"id": 123456, "reference": self.attempt_ref},
        }}

    def paystack_lookup(self, refund_ref, status="processed", amount=25000, transaction=123456):
        return {"status": True, "data": [{
            "reference": refund_ref, "id": 98765, "currency": "GHS",
            "amount": amount, "status": status, "transaction": transaction,
        }]}

    def flutterwave_post(self):
        return {"status":"success", "data": {
            "id": 88899, "tx_id": 123456, "amount_refunded": 250,
            "status": "completed",
        }}

    def flutterwave_lookup(self, status="completed-momo", amount=250, transaction=123456):
        return {"status":"success", "data": {
            "id": 88899, "tx_id": transaction, "amount_refunded": amount,
            "status": status,
        }}

    def flutterwave_sale(self, amount=250, currency="GHS"):
        return {"status":"success", "data": {
            "id":123456, "tx_ref":self.attempt_ref, "currency":currency,
            "amount":amount, "status":"successful",
        }}

    def test_refunds_are_off_unless_both_merchant_and_refund_switches_ready(self):
        attempt=self.attempt("paystack")
        with override_settings(PAYSTACK_SECRET_KEY="fake",PAYSTACK_LIVE_ENABLED=True,
                               PAYSTACK_REFUND_ENABLED=False):
            self.assertFalse(gateway_refund_ready("paystack"))
            self.assertFalse(refund_eligibility(attempt)[0])
            with patch("gallery.gateway_refunds._api") as api:
                result,error=start_refund(self.order,attempt,"Return original", "",self.admin)
                self.assertIsNone(result)
                self.assertIn("not approved",error)
                api.assert_not_called()
        self.assertFalse(RefundRequest.objects.exists())

    @override_settings(**PS)
    def test_paystack_full_refund_verified_idempotently_without_artwork_restock(self):
        attempt=self.attempt("paystack")
        self.attempt_ref=attempt.reference
        self.assertTrue(refund_eligibility(attempt)[0])
        with patch("gallery.gateway_refunds._api") as api:
            api.return_value=self.paystack_post("PADRF-"+attempt.reference[3:])
            refund,error=start_refund(self.order,attempt,"Return of original painting", "",self.admin)
            self.assertEqual(error,"")
            api.assert_called_once()
            args=api.call_args.args
            self.assertEqual(args[0],"paystack")
            self.assertEqual(args[1],"/refund")
            self.assertEqual(args[2]["transaction"],attempt.reference)
            self.assertEqual(args[2]["currency"],"GHS")
            self.assertNotIn("amount",args[2])
        self.assertEqual(refund.status,"submitted")
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"refund_pending")
        with patch("gallery.gateway_refunds._api") as api:
            again,error=start_refund(self.order,attempt,"Return of original painting", "",self.admin)
            api.assert_not_called()
            self.assertIsNone(again)
            self.assertIn("not eligible",error)
        with patch("gallery.gateway_refunds._api",return_value=self.paystack_lookup(refund.provider_refund_reference)) as api:
            self.assertTrue(reconcile_refund(refund))
            self.assertIn("?reference=",api.call_args.args[1])
        refund.refresh_from_db()
        attempt.refresh_from_db()
        self.order.refresh_from_db()
        self.art.refresh_from_db()
        self.assertEqual(refund.status,"succeeded")
        self.assertEqual(attempt.status,"refunded")
        self.assertEqual(self.order.status,"refunded")
        self.assertEqual(self.art.inventory,0)
        self.assertFalse(self.art.available)
        self.assertEqual(RefundEvent.objects.filter(refund=refund,kind="verified").count(),1)

    @override_settings(**PS)
    def test_paystack_mismatched_amount_and_original_transaction_never_complete_refund(self):
        attempt=self.attempt("paystack")
        self.attempt_ref=attempt.reference
        with patch("gallery.gateway_refunds._api",return_value=self.paystack_post("PADRF-"+attempt.reference[3:])):
            refund,_=start_refund(self.order,attempt,"Return damaged painting", "",self.admin)
        for data in (self.paystack_lookup(refund.provider_refund_reference,amount=24999),
                     self.paystack_lookup(refund.provider_refund_reference,transaction=111)):
            with patch("gallery.gateway_refunds._api",return_value=data):
                self.assertFalse(reconcile_refund(refund))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"refund_pending")
        self.assertEqual(RefundRequest.objects.get().status,"submitted")

    @override_settings(**PS)
    def test_paystack_timeout_never_resends_but_readonly_reconciliation_can_find_refund(self):
        attempt=self.attempt("paystack")
        self.attempt_ref=attempt.reference
        with patch("gallery.gateway_refunds._api",return_value=None) as api:
            refund,error=start_refund(self.order,attempt,"Please return this artwork", "",self.admin)
            self.assertEqual(error,"")
            api.assert_called_once()
        self.assertEqual(refund.status,"review")
        self.assertEqual(refund.provider_refund_reference,"PADRF-"+attempt.reference[3:])
        self.assertEqual(refund.provider_refund_id,"")
        with patch("gallery.gateway_refunds._api",return_value=self.paystack_lookup(refund.provider_refund_reference)) as api:
            self.assertTrue(reconcile_refund(refund))
            self.assertEqual(api.call_count,1)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"refunded")

    @override_settings(**FW)
    def test_flutterwave_final_status_required_completed_is_not_final(self):
        attempt=self.attempt("flutterwave")
        self.attempt_ref=attempt.reference
        with patch("gallery.gateway_refunds._api",return_value=self.flutterwave_post()) as api:
            refund,error=start_refund(self.order,attempt,"No longer needed for exhibit", "",self.admin)
            self.assertEqual(error,"")
            self.assertEqual(api.call_args.args[1],"/v3/transactions/123456/refund")
            self.assertNotIn("amount",api.call_args.args[2])
        self.assertEqual(refund.status,"submitted")
        def pending(provider, path, data=None):
            return self.flutterwave_lookup("completed") if path.startswith("/v3/refunds/") else self.flutterwave_sale()
        with patch("gallery.gateway_refunds._api",side_effect=pending):
            self.assertFalse(reconcile_refund(refund))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"refund_pending")
        def done(provider, path, data=None):
            return self.flutterwave_lookup("completed-momo") if path.startswith("/v3/refunds/") else self.flutterwave_sale()
        with patch("gallery.gateway_refunds._api",side_effect=done):
            self.assertTrue(reconcile_refund(refund))
        self.art.refresh_from_db()
        self.assertEqual(self.art.inventory,0)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"refunded")

    @override_settings(**FW)
    def test_flutterwave_wrong_amount_currency_or_transaction_is_not_refunded(self):
        attempt=self.attempt("flutterwave")
        self.attempt_ref=attempt.reference
        with patch("gallery.gateway_refunds._api",return_value=self.flutterwave_post()):
            refund,_=start_refund(self.order,attempt,"Need gallery refund now", "",self.admin)
        for refund_data, sale_data in (
            (self.flutterwave_lookup(amount=249),self.flutterwave_sale()),
            (self.flutterwave_lookup(transaction=987654),self.flutterwave_sale()),
            (self.flutterwave_lookup(),self.flutterwave_sale(currency="USD")),
            (self.flutterwave_lookup(),self.flutterwave_sale(amount=249)),
        ):
            def response(provider,path,data=None):
                return refund_data if path.startswith("/v3/refunds/") else sale_data
            with patch("gallery.gateway_refunds._api",side_effect=response):
                self.assertFalse(reconcile_refund(refund))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"refund_pending")

    @override_settings(**FW)
    def test_flutterwave_unknown_post_is_permanently_review_without_second_post(self):
        attempt=self.attempt("flutterwave")
        with patch("gallery.gateway_refunds._api",return_value=None) as api:
            refund,_=start_refund(self.order,attempt,"Need full refund please", "",self.admin)
            self.assertEqual(api.call_count,1)
        self.assertEqual(refund.status,"review")
        self.assertEqual(refund.provider_refund_id,"")
        with patch("gallery.gateway_refunds._api") as api:
            self.assertFalse(reconcile_refund(refund))
            api.assert_not_called()

    @override_settings(**PS)
    def test_anonymous_refund_post_blocked(self):
        attempt=self.attempt("paystack")
        visitor=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        with patch("gallery.gateway_refunds._api") as api:
            response=visitor.post("/ops/refund/"+self.order.reference+"/",{
                "confirm":self.order.reference,"reason":"Please refund all"})
        self.assertIn(response.status_code,(302,403))
        self.assertFalse(RefundRequest.objects.exists())
        api.assert_not_called()

    @override_settings(**FW)
    def test_flutterwave_provider_precision_discrepancy_prevents_refund_acknowledgment(self):
        attempt=self.attempt("flutterwave")
        self.attempt_ref=attempt.reference
        response=self.flutterwave_post()
        response["data"]["amount_refunded"]=250.004
        with patch("gallery.gateway_refunds._api",return_value=response) as api:
            refund,error=start_refund(self.order,attempt,
                                       "Refund original artwork requested","",self.admin)
        self.assertEqual(error,"")
        api.assert_called_once()
        refund.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(refund.status,"review")
        self.assertEqual(self.order.status,"refund_pending")
        self.assertFalse(refund.verified_at)

    @override_settings(**FW)
    def test_flutterwave_refund_verification_rejects_overprecision_and_nonfinite_values(self):
        from gallery.gateway_refunds import _as_amount
        self.assertEqual(_as_amount("250.00"),Decimal("250.00"))
        self.assertEqual(_as_amount(250),Decimal("250"))
        for invalid in ("NaN","Infinity","-Infinity",True,"-250.00"):
            with self.subTest(value=invalid):
                self.assertIsNone(_as_amount(invalid))
        self.assertNotEqual(_as_amount("250.004"),Decimal("250.00"))

        attempt=self.attempt("flutterwave")
        self.attempt_ref=attempt.reference
        with patch("gallery.gateway_refunds._api",return_value=self.flutterwave_post()):
            refund,_=start_refund(self.order,attempt,
                                   "Request refund for original art","",self.admin)
        self.assertEqual(refund.status,"submitted")
        for wrong_refund in (250.004,249.999,"NaN","Infinity",-250):
            with self.subTest(refund_amount=wrong_refund):
                def response(provider,path,data=None):
                    return (self.flutterwave_lookup(amount=wrong_refund)
                            if path.startswith("/v3/refunds/")
                            else self.flutterwave_sale())
                with patch("gallery.gateway_refunds._api",side_effect=response):
                    self.assertFalse(reconcile_refund(refund))
        def wrong_original_sale(provider,path,data=None):
            return (self.flutterwave_lookup()
                    if path.startswith("/v3/refunds/")
                    else self.flutterwave_sale(amount=250.004))
        with patch("gallery.gateway_refunds._api",side_effect=wrong_original_sale):
            self.assertFalse(reconcile_refund(refund))
        refund.refresh_from_db()
        attempt.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(refund.status,"submitted")
        self.assertEqual(attempt.status,"paid")
        self.assertEqual(self.order.status,"refund_pending")
