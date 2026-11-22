"""Regression tests for source-verified WordPress photo and CSS restoration."""
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from wagtail.images import get_image_model
from wagtail.models import Page, Site

from home.journal_source import extract_original_media, media_upload_path
from home.models import ArticlePage, ArticlePhoto, HomePage, JournalIndexPage
from gallery.management.commands.import_wordpress import normalized_html, plain_text
from gallery.management.commands import repair_wordpress_journal as repair


class JournalImportSafetyTests(SimpleTestCase):
    def test_embedded_elementor_css_is_never_added_to_article(self):
        source = (
            '<style>/*! elementor-pro - v3 */ .elementor-gallery { color:red }</style>'
            '<script>alert(1)</script><p>Original gallery announcement.</p>'
        )
        self.assertEqual(plain_text(source), "Original gallery announcement.")
        self.assertIn("Original gallery announcement", normalized_html(source))
        self.assertNotIn("elementor-gallery", normalized_html(source))
        self.assertNotIn("alert(1)", normalized_html(source))
        self.assertEqual(plain_text("<style>.elementor{bad}</style><a></a>"), "")

    def test_paintathon_legacy_images_are_watermarked_but_event_photos_are_not(self):
        from gallery import image_policy
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            for filename in ("products", "artworks"):
                (root / f"{filename}.json").write_text("[]")
            roots="https://www.padikiartgallery.com/wp-content/uploads/"
            stories=[
                {"id":2685,"category":"GWR","image":"2024/05/painting-cover.jpg",
                 "content":f'<a href="{roots}2024/05/painting-1.jpg">Painting</a>'},
                {"id":2888,"category":"EVENTS","image":"2024/06/event-portrait.jpg",
                 "content":f'<a href="{roots}2024/06/event-photo.jpg">Event</a>'},
            ]
            (root/"stories.json").write_text(json.dumps(stories))
            image_policy.legacy_artwork_files.cache_clear()
            try:
                with patch.object(image_policy,"LEGACY_DATA_ROOT",root):
                    self.assertTrue(image_policy.is_legacy_artwork("2024/05/painting-cover.jpg"))
                    self.assertTrue(image_policy.is_legacy_artwork("2024/05/painting-1.jpg"))
                    self.assertFalse(image_policy.is_legacy_artwork("2024/06/event-portrait.jpg"))
                    self.assertFalse(image_policy.is_legacy_artwork("2024/06/event-photo.jpg"))
            finally:
                image_policy.legacy_artwork_files.cache_clear()

    def test_only_verifiable_legacy_image_hosts_are_allowed(self):
        host = "https://www.padikiartgallery.com/wp-content/uploads/"
        self.assertEqual(media_upload_path(host + "2024/06/photo.jpg?width=500"), "2024/06/photo.jpg")
        self.assertEqual(media_upload_path(
            "https://i1.wp.com/www.padikiartgallery.com/wp-content/uploads/2024/06/a.png?ssl=1"
        ), "2024/06/a.png")
        for bad in (
            "https://attacker.invalid/wp-content/uploads/2024/06/a.jpg",
            "file:///wp-content/uploads/2024/06/a.jpg",
            "https://www.padikiartgallery.com/wp-content/uploads/../private.jpg",
            "https://www.padikiartgallery.com/wp-content/uploads/test.svg",
            "//attacker.invalid/wp-content/uploads/2024/06/a.jpg",
        ):
            self.assertIsNone(media_upload_path(bad), msg=bad)
        html = (
            '<a href="'+host+'2024/06/photo.jpg">Picture</a>'
            '<img src="'+host+'2024/06/photo.jpg">'
            '<img src="https://evil.invalid/wp-content/uploads/bad.jpg">'
        )
        self.assertEqual(extract_original_media(html), ["2024/06/photo.jpg"])


class JournalPhotoRestoreTests(TestCase):
    def setUp(self):
        root = Page.get_first_root_node()
        home = HomePage.objects.first()
        if home is None:
            home = root.add_child(instance=HomePage(title="Home", slug="home"))
            home.save_revision().publish()
        journal = JournalIndexPage.objects.first()
        if journal is None:
            journal = home.add_child(instance=JournalIndexPage(title="Journal", slug="journal"))
            journal.save_revision().publish()
        Site.objects.update(is_default_site=False)
        Site.objects.update_or_create(
            hostname="padikiartgallery.com", port=443,
            defaults={"root_page":home, "is_default_site":True},
        )
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.uploads = self.root / "uploads"
        (self.uploads / "2024/06").mkdir(parents=True)
        for file in ("one.jpg","two.jpg","three.jpg","cover.jpg"):
            (self.uploads / "2024/06" / file).write_bytes(b"test-source-file")
        base = "https://www.padikiartgallery.com/wp-content/uploads/2024/06/"
        self.source = [
            {"id":2001,"image":"2024/06/one.jpg","content":
             "<style>/*! elementor-pro */ .elementor-gallery{display:block}</style>"
             + "".join(f'<a href="{base}{file}">original</a>'
                       for file in ("one.jpg","two.jpg","three.jpg"))},
            {"id":2002,"image":"","content":f'<figure><img src="{base}cover.jpg"></figure>'},
        ]
        (self.root/"stories.json").write_text(json.dumps(self.source))
        self.photo = get_image_model().objects.create(
            title="Legacy image fixture", file="original_images/test-journal-photo.jpg",
            width=80, height=60
        )
        self.article = journal.add_child(instance=ArticlePage(
            title="Old gathering",slug="old-gathering",legacy_wp_id=2001,
            featured_image=self.photo,summary="/*! elementor-pro */ bad CSS",
            body="<p>/*! elementor-pro */ .elementor-gallery bad CSS</p>",
            search_description="/*! elementor-pro CSS",
        ))
        self.article.save_revision().publish()
        self.cover = journal.add_child(instance=ArticlePage(
            title="Photo announcement", slug="photo-announcement",
            legacy_wp_id=2002,summary="", body="",
            search_description=repair.OLD_GENERIC_SEARCH
        ))
        self.cover.save_revision().publish()

    def _run(self, *args):
        with patch.object(repair,"DATA",self.root), patch.object(repair,"UPLOADS",self.uploads), \
             patch.object(repair.WordPressImporter,"image_for",return_value=self.photo):
            out=io.StringIO()
            call_command("repair_wordpress_journal",*args,stdout=out)
        return out.getvalue()

    def test_retired_wordpress_paintings_are_never_repaired(self):
        retired=self.article.get_parent().add_child(instance=ArticlePage(
            title="Retired portfolio post", slug="retired-painting-story",
            legacy_wp_id=2003, summary="",
            search_description=repair.OLD_GENERIC_SEARCH
        ))
        retired.save_revision().publish()
        retired.unpublish()
        self.source.append({
            "id": 2003, "category": "ABSTRACTS", "image": "",
            "content": "<style>/*! elementor-pro */ CSS</style>"
        })
        (self.root/"stories.json").write_text(json.dumps(self.source))
        preview=self._run()
        self.assertNotIn("2003",preview)
        self._run("--apply")
        retired.refresh_from_db()
        self.assertFalse(retired.live)
        self.assertEqual(retired.search_description,repair.OLD_GENERIC_SEARCH)
        self.assertFalse(retired.story_photos.exists())

    def test_dry_run_makes_no_changes(self):
        result=self._run()
        self.assertIn("DRY RUN",result)
        self.assertEqual(ArticlePhoto.objects.count(),0)
        self.article.refresh_from_db()
        self.cover.refresh_from_db()
        self.assertIn("elementor",self.article.summary)
        self.assertIsNone(self.cover.featured_image_id)

    def test_artwork_only_photo_protection_and_paginated_gallery(self):
        from gallery.image_policy import is_artwork_image
        from django.test import RequestFactory
        self.assertFalse(is_artwork_image(self.photo.pk))
        for n in range(23):
            ArticlePhoto.objects.create(
                article=self.article, image=self.photo, sort_order=n,
                legacy_source_file=f"2024/06/photo-{n}.jpg",
                is_artwork_preview=(n == 0),
            )
        self.assertTrue(is_artwork_image(self.photo.pk))
        ctx=self.article.get_context(RequestFactory().get(
            "/journal/old-gathering/?photos=2"))
        self.assertEqual(ctx["photo_count"], 23)
        self.assertEqual(ctx["photo_page"].number, 2)
        self.assertEqual(len(ctx["photo_page"]), 5)
        self.assertTrue(ctx["photo_page"].has_previous())
        first=ArticlePhoto.objects.filter(article=self.article, is_artwork_preview=True)
        first.update(is_artwork_preview=False)
        self.assertFalse(is_artwork_image(self.photo.pk))

    def test_apply_restores_photos_cleans_css_and_is_idempotent(self):
        out=self._run("--apply")
        self.assertIn("Applied",out)
        self.article.refresh_from_db()
        self.cover.refresh_from_db()
        self.assertEqual(self.article.summary,"")
        self.assertEqual(self.article.body,"")
        self.assertNotIn("elementor",self.article.search_description)
        self.assertEqual(self.article.story_photos.count(),2)
        self.assertEqual(
            set(self.article.story_photos.values_list("legacy_source_file",flat=True)),
            {"2024/06/two.jpg","2024/06/three.jpg"}
        )
        self.assertEqual(self.cover.featured_image_id,self.photo.pk)
        self.assertEqual(self.cover.story_photos.count(),0)
        self.assertEqual(ArticlePhoto.objects.count(),2)
        self._run("--apply")
        self.assertEqual(ArticlePhoto.objects.count(),2)
        self.assertEqual(self.article.story_photos.count(),2)
