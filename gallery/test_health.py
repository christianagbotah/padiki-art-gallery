"""Safe external uptime checks must not expose private state."""
from unittest.mock import patch

from django.db import OperationalError
from django.test import Client, TestCase


class HealthEndpointTests(TestCase):
    def setUp(self):
        self.client = Client(HTTP_HOST="padikiartgallery.com",
                             HTTP_X_FORWARDED_PROTO="https")

    def test_get_returns_a_small_status_without_internals(self):
        response = self.client.get("/healthz/")
        self.assertEqual(response.status_code, 200)
        self.assertJSONEqual(response.content, {"status": "ok"})
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        for secret in ("PADIKI_DB_PASSWORD", "postgres", "password", "lightworld"):
            self.assertNotIn(secret, response.content.decode())

    def test_head_is_supported_for_monitoring(self):
        self.assertEqual(self.client.head("/healthz/").status_code, 200)

    def test_db_failure_is_503_without_leaking_exception(self):
        with patch("gallery.health.connection.cursor",
                   side_effect=OperationalError("internal-db-host test password")):
            response = self.client.get("/healthz/")
        self.assertEqual(response.status_code, 503)
        self.assertJSONEqual(response.content, {"status": "unavailable"})
        self.assertNotIn("internal-db-host", response.content.decode())

    def test_post_is_not_supported(self):
        self.assertEqual(self.client.post("/healthz/").status_code, 405)
