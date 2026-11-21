from datetime import timedelta
from decimal import Decimal
from django.test import Client, TestCase
from django.utils import timezone
from gallery.models import Artwork, ArtworkReservation, Order, OrderLine, PaymentAttempt


class PadikiArtFinderTests(TestCase):
    def setUp(self):
        self.client=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        self.roots=Artwork.objects.create(
            title="Roots and Home",slug="roots-and-home",category="culture",
            price=Decimal("3000.00"),sale_price=Decimal("2300.00"),
            for_sale=True,available=True,inventory=1,
        )
        self.identity=Artwork.objects.create(
            title="Women of History",slug="women-of-history",category="feminism",
            price=Decimal("1200.00"),for_sale=True,available=True,inventory=1,
        )
        self.earth=Artwork.objects.create(
            title="The Living Earth",slug="the-living-earth",category="nature",
            price=Decimal("3600.00"),for_sale=True,available=True,inventory=1,
        )
        self.sold=Artwork.objects.create(
            title="Heritage Collected",slug="heritage-collected",category="slavery",
            price=Decimal("1900.00"),for_sale=True,available=False,inventory=0,
        )
        self.decor=Artwork.objects.create(
            title="A Decorative Placeholder",slug="a-decorative-placeholder",category="other",
            price=None,for_sale=False,available=True,inventory=1,
        )

    def test_public_guide_is_indexable_and_uses_real_art(self):
        response=self.client.get("/art-finder/")
        self.assertEqual(response.status_code,200)
        self.assertContains(response,"Find the art")
        self.assertContains(response,"Roots and Home")
        self.assertContains(response,"Women of History")
        self.assertContains(response,"The Living Earth")
        self.assertNotContains(response,"Heritage Collected")
        self.assertNotContains(response,"A Decorative Placeholder")
        self.assertEqual(response.context["match_count"],3)
        self.assertNotContains(response,'name="robots" content="noindex, follow"')
        self.assertContains(self.client.get("/"),"Find your painting")
        self.assertContains(self.client.get("/shop/"),"Try the Art Finder")
        self.assertIn("/art-finder/",self.client.get("/sitemap.xml").content.decode())

    def test_heritage_matches_real_story_categories_only(self):
        response=self.client.get("/art-finder/?applied=1&story=heritage&budget=all&available_only=on")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.context["match_count"],1)
        self.assertContains(response,"Roots and Home")
        self.assertNotContains(response,"Women of History")
        self.assertNotContains(response,"The Living Earth")
        self.assertNotContains(response,"Heritage Collected")
        self.assertContains(response,'name="robots" content="noindex, follow"')

    def test_carefully_budgeted_selection_uses_actual_discounted_price(self):
        accepted=self.client.get("/art-finder/?applied=1&story=heritage&budget=1500to2500&available_only=on")
        self.assertEqual(accepted.context["match_count"],1)
        self.assertContains(accepted,"Roots and Home")
        # Original is ₵3,000, but current actual sale price is ₵2,300.
        over=self.client.get("/art-finder/?applied=1&story=heritage&budget=over2500&available_only=on")
        self.assertEqual(over.context["match_count"],0)
        under=self.client.get("/art-finder/?applied=1&story=identity&budget=under1500&available_only=on")
        self.assertEqual(under.context["match_count"],1)
        self.assertContains(under,"Women of History")

    def test_collected_works_can_be_shown_as_inspiration_but_not_available(self):
        response=self.client.get("/art-finder/?applied=1&story=heritage&budget=all")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.context["match_count"],2)
        self.assertContains(response,"Heritage Collected")
        self.assertContains(response,"Not available")
        self.assertNotContains(response,"A Decorative Placeholder")

    def test_active_reservation_suppresses_acquirable_original(self):
        order=Order.objects.create(
            customer_name="Test Collector",email="buyer@example.invalid",
            phone="0200000000",subtotal=Decimal("2300.00"),status="confirmed",
        )
        line=OrderLine.objects.create(
            order=order,artwork=self.roots,artwork_title=self.roots.title,
            unit_price=Decimal("2300.00"),quantity=1
        )
        hold=ArtworkReservation.objects.create(
            artwork=self.roots,order_line=line,quantity=1,state="active",
            expires_at=timezone.now()+timedelta(hours=1)
        )
        response=self.client.get("/art-finder/?applied=1&story=heritage&budget=all&available_only=on")
        self.assertEqual(response.context["match_count"],0)
        hold.expires_at=timezone.now()-timedelta(hours=2)
        hold.save(update_fields=["expires_at"])
        fresh=self.client.get("/art-finder/?applied=1&story=heritage&budget=all&available_only=on")
        self.assertEqual(fresh.context["match_count"],1)
        PaymentAttempt.objects.create(order=order,status="initiated",amount=Decimal("2300.00"))
        pending=self.client.get("/art-finder/?applied=1&story=heritage&budget=all&available_only=on")
        self.assertEqual(pending.context["match_count"],0)
        self.assertEqual(Order.objects.count(),1)  # finder did not create another order

    def test_invalid_choices_do_not_expand_or_expose_catalogue(self):
        for query in (
            "?applied=1&story=invalid&budget=all",
            "?applied=1&story=identity&budget=__malicious__",
            "?applied=1&story=unknown&budget=unknown",
            "?applied=1&story=%3Cscript%3E&budget=all",
        ):
            response=self.client.get("/art-finder/"+query)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.context["match_count"],0)
            self.assertContains(response,"Some options were not recognised")
            self.assertNotContains(response,"Roots and Home")
            self.assertContains(response,'name="robots" content="noindex, follow"')

    def test_no_personal_data_orders_or_profile_from_visiting_guide(self):
        before=Order.objects.count()
        client_session=self.client.session
        self.client.get("/art-finder/?story=nature&budget=over2500&applied=1")
        self.assertEqual(Order.objects.count(),before)
        self.assertNotIn("padiki_finder",self.client.session)
        self.assertEqual(client_session.get("padiki_saved",[]),[])
        self.assertEqual(self.client.get("/art-finder/").context["match_count"],3)

    def test_no_exact_match_returns_useful_next_step(self):
        response=self.client.get("/art-finder/?story=identity&budget=over2500&available_only=on&applied=1")
        self.assertEqual(response.context["match_count"],0)
        self.assertContains(response,"No exact matches right now")
        self.assertContains(response,"Discuss a commissioned artwork")
        self.assertContains(response,"Explore from the beginning")
