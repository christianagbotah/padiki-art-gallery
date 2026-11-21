import json
import re
from datetime import timedelta
from decimal import Decimal
from django.test import Client, TestCase
from django.utils import timezone
from gallery.models import Artwork, Order, OrderLine, ArtworkReservation, PaymentAttempt
from gallery.catalogue import filtered_catalogue


class CatalogueDiscoveryTests(TestCase):
    def setUp(self):
        self.client = Client(HTTP_HOST="padikiartgallery.com",
                             HTTP_X_FORWARDED_PROTO="https")
        self.heritage=Artwork.objects.create(
            title="Heritage of Home", slug="heritage-of-home", artist_name="Artist Adjoa",
            medium="Acrylic on canvas", category="culture", sku="PAD-CULT-001",
            price=Decimal("4100.00"), sale_price=Decimal("2900.00"), for_sale=True,
            available=True, inventory=1
        )
        self.abstract=Artwork.objects.create(
            title="Light and Stillness", slug="light-and-stillness",
            artist_name="Artist Berenice", medium="Oil on canvas",
            category="abstract", price=Decimal("5100.00"),
            for_sale=True, available=True, inventory=1
        )
        self.unpriced=Artwork.objects.create(
            title="Pastoral Memory",slug="pastoral-memory",artist_name="Artist Adjoa",
            medium="Mixed media", category="nature",price=None,
            for_sale=True, available=True,inventory=1
        )

    def test_unfiltered_shop_renders_full_catalogue_and_indexable_page(self):
        response=self.client.get("/shop/")
        self.assertEqual(response.status_code,200)
        self.assertContains(response,"Find your forever piece.")
        self.assertContains(response,self.heritage.title)
        self.assertContains(response,"Refine your discovery")
        self.assertContains(response,"Available to acquire")
        self.assertNotContains(response,'name="robots" content="noindex, follow"')
        self.assertContains(response,'href="https://padikiartgallery.com/shop/"')

    def test_catalogue_structured_data_is_valid_and_never_indexes_filtered_urls(self):
        raw=self.client.get("/shop/").content.decode("utf-8")
        scripts=re.findall(r'<script type="application/ld\+json">(.*?)</script>',raw,re.S)
        decoded=[json.loads(script) for script in scripts]
        collection=next(obj for obj in decoded if obj.get("@type")=="CollectionPage")
        self.assertEqual(collection["mainEntity"]["numberOfItems"],3)
        self.assertEqual(len(collection["mainEntity"]["itemListElement"]),3)
        self.assertTrue(all("/artwork/" in item["url"] for item in collection["mainEntity"]["itemListElement"]))
        self.assertTrue(any(obj.get("@type")=="BreadcrumbList" for obj in decoded))
        filtered=self.client.get("/shop/?sort=title")
        self.assertContains(filtered,'name="robots" content="noindex, follow"')
        self.assertNotContains(filtered,'"@type":"CollectionPage"')

    def test_search_matches_artist_sku_and_medium_without_private_content(self):
        for q in ("Artist Adjoa", "PAD-CULT-001", "Acrylic"):
            response=self.client.get("/shop/",{"q":q})
            self.assertEqual(response.status_code,200)
            self.assertContains(response,self.heritage.title)
            self.assertNotContains(response,self.abstract.title)
            self.assertContains(response,'name="robots" content="noindex, follow"')

    def test_effective_sale_price_filters_and_sorting(self):
        # Heritage is ₵2,900 on sale, not its higher list price.
        response=self.client.get("/shop/",{"min_price":"2800","max_price":"3000"})
        self.assertContains(response,self.heritage.title)
        self.assertNotContains(response,self.abstract.title)
        self.assertNotContains(response,self.unpriced.title)
        response=self.client.get("/shop/",{"sort":"price"})
        rows=list(response.context["artworks"])
        self.assertEqual(rows[0].pk,self.heritage.pk)
        self.assertEqual(rows[1].pk,self.abstract.pk)
        self.assertEqual(rows[2].pk,self.unpriced.pk)

    def test_exact_filter_and_combination_preserve_catalogue_context(self):
        response=self.client.get("/shop/",{
            "category":"culture","artist":"Artist Adjoa",
            "medium":"acrylic","availability":"ready","sort":"price-desc"
        })
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.context["artworks"].paginator.count,1)
        self.assertContains(response,self.heritage.title)
        self.assertNotContains(response,self.abstract.title)
        self.assertContains(response,"Current selection")
        self.assertContains(response,"Clear all filters")

    def test_active_reservation_is_unavailable_but_expired_hold_can_reopen(self):
        order=Order.objects.create(
            customer_name="Private Collector",email="private@example.invalid",
            phone="0200000000",subtotal=Decimal("2900.00"),status="confirmed"
        )
        line=OrderLine.objects.create(
            order=order,artwork=self.heritage,
            artwork_title=self.heritage.title,unit_price=Decimal("2900.00"),quantity=1
        )
        hold=ArtworkReservation.objects.create(
            artwork=self.heritage,order_line=line,quantity=1,
            state="active",expires_at=timezone.now()+timedelta(hours=2)
        )
        response=self.client.get("/shop/",{"availability":"ready"})
        self.assertNotContains(response,self.heritage.title)
        self.assertContains(response,self.abstract.title)
        hold.expires_at=timezone.now()-timedelta(hours=2)
        hold.save(update_fields=["expires_at"])
        response=self.client.get("/shop/",{"availability":"ready"})
        self.assertContains(response,self.heritage.title)
        # A payment attempt initiated at Hubtel holds it even after expiry.
        PaymentAttempt.objects.create(
            order=order, amount=Decimal("2900.00"),status="initiated"
        )
        response=self.client.get("/shop/",{"availability":"ready"})
        self.assertNotContains(response,self.heritage.title)

    def test_invalid_filters_do_not_show_misleading_catalogue_or_crash(self):
        for args in (
            {"min_price":"3000","max_price":"100"},
            {"category":"not-an-art-style"},
            {"sort":"__drop_tables"},
            {"max_price":"not-money"},
        ):
            response=self.client.get("/shop/",args)
            self.assertEqual(response.status_code,200)
            self.assertContains(response,"Please check your filters")
            self.assertEqual(response.context["artworks"].paginator.count,0)

    def test_pagination_preserves_safe_filter_values(self):
        for i in range(15):
            Artwork.objects.create(
                title=f"Adjoa Originals {i:02d}",
                slug=f"adjoa-originals-{i:02d}",category="culture",
                artist_name="Artist Adjoa",medium="Acrylic",
                price=Decimal("500.00"),inventory=1,for_sale=True
            )
        response=self.client.get("/shop/",{
            "q":"Adjoa", "category":"culture", "artist":"Artist Adjoa",
            "sort":"title","page":"1"
        })
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.context["artworks"].paginator.count,16)
        self.assertContains(response,"page=2")
        self.assertContains(response,"artist=Artist+Adjoa")
        self.assertContains(response,"category=culture")
        self.assertContains(response,"sort=title")
        self.assertContains(response,"q=Adjoa")

    def test_search_is_html_escaped(self):
        response=self.client.get("/shop/",{"q":"<script>alert(1)</script>"})
        self.assertEqual(response.status_code,200)
        self.assertNotContains(response,"<script>alert(1)</script>")
        self.assertContains(response,"&lt;script&gt;alert(1)&lt;/script&gt;",html=False)
