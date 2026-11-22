"""Import published Padiki WordPress artwork, news, events and information pages.
Read-only source. Idempotent on legacy IDs; original database and customer orders untouched.
"""
import json
import re
import html
from pathlib import Path
from decimal import Decimal, InvalidOperation
from datetime import datetime
from django.core.management.base import BaseCommand
from django.core.files import File
from django.utils import timezone
from django.utils.text import slugify
from django.db import transaction
from wagtail.images import get_image_model
from wagtail.models import Page, Site
from wagtail.contrib.redirects.models import Redirect
from home.models import HomePage, JournalIndexPage, ArticlePage, EventsIndexPage, EventPage, StandardPage
from home.journal_source import without_embedded_styles
from gallery.models import Artwork, GallerySettings

APP = Path("/home/lightworld/webapps/padiki-wagtail")
DATA = APP / "var" / "legacy"
UPLOADS = Path("/home/lightworld/websites/padikiartgallery/wp-content/uploads")
VALID_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}

def normalized_html(text):
    text = without_embedded_styles(text)
    text = re.sub(r"\[[^\]]{0,150}\]", "", text)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    try:
        import bleach
        from django.utils.html import strip_tags
        cleaned = bleach.clean(text, tags={"p","h2","h3","h4","strong","b","em","i","ul","ol","li",
            "blockquote","br","a","figure","figcaption"}, attributes={"a":["href","title"]},
            protocols={"http","https","mailto"}, strip=True)[:150000]
        return cleaned if strip_tags(cleaned).strip() else ""
    except ImportError:
        from django.utils.html import strip_tags, escape
        return "".join("<p>" + escape(line.strip()) + "</p>" for line in strip_tags(text).splitlines() if line.strip())[:150000]

def plain_text(value):
    from django.utils.html import strip_tags
    cleaned = re.sub(r"\[[^\]]{0,150}\]", "", without_embedded_styles(value))
    return html.unescape(strip_tags(cleaned)).strip()

def category_of(value):
    v = (value or "").lower()
    if "animal" in v: return "animal"
    if "realism" in v: return "realism"
    if "child art" in v: return "child_art"
    if "femin" in v: return "feminism"
    if "plant" in v or "nature" in v: return "nature"
    if "slaver" in v or "freedom" in v: return "slavery"
    if "culture" in v or "heritage" in v: return "culture"
    if "abstract" in v: return "abstract"
    return "other"

def number(value):
    try:
        if value in (None, "", "NULL"): return None
        return Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError): return None

def clean_slug(item):
    return (slugify(html.unescape(item.get("slug") or item.get("title") or "")) or "work-" + str(item["id"]))[:200]

def wp_date(item):
    try:
        return datetime.strptime(item["date"], "%Y-%m-%d").date()
    except (ValueError, KeyError):
        return None

class Command(BaseCommand):
    help = "Import public Padiki legacy WordPress posts, art, page content, and images"

    def handle(self, *args, **opts):
        self.img_ids = json.loads((DATA / "import-images.json").read_text()) if (DATA / "import-images.json").exists() else {}
        self.img_model = get_image_model()
        self.stats = {}
        root = Page.get_first_root_node()
        homepage = HomePage.objects.first()
        if not homepage:
            homepage = root.add_child(instance=HomePage(title="Home",slug="home"))
            homepage.save_revision().publish()
        site = Site.objects.filter(is_default_site=True).first() or Site.objects.first()
        if not site:
            site = Site.objects.create(hostname="padikiartgallery.com", port=443, site_name="Padiki Art Gallery", is_default_site=True, root_page=homepage)
        else:
            site.hostname="padikiartgallery.com"
            site.port=443
            site.site_name="Padiki Art Gallery"
            site.root_page=homepage
            site.is_default_site=True
            site.save()
        self.site = site
        self.homepage = homepage
        journal = JournalIndexPage.objects.first()
        if not journal:
            journal = homepage.add_child(instance=JournalIndexPage(title="Journal",slug="journal",seo_title="Padiki Art Gallery Journal"))
            journal.save_revision().publish()
        events = EventsIndexPage.objects.first()
        if not events:
            events = homepage.add_child(instance=EventsIndexPage(title="Events",slug="events"))
            events.save_revision().publish()
        self.journal, self.events = journal, events
        self.import_art()
        self.import_posts()
        self.import_events()
        self.import_pages()
        settings = GallerySettings.for_site(site)
        featured = Artwork.objects.filter(legacy_wp_id=2205).first() or Artwork.objects.filter(image__isnull=False).first()
        if featured and featured.image and not settings.hero_image:
            settings.hero_image = featured.image
            settings.save()
        (DATA / "import-images.json").write_text(json.dumps(self.img_ids, indent=2))
        for k,v in self.stats.items():
            self.stdout.write(f"{k}: {v}")
        self.stdout.write(self.style.SUCCESS("Public WordPress content import completed without modifying WordPress."))

    def image_for(self, relative):
        if not relative:
            return None
        relative = str(relative).split("?")[0].replace("\\", "/").lstrip("/")
        if relative.startswith("wp-content/uploads/"):
            relative = relative[len("wp-content/uploads/"):]
        original = (UPLOADS / relative).resolve()
        try:
            original.relative_to(UPLOADS.resolve())
        except ValueError:
            return None
        if original.suffix.lower() not in VALID_EXTS or not original.is_file():
            return None
        # Avoid accidentally loading extremely large scans into an application worker.
        if original.stat().st_size > 38 * 1024 * 1024:
            return None
        saved_id = self.img_ids.get(relative)
        if saved_id:
            existing = self.img_model.objects.filter(pk=saved_id).first()
            if existing:
                return existing
        try:
            with open(original, "rb") as src:
                item = self.img_model.objects.create(title=original.stem.replace("-", " ")[:230], file=File(src, name=original.name))
            self.img_ids[relative] = item.pk
            return item
        except Exception as exc:
            self.stderr.write("Unable to import image " + relative + ": " + str(exc)[:160])
            return None

    def import_art(self):
        count = 0
        for group, for_sale in (("products", True), ("artworks", False)):
            for item in json.loads((DATA / (group + ".json")).read_text()):
                legacy_id = int(item["id"])
                art = Artwork.objects.filter(legacy_wp_id=legacy_id).first()
                if art and art.image:
                    continue
                if not art:
                    slug = clean_slug(item)
                    if Artwork.objects.filter(slug=slug).exists():
                        slug = slug[:180] + "-" + str(legacy_id)
                    art = Artwork(legacy_wp_id=legacy_id, slug=slug)
                art.title = html.unescape(item["title"] or "Untitled Artwork")[:240]
                art.description = plain_text(item.get("content") or item.get("excerpt"))[:12000]
                art.category = category_of(item.get("category"))
                art.for_sale = for_sale
                art.available = item.get("stock_status") != "outofstock"
                art.inventory = 1 if art.available else 0
                art.price = number(item.get("price")) if for_sale else None
                art.sale_price = number(item.get("sale_price")) if for_sale else None
                art.sku = item.get("sku", "")[:80]
                art.featured = for_sale and legacy_id in (2205,2204,2197,2202,2206,2208)
                art.image = self.image_for(item.get("image"))
                art.save()
                count += 1
                if not for_sale:
                    self.old_redirect("/portfolio/" + clean_slug(item) + "/", "/artwork/" + art.slug + "/")
        self.stats["artworks imported"] = count

    def publish(self, parent, model, item, extra):
        slug = clean_slug(item)
        if Page.objects.child_of(parent).filter(slug=slug).exists():
            slug = slug[:180] + "-" + str(item["id"])
        page = model(title=html.unescape(item["title"])[:255], slug=slug, **extra)
        page = parent.add_child(instance=page)
        page.save_revision().publish()
        dt = wp_date(item)
        if dt:
            start = timezone.make_aware(datetime.combine(dt, datetime.min.time()))
            Page.objects.filter(pk=page.pk).update(first_published_at=start)
        return page

    def import_posts(self):
        count = 0
        from gallery.legacy_portfolio import ART_CATEGORIES
        for item in json.loads((DATA/"stories.json").read_text()):
            if item.get("category") in ART_CATEGORIES:
                # Painting portfolios are imported by the audited gallery-only
                # conversion, not silently relabelled as news stories.
                continue
            if ArticlePage.objects.filter(legacy_wp_id=item["id"]).exists():
                continue
            body = normalized_html(item.get("content"))
            excerpt = plain_text(item.get("excerpt") or item.get("content"))[:340]
            from home.editorial_taxonomy import LEGACY_EDITORIAL_KINDS
            article = self.publish(self.journal, ArticlePage, item, {
                "legacy_wp_id":item["id"],
                "editorial_kind":LEGACY_EDITORIAL_KINDS.get(int(item["id"]), "news"),
                "published_on":wp_date(item),
                "summary":excerpt, "body":body, "featured_image":self.image_for(item.get("image")),
                "search_description":excerpt[:160]})
            self.old_redirect("/" + clean_slug(item) + "/", article.url)
            count += 1
        self.stats["journal stories imported"] = count

    def import_events(self):
        count = 0
        for item in json.loads((DATA/"events.json").read_text()):
            if EventPage.objects.filter(legacy_wp_id=item["id"]).exists():
                continue
            event = self.publish(self.events, EventPage, item, {
                "legacy_wp_id":item["id"], "summary":plain_text(item.get("excerpt") or item.get("content"))[:330],
                "body":normalized_html(item.get("content")), "featured_image":self.image_for(item.get("image"))})
            self.old_redirect("/" + clean_slug(item) + "/", event.url)
            count += 1
        self.stats["events imported"] = count

    def import_pages(self):
        pages = {item["slug"]:item for item in json.loads((DATA/"pages.json").read_text())}
        choices = [("company-profile","about","About Padiki Art Gallery"),
                   ("meet-padiki","meet-padiki","Meet Padiki"),
                   ("privacy-policy","privacy-policy","Privacy Policy"),
                   ("tales-and-brushstrokes","tales-and-brushstrokes","Tales and Brushstrokes")]
        count = 0
        for source,slug,title in choices:
            item = pages.get(source)
            if not item or StandardPage.objects.filter(slug=slug).exists():
                continue
            body = normalized_html(item.get("content"))
            if not plain_text(body):
                if source == "company-profile":
                    body = "<h2>Our heritage needs to be passed on.</h2><p>Founded in December 2022 by Ghanaian visual artist and curator Sharon Dede Padi, Padiki Art Gallery celebrates African culture, feminism and heritage through paintings and artistic expression.</p><p>The gallery organises painting competitions, workshops and sip-and-paint sessions, creating spaces to enjoy art and discover new creative voices.</p>"
                elif source == "meet-padiki":
                    body = "<p>Sharon Dede Padi, known as Padiki, is the artist and curator behind Padiki Art Gallery. With a background in architecture, construction and project management, she has long pursued painting as a creative passion. Her works celebrate Ghanaian and African heritage.</p>"
            page = self.homepage.add_child(instance=StandardPage(title=title, slug=slug,
                introduction=plain_text(item.get("excerpt"))[:420], body=body))
            page.save_revision().publish()
            if source == "company-profile":
                self.old_redirect("/company-profile/", "/about/")
            count += 1
        self.stats["information pages imported"] = count

    def old_redirect(self, old, new):
        if not new or old == new: return
        Redirect.objects.update_or_create(
            site=self.site, old_path=Redirect.normalise_path(old),
            defaults={"redirect_link":new, "is_permanent":True})
