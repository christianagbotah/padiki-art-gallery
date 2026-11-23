from django.db import models
from wagtail.models import Page
from wagtail.fields import RichTextField
from wagtail.admin.panels import FieldPanel, InlinePanel
from wagtail.models import Orderable
from modelcluster.fields import ParentalKey
from wagtail.search import index
from .editorial_taxonomy import EDITORIAL_KIND_CHOICES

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
        from django.utils import timezone
        ctx["upcoming_events"] = EventPage.objects.live().public().filter(
            event_date__gte=timezone.now()).order_by("event_date")[:3]
        return ctx

class JournalIndexPage(Page):
    subpage_types = ["home.ArticlePage"]
    parent_page_types = ["home.HomePage"]
    max_count = 1
    def get_context(self, request):
        from django.core.paginator import Paginator
        ctx = super().get_context(request)
        from django.db.models import Count
        section = (request.GET.get("section") or "").strip()[:20]
        valid = dict(EDITORIAL_KIND_CHOICES)
        if section not in valid:
            section = ""
        base = ArticlePage.objects.live().public().descendant_of(self)
        counts = dict(base.values("editorial_kind").annotate(total=Count("pk")).values_list("editorial_kind", "total"))
        ctx["editorial_sections"] = [
            {"slug": key, "label": label, "count": counts.get(key, 0)}
            for key, label in EDITORIAL_KIND_CHOICES if counts.get(key, 0)
        ]
        ctx["section"] = section
        ctx["section_label"] = valid.get(section, "All stories")
        ctx["total_stories"] = base.count()
        posts = base.filter(editorial_kind=section) if section else base
        posts = posts.order_by("-published_on", "-first_published_at", "-pk")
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
    editorial_kind = models.CharField(max_length=20, choices=EDITORIAL_KIND_CHOICES,
                                     default="news", db_index=True)
    content_panels = Page.content_panels + [FieldPanel("editorial_kind"), FieldPanel("published_on"), FieldPanel("summary"),
                                            FieldPanel("featured_image"), FieldPanel("body"),
                                            InlinePanel("story_photos", label="Article and event photographs")]
    search_fields = Page.search_fields + [index.SearchField("summary"), index.SearchField("body")]

    @property
    def display_summary(self):
        from django.utils.html import strip_tags
        summary = strip_tags(self.summary or "").strip()
        if summary.startswith(("http://", "https://")) and " " not in summary:
            return "Discover the latest creative update from Padiki Art Gallery."
        if summary and not summary.startswith("/*! elementor-"):
            return summary
        if self.featured_image_id:
            return "A photographic update from the Padiki Art Gallery archive."
        return "An archived gallery update; additional written details have not been provided."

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
        same_section = ArticlePage.objects.live().public().filter(
            editorial_kind=self.editorial_kind).exclude(pk=self.pk).order_by(
            "-published_on", "-first_published_at")
        ctx["more_stories"] = list(same_section[:3])
        if not ctx["more_stories"]:
            ctx["more_stories"] = ArticlePage.objects.live().public().exclude(
                pk=self.pk).order_by("-published_on", "-first_published_at")[:3]
        from django.core.paginator import Paginator
        photos = self.story_photos.select_related("image").order_by("sort_order", "pk")
        ctx["photo_page"] = Paginator(photos, 18).get_page(request.GET.get("photos"))
        ctx["photo_count"] = photos.count()
        return ctx

class ArticlePhoto(Orderable):
    """Public journal photo, sourced from a real image and editable in Wagtail."""
    article = ParentalKey("home.ArticlePage", related_name="story_photos",
                          on_delete=models.CASCADE)
    image = models.ForeignKey("wagtailimages.Image", related_name="+",
                              on_delete=models.PROTECT)
    caption = models.CharField(max_length=255, blank=True)
    is_artwork_preview = models.BooleanField(default=False,
        help_text="Apply artwork-only watermark protection to paintings shown in this story.")
    legacy_source_file = models.CharField(
        max_length=500, blank=True, db_index=True, editable=False)
    panels = [FieldPanel("image"), FieldPanel("caption"), FieldPanel("is_artwork_preview")]


class EventsIndexPage(Page):
    subpage_types = ["home.EventPage"]
    parent_page_types = ["home.HomePage"]
    max_count = 1
    def get_context(self, request):
        from django.utils import timezone
        ctx = super().get_context(request)
        events = EventPage.objects.live().public().descendant_of(self)
        now = timezone.now()
        ctx["upcoming_events"] = events.filter(event_date__gte=now).order_by("event_date")
        ctx["past_events"] = events.filter(event_date__lt=now).order_by("-event_date")
        ctx["undated_events"] = events.filter(event_date__isnull=True).order_by("-first_published_at", "-pk")
        ctx["total_events"] = events.count()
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

    def get_context(self, request):
        from django.utils import timezone
        ctx = super().get_context(request)
        ctx["is_upcoming"] = bool(self.event_date and self.event_date >= timezone.now())
        ctx["is_past"] = bool(self.event_date and self.event_date < timezone.now())
        return ctx

class StandardPage(Page):
    parent_page_types = ["home.HomePage"]
    subpage_types = []
    introduction = models.TextField(blank=True)
    body = RichTextField(blank=True)
    feature_image = models.ForeignKey("wagtailimages.Image", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    content_panels = Page.content_panels + [FieldPanel("introduction"), FieldPanel("feature_image"), FieldPanel("body")]
