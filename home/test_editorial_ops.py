"""Regression checks for honest historical event labels and private editorial review."""
import csv
import io
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from PIL import Image
from wagtail.images import get_image_model
from wagtail.models import Page, Site

from home.models import HomePage, JournalIndexPage, ArticlePage, EventsIndexPage, EventPage


@override_settings(SECURE_SSL_REDIRECT=False)
class EditorialReadinessTests(TestCase):
    def setUp(self):
        root = Page.get_first_root_node()
        home = HomePage.objects.first()
        if home is None:
            home = root.add_child(instance=HomePage(title="Home", slug="home"))
            home.save_revision().publish()
        self.home = home
        journal = JournalIndexPage.objects.first()
        if journal is None:
            journal = home.add_child(instance=JournalIndexPage(title="Journal", slug="journal"))
            journal.save_revision().publish()
        events = EventsIndexPage.objects.first()
        if events is None:
            events = home.add_child(instance=EventsIndexPage(title="Events", slug="events"))
            events.save_revision().publish()
        Site.objects.update(is_default_site=False)
        Site.objects.update_or_create(
            hostname="padikiartgallery.com", port=443,
            defaults={"root_page":home,"is_default_site":True,"site_name":"Padiki Art Gallery"}
        )
        self.public = Client(HTTP_HOST="padikiartgallery.com",
                             HTTP_X_FORWARDED_PROTO="https")
        buf = io.BytesIO()
        Image.new("RGB", (100, 90), (120, 92, 62)).save(buf, "PNG")
        self.cover = get_image_model().objects.create(
            title="Archival cover", file=ContentFile(buf.getvalue(), name="archive-cover.png")
        )
        self.photo = journal.add_child(instance=ArticlePage(
            title="Photographic archive",slug="photographic-archive",
            featured_image=self.cover,legacy_wp_id=9001,editorial_kind="gallery"
        ))
        self.photo.save_revision().publish()
        self.story = journal.add_child(instance=ArticlePage(
            title="Verified news report",slug="verified-news-report",
            featured_image=self.cover,
            summary="Source-verified words",body="<p>An archived news report.</p>",
            search_description="An archived report from Padiki Art Gallery.",
            legacy_wp_id=9002,editorial_kind="news",
        ))
        self.story.save_revision().publish()
        self.formula = journal.add_child(instance=ArticlePage(
            title='=HYPERLINK("https://example.invalid", "press")',
            slug="csv-headline",legacy_wp_id=9003,editorial_kind="media",
        ))
        self.formula.save_revision().publish()
        now = timezone.now()
        self.future = self.add_event(events, "Future workshop", "future-workshop", now + timedelta(days=14))
        self.past = self.add_event(events, "Past exhibition", "past-exhibition", now - timedelta(days=400))
        self.undated = self.add_event(events, "Undated heritage exhibition 2023", "undated-exhibition", None)
        User = get_user_model()
        self.admin = User.objects.create_superuser("editor-chief", "chief@example.com", "TestPassword1")
        self.staff = User.objects.create_user("unauthorized", "unprivileged@example.com", "TestPassword1",
                                              is_staff=True)
        self.editor = Client(HTTP_HOST="padikiartgallery.com",
                             HTTP_X_FORWARDED_PROTO="https")
        self.editor.force_login(self.admin)
        self.unprivileged = Client(HTTP_HOST="padikiartgallery.com",
                                   HTTP_X_FORWARDED_PROTO="https")
        self.unprivileged.force_login(self.staff)

    def add_event(self, parent, title, slug, date):
        page = parent.add_child(instance=EventPage(title=title,slug=slug,event_date=date))
        page.save_revision().publish()
        return page

    def test_events_separate_future_past_and_undated(self):
        response = self.public.get("/events/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["upcoming_events"]), [self.future])
        self.assertEqual(list(response.context["past_events"]), [self.past])
        self.assertEqual(list(response.context["undated_events"]), [self.undated])
        self.assertContains(response, "Confirmed date")
        self.assertContains(response, "Date not verified")
        home = self.public.get("/")
        self.assertEqual(list(home.context["upcoming_events"]), [self.future])

    def test_event_detail_labels_and_schema(self):
        undated = self.public.get("/events/undated-exhibition/")
        self.assertEqual(undated.status_code, 200)
        self.assertContains(undated, "Date not verified")
        self.assertNotContains(undated, "EventScheduled")
        past = self.public.get("/events/past-exhibition/")
        self.assertContains(past, "EventCompleted")
        self.assertNotContains(past, "padikiartgallery.comhttps://")
        future = self.public.get("/events/future-workshop/")
        self.assertContains(future, "EventScheduled")
        self.assertNotContains(future, '"location":{"@type":"Place"')
        # Unknown venues must not be silently turned into Padiki's address.
        self.assertNotContains(future, '"name":"Padiki Art Gallery","address"')

    def test_noneditors_cannot_access_private_editorial_data(self):
        for path in ("/ops/editorial/", "/ops/editorial/export/"):
            public = self.public.get(path)
            self.assertEqual(public.status_code, 302)
            self.assertIn("/admin/login/", public["Location"])
            self.assertEqual(self.unprivileged.get(path).status_code, 403)

    def test_private_dashboard_filters_with_factual_counts(self):
        response = self.editor.get("/ops/editorial/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "private, no-store, max-age=0")
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(response.context["totals"]["articles"], 3)
        self.assertEqual(response.context["totals"]["photo_only"], 1)
        self.assertEqual(response.context["totals"]["events"], 3)
        self.assertEqual(response.context["totals"]["undated_events"], 1)
        self.assertEqual(response.context["totals"]["no_summary"], 2)
        self.assertEqual(response.context["totals"]["no_seo"], 5)
        self.assertEqual(response.context["total_matching"], 5)
        self.assertContains(response, "Photographic archive")
        self.assertContains(response, "Edit in Wagtail")
        focus = self.editor.get("/ops/editorial/?focus=undated_events")
        self.assertEqual(focus.context["total_matching"], 1)
        self.assertContains(focus, "Undated heritage exhibition 2023")
        self.assertNotContains(focus, "Future workshop")
        self.assertEqual(self.editor.get("/ops/editorial/?focus=photo_only").context["total_matching"], 1)
        seo = self.editor.get("/ops/editorial/?focus=no_seo")
        self.assertEqual(seo.context["total_matching"], 5)
        self.assertContains(seo, "No SEO description")
        self.assertNotContains(seo, "Verified news report")
        self.assertEqual(self.editor.get("/ops/editorial/?focus=all&q=9002").context["total_matching"], 1)

    def test_wagtail_admin_exposes_staff_operations_and_public_pages_render(self):
        # The editor sees protected navigation inside the native Wagtail CMS.
        dashboard = self.editor.get("/admin/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertContains(dashboard, "Gallery operations")
        self.assertContains(dashboard, "Artwork content")
        # The Wagtail front-end userbar must not break visitor-facing pages.
        self.assertEqual(self.public.get("/events/").status_code, 200)
        self.assertEqual(self.editor.get("/events/").status_code, 200)

    def test_csv_export_is_safe_and_filter_preserving(self):
        response = self.editor.get("/ops/editorial/export/?focus=all")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        records = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
        self.assertEqual(len(records), 6)
        dangerous = next(r for r in records if "HYPERLINK" in r["Title"])
        self.assertTrue(dangerous["Title"].startswith("'=HYPERLINK"))
        self.assertIn("/admin/pages/", dangerous["Wagtail edit URL"])
        filtered = self.editor.get("/ops/editorial/export/?focus=undated_events")
        rows = list(csv.DictReader(io.StringIO(filtered.content.decode("utf-8-sig"))))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Title"], "Undated heritage exhibition 2023")
        seo = self.editor.get("/ops/editorial/export/?focus=no_seo")
        seo_rows = list(csv.DictReader(io.StringIO(seo.content.decode("utf-8-sig"))))
        self.assertEqual(len(seo_rows), 5)
        self.assertTrue(all(row["Has SEO description"] == "No" for row in seo_rows))
