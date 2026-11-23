"""Canonical host migration safeguards without rewriting payment POST requests."""
from django.test import Client, TestCase, override_settings


@override_settings(SECURE_SSL_REDIRECT=False)
class CanonicalDomainTests(TestCase):
    def setUp(self):
        self.www = Client(HTTP_HOST="www.padikiartgallery.com",
                          HTTP_X_FORWARDED_PROTO="https")
        self.apex = Client(HTTP_HOST="padikiartgallery.com",
                           HTTP_X_FORWARDED_PROTO="https")

    def test_www_public_get_is_permanent_redirect_with_path_and_query(self):
        response = self.www.get("/journal/?section=gallery&page=2")
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response["Location"],
                         "https://padikiartgallery.com/journal/?section=gallery&page=2")

    def test_www_public_head_is_permanent_redirect(self):
        response = self.www.head("/events/")
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response["Location"], "https://padikiartgallery.com/events/")

    def test_canonical_apex_does_not_redirect_back_to_www(self):
        response = self.apex.get("/healthz/")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Location", response)

    def test_www_post_is_not_redirected_to_preserve_webhook_body(self):
        response = self.www.post("/healthz/", data="test", content_type="text/plain")
        self.assertEqual(response.status_code, 405)
        self.assertNotIn("Location", response)
