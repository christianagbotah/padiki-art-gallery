"""Source-verified recovery for photo-led WordPress journal entries.

Read-only dry run unless --apply. Original WordPress files remain unchanged.
"""
import json
import os
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from wagtail.images import get_image_model
from django.utils.html import strip_tags
from home.models import ArticlePage, ArticlePhoto
from home.journal_source import extract_original_media
from gallery.management.commands.import_wordpress import (
    Command as WordPressImporter, DATA, UPLOADS,
)

ELEMENTOR_SIGNATURE = "/*! elementor-pro"
OLD_GENERIC_SEARCH = "Art, culture and creative stories from Padiki Art Gallery."


def repair_plan(article, source):
    """Calculate source-backed fixes; never replace edited prose with generated prose."""
    raw = source.get("content") or ""
    media = extract_original_media(raw)
    original_cover = str(source.get("image") or "").lstrip("/")
    existing = set(article.story_photos.values_list("legacy_source_file", flat=True))
    # Multiple source photographs constitute an actual gallery. A one-image
    # post gets a featured photo (below), not a redundant gallery section.
    if len(media) < 2:
        media = []
    media = [
        rel for rel in media if rel != original_cover
        and rel not in existing and (UPLOADS / rel).is_file()
    ]
    summary_css = article.summary.strip().startswith(ELEMENTOR_SIGNATURE)
    body_css = strip_tags(article.body).strip().startswith(ELEMENTOR_SIGNATURE)
    search_css = article.search_description.strip().startswith(ELEMENTOR_SIGNATURE)
    main_path = None
    if article.featured_image_id is None:
        main_path = next((
            rel for rel in extract_original_media(raw)
            if (UPLOADS / rel).is_file()
        ), None)
        if main_path in media:
            media.remove(main_path)
    new_search = None
    empty_text = not article.summary.strip() and not strip_tags(article.body).strip()
    if search_css or (empty_text and article.search_description == OLD_GENERIC_SEARCH):
        prefix = "Photo archive" if (article.featured_image_id or main_path or media) else "Archive update"
        new_search = f"{prefix}: {article.title}. Padiki Art Gallery, Accra."[:160]
    return {
        "media": media, "main_path": main_path,
        "summary_css": summary_css, "body_css": body_css,
        "search_css": search_css, "new_search": new_search,
    }


class Command(BaseCommand):
    help = "Fix CSS-polluted legacy Journal posts and restore WordPress photos (dry-run by default)"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Apply vetted source-backed repairs")

    def handle(self, *args, **opts):
        src = DATA / "stories.json"
        if not src.is_file():
            raise CommandError("Original WordPress stories export is missing; nothing changed")
        from gallery.legacy_portfolio import ART_CATEGORIES
        # Never edit the 49 WordPress painting posts retired from the Journal.
        # Only published editorial records participate in this reconciliation.
        source = {int(row["id"]): row for row in json.loads(src.read_text())
                  if row.get("category") not in ART_CATEGORIES}
        proposed = []
        for article in ArticlePage.objects.live().filter(
            legacy_wp_id__in=source.keys()
        ).order_by("legacy_wp_id"):
            plan = repair_plan(article, source[article.legacy_wp_id])
            if any((plan["media"], plan["main_path"], plan["summary_css"],
                    plan["body_css"], plan["new_search"])):
                proposed.append((article, plan))
                self.stdout.write(
                    f"{article.legacy_wp_id} {article.slug[:40]}: "
                    f"{len(plan['media'])} photos, "
                    f"cover={bool(plan['main_path'])}, "
                    f"CSS={bool(plan['summary_css'] or plan['body_css'] or plan['search_css'])}, "
                    f"metadata={bool(plan['new_search'])}"
                )
        self.stdout.write(
            f"Plan: {len(proposed)} posts; "
            f"{sum(len(p['media']) for _, p in proposed)} gallery photos; "
            f"{sum(bool(p['main_path']) for _, p in proposed)} recovered covers."
        )
        if not opts["apply"]:
            self.stdout.write("DRY RUN ONLY: no changes made. Use --apply after review.")
            return

        importer = WordPressImporter()
        cache = DATA / "import-images.json"
        importer.img_model = get_image_model()
        importer.img_ids = json.loads(cache.read_text()) if cache.is_file() else {}
        original_cache = len(importer.img_ids)
        with transaction.atomic():
            for article, plan in proposed:
                changed = []
                if plan["main_path"]:
                    image = importer.image_for(plan["main_path"])
                    if image:
                        article.featured_image = image
                        changed.append("featured_image")
                if plan["summary_css"]:
                    article.summary = ""
                    changed.append("summary")
                if plan["body_css"]:
                    article.body = ""
                    changed.append("body")
                if plan["new_search"]:
                    article.search_description = plan["new_search"]
                    changed.append("search_description")
                if changed:
                    article.save(update_fields=changed)
                photo_count = article.story_photos.count()
                added = 0
                for rel in plan["media"]:
                    image = importer.image_for(rel)
                    if image:
                        obj, created = ArticlePhoto.objects.get_or_create(
                            article=article, legacy_source_file=rel,
                            defaults={"image": image, "sort_order": photo_count + added,
                                      "is_artwork_preview": article.legacy_wp_id == 2685}
                        )
                        if created:
                            added += 1
                if changed or added:
                    article.save_revision().publish()
        if len(importer.img_ids) != original_cache:
            temp = cache.with_suffix(".json.tmp")
            temp.write_text(json.dumps(importer.img_ids, indent=2))
            os.replace(temp, cache)
        self.stdout.write(self.style.SUCCESS(
            f"Applied source-backed Journal repairs to {len(proposed)} article(s)."
        ))
