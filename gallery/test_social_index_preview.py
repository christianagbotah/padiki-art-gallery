"""Prevent template-only comments from leaking into collector-facing pages."""
from django.template.loader import render_to_string
from django.test import SimpleTestCase


class SocialIndexPreviewTests(SimpleTestCase):
    def test_index_social_preview_renders_brand_image_without_developer_comment(self):
        html = render_to_string("gallery/partials/social_index_image.html")
        self.assertNotIn("Social previews on index pages", html)
        self.assertNotIn("Never leak an unwatermarked original painting", html)
        self.assertNotIn("{# ", html)
        self.assertNotIn("{% comment", html)
        self.assertIn('property="og:image"', html)
        self.assertIn('name="twitter:image"', html)
        self.assertIn("/static/brand/padiki-social.jpg", html)
        self.assertNotIn("media/", html)
