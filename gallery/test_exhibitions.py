import json
import re
from datetime import timedelta
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.utils import timezone
from gallery.models import Artwork, CuratedExhibition, ExhibitionArtwork, Order
from gallery.exhibitions import published_exhibitions


class OnlineViewingRoomTests(TestCase):
    def setUp(self):
        self.client=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        self.first=Artwork.objects.create(
            title="Roots and Rhythm",slug="roots-and-rhythm",category="culture",
            artist_name="Padiki Artist",description="An original work about identity.",
            for_sale=True,inventory=1,
        )
        self.second=Artwork.objects.create(
            title="A New Morning",slug="a-new-morning",category="nature",
            artist_name="Padiki Artist",description="A study of nature and colour.",
            for_sale=True,inventory=1,
        )
        self.room=CuratedExhibition.objects.create(
            title="The Stories We Carry",slug="stories-we-carry",
            introduction="Two artworks tracing the link between people and place.",
            curator_story="These paintings explore home, memory, and belonging.",
            curator_credit="Padiki Art Gallery",
            seo_description="Original paintings exploring home and memory.",
        )

    def _publish(self):
        self.room.is_published=True
        self.room.save(update_fields=["is_published"])
        return self.room

    def _add(self,artwork,order=0,note=""):
        return ExhibitionArtwork.objects.create(
            exhibition=self.room,artwork=artwork,sort_order=order,curator_note=note
        )

    def test_empty_public_page_has_real_catalogue_themes_not_invented_exhibition(self):
        response=self.client.get("/exhibitions/")
        self.assertEqual(response.status_code,200)
        self.assertContains(response,"The next story is taking shape")
        self.assertContains(response,"Culture &amp; Heritage")
        self.assertContains(response,"Plants &amp; Nature")
        self.assertNotContains(response,self.room.title)
        self.assertContains(response,"Explore the existing collections")
        self.assertEqual(Order.objects.count(),0)

    def test_draft_stays_private_even_when_it_contains_original_art(self):
        self._add(self.first)
        self.assertEqual(self.client.get("/exhibitions/stories-we-carry/").status_code,404)
        self.assertNotContains(self.client.get("/exhibitions/"),self.room.title)
        self.assertNotContains(self.client.get("/"),self.room.title)
        sitemap=self.client.get("/sitemap.xml")
        self.assertEqual(sitemap.status_code,200)
        self.assertNotIn("stories-we-carry",sitemap.content.decode())

    def test_published_but_empty_exhibition_remains_hidden(self):
        self._publish()
        self.assertFalse(published_exhibitions().exists())
        self.assertEqual(self.client.get("/exhibitions/stories-we-carry/").status_code,404)
        self.assertNotContains(self.client.get("/exhibitions/"),self.room.title)

    def test_publication_appears_on_listing_detail_homepage_and_sitemap(self):
        self._add(self.first,order=0,note="The first painting starts our story.")
        self._publish()
        index=self.client.get("/exhibitions/")
        self.assertContains(index,self.room.title)
        self.assertContains(index,"1 artwork")
        detail=self.client.get("/exhibitions/stories-we-carry/")
        self.assertEqual(detail.status_code,200)
        self.assertContains(detail,"The first painting starts our story.")
        self.assertContains(detail,self.first.title)
        self.assertContains(detail,"Request a closer viewing")
        self.assertContains(detail,"Original paintings exploring home and memory.")
        self.assertContains(self.client.get("/"),self.room.title)
        self.assertIn("/exhibitions/stories-we-carry/",self.client.get("/sitemap.xml").content.decode())

    def test_future_publication_is_hidden_until_day_reached(self):
        self._add(self.first)
        self._publish()
        self.room.published_on=timezone.localdate()+timedelta(days=2)
        self.room.save(update_fields=["published_on"])
        self.assertEqual(self.client.get("/exhibitions/stories-we-carry/").status_code,404)
        self.assertNotContains(self.client.get("/exhibitions/"),self.room.title)
        self.room.published_on=timezone.localdate()
        self.room.save(update_fields=["published_on"])
        self.assertContains(self.client.get("/exhibitions/"),self.room.title)

    def test_work_order_is_curatorial_not_catalogue_sorting(self):
        self._add(self.first,order=20,note="Second work")
        self._add(self.second,order=10,note="Opening work")
        self._publish()
        page=self.client.get("/exhibitions/stories-we-carry/")
        self.assertEqual(page.status_code,200)
        content=page.content.decode()
        self.assertLess(content.index("A New Morning"),content.index("Roots and Rhythm"))
        self.assertLess(content.index("Opening work"),content.index("Second work"))
        self.assertContains(page,"2 artworks in this room")
        self.assertContains(page,"Ask about availability")
        self.assertEqual(Order.objects.count(),0)

    def test_json_ld_is_valid_and_only_links_to_real_artworks(self):
        self._add(self.first,order=0)
        self._add(self.second,order=1)
        self._publish()
        detail=self.client.get("/exhibitions/stories-we-carry/").content.decode()
        scripts=re.findall(r'<script type="application/ld\+json">(.*?)</script>',detail,re.S)
        parsed=[json.loads(raw) for raw in scripts]
        collection=next(schema for schema in parsed if schema.get("@type")=="CollectionPage")
        self.assertEqual(collection["mainEntity"]["numberOfItems"],2)
        self.assertEqual(collection["mainEntity"]["itemListElement"][0]["name"],self.first.title)
        self.assertEqual(collection["mainEntity"]["itemListElement"][1]["name"],self.second.title)
        self.assertTrue(any(schema.get("@type")=="BreadcrumbList" for schema in parsed))
        index=self.client.get("/exhibitions/").content.decode()
        index_json=[json.loads(raw) for raw in re.findall(
            r'<script type="application/ld\+json">(.*?)</script>',index,re.S)]
        listing=next(schema for schema in index_json if schema.get("@type")=="CollectionPage")
        self.assertEqual(listing["mainEntity"]["numberOfItems"],1)

    def test_editorial_notes_escape_script_in_html_and_json(self):
        self.room.title="A Heritage <script>alert(1)</script> Viewing"
        self.room.save(update_fields=["title"])
        self._add(self.first,note="<img src=x onerror=alert(1)>")
        self._publish()
        rendered=self.client.get("/exhibitions/stories-we-carry/").content.decode()
        self.assertNotIn("<script>alert(1)</script>",rendered)
        self.assertNotIn("<img src=x onerror=",rendered)
        self.assertIn("&lt;img",rendered)
        self.assertIn("\\u003cscript",rendered)

    def test_editor_has_to_write_introduction_before_publishing(self):
        self.room.introduction=""
        self.room.is_published=True
        with self.assertRaises(ValidationError):
            self.room.full_clean()

    def test_draft_seed_is_idempotent_and_never_publishes_rooms(self):
        from django.core.management import call_command
        original_published=CuratedExhibition.objects.filter(is_published=True).count()
        call_command("seed_exhibition_drafts",verbosity=0)
        first=CuratedExhibition.objects.get(slug="culture-and-heritage-room")
        self.assertFalse(first.is_published)
        self.assertTrue(first.selected_artworks.filter(artwork=self.first).exists())
        call_command("seed_exhibition_drafts",verbosity=0)
        self.assertEqual(CuratedExhibition.objects.filter(slug="culture-and-heritage-room").count(),1)
        self.assertEqual(first.selected_artworks.count(),1)
        self.assertEqual(CuratedExhibition.objects.filter(is_published=True).count(),original_published)
        self.assertEqual(self.client.get("/exhibitions/culture-and-heritage-room/").status_code,404)

    def test_exhibitions_appear_as_real_cms_snippets_not_fake_wagtail_pages(self):
        self._add(self.first,0)
        self._publish()
        admin=User.objects.create_superuser(
            "exhibition-editor",email="admin@example.invalid",password="do-not-use")
        self.client.force_login(admin)
        # Wagtail snippet remains an editable model; no fake public Page rows.
        self.assertTrue(CuratedExhibition.objects.filter(
            title=self.room.title,is_published=True
        ).exists())
        self.assertEqual(ExhibitionArtwork.objects.filter(exhibition=self.room).count(),1)
        listing=self.client.get("/admin/snippets/gallery/curatedexhibition/")
        self.assertEqual(listing.status_code,200)
        self.assertContains(listing,self.room.title)
        add=self.client.get("/admin/snippets/gallery/curatedexhibition/add/")
        self.assertEqual(add.status_code,200)
        self.assertContains(add,"Artwork in viewing room")
