"""Private, expiring guest order recovery without SMTP or new payment."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from urllib.parse import urlsplit

from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from gallery.models import Artwork, Order
from gallery.order_access import create_link_token, validate_link_token


@override_settings(
    SECURE_SSL_REDIRECT=False,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    EMAIL_HOST="smtp.example.invalid",
    SHOP_NOTIFICATION_EMAIL="gallery@example.invalid",
    DEFAULT_FROM_EMAIL="Padiki <notice@example.invalid>",
)
class CollectorOrderLinkKeeperTests(TestCase):
    def setUp(self):
        self.collector = Client(
            HTTP_HOST="padikiartgallery.com",
            HTTP_X_FORWARDED_PROTO="https",
        )
        self.stranger = Client(
            HTTP_HOST="padikiartgallery.com",
            HTTP_X_FORWARDED_PROTO="https",
        )
        self.artwork = Artwork.objects.create(
            title="Heritage Artwork",
            slug="heritage-artwork-link-test",
            category="culture",
            price=Decimal("750.00"),
            available=True,
            inventory=1,
            for_sale=True,
        )
        session = self.collector.session
        session["padiki_cart"] = {str(self.artwork.pk): 1}
        session.save()

    def submit_order(self):
        response = self.collector.post(
            reverse("checkout"),
            {
                "customer_name": "Private Collector",
                "email": "collector@example.invalid",
                "phone": "0241234567",
                "fulfilment": "pickup",
            },
        )
        self.assertEqual(response.status_code, 302)
        order = Order.objects.get(email="collector@example.invalid")
        self.assertEqual(response["Location"], reverse("order_complete", args=[order.reference]))
        return order

    def test_checkout_shows_saveable_private_30_day_link_and_cannot_be_shared_by_reference(self):
        order = self.submit_order()
        url = reverse("order_complete", args=[order.reference])
        response = self.collector.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Save your private order link.")
        self.assertContains(response, "Copy link")
        self.assertContains(response, "It expires 30 days")
        self.assertContains(response, "not proof of payment")
        self.assertContains(response, "css/order-save-link.")
        self.assertContains(response, "js/order-save-link.")
        self.assertIn("private, no-store", response["Cache-Control"])
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        private_url = response.context["private_order_url"]
        self.assertTrue(private_url.startswith("https://padikiartgallery.com/order/"))
        self.assertNotIn("collector@example.invalid", private_url)
        self.assertNotIn(order.customer_name, private_url)
        self.assertEqual(self.stranger.get(url).status_code, 404)

        # An unauthorized browser can use a saved link but not the bare reference.
        signed_path = urlsplit(private_url).path
        saved = self.stranger.get(signed_path)
        self.assertEqual(saved.status_code, 200)
        self.assertContains(saved, "Private Collector")
        self.assertContains(saved, "30 days")
        self.assertNotContains(saved, "Save your private order link.")
        self.assertNotContains(saved, "js/order-save-link.")
        self.assertNotIn("private_order_url", saved.context)
        self.assertEqual(saved["Referrer-Policy"], "no-referrer")
        self.assertIn("no-store", saved["Cache-Control"])
        # The signed URL must not be advertised in canonical/social tags.
        self.assertNotIn('<link rel="canonical"', saved.content.decode())
        self.assertNotIn('<meta property="og:url"', saved.content.decode())
        self.assertNotIn('<link rel="canonical"', response.content.decode())
        self.assertNotIn('<meta property="og:url"', response.content.decode())

    def test_mail_contains_private_link_only_for_collector_and_never_claims_payment(self):
        order = self.submit_order()
        self.assertEqual(len(mail.outbox), 2)
        staff_mail, buyer_mail = mail.outbox
        self.assertIn("gallery@example.invalid", staff_mail.to)
        self.assertIn(order.reference, staff_mail.body)
        self.assertNotIn("/order/", staff_mail.body)
        self.assertEqual(buyer_mail.to, ["collector@example.invalid"])
        self.assertIn("private 30-day order status link", buyer_mail.body)
        self.assertIn("purchase request, not a payment confirmation", buyer_mail.body)
        self.assertIn("/order/", buyer_mail.body)
        self.assertNotIn("Payment verified", buyer_mail.body)

    def test_signed_url_expires_without_a_session_and_cannot_renew_itself(self):
        order = self.submit_order()
        with patch("django.core.signing.time.time", return_value=1600000000):
            token = create_link_token(order.reference)
        url = reverse("secure_order", args=[order.reference, token])
        with patch("django.core.signing.time.time", return_value=1600000000 + (30 * 86400) - 10):
            self.assertTrue(validate_link_token(order.reference, token))
            response = self.stranger.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("private_order_url", response.context)
        with patch("django.core.signing.time.time", return_value=1600000000 + (30 * 86400) + 10):
            self.assertFalse(validate_link_token(order.reference, token))
            self.assertEqual(self.stranger.get(url).status_code, 404)

    def test_read_only_tracking_does_not_initiate_payments_or_create_orders(self):
        order = self.submit_order()
        path = urlsplit(self.collector.get(
            reverse("order_complete", args=[order.reference])
        ).context["private_order_url"]).path
        with patch("gallery.payments._request") as send_to_gateway:
            for _ in range(2):
                response = self.stranger.get(path)
                self.assertEqual(response.status_code, 200)
            send_to_gateway.assert_not_called()
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(order.payment_attempts.count(), 0)

    def test_private_link_cannot_be_tampered_with_to_read_a_different_order(self):
        order = self.submit_order()
        token = create_link_token(order.reference)
        bad = reverse("secure_order", args=["PAD-OTHER-ORDER", token])
        self.assertEqual(self.stranger.get(bad).status_code, 404)
