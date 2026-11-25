"""Safe multi-provider checkout integration tests. NO live API calls."""
import hashlib
import hmac
import json
import time
from decimal import Decimal
from unittest.mock import patch
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from gallery.models import Artwork, Order, OrderLine, PaymentAttempt, TransactionalSMS
from gallery.payment_gateways import (gateway_ready, initiate_checkout,
                                      verify_gateway_attempt, available_gateways)
from gallery.refunds import refund_eligibility
from gallery.reservations import reserve_for_order
from gallery.transactional_sms import ghana_msisdn, send_verified_order_sms

PAYSTACK = {
    "PAYSTACK_SECRET_KEY": "sk_test_padiki_only",
    "PAYSTACK_LIVE_ENABLED": True,
    "PAYSTACK_WEBHOOK_SECRET": "",
    "HUBTEL_LIVE_ENABLED": False,
    "FLUTTERWAVE_LIVE_ENABLED": False,
    "HUBTEL_SMS_ENABLED": False,
}
FLUTTERWAVE = {
    "FLUTTERWAVE_SECRET_KEY": "FLWSECK_TEST_PADIKI",
    "FLUTTERWAVE_WEBHOOK_HASH": "padiki-test-webhook-secret",
    "FLUTTERWAVE_LIVE_ENABLED": True,
    "PAYSTACK_LIVE_ENABLED": False,
    "HUBTEL_LIVE_ENABLED": False,
    "HUBTEL_SMS_ENABLED": False,
}


class MultipleGalleryGatewaysTests(TestCase):
    def setUp(self):
        self.client=Client(HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https")
        self.art=Artwork.objects.create(title="A unique Padiki original",slug="single-original",
            category="culture",price=Decimal("230.00"),inventory=1,for_sale=True,available=True)
        self.order=Order.objects.create(customer_name="Padiki Collector",email="buyer@example.invalid",
            phone="0241234567",fulfilment="pickup",subtotal=Decimal("230.00"),status="confirmed")
        OrderLine.objects.create(order=self.order,artwork=self.art,artwork_title=self.art.title,
                                 unit_price=Decimal("230.00"),quantity=1)
        ok, reason = reserve_for_order(self.order)
        self.assertTrue(ok, reason)
        session=self.client.session
        session["padiki_last_order"]=self.order.reference
        session.save()

    def _attempt(self, provider):
        return PaymentAttempt.objects.create(
            order=self.order,provider=provider,amount=self.order.subtotal,status="initiated"
        )

    def _paystack_response(self, ref, amount=23000, currency="GHS", email=None):
        return {"status":True,"data":{
            "status":"success","reference":ref,"amount":amount,"currency":currency,
            "id":192283,"channel":"mobile_money",
            "customer":{"email":email or self.order.email},
        }}

    def _flutterwave_response(self, ref, amount="230.00",currency="GHS",tid=102938):
        return {"status":"success","data":{
            "status":"successful","tx_ref":ref,"amount":amount,"currency":currency,
            "id":tid,"payment_type":"card","customer":{"email":self.order.email},
        }}

    def test_none_enabled_by_default_and_legacy_payment_is_hubtel(self):
        self.assertEqual(PaymentAttempt.objects.create(
            order=self.order,amount=self.order.subtotal
        ).provider,"hubtel")
        self.assertEqual(gateway_ready("unknown"),False)
        self.assertEqual(self.client.get("/order/"+self.order.reference+"/confirmed/").status_code,200)

    @override_settings(**PAYSTACK)
    def test_paystack_checkout_uses_exact_pesewas_and_gated_redirect(self):
        attempt=PaymentAttempt.objects.create(
            order=self.order,provider="paystack",amount=self.order.subtotal)
        with patch("gallery.payment_gateways._api",return_value={
            "status":True,"data":{
                "authorization_url":"https://checkout.paystack.com/padikitest",
                "access_code":"access-123",
                "reference":attempt.reference
            }
        }) as mocked:
            url=initiate_checkout(attempt)
        self.assertEqual(url,"https://checkout.paystack.com/padikitest")
        body=mocked.call_args.args[2]
        self.assertEqual(body["amount"],23000)
        self.assertEqual(body["currency"],"GHS")
        self.assertEqual(body["reference"],attempt.reference)
        self.assertIn("/payments/paystack/return/",body["callback_url"])
        attempt.refresh_from_db()
        self.assertEqual(attempt.status,"initiated")
        self.assertEqual(attempt.provider_checkout_id,"access-123")

    @override_settings(**FLUTTERWAVE)
    def test_flutterwave_checkout_uses_ghs_and_host_validation(self):
        attempt=PaymentAttempt.objects.create(order=self.order,
            provider="flutterwave",amount=self.order.subtotal)
        with patch("gallery.payment_gateways._api",return_value={
            "status":"success","data":{"link":"https://checkout.flutterwave.com/v3/hosted/pay/padiki"}
        }) as mocked:
            self.assertTrue(initiate_checkout(attempt))
        request=mocked.call_args.args[2]
        self.assertEqual(request["amount"],"230.00")
        self.assertEqual(request["currency"],"GHS")
        self.assertEqual(request["tx_ref"],attempt.reference)
        self.assertEqual(request["customer"]["email"],self.order.email)
        self.assertEqual(request["payment_options"],"card,ghanamobilemoney")
        attempt.refresh_from_db()
        self.assertEqual(attempt.status,"initiated")

    @override_settings(**PAYSTACK)
    def test_disallowed_provider_checkout_host_never_redirects_collector(self):
        attempt=PaymentAttempt.objects.create(order=self.order,provider="paystack",amount=self.order.subtotal)
        with patch("gallery.payment_gateways._api",return_value={
            "status":True,"data":{"authorization_url":"https://evil.invalid/steal",
                                  "reference":attempt.reference}
        }):
            self.assertIsNone(initiate_checkout(attempt))
        attempt.refresh_from_db()
        self.assertEqual(attempt.status,"pending")

    @override_settings(**PAYSTACK)
    def test_independent_paystack_verify_settles_exactly_once(self):
        attempt=self._attempt("paystack")
        with patch("gallery.payment_gateways._api",return_value=self._paystack_response(attempt.reference)):
            self.assertTrue(verify_gateway_attempt(attempt))
        self.order.refresh_from_db()
        self.art.refresh_from_db()
        self.assertEqual(self.order.status,"paid")
        self.assertEqual(self.art.inventory,0)
        attempt.refresh_from_db()
        self.assertEqual(attempt.provider_transaction_id,"192283")
        self.assertIsNotNone(attempt.verified_at)
        with patch("gallery.payment_gateways._api") as mocked:
            self.assertTrue(verify_gateway_attempt(attempt))
            mocked.assert_not_called()
        self.art.refresh_from_db()
        self.assertEqual(self.art.inventory,0)

    @override_settings(**PAYSTACK)
    def test_paystack_mismatch_amount_currency_reference_email_all_fail(self):
        for key,value in (
            ("amount",22999),("currency","NGN"),("reference","PA-BADREF"),
            ("customer",{"email":"not-collector@example.invalid"}),
        ):
            attempt=self._attempt("paystack")
            response=self._paystack_response(attempt.reference)
            response["data"][key]=value
            with patch("gallery.payment_gateways._api",return_value=response):
                self.assertFalse(verify_gateway_attempt(attempt))
            attempt.refresh_from_db()
            self.assertEqual(attempt.status,"initiated")
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"confirmed")
        self.art.refresh_from_db()
        self.assertEqual(self.art.inventory,1)

    @override_settings(**FLUTTERWAVE)
    def test_flutterwave_verified_by_reference_when_callback_missing(self):
        attempt=self._attempt("flutterwave")
        with patch("gallery.payment_gateways._api",
                   return_value=self._flutterwave_response(attempt.reference)) as mocked:
            self.assertTrue(verify_gateway_attempt(attempt))
            self.assertIn("verify_by_reference?tx_ref=",mocked.call_args.args[1])
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"paid")

    @override_settings(**FLUTTERWAVE)
    def test_flutterwave_mismatch_cannot_reduce_original_stock(self):
        attempt=self._attempt("flutterwave")
        for fake in (
            self._flutterwave_response("PA-BAD",tid=102938),
            self._flutterwave_response(attempt.reference,amount="229.99"),
            self._flutterwave_response(attempt.reference,currency="USD"),
        ):
            with patch("gallery.payment_gateways._api",return_value=fake):
                self.assertFalse(verify_gateway_attempt(attempt,transaction_id=102938))
        self.order.refresh_from_db()
        self.art.refresh_from_db()
        self.assertEqual(self.order.status,"confirmed")
        self.assertEqual(self.art.inventory,1)

    @override_settings(**PAYSTACK)
    def test_signed_paystack_webhook_never_trusts_raw_success(self):
        attempt=self._attempt("paystack")
        body=json.dumps({"event":"charge.success","data":{"reference":attempt.reference,
                    "status":"success","amount":23000}}).encode()
        path="/payments/paystack/webhook/"
        self.assertEqual(self.client.post(path,data=body,content_type="application/json").status_code,403)
        signature=hmac.new(PAYSTACK["PAYSTACK_SECRET_KEY"].encode(),body,hashlib.sha512).hexdigest()
        with patch("gallery.payment_gateways._api",return_value={
            "status":True,"data":{"status":"failed","reference":attempt.reference,
                                "amount":23000,"currency":"GHS"}
        }):
            r=self.client.post(path,data=body,content_type="application/json",
                               HTTP_X_PAYSTACK_SIGNATURE=signature)
        self.assertEqual(r.status_code,200)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"confirmed")
        with patch("gallery.payment_gateways._api",return_value=self._paystack_response(attempt.reference)):
            r=self.client.post(path,data=body,content_type="application/json",
                               HTTP_X_PAYSTACK_SIGNATURE=signature)
        self.assertEqual(r.status_code,200)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"paid")

    @override_settings(**PAYSTACK)
    def test_modern_timestamped_paystack_webhook_and_replay_rejection(self):
        attempt=self._attempt("paystack")
        body=json.dumps({"event":"charge.success", "data":{
            "reference":attempt.reference,"status":"success"
        }}).encode()
        path="/payments/paystack/webhook/"
        secret="whsec_padiki_test_signing_key"
        now=int(time.time())
        def signed_header(stamp):
            proof=hmac.new(secret.encode(),str(stamp).encode()+b"."+body,
                           hashlib.sha512).hexdigest()
            return f"t={stamp},v1=whk_padiki:{proof}"
        with override_settings(PAYSTACK_WEBHOOK_SECRET=secret):
            stale=self.client.post(path,data=body,content_type="application/json",
                      HTTP_PAYSTACK_SIGNATURE=signed_header(now-601))
            self.assertEqual(stale.status_code,403)
            tamper=self.client.post(path,data=body,content_type="application/json",
                      HTTP_PAYSTACK_SIGNATURE=f"t={now},v1=whk_padiki:bad")
            self.assertEqual(tamper.status_code,403)
            with patch("gallery.payment_gateways._api",
                       return_value=self._paystack_response(attempt.reference)):
                valid=self.client.post(path,data=body,content_type="application/json",
                        HTTP_PAYSTACK_SIGNATURE=signed_header(now))
            self.assertEqual(valid.status_code,200)
            self.order.refresh_from_db()
            self.assertEqual(self.order.status,"paid")

    @override_settings(**FLUTTERWAVE)
    def test_signed_flutterwave_webhook_verifies_transaction_id(self):
        attempt=self._attempt("flutterwave")
        payload={"event":"charge.completed","data":{
            "tx_ref":attempt.reference,"id":102938,"status":"successful"
        }}
        body=json.dumps(payload).encode()
        path="/payments/flutterwave/webhook/"
        self.assertEqual(self.client.post(path,data=body,content_type="application/json",
            HTTP_VERIF_HASH="wrong").status_code,403)
        with patch("gallery.payment_gateways._api",
                   return_value=self._flutterwave_response(attempt.reference)) as mocked:
            r=self.client.post(path,data=body,content_type="application/json",
                               HTTP_VERIF_HASH=FLUTTERWAVE["FLUTTERWAVE_WEBHOOK_HASH"])
            self.assertIn("/102938/verify",mocked.call_args.args[1])
        self.assertEqual(r.status_code,200)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"paid")

    @override_settings(**PAYSTACK)
    def test_return_callback_requires_original_collector_session(self):
        attempt=self._attempt("paystack")
        outsider=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        url=f"/payments/paystack/return/{attempt.reference}/"
        self.assertEqual(outsider.get(url).status_code,404)
        with patch("gallery.payment_gateways._api",return_value=self._paystack_response(attempt.reference)):
            response=self.client.get(url)
        self.assertEqual(response.status_code,302)
        self.assertIn(self.order.reference,response.url)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"paid")

    @override_settings(HUBTEL_API_ID="padiki-test-id",HUBTEL_API_KEY="padiki-test-key",
        HUBTEL_COLLECTION_ACCOUNT="123456",HUBTEL_LIVE_ENABLED=True)
    def test_hubtel_return_keeps_signed_collector_order_private(self):
        from gallery.order_access import link_for_order
        private_url=link_for_order(self.order)
        token=private_url.split("/access/")[1].strip("/")
        attempt=self._attempt("hubtel")
        outsider=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        path=f"/payments/hubtel/return/{attempt.reference}/"
        self.assertEqual(outsider.get(path).status_code,404)
        sess=outsider.session
        sess["padiki_payment_token_" + attempt.reference]=token
        sess.save()
        with patch("gallery.multi_gateway_views.reconcile_attempt",return_value=False) as checked:
            returned=outsider.get(path)
            checked.assert_called_once_with(attempt.reference)
        self.assertEqual(returned.status_code,302)
        self.assertIn("/access/",returned.url)
        self.assertIn(self.order.reference,returned.url)

    @override_settings(**PAYSTACK)
    def test_gateway_initiation_cannot_be_used_by_anonymous_other_visitor(self):
        outsider=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        path=f"/payments/paystack/start/{self.order.reference}/"
        self.assertEqual(outsider.post(path).status_code,404)
        self.assertEqual(outsider.get(path).status_code,405)
        self.assertEqual(PaymentAttempt.objects.count(),0)
        with patch("gallery.payment_gateways._api",return_value={
            "status":True,"data":{"reference":"wrong",
                                  "authorization_url":"https://checkout.paystack.com/test"}
        }):
            result=self.client.post(path)
        self.assertEqual(result.status_code,302)
        self.assertFalse(PaymentAttempt.objects.filter(status="paid").exists())

    @override_settings(**PAYSTACK)
    def test_order_page_offers_only_configured_gateways(self):
        response=self.client.get(f"/order/{self.order.reference}/confirmed/")
        self.assertContains(response,"Pay with Paystack")
        self.assertNotContains(response,"Pay with Hubtel")
        self.assertNotContains(response,"Pay with Flutterwave")
        self.assertEqual(available_gateways(),[("paystack","Paystack")])

    @override_settings(**PAYSTACK)
    def test_paystack_refund_not_mistaken_for_hubtel_refund(self):
        attempt=self._attempt("paystack")
        attempt.status="paid"
        attempt.verified_at=timezone.now()
        attempt.save(update_fields=["status","verified_at"])
        self.order.status="paid"
        self.order.save(update_fields=["status"])
        okay,reason=refund_eligibility(attempt)
        self.assertFalse(okay)
        self.assertIn("merchant authorization",reason)

    @override_settings(**{**PAYSTACK, "EMAIL_HOST": "smtp.example.invalid"})
    def test_staff_confirmation_email_works_with_only_paystack_configured(self):
        from django.contrib.auth import get_user_model
        staff = get_user_model().objects.create_superuser(
            username="padiki-test-staff", email="staff@example.invalid", password="not-a-live-password"
        )
        self.client.force_login(staff)
        with patch("gallery.refund_views.send_mail", return_value=1) as email:
            response = self.client.post(
                f"/ops/confirm/{self.order.reference}/", {"confirm":self.order.reference}
            )
        self.assertEqual(response.status_code,302)
        email.assert_called_once()
        self.assertIn("selected provider verifies", email.call_args.args[1])

    @override_settings(**{**PAYSTACK, "HUBTEL_SMS_CLIENT_ID": "sms-client",
        "HUBTEL_SMS_CLIENT_SECRET": "sms-secret", "HUBTEL_SMS_SENDER": "PadikiArt",
        "HUBTEL_SMS_ENABLED": True})
    def test_payment_settlement_queues_sms_without_waiting_for_hubtel_sms(self):
        attempt=self._attempt("paystack")
        with patch("gallery.payment_gateways._api",
                   return_value=self._paystack_response(attempt.reference)):
            with patch("gallery.transactional_sms.urlrequest.urlopen") as send:
                self.assertTrue(verify_gateway_attempt(attempt))
                send.assert_not_called()
        queued=TransactionalSMS.objects.get(order=self.order,event="payment_verified")
        self.assertEqual(queued.status,"pending")

    @override_settings(**PAYSTACK)
    def test_optional_sms_outbox_db_error_does_not_reverse_verified_payment(self):
        from django.db import DatabaseError
        attempt=self._attempt("paystack")
        with patch("gallery.payment_gateways._api",
                   return_value=self._paystack_response(attempt.reference)):
            with patch("gallery.transactional_sms.queue_verified_order_sms",
                       side_effect=DatabaseError("test-only simulated SMS outbox failure")):
                self.assertTrue(verify_gateway_attempt(attempt))
        self.order.refresh_from_db()
        self.art.refresh_from_db()
        self.assertEqual(self.order.status,"paid")
        self.assertEqual(self.art.inventory,0)


class PadikiTransactionalSMSTests(TestCase):
    def setUp(self):
        self.order=Order.objects.create(customer_name="Buyer",email="buyer@example.invalid",
            phone="0241234567",status="paid",subtotal=Decimal("230.00"))
        PaymentAttempt.objects.create(order=self.order,amount=Decimal("230.00"),provider="paystack",
            status="paid",verified_at=timezone.now(),provider_transaction_id="txn12345")

    @override_settings(HUBTEL_SMS_CLIENT_ID="sms-test-client",
        HUBTEL_SMS_CLIENT_SECRET="sms-test-secret",
        HUBTEL_SMS_SENDER="PadikiArt", HUBTEL_SMS_ENABLED=True)
    def test_wrong_paid_amount_or_unverified_label_never_generates_a_receipt(self):
        from gallery.transactional_sms import queue_verified_order_sms
        attempt=self.order.payment_attempts.first()
        attempt.amount=Decimal("229.99")
        attempt.save(update_fields=["amount"])
        with patch("gallery.transactional_sms.urlrequest.urlopen") as api:
            self.assertFalse(queue_verified_order_sms(self.order.pk))
            self.assertFalse(send_verified_order_sms(self.order.pk))
            api.assert_not_called()
        self.assertEqual(TransactionalSMS.objects.count(),0)
        attempt.amount=Decimal("230.00")
        attempt.verified_at=None
        attempt.save(update_fields=["amount","verified_at"])
        self.assertFalse(queue_verified_order_sms(self.order.pk))
        attempt.verified_at=timezone.now()
        attempt.save(update_fields=["verified_at"])
        self.assertTrue(queue_verified_order_sms(self.order.pk))

    def test_ghana_number_normalisation(self):
        self.assertEqual(ghana_msisdn("024 123 4567"),"233241234567")
        self.assertEqual(ghana_msisdn("+233241234567"),"233241234567")
        self.assertIsNone(ghana_msisdn("012"))
        self.assertIsNone(ghana_msisdn("+447000000000"))

    def test_sms_is_off_without_distinct_credentials(self):
        self.assertFalse(send_verified_order_sms(self.order.pk))
        self.assertEqual(TransactionalSMS.objects.count(),0)

    @override_settings(HUBTEL_SMS_CLIENT_ID="sms-client",
        HUBTEL_SMS_CLIENT_SECRET="sms-secret",
        HUBTEL_SMS_SENDER="PadikiArt",HUBTEL_SMS_ENABLED=True)
    def test_approved_transactional_sms_once_only_and_ascii_ghc(self):
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self,n): return b'{"status":0,"messageId":"sms123"}'
        with patch("gallery.transactional_sms.urlrequest.urlopen",return_value=FakeResponse()) as external:
            self.assertTrue(send_verified_order_sms(self.order.pk))
            self.assertFalse(send_verified_order_sms(self.order.pk))
        external.assert_called_once()
        req=external.call_args.args[0]
        self.assertEqual(req.full_url,"https://sms.hubtel.com/v1/messages/send")
        self.assertEqual(req.get_method(),"POST")
        body=json.loads(req.data)
        self.assertEqual(body["To"],"233241234567")
        self.assertEqual(body["From"],"PadikiArt")
        self.assertIn("₵230.00",body["Content"])
        self.assertNotIn("GHC",body["Content"])
        self.assertEqual(TransactionalSMS.objects.get().status,"sent")
        self.assertEqual(TransactionalSMS.objects.get().provider_message_id,"sms123")


    @override_settings(HUBTEL_SMS_CLIENT_ID="sms-client",
        HUBTEL_SMS_CLIENT_SECRET="sms-secret",
        HUBTEL_SMS_SENDER="PadikiArt",HUBTEL_SMS_ENABLED=True)
    def test_queue_dispatches_once_separately_from_payment(self):
        from gallery.transactional_sms import queue_verified_order_sms, dispatch_queued_sms
        self.assertTrue(queue_verified_order_sms(self.order.pk))
        self.assertFalse(queue_verified_order_sms(self.order.pk))
        notice=TransactionalSMS.objects.get(order=self.order)
        self.assertEqual(notice.status,"pending")
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self,n): return b'{"status":0,"messageId":"sms123"}'
        with patch("gallery.transactional_sms.urlrequest.urlopen",return_value=FakeResponse()) as send:
            self.assertEqual(dispatch_queued_sms(),1)
            self.assertEqual(dispatch_queued_sms(),0)
            send.assert_called_once()
        notice.refresh_from_db()
        self.assertEqual(notice.status,"sent")

    @override_settings(HUBTEL_SMS_CLIENT_ID="sms-client",
        HUBTEL_SMS_CLIENT_SECRET="sms-secret",
        HUBTEL_SMS_SENDER="PadikiArt",HUBTEL_SMS_ENABLED=True)
    def test_ambiguous_timeout_is_held_for_review_not_resubmitted(self):
        from gallery.transactional_sms import queue_verified_order_sms, dispatch_queued_sms
        self.assertTrue(queue_verified_order_sms(self.order.pk))
        with patch("gallery.transactional_sms.urlrequest.urlopen",side_effect=TimeoutError) as send:
            self.assertEqual(dispatch_queued_sms(),0)
            self.assertEqual(dispatch_queued_sms(),0)
            send.assert_called_once()
        notice=TransactionalSMS.objects.get(order=self.order)
        self.assertEqual(notice.status,"failed")
        self.assertEqual(notice.last_error,"TimeoutError")

    @override_settings(HUBTEL_SMS_CLIENT_ID="sms-client",
        HUBTEL_SMS_CLIENT_SECRET="sms-secret",
        HUBTEL_SMS_SENDER="PadikiArt",HUBTEL_SMS_ENABLED=True,
        PAYSTACK_LIVE_ENABLED=False,FLUTTERWAVE_LIVE_ENABLED=False,HUBTEL_LIVE_ENABLED=False)
    def test_reconciler_sends_pending_sms_even_without_enabled_gateways(self):
        from io import StringIO
        from django.core.management import call_command
        from gallery.transactional_sms import queue_verified_order_sms
        self.assertTrue(queue_verified_order_sms(self.order.pk))
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self,n): return b'{"status":0,"messageId":"sms234"}'
        output=StringIO()
        with patch("gallery.transactional_sms.urlrequest.urlopen",return_value=FakeResponse()) as send:
            call_command("reconcile_payments",stdout=output)
            send.assert_called_once()
        self.assertIn("no payment requests made",output.getvalue())
        self.assertIn("Verified order SMS accepted: 1",output.getvalue())


    @override_settings(HUBTEL_SMS_CLIENT_ID="sms-client",
        HUBTEL_SMS_CLIENT_SECRET="sms-secret",
        HUBTEL_SMS_SENDER="PadikiArt",HUBTEL_SMS_ENABLED=True)
    def test_sender_worker_crash_never_blindly_resends(self):
        from gallery.transactional_sms import queue_verified_order_sms, dispatch_queued_sms
        self.assertTrue(queue_verified_order_sms(self.order.pk))
        with patch("gallery.transactional_sms.urlrequest.urlopen",
                   side_effect=KeyboardInterrupt) as send:
            with self.assertRaises(KeyboardInterrupt):
                dispatch_queued_sms()
            self.assertEqual(dispatch_queued_sms(),0)
            send.assert_called_once()
        notice=TransactionalSMS.objects.get(order=self.order)
        self.assertEqual(notice.status,"failed")
        self.assertIn("check before retry",notice.last_error)
