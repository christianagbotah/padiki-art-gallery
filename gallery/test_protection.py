import tempfile
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from gallery import protected_media


class ProtectedImageDeliveryTests(TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="padiki-image-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "images").mkdir()
        (self.root / "original_images").mkdir()
        self.legacy = self.root / "legacy"
        self.legacy.mkdir()
        self.cache = self.root / "cached"
        self.original = self.root / "original_images" / "gallery-original.jpg"
        self.rendition = self.root / "images" / "gallery-resized.jpg"
        self.old = self.legacy / "old-image.jpg"
        for file in (self.original, self.rendition, self.old):
            im = Image.new("RGB", (1400, 700), (190, 117, 71))
            im.save(file, "JPEG", quality=90)
        self.app_patch = patch.object(protected_media, "APP_MEDIA_ROOT", self.root)
        self.legacy_patch = patch.object(protected_media, "LEGACY_ROOT", self.legacy)
        self.cache_patch = patch.object(protected_media, "CACHE_ROOT", self.cache)
        self.app_patch.start()
        self.legacy_patch.start()
        self.cache_patch.start()
        self.addCleanup(self.app_patch.stop)
        self.addCleanup(self.legacy_patch.stop)
        self.addCleanup(self.cache_patch.stop)
        self.client = Client(HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https")

    def test_anonymous_cannot_access_original(self):
        response = self.client.get("/art-preview/original_images/gallery-original.jpg")
        self.assertEqual(response.status_code, 403)

    def test_public_rendition_is_size_limited_and_visibly_stamped(self):
        with patch("gallery.protected_media.is_artwork_rendition", return_value=True):
            response = self.client.get("/art-preview-v2/images/gallery-resized.jpg")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/jpeg")
        self.assertEqual(response["X-Accel-Redirect"].startswith("/__padiki_watermark_cache/"), True)
        self.assertTrue(self.cache.exists())
        out = list(self.cache.glob("*.jpg"))
        self.assertEqual(len(out), 1)
        with Image.open(out[0]) as stamped:
            self.assertLessEqual(stamped.width, 1200)
            self.assertLessEqual(stamped.height, 1200)
            self.assertNotEqual(stamped.getpixel((100, stamped.height - 8)), (190, 117, 71))
        # Same file and version use the cache, not fresh transformation.
        with patch("gallery.protected_media.is_artwork_rendition", return_value=True):
            response2 = self.client.get("/art-preview-v2/images/gallery-resized.jpg")
        self.assertEqual(response2["X-Accel-Redirect"], response["X-Accel-Redirect"])
        self.assertEqual(len(list(self.cache.glob("*.jpg"))), 1)

    def test_legacy_urls_are_also_watermarked_and_non_images_rejected(self):
        with patch("gallery.protected_media.is_legacy_artwork",return_value=True):
            response = self.client.get("/wp-content/uploads/old-image.jpg")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(list(self.cache.glob("*.jpg"))), 1)
        self.assertEqual(self.client.get("/wp-content/uploads/missing.php").status_code,404)

    def test_portrait_and_story_photos_have_no_watermarks(self):
        # Clean editorial images do not display the hard footer line.
        with patch("gallery.protected_media.is_artwork_rendition",return_value=False):
            response=self.client.get("/art-preview-v2/images/gallery-resized.jpg")
        self.assertEqual(response.status_code,200)
        cached=list(self.cache.glob("*.jpg"))
        self.assertEqual(len(cached),1)
        with Image.open(cached[0]) as picture:
            self.assertLessEqual(picture.width,1600)
            # A uniform test source stays uniform after clean resizing.
            actual=picture.getpixel((100,picture.height-8))
            self.assertTrue(all(abs(x-y)<12 for x,y in zip(actual,(190,117,71))))

    def test_authenticated_cms_editor_can_inspect_private_originals(self):
        user=get_user_model().objects.create_superuser(username="gallery-reviewer", email="qa@example.invalid", password="unused-password")
        self.client.force_login(user)
        response=self.client.get("/art-preview/original_images/gallery-original.jpg")
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.streaming)
        self.assertIn("no-store", response["Cache-Control"])
        response.close()
