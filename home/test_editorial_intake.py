"""Regression coverage for human-verified editorial metadata drafts.

The import must never silently overwrite existing copy or publish content.
"""
import csv
import io

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from wagtail.models import Page, Site

from .models import HomePage, JournalIndexPage, ArticlePage, EventsIndexPage, EventPage


@override_settings(SECURE_SSL_REDIRECT=False)
class EditorialDraftIntakeTests(TestCase):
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
        events = EventsIndexPage.objects.first()
        if events is None:
            events = home.add_child(instance=EventsIndexPage(title="Events", slug="events"))
            events.save_revision().publish()
        Site.objects.update(is_default_site=False)
        Site.objects.update_or_create(
            hostname="padikiartgallery.com", port=443,
            defaults={"root_page": home, "is_default_site": True},
        )
        self.article = journal.add_child(instance=ArticlePage(
            title="Photo album from exhibition", slug="photo-album-example",
            summary="", search_description="",
            body="<p>Photographs from an original gallery show with the artist.</p>",
            editorial_kind="gallery",
        ))
        self.article.save_revision().publish()
        self.event = events.add_child(instance=EventPage(
            title="Gallery event", slug="gallery-event-example",
            summary="", search_description="",
            body="<p>Earlier gallery programme.</p>",
        ))
        self.event.save_revision().publish()
        User = get_user_model()
        self.user = User.objects.create_superuser(
            "editor-drafts-admin", "drafts@example.invalid", "test-only",
        )
        self.other_user = User.objects.create_superuser(
            "other-editor-admin", "other@example.invalid", "test-only",
        )
        self.no_access_user = User.objects.create_user(
            "editor-no-access", password="test-only", is_staff=True,
        )
        opts = {
            "HTTP_HOST": "padikiartgallery.com",
            "HTTP_X_FORWARDED_PROTO": "https",
        }
        self.staff = Client(**opts)
        self.staff.force_login(self.user)
        self.other = Client(**opts)
        self.other.force_login(self.other_user)
        self.guest = Client(**opts)
        self.no_access = Client(**opts)
        self.no_access.force_login(self.no_access_user)

    def template(self):
        response = self.staff.get("/ops/editorial/worksheet/template/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))

    def prepare(self):
        rows = self.template()
        row = next(row for row in rows[1:] if row[1] == str(self.article.pk))
        row[5] = "The gallery confirmed photographs from its archived exhibition programme."
        row[6] = "A verified collection of archival photographs from a Padiki Art Gallery programme in Accra."
        return rows

    def preview(self, rows, client=None):
        file = io.StringIO()
        writer = csv.writer(file)
        writer.writerows(rows)
        upload = SimpleUploadedFile(
            "editorial.csv", file.getvalue().encode("utf-8"), content_type="text/csv"
        )
        return (client or self.staff).post(
            "/ops/editorial/worksheet/", {"mode":"preview", "file":upload},
        )

    def apply(self, token, client=None, **kw):
        fields = {
            "mode":"apply", "verified":"yes",
            "confirmation":"SAVE EDITORIAL DRAFTS", "token":token,
        }
        fields.update(kw)
        return (client or self.staff).post("/ops/editorial/worksheet/", fields)

    def test_permission_boundaries_include_signed_draft_and_template(self):
        paths = (
            "/ops/editorial/worksheet/",
            "/ops/editorial/worksheet/template/",
        )
        for path in paths:
            self.assertEqual(self.guest.get(path).status_code, 302)
            self.assertEqual(self.no_access.get(path).status_code, 403)
            response = self.staff.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn("no-store", response["Cache-Control"])
            self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(self.guest.post(paths[0], {}).status_code, 302)
        self.assertEqual(self.no_access.post(paths[0], {}).status_code, 403)
        self.assertContains(self.staff.get("/ops/editorial/"),
                            "Write verified drafts in browser")

    def test_template_contains_provenance_excerpt_and_version_but_does_not_invent_copy(self):
        rows = self.template()
        self.assertEqual(rows[0], [
            "page_type", "page_id", "title", "record_version",
            "source_excerpt", "summary", "search_description",
        ])
        row = next(row for row in rows[1:] if row[1] == str(self.article.pk))
        self.assertEqual(row[0], "article")
        self.assertEqual(row[2], "Photo album from exhibition")
        self.assertEqual(len(row[3]), 24)
        self.assertIn("Photographs from an original gallery show", row[4])
        self.assertEqual(row[5], "")
        self.assertEqual(row[6], "")
        self.assertTrue(any(row[0] == "event" for row in rows[1:]))

    def test_review_and_save_unpublished_wagtail_revision_preserves_public_page(self):
        old = ArticlePage.objects.get(pk=self.article.pk)
        old_revision = old.latest_revision_id
        preview = self.preview(self.prepare())
        self.assertEqual(preview.status_code, 200)
        self.assertContains(preview, "1 page ready for a draft")
        self.assertContains(preview, "No publication")
        token = preview.context["token"]
        self.assertTrue(token)
        unchanged = ArticlePage.objects.get(pk=self.article.pk)
        self.assertEqual(unchanged.summary, "")
        self.assertEqual(unchanged.latest_revision_id, old_revision)

        result = self.apply(token)
        self.assertEqual(result.status_code, 302)
        self.assertEqual(result["Location"], "/ops/editorial/")
        page = ArticlePage.objects.get(pk=self.article.pk)
        self.assertEqual(page.summary, "")
        self.assertEqual(page.search_description, "")
        self.assertTrue(page.live)
        self.assertTrue(page.has_unpublished_changes)
        self.assertNotEqual(page.latest_revision_id, old_revision)
        draft = page.get_latest_revision_as_object()
        self.assertIn("gallery confirmed photographs", draft.summary)
        self.assertIn("Padiki Art Gallery programme", draft.search_description)
        self.assertEqual(draft.body, old.body)
        self.assertTrue(EventPage.objects.get(pk=self.event.pk).live)

        # Publishing remains a separate explicit Wagtail operation.
        page.latest_revision.publish()
        published = ArticlePage.objects.get(pk=self.article.pk)
        self.assertIn("gallery confirmed photographs", published.summary)
        self.assertFalse(published.has_unpublished_changes)

    def test_replay_and_editor_switch_are_blocked(self):
        preview = self.preview(self.prepare())
        token = preview.context["token"]
        wrong_editor = self.apply(token, client=self.other)
        self.assertContains(wrong_editor, "another editor")
        page = ArticlePage.objects.get(pk=self.article.pk)
        self.assertFalse(page.has_unpublished_changes)

        first = self.apply(token)
        self.assertEqual(first.status_code, 302)
        replay = self.apply(token)
        self.assertContains(replay, "unpublished edits")
        page = ArticlePage.objects.get(pk=self.article.pk)
        self.assertTrue(page.has_unpublished_changes)

    def test_changes_in_wagtail_after_export_or_preview_are_blocked(self):
        original = self.prepare()
        self.article.title = "Newly corrected editorial title"
        self.article.save_revision().publish()
        rejected = self.preview(original)
        self.assertContains(rejected, "changed in Wagtail")
        self.article = ArticlePage.objects.get(pk=self.article.pk)
        fresh = self.prepare()
        token = self.preview(fresh).context["token"]
        self.article.body = "<p>New verified source body.</p>"
        self.article.save_revision().publish()
        rejected = self.apply(token)
        self.assertContains(rejected, "changed in Wagtail")
        page = ArticlePage.objects.get(pk=self.article.pk)
        self.assertEqual(page.summary, "")
        self.assertFalse(page.has_unpublished_changes)

    def test_existing_copy_is_not_overwritten_even_with_a_valid_csv(self):
        self.article.summary = "An existing editor-written summary."
        self.article.save_revision().publish()
        altered = self.prepare()
        rejected = self.preview(altered)
        self.assertContains(rejected, "already has different content")
        self.assertEqual(ArticlePage.objects.get(pk=self.article.pk).summary,
                         "An existing editor-written summary.")

    def test_invalid_inputs_fail_closed_without_any_draft(self):
        rows = self.prepare()
        cases = [
            (5, "too short", "Summary must"),
            (6, "Brief SEO", "SEO description must"),
            (5, "<script>alert(1)</script>", "plain text"),
            (5, "https://example.invalid", "Summary must"),
        ]
        for column, value, expected in cases:
            with self.subTest(column=column, value=value):
                data = [list(row) for row in rows]
                target = next(row for row in data[1:] if row[1] == str(self.article.pk))
                target[column] = value
                response = self.preview(data)
                self.assertContains(response, expected)
        duplicate = [*rows, list(rows[1])]
        self.assertContains(self.preview(duplicate), "duplicate or invalid page ID")
        altered_header = [list(row) for row in rows]
        altered_header[0][-1] = "price"
        self.assertContains(self.preview(altered_header), "Column names differ")
        fake = [list(row) for row in rows]
        fake[1][1] = "9999999"
        self.assertContains(self.preview(fake), "no longer exists")
        self.assertFalse(ArticlePage.objects.get(pk=self.article.pk).has_unpublished_changes)

    def quick(self, page=None, client=None, **changes):
        from .editorial_intake import _version
        target = page or self.article
        # Refresh Wagtail revision metadata after publish; the in-memory model
        # can retain an older latest_revision_id even though its DB row changed.
        target = type(target).objects.get(pk=target.pk)
        data = {
            "mode": "quick_preview", "page_id": str(target.pk),
            "record_version": _version(target),
            "summary": "", "search_description": "",
        }
        data.update(changes)
        return (client or self.staff).post("/ops/editorial/worksheet/", data)

    def test_quick_editorial_worklist_only_shows_eligible_incomplete_pages(self):
        response = self.staff.get("/ops/editorial/worksheet/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Finish your stories")
        self.assertContains(response, "Photo album from exhibition")
        self.assertContains(response, "Gallery event")
        self.assertContains(response, "Original published source excerpt")
        self.assertContains(response, 'name="mode" value="quick_preview"', count=2)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertNotContains(response, 'name="event_date"')
        self.assertNotContains(response, 'name="featured_image"')
        self.assertEqual(len(response.context["quick_rows"]), 2)
        self.article.summary = "Existing verified summary for the journal."
        self.article.search_description = "Existing manually verified description for search results in the gallery archive."
        self.article.save_revision().publish()
        queue = self.staff.get("/ops/editorial/worksheet/").context["quick_rows"]
        self.assertEqual([row["page"].pk for row in queue], [self.event.pk])
        self.assertEqual(self.guest.post(
            "/ops/editorial/worksheet/", {"mode":"quick_preview"}
        ).status_code, 302)
        self.assertEqual(self.no_access.post(
            "/ops/editorial/worksheet/", {"mode":"quick_preview"}
        ).status_code, 403)

    def test_quick_editorial_save_makes_draft_not_public_and_ignores_extra_fields(self):
        initial = self.article.latest_revision_id
        preview = self.quick(
            summary="Gallery source records describe a photographed exhibition archive in Accra.",
            search_description="A verified photographic journal record from an original Padiki Art Gallery exhibition in Accra.",
            title="Fake title", event_date="2035-01-01", body="FAKE STORY",
        )
        self.assertEqual(preview.status_code, 200)
        self.assertContains(preview, "1 page ready for a draft")
        self.assertEqual(len(preview.context["changes"]), 1)
        self.assertEqual(
            set(preview.context["changes"][0]["changes"]),
            {"summary", "search_description"},
        )
        fresh = ArticlePage.objects.get(pk=self.article.pk)
        self.assertEqual(fresh.summary, "")
        self.assertEqual(fresh.latest_revision_id, initial)
        self.assertEqual(self.apply(preview.context["token"]).status_code, 302)
        fresh = ArticlePage.objects.get(pk=self.article.pk)
        self.assertEqual(fresh.summary, "")
        self.assertEqual(fresh.title, "Photo album from exhibition")
        self.assertTrue(fresh.has_unpublished_changes)
        draft = fresh.get_latest_revision_as_object()
        self.assertIn("photographed exhibition archive", draft.summary)
        self.assertIn("verified photographic journal", draft.search_description)
        self.assertIn("Photographs from an original", draft.body)
        # Published copy remains unchanged and no second import can replay.
        self.assertContains(self.apply(preview.context["token"]), "unpublished edits")
        queue = self.staff.get("/ops/editorial/worksheet/").context["quick_rows"]
        self.assertNotIn(self.article.pk, [row["page"].pk for row in queue])

    def test_quick_event_seo_only_and_existing_summary_are_preserved(self):
        self.event.summary = "A confirmed event summary from the gallery's own event records."
        self.event.save_revision().publish()
        from .editorial_intake import _version
        self.event = EventPage.objects.get(pk=self.event.pk)
        response = self.staff.get("/ops/editorial/worksheet/")
        row = next(item for item in response.context["quick_rows"]
                   if item["page"].pk == self.event.pk)
        self.assertFalse(row["missing_summary"])
        self.assertTrue(row["missing_seo"])
        preview = self.quick(
            page=self.event,
            search_description="The original Padiki Art Gallery event record, as reviewed against gallery documentation.",
            summary="",
            venue="Fictional venue",
        )
        self.assertEqual(set(preview.context["changes"][0]["changes"]), {"search_description"})
        self.assertEqual(self.apply(preview.context["token"]).status_code, 302)
        saved = EventPage.objects.get(pk=self.event.pk)
        self.assertEqual(saved.summary, "A confirmed event summary from the gallery's own event records.")
        self.assertEqual(saved.venue, "")
        draft = saved.get_latest_revision_as_object()
        self.assertEqual(draft.summary, saved.summary)
        self.assertIn("original Padiki Art Gallery event", draft.search_description)

    def test_quick_draft_expired_edit_and_second_editor_are_rejected(self):
        token = self.quick(
            summary="Verified original source information from the gallery's historic records."
        ).context["token"]
        rejection = self.apply(token, client=self.other)
        self.assertContains(rejection, "another editor")
        self.article.title = "Gallery editor revised the title"
        self.article.save_revision().publish()
        self.assertContains(self.apply(token), "changed in Wagtail")
        self.assertFalse(ArticlePage.objects.get(pk=self.article.pk).has_unpublished_changes)

    def test_quick_invalid_fields_and_overwrites_are_rejected_without_drafts(self):
        for value, expected in (
            ("too short", "Summary must"),
            ("<img src=x onerror=alert(1)>", "plain text"),
            ("https://example.invalid", "Summary must"),
        ):
            response = self.quick(summary=value)
            self.assertContains(response, expected)
        for candidate in ("", "-1", "9999999", "not-an-id"):
            response = self.staff.post("/ops/editorial/worksheet/", {
                "mode":"quick_preview", "page_id":candidate,
                "summary":"Some long source-confirmed summary from the gallery.",
            })
            self.assertEqual(response.status_code, 200)
            self.assertContains(
                response,
                "Only published journal" if candidate in ("-1", "9999999")
                else "valid journal or event page",
            )
        self.article.summary = "A previously approved human-written description of this artwork."
        self.article.save_revision().publish()
        self.article = ArticlePage.objects.get(pk=self.article.pk)
        rejected = self.quick(
            summary="Another fake summary intended to replace the existing text."
        )
        self.assertContains(rejected, "already has different content")
        self.assertFalse(ArticlePage.objects.get(pk=self.article.pk).has_unpublished_changes)

    def test_attestation_post_only_and_csrf_are_enforced(self):
        token = self.preview(self.prepare()).context["token"]
        denied = self.apply(token, verified="")
        self.assertContains(denied, "Confirm the verified sources")
        denied = self.apply(token, confirmation="publish")
        self.assertContains(denied, "Confirm the verified sources")
        self.assertEqual(self.staff.post(
            "/ops/editorial/worksheet/template/", {}, follow=False,
        ).status_code, 405)
        strict = Client(
            enforce_csrf_checks=True,
            HTTP_HOST="padikiartgallery.com",
            HTTP_X_FORWARDED_PROTO="https",
        )
        strict.force_login(self.user)
        self.assertEqual(strict.post(
            "/ops/editorial/worksheet/",
            {"mode":"apply", "verified":"yes", "confirmation":"SAVE EDITORIAL DRAFTS", "token":token},
        ).status_code, 403)
        self.assertFalse(ArticlePage.objects.get(pk=self.article.pk).has_unpublished_changes)
