"""Social previews for gallery discovery pages must never expose originals.

The generic card is built only from the official gallery logo. Artwork detail
pages retain their separately protected, watermarked image renditions.
"""
import re
from pathlib import Path

from django.contrib.staticfiles import finders
from django.test import Client, TestCase, override_settings
from PIL import Image
from wagtail.models import Page, Site

from home.models import EventsIndexPage, HomePage, JournalIndexPage


@override_settings(
    SECURE_SSL_REDIRECT=False,
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)
class SocialDiscoveryPreviewTests(TestCase):
    def setUp(self):
        self.client = Client(
            HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https"
        )
        root = Page.get_first_root_node()
        homepage = HomePage.objects.first()
        if homepage is None:
            homepage = root.add_child(instance=HomePage(title="Home", slug="home"))
            homepage.save_revision().publish()
        if not JournalIndexPage.objects.first():
            journal = homepage.add_child(
                instance=JournalIndexPage(title="Journal", slug="journal")
            )
            journal.save_revision().publish()
        if not EventsIndexPage.objects.first():
            events = homepage.add_child(
                instance=EventsIndexPage(title="Events", slug="events")
            )
            events.save_revision().publish()
        Site.objects.update(is_default_site=False)
        Site.objects.update_or_create(
            hostname="padikiartgallery.com", port=443,
            defaults={"root_page": homepage, "is_default_site": True},
        )

    def test_brand_card_is_real_1200_by_630_jpeg_without_artwork_pixels(self):
        location = finders.find("brand/padiki-social.jpg")
        self.assertIsNotNone(location)
        with Image.open(location) as img:
            self.assertEqual(img.size, (1200, 630))
            self.assertEqual(img.format, "JPEG")
        self.assertLess(Path(location).stat().st_size, 300000)

    def test_seven_public_discovery_indexes_have_one_safe_social_preview(self):
        for path in (
            "/shop/", "/artworks/", "/collections/", "/exhibitions/",
            "/art-finder/", "/journal/", "/events/",
        ):
            with self.subTest(path=path):
                page = self.client.get(path)
                self.assertEqual(page.status_code, 200)
                html = page.content.decode()
                sources = re.findall(r'<meta property="og:image" content="([^"]+)"', html)
                self.assertEqual(len(sources), 1)
                self.assertRegex(
                    sources[0],
                    r"^https://padikiartgallery[.]com/static/brand/padiki-social[.]jpg$",
                )
                self.assertIn('<meta property="og:image:width" content="1200">', html)
                self.assertIn('<meta property="og:image:height" content="630">', html)
                self.assertIn('<meta name="twitter:image"', html)
                self.assertNotIn("/media/original_images/", sources[0])

    def test_filtered_journal_keeps_robots_noindex_but_still_shares_card(self):
        response = self.client.get("/journal/?section=events")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'content="noindex, follow"')
        self.assertContains(response, "brand/padiki-social.jpg")
