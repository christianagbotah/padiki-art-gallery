"""Legacy WordPress portfolio correction without losing editorial posts or shop data."""
from decimal import Decimal
from io import BytesIO, StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from PIL import Image
from wagtail.images import get_image_model
from wagtail.models import Page, Site
from wagtail.contrib.redirects.models import Redirect

from home.models import HomePage, JournalIndexPage, ArticlePage
from gallery.models import Artwork
from gallery.image_policy import is_legacy_artwork, legacy_artwork_files
from gallery.management.commands.reclassify_wordpress_artworks import (
    ART_CATEGORIES, artwork_sources, portfolio_plan, safe_original_description,
)


class PortfolioSourceClassificationTests(TestCase):
    def test_only_explicit_portfolio_categories_classify_as_art(self):
        rows = [
            {"id": 1, "category": "ABSTRACTS"}, {"id": 2, "category": "NEWS"},
            {"id": 3, "category": "CULTURE AND HERITAGE"},
            {"id": 4, "category": "EVENTS"}, {"id": 5, "category": "REALISM"},
            {"id": 6, "category": "CHILD ART"},
            {"id": 7, "category": "GWR"},
            {"id": 8, "category": "NEWS, EVENTS"},
            {"id": 9, "category": "Uncategorized, ABSTRACTS"},
        ]
        self.assertEqual([r["id"] for r in artwork_sources(rows)], [1,3,5,6,9])

    def test_source_description_does_not_fabricate_empty_painting_story(self):
        self.assertEqual(safe_original_description("<p><strong>Description:</strong></p>"), "")
        self.assertEqual(safe_original_description("<p>Description: Original artist wording.</p>"),
                         "Original artist wording.")
        self.assertEqual(safe_original_description(""), "")

    def test_name_and_photo_must_both_match_shop_product(self):
        s=[{"id":1,"title":"Sweet Mother","slug":"sweet-mother",
            "image":"2023/05/painting.jpg","category":"FEMINISM"}]
        p=[{"id":44,"title":"Sweet Mother","image":"2023/05/other.jpg"}]
        self.assertIsNone(portfolio_plan(s,p)[0]["product_id"])
        p[0]["image"]="2023/05/painting.jpg"
        self.assertEqual(portfolio_plan(s,p)[0]["product_id"],44)


    def test_legacy_wordpress_art_photos_get_watermarked_but_press_photos_do_not(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            (root/"products.json").write_text("[]")
            (root/"artworks.json").write_text("[]")
            (root/"stories.json").write_text(json.dumps([
                {"id":5,"category":"ABSTRACTS","image":"2023/05/painting.jpg"},
                {"id":6,"category":"EVENTS","image":"2023/05/press-photo.jpg"},
                {"id":7,"category":"NEWS","image":"2023/05/person.jpg"},
            ]))
            with patch("gallery.image_policy.LEGACY_DATA_ROOT",root):
                legacy_artwork_files.cache_clear()
                self.assertTrue(is_legacy_artwork("2023/05/painting.jpg"))
                self.assertTrue(is_legacy_artwork("2023/05/painting-400x400.jpg"))
                self.assertFalse(is_legacy_artwork("2023/05/press-photo.jpg"))
                self.assertFalse(is_legacy_artwork("2023/05/person.jpg"))
                legacy_artwork_files.cache_clear()


@override_settings(SECURE_SSL_REDIRECT=False)
class PortfolioMigrationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tmp = TemporaryDirectory()
        cls.media_override = override_settings(MEDIA_ROOT=cls.tmp.name)
        cls.media_override.enable()

    @classmethod
    def tearDownClass(cls):
        cls.media_override.disable()
        cls.tmp.cleanup()
        super().tearDownClass()

    def setUp(self):
        root = Page.get_first_root_node()
        home = HomePage.objects.first()
        if home is None:
            home = root.add_child(instance=HomePage(title="Home",slug="home"))
            home.save_revision().publish()
        journal = JournalIndexPage.objects.first()
        if journal is None:
            journal = home.add_child(instance=JournalIndexPage(title="Journal",slug="journal"))
            journal.save_revision().publish()
        Site.objects.update(is_default_site=False)
        Site.objects.update_or_create(
            hostname="padikiartgallery.com", port=443,
            defaults={"root_page":home,"is_default_site":True,"site_name":"Padiki Art Gallery"}
        )
        self.client = Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        self.journal = journal
        self.img_sold = self.image("Sold painting")
        self.img_gallery = self.image("Display painting")
        self.img_news = self.image("Press photograph")
        self.product = Artwork.objects.create(
            title="Test Star",slug="test-star-for-sale",category="culture",image=self.img_sold,
            legacy_wp_id=501,for_sale=True,available=True,inventory=1,
            price=Decimal("250.00"),sku="PAD-REAL-PRODUCT"
        )
        self.sold_post = self.article(101,"Test Star","test-star",self.img_sold)
        self.gallery_post = self.article(102,"Morning Colors","morning-colors",self.img_gallery)
        self.news_post = self.article(103,"A gallery news event","gallery-news",self.img_news)
        self.stories = [
            {"id":101,"title":"Test Star","slug":"test-star",
             "category":"CULTURE AND HERITAGE","image":"2023/05/star.jpg","date":"2023-05-02",
             "content":""},
            {"id":102,"title":"Morning Colors","slug":"morning-colors",
             "category":"REALISM","image":"2023/05/morning.jpg","date":"2023-05-03",
             "content":"<strong>Description:</strong>"},
            {"id":103,"title":"A gallery news event","slug":"gallery-news",
             "category":"NEWS, EVENTS","image":"2023/05/news.jpg","date":"2023-05-04",
             "content":"<p>Community update that remains editorial.</p>"},
        ]
        self.products=[{"id":501,"title":"Test Star","image":"2023/05/star.jpg"}]
        self.stories_file=Path(self.tmp.name)/"stories.json"
        self.products_file=Path(self.tmp.name)/"products.json"
        self.stories_file.write_text(json.dumps(self.stories))
        self.products_file.write_text(json.dumps(self.products))

    def image(self, name):
        data=BytesIO()
        Image.new("RGB",(38,45),(150,120,80)).save(data,"PNG")
        obj=get_image_model()
        return obj.objects.create(title=name,
            file=ContentFile(data.getvalue(),name=name.lower().replace(" ","-")+".png"))

    def article(self, number, title, slug, picture):
        page=self.journal.add_child(instance=ArticlePage(
            title=title, slug=slug, legacy_wp_id=number,
            summary="", body="", featured_image=picture))
        page.save_revision().publish()
        return page

    def command(self, apply=False):
        out=StringIO()
        call_command("reclassify_wordpress_artworks",
                     stories=str(self.stories_file),
                     products=str(self.products_file),
                     apply=apply, stdout=out)
        return out.getvalue()

    def test_default_dry_run_is_read_only_and_no_redirect_created(self):
        result=self.command()
        self.assertIn("CLASSIFIED_ART=2",result)
        self.assertIn("CREATE_GALLERY_ONLY=1",result)
        self.assertIn("EXISTING_PRODUCTS=1",result)
        self.assertIn("EDITORIAL_LEFT_UNTOUCHED=1",result)
        self.assertEqual(Artwork.objects.count(),1)
        self.assertEqual(ArticlePage.objects.live().count(),3)
        self.assertFalse(Redirect.objects.exists())

    def test_apply_preserves_existing_product_while_reclassifying_gallery_work(self):
        self.command(apply=True)
        paintings = Artwork.objects.filter(image__isnull=False)
        self.assertEqual(paintings.count(),2)
        self.product.refresh_from_db()
        self.assertEqual(self.product.price,Decimal("250.00"))
        self.assertTrue(self.product.for_sale)
        self.assertEqual(self.product.sku,"PAD-REAL-PRODUCT")
        new = Artwork.objects.get(legacy_wp_id=102)
        self.assertEqual(new.category,"realism")
        self.assertEqual(new.title,"Morning Colors")
        self.assertEqual(new.image_id,self.img_gallery.pk)
        self.assertFalse(new.for_sale)
        self.assertFalse(new.can_buy)
        self.assertIsNone(new.price)
        self.assertEqual(new.description,"")
        self.assertEqual(ArticlePage.objects.live().count(),1)
        self.assertTrue(ArticlePage.objects.get(legacy_wp_id=103).live)
        self.assertFalse(ArticlePage.objects.get(legacy_wp_id=101).live)
        self.assertFalse(ArticlePage.objects.get(legacy_wp_id=102).live)
        self.assertEqual(Redirect.objects.count(),4)

        self.assertEqual(self.client.get("/journal/morning-colors/").status_code,301)
        self.assertEqual(self.client.get("/morning-colors/").status_code,301)
        self.assertEqual(self.client.get("/journal/test-star/").status_code,301)
        self.assertEqual(
            self.client.get("/journal/test-star/")["Location"],
            "/artwork/test-star-for-sale/"
        )
        self.assertEqual(self.client.get("/journal/gallery-news/").status_code,200)

        archive=self.client.get("/artworks/")
        self.assertEqual(archive.status_code,200)
        self.assertContains(archive,"Morning Colors")
        self.assertContains(archive,"Test Star")
        display=self.client.get("/artworks/?status=display")
        self.assertEqual(display.status_code,200)
        self.assertContains(display,"Morning Colors")
        self.assertNotContains(display,"Test Star")
        sales=self.client.get("/shop/")
        self.assertEqual(sales.status_code,200)
        self.assertContains(sales,"Test Star")
        self.assertNotContains(sales,"Morning Colors")
        # Running a second time must not add more artwork or redirects.
        self.assertIn("ALREADY_CONVERTED=1",self.command(apply=True))
        self.assertEqual(Artwork.objects.count(),2)
        self.assertEqual(Redirect.objects.count(),4)

    def test_category_filter_is_browseable_and_non_sale_is_not_sold(self):
        self.command(apply=True)
        page=self.client.get("/artworks/?category=realism")
        self.assertEqual(page.status_code,200)
        self.assertContains(page,"Morning Colors")
        self.assertNotContains(page,"Test Star")
        self.assertContains(page,"Gallery display")
        self.assertNotContains(page,"Collected / Sold")
        self.assertContains(page,"noindex")

    def test_repairs_stale_trailing_slash_news_redirect_without_touching_target(self):
        site = Site.objects.get(is_default_site=True)
        Redirect.objects.create(site=site, old_path="/old-news-report/",
                                redirect_link="/journal/gallery-news/",
                                is_permanent=True)
        before = self.client.get("/old-news-report/")
        self.assertEqual(before.status_code, 404)
        dry = self.command()
        self.assertIn("LEGACY_REDIRECT_PATHS_TO_REPAIR=1", dry)
        self.assertTrue(Redirect.objects.filter(old_path="/old-news-report/").exists())
        result = self.command(apply=True)
        self.assertIn("LEGACY_REDIRECTS_REPAIRED=1", result)
        self.assertFalse(Redirect.objects.filter(old_path="/old-news-report/").exists())
        response = self.client.get("/old-news-report/")
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response["Location"], "/journal/gallery-news/")
        self.assertIn("LEGACY_REDIRECTS_REPAIRED=0", self.command(apply=True))

    def test_unexpected_source_artwork_image_mismatch_aborts_all_changes(self):
        self.stories[0]["title"]="Test Star"
        self.stories[0]["image"]="different.jpg"
        self.stories_file.write_text(json.dumps(self.stories))
        with self.assertRaises(CommandError):
            self.command(apply=True)
        self.assertTrue(self.sold_post.live)
        self.assertTrue(self.gallery_post.live)
        self.assertEqual(Artwork.objects.count(),1)
        self.assertFalse(Redirect.objects.exists())
