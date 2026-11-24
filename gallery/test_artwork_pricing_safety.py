"""Fail-closed artwork prices: a bad Wagtail asking price is never an offer."""
from decimal import Decimal
from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings
from gallery.models import Artwork, Order
from gallery.catalogue_quality import assess_artwork


@override_settings(SECURE_SSL_REDIRECT=False)
class ArtworkPricingSafetyTests(TestCase):
    def setUp(self):
        self.client=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        self.work=Artwork.objects.create(
            title="Golden Original",slug="golden-original-price-safety",
            price=Decimal("800.00"),sale_price=Decimal("700.00"),
            available=True,inventory=2,for_sale=True,category="culture",
        )

    def set_price(self, price, sale_price=None):
        self.work.price=price
        self.work.sale_price=sale_price
        self.work.save(update_fields=["price","sale_price"])

    def test_real_positive_offer_still_works(self):
        self.assertEqual(self.work.selling_price,Decimal("700.00"))
        self.assertTrue(self.work.on_sale)
        self.assertTrue(self.work.can_buy)
        self.assertContains(self.client.get(f"/artwork/{self.work.slug}/"),"₵700.00")
        r=self.client.post(f"/cart/add/{self.work.pk}/",{"quantity":"1"})
        self.assertRedirects(r,"/cart/")

    def test_zero_and_negative_regular_prices_are_never_purchasable(self):
        for price in (Decimal("0"),Decimal("-10"),None):
            with self.subTest(price=price):
                self.set_price(price)
                self.assertIsNone(self.work.selling_price)
                self.assertFalse(self.work.can_buy)
                self.assertFalse(self.work.on_sale)
                detail=self.client.get(f"/artwork/{self.work.slug}/")
                self.assertContains(detail,"Price awaiting gallery confirmation")
                self.assertNotContains(detail,"Available for acquisition")
                self.assertNotContains(detail,"Reserved for a collector")
                self.assertNotContains(detail,"Add to collection bag")
                self.assertNotContains(detail,'"offers"')
                card=self.client.get("/shop/")
                self.assertContains(card,"Price being confirmed")
                self.assertNotContains(card,"₵-10")
                post=self.client.post(f"/cart/add/{self.work.pk}/",{"quantity":"1"})
                self.assertRedirects(post,f"/artwork/{self.work.slug}/")
                self.assertEqual(Order.objects.count(),0)

    def test_bad_promotional_prices_are_not_listed_or_charged(self):
        for discount in (Decimal("0"),Decimal("-200")):
            with self.subTest(discount=discount):
                self.set_price(Decimal("800"),discount)
                self.assertIsNone(self.work.selling_price)
                self.assertFalse(self.work.can_buy)
                self.assertFalse(self.work.on_sale)
                detail=self.client.get(f"/artwork/{self.work.slug}/")
                self.assertContains(detail,"Price awaiting gallery confirmation")
                self.assertNotContains(detail,"₵-200")
                self.assertNotContains(detail,'"offers"')
                shop=self.client.get("/shop/")
                self.assertContains(shop,"Price being confirmed")
                self.assertNotContains(shop,"₵-200")
                audit=assess_artwork(self.work)
                self.assertIn("Special price is zero or negative",audit["flags"])

    def test_invalid_offers_excluded_from_price_and_ready_filters(self):
        self.set_price(Decimal("800"),Decimal("-100"))
        for params in (
            {"availability":"ready"},
            {"max_price":"1000"},
            {"min_price":"0"},
            {"sort":"price","availability":"ready"},
        ):
            with self.subTest(params=params):
                result=self.client.get("/shop/",params)
                self.assertEqual(result.status_code,200)
                self.assertNotContains(result,self.work.title)
        # Still displayed for gallery staff/collectors, with no false sale promise.
        self.assertContains(self.client.get("/shop/"),self.work.title)

    def test_gallery_editor_gets_precise_validation_errors(self):
        for price,discount,field in (
            (Decimal("0"),None,"price"),
            (Decimal("-3"),None,"price"),
            (Decimal("800"),Decimal("0"),"sale_price"),
            (Decimal("800"),Decimal("-3"),"sale_price"),
            (None,Decimal("20"),"sale_price"),
            (Decimal("800"),Decimal("800"),"sale_price"),
            (Decimal("800"),Decimal("900"),"sale_price"),
        ):
            with self.subTest(price=price,discount=discount):
                self.work.price=price
                self.work.sale_price=discount
                with self.assertRaises(ValidationError) as context:
                    self.work.full_clean()
                self.assertIn(field,context.exception.message_dict)
        self.work.price=Decimal("800")
        self.work.sale_price=Decimal("700")
        self.work.full_clean()
