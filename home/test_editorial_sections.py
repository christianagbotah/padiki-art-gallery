"""Source-preserving Wagtail journal classification and filtering."""
from django.test import Client, TestCase, override_settings
from wagtail.models import Page, Site
from home.models import ArticlePage, EventPage, EventsIndexPage, HomePage, JournalIndexPage
from home.editorial_taxonomy import EDITORIAL_KIND_CHOICES, LEGACY_EDITORIAL_KINDS


@override_settings(SECURE_SSL_REDIRECT=False)
class EditorialJournalTests(TestCase):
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
            defaults={"root_page":home, "is_default_site":True, "site_name":"Padiki Art Gallery"}
        )
        self.client = Client(HTTP_HOST="padikiartgallery.com",
                             HTTP_X_FORWARDED_PROTO="https")
        self.journal = journal
        self.news = self.create_article(2290, "Padiki Press Update", "press-update", "news")
        self.coverage = self.create_article(2940, "Music and Arts 2024", "music-and-arts-2024", "events")
        self.gallery = self.create_article(3051, "Visit to the Gallery", "gallery-visit", "gallery")
        self.media = self.create_article(3157, "Interview on Radio", "radio-interview", "media")

    def create_article(self, legacy_id, title, slug, kind):
        article = self.journal.add_child(instance=ArticlePage(
            title=title, slug=slug, legacy_wp_id=legacy_id, editorial_kind=kind))
        article.save_revision().publish()
        return article

    def test_documented_legacy_editorial_mapping_is_complete_and_has_allowed_values(self):
        self.assertEqual(len(LEGACY_EDITORIAL_KINDS), 60)
        self.assertTrue(set(LEGACY_EDITORIAL_KINDS.values()).issubset(dict(EDITORIAL_KIND_CHOICES)))
        self.assertEqual(LEGACY_EDITORIAL_KINDS[2940], "events")
        self.assertEqual(LEGACY_EDITORIAL_KINDS[3157], "media")

    def test_main_journal_includes_all_editorial_records_and_section_counts(self):
        response = self.client.get("/journal/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_stories"], 4)
        self.assertEqual(response.context["section"], "")
        self.assertEqual(response.context["stories"].paginator.count, 4)
        self.assertEqual(sum(x["count"] for x in response.context["editorial_sections"]), 4)
        for name in ("Past events & appearances", "Gallery life & visits", "Press & media"):
            self.assertContains(response, name.replace("&", "&amp;"), html=False)
        self.assertNotContains(response, 'name="robots" content="noindex, follow"')

    def test_filtered_section_is_paged_and_search_engine_noindexed(self):
        response = self.client.get("/journal/?section=events")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["stories"].paginator.count, 1)
        self.assertContains(response, "Music and Arts 2024")
        self.assertNotContains(response, "Padiki Press Update")
        self.assertContains(response, 'name="robots" content="noindex, follow"')
        self.assertContains(response, 'aria-current="page"')
        # Historical event coverage must not appear in the upcoming Events page.
        self.assertEqual(EventPage.objects.count(), 0)

    def test_unknown_section_falls_back_to_full_journal(self):
        response = self.client.get("/journal/?section=arbitrary")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["section"], "")
        self.assertEqual(response.context["stories"].paginator.count, 4)

    def test_staff_wagtail_editable_category_and_single_article_are_visible(self):
        response = self.client.get("/journal/radio-interview/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Press &amp; media", html=False)
        self.assertContains(response, "/journal/?section=media")
        self.assertNotContains(response, "padikiartgallery.comhttps://")
        self.media.editorial_kind = "news"
        self.media.save()
        changed = self.client.get("/journal/?section=news")
        self.assertEqual(changed.context["stories"].paginator.count, 2)
        self.assertNotContains(self.client.get("/journal/?section=media"), "Interview on Radio")

    def test_news_pagination_preserves_section_query_parameter(self):
        for i in range(15):
            self.create_article(None, f"Extra Press Update {i}", f"extra-press-{i}", "news")
        response = self.client.get("/journal/?section=news")
        self.assertContains(response, "page=2&amp;section=news", html=False)
        self.assertEqual(response.context["stories"].paginator.count, 16)
        next_page = self.client.get("/journal/?page=2&section=news")
        self.assertEqual(next_page.status_code, 200)
        self.assertEqual(len(next_page.context["stories"]), 4)
