from decimal import Decimal
from unittest.mock import patch
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from .models import Artwork, Order, OrderLine, Enquiry, PaymentAttempt
from .payments import reconcile_attempt
from .reservations import reserve_for_order

class ShopSmokeTests(TestCase):
    def setUp(self):
        self.artwork = Artwork.objects.create(title="Padiki Test Artwork",slug="padiki-test-artwork",
            price=Decimal("500.00"),inventory=1,available=True,for_sale=True)
        self.client = Client(enforce_csrf_checks=True,
            HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https")
    def test_artwork_cart_checkout_csrf_and_order_pending(self):
        r = self.client.get("/artwork/padiki-test-artwork/")
        self.assertEqual(r.status_code,200)
        csrf = self.client.cookies["csrftoken"].value
        r = self.client.post("/cart/add/"+str(self.artwork.pk)+"/",
            {"quantity":"1","csrfmiddlewaretoken":csrf},
            HTTP_REFERER="https://padikiartgallery.com/artwork/padiki-test-artwork/")
        self.assertEqual(r.status_code,302)
        r = self.client.get("/checkout/")
        self.assertEqual(r.status_code,200)
        r = self.client.post("/checkout/",{"customer_name":"Sample Customer",
            "email":"testing@example.invalid","phone":"0200000000","fulfilment":"pickup",
            "csrfmiddlewaretoken":self.client.cookies["csrftoken"].value},
            HTTP_REFERER="https://padikiartgallery.com/checkout/")
        self.assertEqual(r.status_code,302)
        order = Order.objects.get(email="testing@example.invalid")
        self.assertEqual(order.status,"pending")
        self.assertEqual(order.subtotal,Decimal("500.00"))
        self.assertEqual(order.lines.count(),1)
        self.assertEqual(self.artwork.inventory,1)
        self.assertEqual(self.client.get(r.url).status_code,200)
    def test_contact_messages_persist(self):
        r = self.client.get("/contact/")
        self.assertEqual(r.status_code,200)
        r = self.client.post("/contact/",{"name":"Sample Customer","email":"testing@example.invalid",
            "subject":"Artwork details","message":"Can I view this artwork?",
            "csrfmiddlewaretoken":self.client.cookies["csrftoken"].value},
            HTTP_REFERER="https://padikiartgallery.com/contact/")
        self.assertEqual(r.status_code,302)
        self.assertEqual(Enquiry.objects.count(),1)

    @override_settings(HUBTEL_API_ID="test",HUBTEL_API_KEY="test",HUBTEL_COLLECTION_ACCOUNT="123456",HUBTEL_LIVE_ENABLED=True)
    def test_payment_requires_authoritative_provider_status_and_exact_amount(self):
        order=Order.objects.create(customer_name="Test",email="testing@example.invalid",
            phone="0200000000",status="confirmed",subtotal=Decimal("500.00"))
        OrderLine.objects.create(order=order,artwork=self.artwork,artwork_title=self.artwork.title,
            unit_price=Decimal("500.00"),quantity=1)
        valid, reason = reserve_for_order(order)
        self.assertTrue(valid, reason)
        attempt=PaymentAttempt.objects.create(order=order,amount=Decimal("500.00"),status="initiated")
        with patch("gallery.payments._request",return_value={"responseCode":"0000",
                "data":{"status":"Paid","clientReference":attempt.reference,"amount":499.99}}):
            self.assertFalse(reconcile_attempt(attempt.reference))
        order.refresh_from_db()
        self.assertEqual(order.status,"confirmed")
        with patch("gallery.payments._request",return_value={"responseCode":"0000",
                "data":{"status":"Paid","clientReference":attempt.reference,"amount":500,
                        "transactionId":"provider-verified-test", "paymentMethod":"mobilemoney", "orderId":"0123456789ABCDEF"}}):
            self.assertTrue(reconcile_attempt(attempt.reference))
            self.assertTrue(reconcile_attempt(attempt.reference))
        order.refresh_from_db()
        self.artwork.refresh_from_db()
        self.assertEqual(order.status,"paid")
        self.assertEqual(self.artwork.inventory,0)
        self.assertFalse(self.artwork.available)
