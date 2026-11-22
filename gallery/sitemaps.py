from django.contrib.sitemaps import Sitemap
from django.urls import reverse
from wagtail.contrib.sitemaps.sitemap_generator import Sitemap as WagtailSitemap
from wagtail.contrib.sitemaps.views import sitemap as wagtail_sitemap
from .models import Artwork
from .exhibitions import published_exhibitions

class ArtworkSitemap(Sitemap):
    protocol = "https"
    priority = 0.85
    changefreq = "weekly"

    def items(self):
        # Legacy WordPress taxonomy placeholders have no primary painting
        # image; do not advertise incomplete gallery pages to search engines.
        return Artwork.objects.filter(image__isnull=False).order_by("pk")

    def lastmod(self, item):
        return item.updated_at

    def location(self, item):
        return reverse("artwork_detail", kwargs={"slug": item.slug})


class ExhibitionSitemap(Sitemap):
    protocol = "https"
    priority = 0.75
    changefreq = "monthly"
    def items(self):
        return published_exhibitions()
    def lastmod(self, item):
        return item.updated_at
    def location(self, item):
        return reverse("exhibition_detail", kwargs={"slug": item.slug})


class PublicSectionsSitemap(Sitemap):
    protocol = "https"
    priority = 0.7
    changefreq = "weekly"

    def items(self):
        return ["shop", "artworks_archive", "art_finder", "collections", "exhibitions", "contact", "commission_request", "viewing_request"]

    def location(self, item):
        return reverse(item)


def gallery_sitemap(request):
    return wagtail_sitemap(request, sitemaps={
        "wagtail": WagtailSitemap(request),
        "artworks": ArtworkSitemap(),
        "viewing_rooms": ExhibitionSitemap(),
        "public": PublicSectionsSitemap(),
    })
