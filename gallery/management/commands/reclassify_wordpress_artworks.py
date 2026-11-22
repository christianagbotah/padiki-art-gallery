"""Safely split WordPress painting/portfolio posts from real Padiki editorial posts.

Default is read-only. Run --apply only after reviewing --dry-run and backups.
Original ArticlePage revisions and WordPress source are preserved; the Wagtail
article is unpublished once a protected Artwork page and redirect are ready.
"""
import html
import json
import re
from datetime import datetime
from pathlib import Path
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from wagtail.contrib.redirects.models import Redirect
from wagtail.models import Site
from gallery.models import Artwork
from home.models import ArticlePage
from gallery.management.commands.import_wordpress import category_of

DATA = Path("/home/lightworld/webapps/padiki-wagtail/var/legacy")
from gallery.legacy_portfolio import ART_CATEGORIES, artwork_sources


def normalized_title(value):
    return re.sub(r"[^a-z0-9]+", "", html.unescape(value or "").lower())


def source_image(value):
    return str(value or "").strip().replace("\\", "/").lstrip("/")


def _load(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("Expected a list")
        ids = [int(row["id"]) for row in data]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate WordPress IDs")
        return data
    except (OSError, TypeError, ValueError, KeyError) as exc:
        raise CommandError("Invalid or unavailable legacy WordPress export") from exc


def portfolio_plan(stories, products):
    """Read-only source mapping, validated before database changes."""
    product_index = {}
    for item in products:
        key = (normalized_title(item.get("title")), source_image(item.get("image")))
        if key in product_index:
            raise CommandError("Duplicate product identity in source export")
        product_index[key] = int(item["id"])
    plan = []
    for row in artwork_sources(stories):
        legacy_id = int(row["id"])
        title = html.unescape(row.get("title", "")).strip()
        picture = source_image(row.get("image"))
        if not title or not picture or not row.get("slug"):
            raise CommandError(f"Artwork source {legacy_id} has no title, image or slug")
        product_id = product_index.get((normalized_title(title), picture))
        plan.append({"row":row, "legacy_id":legacy_id, "title":title,
                     "image":picture, "product_id":product_id})
    return plan


def safe_original_description(value):
    """No invented stories, dimensions, medium or provenance."""
    from django.utils.html import strip_tags
    value = re.sub(r"<!--.*?-->", " ", value or "", flags=re.DOTALL)
    value = html.unescape(strip_tags(value)).strip()
    value = re.sub(r"\s+", " ", value)
    value = re.sub(r"^(Description|Art Description)\s*:\s*", "", value, flags=re.IGNORECASE)
    if not value or value.lower() in ("description", "description:"):
        return ""
    return value[:12000]


def normalize_site_redirect_paths(site):
    """Repair historical WP URLs stored with a trailing slash.

    Wagtail normalizes requested paths by removing trailing slashes.
    Only old_path is changed; targets and permanence are preserved.
    """
    fixed = conflicts = 0
    for record in Redirect.objects.select_for_update().filter(site=site).order_by("pk"):
        normal = Redirect.normalise_path(record.old_path)
        if record.old_path == normal:
            continue
        if Redirect.objects.filter(site=site, old_path=normal).exclude(pk=record.pk).exists():
            conflicts += 1
            continue
        record.old_path = normal
        record.save(update_fields=["old_path"])
        fixed += 1
    return fixed, conflicts


class Command(BaseCommand):
    help = "Audit or safely reclassify WP artwork posts into gallery-only artworks. Default dry-run."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Apply conversion after review and DB backup")
        parser.add_argument("--stories", default=str(DATA / "stories.json"), help="Read-only original WP posts JSON")
        parser.add_argument("--products", default=str(DATA / "products.json"), help="Read-only original WP product JSON")

    def handle(self, *args, **options):
        stories = _load(options["stories"])
        products = _load(options["products"])
        plan = portfolio_plan(stories, products)
        site = Site.objects.filter(is_default_site=True).first()
        if site is None:
            raise CommandError("Wagtail default site is not configured")
        verified = []
        for item in plan:
            article = ArticlePage.objects.filter(legacy_wp_id=item["legacy_id"]).first()
            if not article or article.featured_image_id is None:
                raise CommandError(f"Source {item['legacy_id']} missing original Wagtail article/image")
            existing_wp = Artwork.objects.filter(legacy_wp_id=item["legacy_id"]).first()
            if item["product_id"]:
                target = Artwork.objects.filter(legacy_wp_id=item["product_id"]).first()
                if not target or not target.for_sale:
                    raise CommandError(f"Source {item['legacy_id']} has missing/disabled shop product")
                if target.image_id != article.featured_image_id or normalized_title(target.title) != normalized_title(item["title"]):
                    raise CommandError(f"Source {item['legacy_id']} doesn't match verified product image/title")
                if existing_wp and existing_wp.pk != target.pk:
                    raise CommandError(f"Source {item['legacy_id']} already assigned to a different artwork")
                action = "existing product"
            elif existing_wp:
                target = existing_wp
                if target.for_sale or target.image_id != article.featured_image_id:
                    raise CommandError(f"Source {item['legacy_id']} conflicts with existing gallery artwork")
                action = "already gallery-only"
            else:
                target = None
                title_collisions = Artwork.objects.filter(title__iexact=item["title"], image_id=article.featured_image_id)
                if title_collisions.exists():
                    raise CommandError(f"Source {item['legacy_id']} duplicates an unlinked existing painting")
                slug = (slugify(item["row"]["slug"]) or f"wp-painting-{item['legacy_id']}")[:200]
                if Artwork.objects.filter(slug=slug).exists():
                    raise CommandError(f"Source {item['legacy_id']} has a conflicting artwork slug")
                item["slug"] = slug
                action = "create gallery-only"
            verified.append((item, article, target, action))
        totals = {"existing product":0, "already gallery-only":0, "create gallery-only":0}
        for item, article, target, action in verified:
            totals[action] += 1
            self.stdout.write(f"WP {item['legacy_id']}: {action}: {item['title'][:80]}")
        self.stdout.write(
            f"CLASSIFIED_ART={len(plan)} EXISTING_PRODUCTS={totals['existing product']} "
            f"CREATE_GALLERY_ONLY={totals['create gallery-only']} "
            f"ALREADY_CONVERTED={totals['already gallery-only']} "
            f"EDITORIAL_LEFT_UNTOUCHED={len(stories)-len(plan)}"
        )
        legacy_redirects = sum(
            Redirect.normalise_path(r.old_path) != r.old_path
            for r in Redirect.objects.filter(site=site).only("old_path")
        )
        self.stdout.write(f"LEGACY_REDIRECT_PATHS_TO_REPAIR={legacy_redirects}")
        if not options["apply"]:
            self.stdout.write("DRY RUN. No database changes made. Use --apply after reviewing the plan.")
            return
        with transaction.atomic():
            for item, article, target, action in verified:
                if target is None:
                    row = item["row"]
                    published = None
                    try:
                        published = timezone.make_aware(datetime.strptime(row["date"], "%Y-%m-%d"))
                    except (KeyError, ValueError, TypeError):
                        pass
                    target = Artwork.objects.create(
                        legacy_wp_id=item["legacy_id"],
                        title=item["title"][:240],
                        slug=item["slug"],
                        category=category_of(row.get("category")),
                        image_id=article.featured_image_id,
                        description=safe_original_description(row.get("content")),
                        for_sale=False, available=False, inventory=0,
                        price=None, sale_price=None, sku="",
                        featured=False,
                        **({"created_at":published} if published else {})
                    )
                destination = reverse("artwork_detail", kwargs={"slug":target.slug})
                old_paths = {f"/{slugify(item['row']['slug'])}/",
                             f"/journal/{article.slug}/"}
                for old in old_paths:
                    normalized = Redirect.normalise_path(old)
                    if normalized == Redirect.normalise_path(destination):
                        continue
                    # Earlier WordPress imports stored trailing slashes literally.
                    # Wagtail looks up NORMALISED paths, so repair the old record
                    # rather than adding a duplicate ineffective redirect.
                    previous = Redirect.objects.filter(site=site,old_path=old).first()
                    if (previous and old != normalized
                            and not Redirect.objects.filter(site=site,old_path=normalized).exists()):
                        previous.old_path = normalized
                        previous.redirect_link = destination
                        previous.redirect_page = None
                        previous.is_permanent = True
                        previous.save()
                    else:
                        Redirect.objects.update_or_create(
                            site=site, old_path=normalized,
                            defaults={"redirect_link":destination,
                                      "redirect_page":None, "is_permanent":True}
                        )
                if article.live:
                    article.unpublish()
            fixed, conflicts = normalize_site_redirect_paths(site)
            self.stdout.write(
                f"LEGACY_REDIRECTS_REPAIRED={fixed} "
                f"REDIRECT_COLLISIONS_LEFT_FOR_REVIEW={conflicts}"
            )
            self.stdout.write(self.style.SUCCESS(
                f"Reclassified {len(plan)} portfolio entries, "
                f"created {totals['create gallery-only']} non-sale artwork records; "
                "original posts preserved as unpublished Wagtail pages."
            ))
