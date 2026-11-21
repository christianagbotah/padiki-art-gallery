from django.db import models
from wagtail.models import Page
from wagtail.fields import RichTextField
from wagtail.admin.panels import FieldPanel
from wagtail.search import index

class HomePage(Page):
    max_count = 1
    intro = RichTextField(blank=True)
    content_panels = Page.content_panels + [FieldPanel("intro")]
    def get_context(self, request):
        from gallery.models import Artwork
        ctx = super().get_context(request)
        featured = Artwork.objects.filter(available=True, featured=True).select_related("image")[:6]
        ctx["featured_artworks"] = featured if featured.exists() else Artwork.objects.filter(available=True).select_related("image")[:6]
        ctx["new_artworks"] = Artwork.objects.filter(available=True).select_related("image")[:4]
        ctx["category_spotlights"] = [(name, label, Artwork.objects.filter(category=name).exclude(image=None).select_related("image").first()) for name, label in [("culture", "Culture & Heritage"), ("abstract", "Abstract Expressions"), ("feminism", "Women & Identity")]]
        from gallery.exhibitions import published_exhibitions
        rooms=[]
        for item in published_exhibitions()[:2]:
            entries=list(item.selected_artworks.all())
            rooms.append({"exhibition":item,
                          "cover_artwork":item.cover_artwork or entries[0].artwork})
        ctx["featured_viewing_rooms"] = rooms
        ctx["latest_stories"] = ArticlePage.objects.live().public().order_by("-first_published_at")[:3]
        ctx["upcoming_events"] = EventPage.objects.live().public().order_by("-first_published_at")[:3]
        return ctx

class JournalIndexPage(Page):
    subpage_types = ["home.ArticlePage"]
    parent_page_types = ["home.HomePage"]
    max_count = 1
    def get_context(self, request):
        from django.core.paginator import Paginator
        ctx = super().get_context(request)
        posts = ArticlePage.objects.live().public().descendant_of(self).order_by("-published_on", "-first_published_at")
        ctx["stories"] = Paginator(posts, 12).get_page(request.GET.get("page", 1))
        return ctx

class ArticlePage(Page):
    parent_page_types = ["home.JournalIndexPage"]
    subpage_types = []
    published_on = models.DateField(null=True, blank=True)
    summary = models.TextField(blank=True)
    body = RichTextField(blank=True)
    featured_image = models.ForeignKey("wagtailimages.Image", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    legacy_wp_id = models.PositiveIntegerField(null=True, blank=True, unique=True)
    content_panels = Page.content_panels + [FieldPanel("published_on"), FieldPanel("summary"),
                                            FieldPanel("featured_image"), FieldPanel("body")]
    search_fields = Page.search_fields + [index.SearchField("summary"), index.SearchField("body")]

    @property
    def display_summary(self):
        from django.utils.html import strip_tags
        summary = strip_tags(self.summary or "").strip()
        if summary.startswith(("http://", "https://")) and " " not in summary:
            return "Discover the latest creative update from Padiki Art Gallery."
        return summary or "Art, culture and creative stories from Padiki Art Gallery."

    @property
    def external_link(self):
        """Only expose a known external video/social destination, not arbitrary HTML."""
        from urllib.parse import urlsplit
        from django.utils.html import strip_tags
        candidate = strip_tags(self.body or "").strip()
        if not candidate.startswith("https://") or len(candidate) > 2000 or any(c.isspace() or c in "<>" for c in candidate):
            return ""
        host = (urlsplit(candidate).hostname or "").lower()
        allowed = ("youtube.com", "youtu.be", "tiktok.com", "instagram.com")
        if host not in allowed and not any(host.endswith("." + domain) for domain in allowed):
            return ""
        return candidate

    def get_context(self, request):
        ctx = super().get_context(request)
        ctx["more_stories"] = ArticlePage.objects.live().public().exclude(pk=self.pk).order_by("-first_published_at")[:3]
        return ctx

class EventsIndexPage(Page):
    subpage_types = ["home.EventPage"]
    parent_page_types = ["home.HomePage"]
    max_count = 1
    def get_context(self, request):
        ctx = super().get_context(request)
        ctx["events"] = EventPage.objects.live().public().descendant_of(self).order_by("-first_published_at")
        return ctx

class EventPage(Page):
    parent_page_types = ["home.EventsIndexPage"]
    subpage_types = []
    event_date = models.DateTimeField(null=True, blank=True)
    venue = models.CharField(max_length=240, blank=True)
    summary = models.TextField(blank=True)
    body = RichTextField(blank=True)
    featured_image = models.ForeignKey("wagtailimages.Image", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    legacy_wp_id = models.PositiveIntegerField(null=True, blank=True, unique=True)
    content_panels = Page.content_panels + [FieldPanel("event_date"), FieldPanel("venue"), FieldPanel("summary"),
                                            FieldPanel("featured_image"), FieldPanel("body")]

class StandardPage(Page):
    parent_page_types = ["home.HomePage"]
    subpage_types = []
    introduction = models.TextField(blank=True)
    body = RichTextField(blank=True)
    feature_image = models.ForeignKey("wagtailimages.Image", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    content_panels = Page.content_panels + [FieldPanel("introduction"), FieldPanel("feature_image"), FieldPanel("body")]
