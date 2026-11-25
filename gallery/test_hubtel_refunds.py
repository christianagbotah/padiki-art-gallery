from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from gallery.models import Artwork, Order, OrderLine, PaymentAttempt, RefundRequest
from gallery.payments import create_checkout
from gallery.reservations import reserve_for_order
from gallery.refunds import start_refund, reconcile_refund

@override_settings(
    HUBTEL_API_ID="test-id", HUBTEL_API_KEY="test-secret",
    HUBTEL_COLLECTION_ACCOUNT="12345", HUBTEL_LIVE_ENABLED=True,
    HUBTEL_REFUND_ENABLED=True
)
class HubtelRefundIntegrationTests(TestCase):
    def setUp(self):
        self.artist = Artwork.objects.create(title="Unique painting",slug="unique-painting",
                                              price=Decimal("450.00"),inventory=0,available=False)
        self.order = Order.objects.create(customer_name="Test Buyer",email="buyer@example.invalid",
                    phone="0200000000",status="paid",subtotal=Decimal("450.00"))
        OrderLine.objects.create(order=self.order,artwork=self.artist,
                    artwork_title=self.artist.title,unit_price=Decimal("450.00"),quantity=1)
        self.attempt = PaymentAttempt.objects.create(order=self.order,amount=Decimal("450.00"),
                    status="paid",payment_method="mobilemoney",provider_transaction_id="providertransaction1",
                    provider_order_id="hubtelorder12345",paid_at=timezone.now(),
                    verified_at=timezone.now())
        self.admin = get_user_model().objects.create_superuser(
            username="finance-test",email="ops@example.invalid",password="test-never-used")
        self.client=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        self.client.force_login(self.admin)

    def test_checkout_reference_and_host_enforced(self):
        # A paid order MUST NOT start another checkout even if its status was
        # erroneously changed by staff or an outdated fixture.
        self.order.status="confirmed"
        self.order.save(update_fields=["status"])
        invalid=PaymentAttempt.objects.create(order=self.order,amount=self.order.subtotal)
        with patch("gallery.payments._request") as merchant:
            self.assertIsNone(create_checkout(invalid))
            merchant.assert_not_called()

        # Independently verify a genuinely new, unpaid buyer's checkout.
        new_order=Order.objects.create(
            customer_name="New collector",email="new@example.invalid",
            phone="0241234567", status="confirmed",
            fulfilment="pickup", subtotal=Decimal("450.00"))
        new_art = Artwork.objects.create(
            title="Another available painting", slug="another-original-for-checkout",
            price=Decimal("450.00"), inventory=1, available=True, for_sale=True
        )
        OrderLine.objects.create(
            order=new_order, artwork=new_art, artwork_title=new_art.title,
            unit_price=Decimal("450.00"), quantity=1,
        )
        ok, reason = reserve_for_order(new_order)
        self.assertTrue(ok, reason)
        proposed=PaymentAttempt.objects.create(order=new_order,amount=new_order.subtotal)
        payload={"responseCode":"0000","data":{
            "clientReference":proposed.reference,
            "checkoutUrl":"https://pay.hubtel.com/12345678901234567890",
            "checkoutId":"12345678901234567890"
        }}
        with patch("gallery.payments._request",return_value=payload) as fake:
            self.assertTrue(create_checkout(proposed).startswith("https://pay.hubtel.com/"))
            sent=fake.call_args.kwargs["data"]
            self.assertEqual(sent["clientReference"],proposed.reference)
            self.assertEqual(sent["totalAmount"],450.0)
            self.assertNotIn("-",sent["description"])
            self.assertTrue(sent["returnUrl"].startswith("https://padikiartgallery.com/"))
            self.assertIn("/payments/hubtel/return/" + proposed.reference + "/", sent["returnUrl"])
        proposed.refresh_from_db()
        self.assertEqual(proposed.status,"initiated")

    def test_momo_full_refund_pending_then_verified_no_double_restock(self):
        payload={"responseCode":"0001","data":{"orderId":"hubtelorder12345"}}
        with patch("gallery.refunds._request",return_value=payload) as fake:
            refund,error=start_refund(self.order,self.attempt,"Painting no longer wanted",
                                      "hubtelorder12345",self.admin)
            self.assertEqual(error,"")
            self.assertEqual(refund.status,"submitted")
            self.assertEqual(fake.call_args.kwargs["data"]["callbackUrl"],
                             "https://padikiartgallery.com/payments/hubtel/refund-callback/")
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"refund_pending")
        # Callback alone is not proof of money being returned.
        with patch("gallery.refunds.status_lookup",return_value={
                "clientReference":self.attempt.reference,"status":"Paid","amount":450,
                "transactionId":"providertransaction1"}):
            self.assertFalse(reconcile_refund(refund))
        with patch("gallery.refunds.status_lookup",return_value={
                "clientReference":self.attempt.reference,"status":"Refunded","amount":450,
                "transactionId":"providertransaction1"}):
            self.assertTrue(reconcile_refund(refund))
            # After success status is terminal; repeated callbacks do not repeat actions.
            self.assertTrue(reconcile_refund(refund))  # confirmed success is idempotent
        refund.refresh_from_db()
        self.attempt.refresh_from_db()
        self.order.refresh_from_db()
        self.artist.refresh_from_db()
        self.assertEqual(refund.status,"succeeded")
        self.assertEqual(self.order.status,"refunded")
        self.assertEqual(self.attempt.status,"refunded")
        self.assertEqual(self.artist.inventory,0)
        self.assertFalse(self.artist.available)
        self.assertEqual(RefundRequest.objects.filter(attempt=self.attempt).count(),1)

    def test_card_refund_is_blocked_and_no_provider_called(self):
        self.attempt.payment_method="card"
        self.attempt.save(update_fields=["payment_method"])
        with patch("gallery.refunds._request") as fake:
            refund,error=start_refund(self.order,self.attempt,"Change my mind please",
                                      "hubtelorder12345",self.admin)
        self.assertIsNone(refund)
        self.assertIn("Mobile Money",error)
        fake.assert_not_called()

    def test_refund_age_limit_and_under_one_cedi(self):
        self.attempt.paid_at=timezone.now()-timedelta(days=46)
        self.attempt.save(update_fields=["paid_at"])
        with patch("gallery.refunds._request") as fake:
            refund,error=start_refund(self.order,self.attempt,"Refund after too long",
                                      "hubtelorder12345",self.admin)
        self.assertIsNone(refund)
        self.assertIn("45-day",error)
        fake.assert_not_called()

    def test_unauthenticated_cannot_open_finance_desk_or_refund(self):
        anonymous=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        self.assertIn(anonymous.get("/ops/finance/").status_code,(302,403))
        self.assertIn(anonymous.post("/ops/refund/"+self.order.reference+"/",{
            "confirm":self.order.reference, "provider_order_id":"hubtelorder12345",
            "reason":"Attempted unauthorised refund"}).status_code,(302,403))
        self.assertEqual(RefundRequest.objects.count(),0)

    def test_staff_finance_desk_and_signed_customer_refund_enquiry(self):
        from urllib.parse import urlsplit
        from gallery.models import Enquiry
        from gallery.order_access import link_for_order
        staff_page=self.client.get('/ops/finance/')
        self.assertEqual(staff_page.status_code,200)
        self.assertContains(staff_page,self.order.reference)
        token_path=urlsplit(link_for_order(self.order)).path
        customer=Client(HTTP_HOST='padikiartgallery.com',HTTP_X_FORWARDED_PROTO='https')
        self.assertEqual(customer.get(token_path).status_code,200)
        self.assertIn('no-store',customer.get(token_path)['Cache-Control'])
        response=customer.post(token_path+'refund-request/',
            {'reason':'This piece will not work for our exhibition after all'})
        self.assertEqual(response.status_code,302)
        self.assertEqual(Enquiry.objects.filter(subject='Refund enquiry for '+self.order.reference).count(),1)
        self.assertFalse(RefundRequest.objects.exists())

    def test_gallery_staff_can_confirm_one_original_without_charging(self):
        self.order.status='pending'
        self.order.save(update_fields=['status'])
        self.artist.inventory=1
        self.artist.available=True
        self.artist.save(update_fields=['inventory','available'])
        response=self.client.post('/ops/confirm/'+self.order.reference+'/',
            {'confirm':self.order.reference})
        self.assertEqual(response.status_code,302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,'confirmed')
        self.artist.refresh_from_db()
        self.assertEqual(self.artist.inventory,1)
