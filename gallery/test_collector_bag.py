"""Customer bag regression coverage: quantity, reserved originals and safe amounts."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from gallery.checkout_claims import INITIATION_CLAIM
from gallery.models import Artwork, ArtworkReservation, Order, OrderLine, PaymentAttempt
from gallery.views import _cart_snapshot


@override_settings(SECURE_SSL_REDIRECT=False)
class CollectorBagTests(TestCase):
    def setUp(self):
        self.client=Client(HTTP_HOST="padikiartgallery.com",
                           HTTP_X_FORWARDED_PROTO="https")
        self.art=Artwork.objects.create(
            title="Roots in Colour",slug="roots-in-colour",
            price=Decimal("750.00"),sale_price=Decimal("600.00"),
            inventory=4,for_sale=True,available=True,
            category="culture",
        )
        self.another=Artwork.objects.create(
            title="One Only",slug="one-only",
            price=Decimal("890.00"),
            inventory=1,for_sale=True,available=True,
            category="abstract",
        )

    def set_cart(self, values):
        session=self.client.session
        session["padiki_cart"]=values
        session.save()

    def test_quantity_update_recalculates_discounted_total_without_reserving_artwork(self):
        self.set_cart({str(self.art.pk):1})
        response=self.client.get("/cart/")
        self.assertEqual(response.status_code,200)
        self.assertContains(response,"₵600.00")
        self.assertContains(response,f"/cart/update/{self.art.pk}/")
        self.assertContains(response,"Update")
        self.assertIn("no-store",response["Cache-Control"])
        self.assertEqual(response["X-Robots-Tag"],"noindex, nofollow")
        updated=self.client.post(f"/cart/update/{self.art.pk}/",{"quantity":"3"})
        self.assertRedirects(updated,"/cart/")
        response=self.client.get("/cart/")
        self.assertEqual(response.context["cart_items"][0]["quantity"],3)
        self.assertEqual(response.context["subtotal"],Decimal("1800.00"))
        self.assertContains(response,"₵1,800.00")
        self.assertEqual(ArtworkReservation.objects.count(),0)
        self.assertEqual(Order.objects.count(),0)

    def test_rejects_invalid_quantities_without_changing_cart(self):
        self.set_cart({str(self.art.pk):2})
        for qty in ("0", "-1", "21", "2.1", "abc", "Infinity",
                    "1e2", " 2", "2 ", "999999999999999999999"):
            with self.subTest(qty=qty):
                response=self.client.post(f"/cart/update/{self.art.pk}/",
                                           {"quantity":qty})
                self.assertEqual(response.status_code,400)
                self.assertEqual(self.client.session["padiki_cart"][str(self.art.pk)],2)

    def test_update_does_not_add_artwork_that_is_not_already_in_bag(self):
        self.set_cart({str(self.art.pk):1})
        response=self.client.post(f"/cart/update/{self.another.pk}/",{"quantity":"1"})
        self.assertRedirects(response,"/cart/")
        self.assertNotIn(str(self.another.pk),self.client.session["padiki_cart"])

    def test_excess_quantity_is_rejected_not_silently_charged_or_clamped(self):
        self.set_cart({str(self.another.pk):1})
        response=self.client.post(f"/cart/update/{self.another.pk}/",{"quantity":"2"})
        self.assertRedirects(response,"/cart/")
        self.assertEqual(self.client.session["padiki_cart"][str(self.another.pk)],1)
        self.set_cart({})
        response=self.client.post(f"/cart/add/{self.another.pk}/",{"quantity":"2"})
        self.assertRedirects(response,f"/artwork/{self.another.slug}/")
        self.assertEqual(self.client.session["padiki_cart"],{})

    def test_corrupted_session_quantity_is_safe(self):
        self.set_cart({str(self.art.pk):"20" * 10000})
        response=self.client.get("/cart/")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.context["subtotal"],Decimal("0.00"))
        self.set_cart({str(self.art.pk):"nonsense"})
        response=self.client.post(f"/cart/add/{self.art.pk}/",{"quantity":"1"})
        self.assertRedirects(response,"/cart/")
        self.assertEqual(self.client.session["padiki_cart"][str(self.art.pk)],1)

    def test_held_original_stays_visible_in_bag_but_not_checkout(self):
        self.set_cart({str(self.art.pk):1,str(self.another.pk):1})
        order=Order.objects.create(
            customer_name="Earlier collector",email="earlier@example.invalid",
            phone="0241112233",subtotal=Decimal("890.00"),status="confirmed",
        )
        line=OrderLine.objects.create(order=order,artwork=self.another,
                                      artwork_title=self.another.title,
                                      unit_price=Decimal("890.00"),quantity=1)
        ArtworkReservation.objects.create(
            order_line=line,artwork=self.another,quantity=1,
            state="active",expires_at=timezone.now()+timedelta(hours=2),
        )
        response=self.client.get("/cart/")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.context["subtotal"],Decimal("600.00"))
        self.assertEqual([row["artwork"].pk for row in response.context["unavailable_items"]],
                         [self.another.pk])
        self.assertContains(response,"One Only")
        self.assertContains(response,"Currently reserved by another collector")
        self.assertContains(response,"₵600.00")
        self.assertContains(response,f"/cart/remove/{self.another.pk}/")
        self.assertNotContains(response,"₵1,490.00")
        self.assertEqual(self.client.session["padiki_cart"][str(self.another.pk)],1)
        # Only the currently available original contributes to checkout.
        next_step=self.client.get("/checkout/")
        self.assertEqual(next_step.status_code,200)
        self.assertEqual(next_step.context["subtotal"],Decimal("600.00"))
        removed=self.client.post(f"/cart/remove/{self.another.pk}/")
        self.assertRedirects(removed,"/cart/")
        self.assertNotIn(str(self.another.pk),self.client.session["padiki_cart"])

    def test_only_unavailable_artwork_shows_review_instead_of_fake_checkout(self):
        self.another.inventory=0
        self.another.available=False
        self.another.save(update_fields=["inventory","available"])
        self.set_cart({str(self.another.pk):1})
        response=self.client.get("/cart/")
        self.assertContains(response,"no longer available to acquire")
        self.assertContains(response,"No original currently ready to acquire")
        self.assertNotContains(response,"Request available artworks")
        response=self.client.get("/checkout/")
        self.assertRedirects(response,"/cart/")
        self.assertEqual(Order.objects.count(),0)

    def test_changed_inventory_warns_without_changing_saved_quantity(self):
        self.set_cart({str(self.art.pk):3})
        self.art.inventory=2
        self.art.save(update_fields=["inventory"])
        response=self.client.get("/cart/")
        self.assertEqual(response.context["subtotal"],Decimal("1200.00"))
        self.assertContains(response,"Quantity adjusted from 3 to 2")
        self.assertEqual(self.client.session["padiki_cart"][str(self.art.pk)],3)
        posted=self.client.post(f"/cart/update/{self.art.pk}/",{"quantity":"2"})
        self.assertRedirects(posted,"/cart/")
        self.assertEqual(self.client.session["padiki_cart"][str(self.art.pk)],2)

    def test_reduced_available_quantity_requires_explicit_confirmation_before_order(self):
        self.set_cart({str(self.art.pk): 4, str(self.another.pk): 1})
        self.art.inventory = 2
        self.art.save(update_fields=["inventory"])
        bag = self.client.get("/cart/")
        self.assertEqual(bag.status_code, 200)
        self.assertTrue(bag.context["quantities_need_review"])
        self.assertContains(bag, "Confirm your updated quantities first.")
        self.assertContains(bag, "Quantity adjusted from 4 to 2")
        self.assertNotContains(bag, 'href="/checkout/"')

        checkout = self.client.get("/checkout/")
        self.assertRedirects(checkout, "/cart/", fetch_redirect_response=False)
        self.assertContains(self.client.get("/cart/"), "Artwork availability changed")
        posted = self.client.post("/checkout/", {
            "customer_name": "Gallery Collector",
            "email": "collector@example.invalid",
            "phone": "0241234567",
            "fulfilment": "pickup",
        })
        self.assertRedirects(posted, "/cart/")
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(self.client.session["padiki_cart"][str(self.art.pk)], 4)
        self.assertEqual(self.client.session["padiki_cart"][str(self.another.pk)], 1)

        update = self.client.post(
            f"/cart/update/{self.art.pk}/", {"quantity": "2"}
        )
        self.assertRedirects(update, "/cart/")
        bag = self.client.get("/cart/")
        self.assertFalse(bag.context["quantities_need_review"])
        self.assertContains(bag, 'href="/checkout/"')
        self.assertEqual(self.client.get("/checkout/").status_code, 200)
        submitted = self.client.post("/checkout/", {
            "customer_name": "Gallery Collector",
            "email": "collector@example.invalid",
            "phone": "0241234567",
            "fulfilment": "pickup",
        })
        self.assertEqual(submitted.status_code, 302)
        order = Order.objects.get()
        self.assertEqual(order.lines.get(artwork=self.art).quantity, 2)
        self.assertEqual(order.lines.get(artwork=self.another).quantity, 1)
        self.assertEqual(order.subtotal, Decimal("2090.00"))

    def test_reduction_guard_does_not_apply_to_the_existing_unavailable_item_exclusion(self):
        self.set_cart({str(self.art.pk): 1, str(self.another.pk): 1})
        self.another.available = False
        self.another.save(update_fields=["available"])
        bag = self.client.get("/cart/")
        self.assertFalse(bag.context["quantities_need_review"])
        self.assertEqual(len(bag.context["unavailable_items"]), 1)
        self.assertContains(bag, 'href="/checkout/"')
        checkout = self.client.get("/checkout/")
        self.assertEqual(checkout.status_code, 200)
        self.assertEqual(checkout.context["subtotal"], Decimal("600.00"))
        self.assertEqual(Order.objects.count(), 0)

    def test_checkout_refuses_stale_price_before_creating_order(self):
        self.set_cart({str(self.art.pk):1})
        cached=Artwork.objects.get(pk=self.art.pk)
        Artwork.objects.filter(pk=self.art.pk).update(sale_price=Decimal("620.00"))
        snapshot=({"artwork":cached,"quantity":1,"total":Decimal("600.00")},)
        with patch("gallery.views._cart_items",return_value=(list(snapshot),Decimal("600.00"))):
            response=self.client.post("/checkout/",{
                "customer_name":"Careful Buyer",
                "email":"buyer@example.invalid",
                "phone":"0241234567",
                "fulfilment":"pickup",
            })
        self.assertRedirects(response,"/cart/")
        self.assertEqual(Order.objects.count(),0)
        fresh=self.client.get("/cart/")
        self.assertEqual(fresh.context["subtotal"],Decimal("620.00"))

    def test_quantity_update_requires_post_and_csrf(self):
        self.set_cart({str(self.art.pk):1})
        self.assertEqual(self.client.get(f"/cart/update/{self.art.pk}/").status_code,405)
        strict=Client(enforce_csrf_checks=True,HTTP_HOST="padikiartgallery.com",
                      HTTP_X_FORWARDED_PROTO="https")
        self.assertEqual(strict.post(f"/cart/update/{self.art.pk}/",
                                     {"quantity":"2"}).status_code,403)
        self.assertEqual(strict.get("/cart/").status_code,200)

    def test_shop_and_art_finder_respect_claimed_uncertain_payment_hold(self):
        self.another.inventory=1
        order=Order.objects.create(
            customer_name="Collector with timed out provider",
            email="timed@example.invalid",phone="0241112233",
            subtotal=Decimal("890.00"),status="confirmed",
        )
        line=OrderLine.objects.create(
            order=order,artwork=self.another,artwork_title=self.another.title,
            quantity=1,unit_price=Decimal("890.00"),
        )
        hold=ArtworkReservation.objects.create(
            order_line=line,artwork=self.another,quantity=1,
            state="active",expires_at=timezone.now()-timedelta(hours=1),
        )
        shop=self.client.get("/shop/",{"availability":"ready"})
        self.assertEqual(shop.status_code,200)
        self.assertContains(shop,self.another.title)
        PaymentAttempt.objects.create(
            order=order,provider="hubtel",amount=Decimal("890.00"),
            status="pending",provider_checkout_id=INITIATION_CLAIM,
        )
        shop=self.client.get("/shop/",{"availability":"ready"})
        self.assertNotContains(shop,self.another.title)
        self.assertFalse(self.another.can_buy)
        finder=self.client.get("/art-finder/",{
            "applied":"1","story":"identity","budget":"all",
            "available_only":"on",
        })
        self.assertNotContains(finder,self.another.title)
        hold.refresh_from_db()
        self.assertEqual(hold.state,"active")
