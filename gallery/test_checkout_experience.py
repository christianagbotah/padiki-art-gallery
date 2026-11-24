"""Checkout presentation, privacy, and collection-vs-delivery form regression tests."""
from decimal import Decimal
from pathlib import Path

from django.contrib.staticfiles import finders
from django.test import Client, SimpleTestCase, TestCase, override_settings

from gallery.forms import CheckoutForm
from gallery.models import Artwork, Order


class CheckoutFieldValidationTests(SimpleTestCase):
    BASE = {
        "customer_name": "Gallery Collector",
        "email": "collector@example.invalid",
        "phone": "0241234567",
    }

    def test_pickup_clears_unneeded_delivery_address(self):
        form = CheckoutForm(data={
            **self.BASE, "fulfilment": "pickup",
            "delivery_address": "Old address accidentally left in the browser",
        })
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["delivery_address"], "")

    def test_delivery_requires_an_address_and_keeps_verified_input(self):
        missing = CheckoutForm(data={**self.BASE, "fulfilment": "delivery"})
        self.assertFalse(missing.is_valid())
        self.assertIn("delivery_address", missing.errors)
        address = "House 12, Accra, Ghana"
        valid = CheckoutForm(data={
            **self.BASE, "fulfilment": "delivery", "delivery_address": address,
        })
        self.assertTrue(valid.is_valid(), valid.errors)
        self.assertEqual(valid.cleaned_data["delivery_address"], address)


class MobileDockLayoutTests(SimpleTestCase):
    def test_five_shortcuts_have_five_grid_columns(self):
        from django.template.loader import get_template
        template = get_template("base.html").template.source
        dock = template.split('<nav class="mobile-dock"', 1)[1].split("</nav>", 1)[0]
        self.assertEqual(dock.count('class="dock-link"'), 5)
        css_location = finders.find("css/padiki-premium.css")
        self.assertTrue(css_location)
        css = Path(css_location).read_text()
        self.assertIn(".mobile-dock{display:grid;grid-template-columns:repeat(5,minmax(0,1fr))", css)


@override_settings(SECURE_SSL_REDIRECT=False, EMAIL_HOST="")
class CheckoutPageTests(TestCase):
    def setUp(self):
        self.client = Client(
            HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https",
        )
        self.artwork = Artwork.objects.create(
            title="Harmony in Gold", slug="harmony-in-gold",
            price=Decimal("750.00"), for_sale=True, available=True,
            inventory=2, category="abstract",
        )
        session = self.client.session
        session["padiki_cart"] = {str(self.artwork.pk): 1}
        session.save()

    def details(self, fulfilment="pickup", **overrides):
        return {
            "customer_name": "Gallery Collector",
            "email": "collector@example.invalid",
            "phone": "0241234567",
            "fulfilment": fulfilment,
            **overrides,
        }

    def test_checkout_is_private_and_provides_an_accessible_request_form(self):
        response = self.client.get("/checkout/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("private, no-store", response["Cache-Control"])
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertContains(response, "No payment is taken on this page")
        self.assertContains(response, "data-checkout-request")
        self.assertContains(response, "data-delivery-field")
        html = response.content.decode("utf-8")
        self.assertRegex(html, r"/static/js/checkout-experience\.[a-f0-9]+\.js")
        self.assertRegex(html, r"/static/css/checkout-experience\.[a-f0-9]+\.css")
        self.assertContains(response, 'type="radio"', count=2)
        self.assertContains(response, "₵750.00")

    def test_delivery_without_address_reports_validation_error_without_creating_order(self):
        response = self.client.post("/checkout/", self.details("delivery"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Enter an address for the delivery quotation")
        self.assertIn("private, no-store", response["Cache-Control"])
        self.assertEqual(Order.objects.count(), 0)

    def test_pickup_request_does_not_store_unnecessary_shipping_location(self):
        response = self.client.post(
            "/checkout/",
            self.details("pickup", delivery_address="Discard this previous address"),
        )
        self.assertEqual(response.status_code, 302)
        record = Order.objects.get()
        self.assertEqual(record.fulfilment, "pickup")
        self.assertEqual(record.delivery_address, "")
        self.assertEqual(record.subtotal, Decimal("750.00"))

    def test_delivery_request_keeps_customer_supplied_quote_location(self):
        address = "Accra, Greater Accra, Ghana"
        response = self.client.post(
            "/checkout/", self.details("delivery", delivery_address=address),
        )
        self.assertEqual(response.status_code, 302)
        record = Order.objects.get()
        self.assertEqual(record.fulfilment, "delivery")
        self.assertEqual(record.delivery_address, address)
        self.assertEqual(record.subtotal, Decimal("750.00"))
