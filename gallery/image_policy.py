"""Artwork-only watermark policy.

Artwork includes images linked to gallery Artwork records and their detail images.
Portraits, studio/gallery photographs, journal, event and non-art images are not
watermarked. If an artwork is reused in a journal post, it stays protected.
"""
from functools import lru_cache
import json
from pathlib import Path
import re

from gallery.models import Artwork, ArtworkGalleryImage
from wagtail.images import get_image_model

LEGACY_DATA_ROOT = Path("/home/lightworld/webapps/padiki-wagtail/var/legacy")

@lru_cache(maxsize=1)
def legacy_artwork_files():
    root = LEGACY_DATA_ROOT
    files = set()
    for name in ("products", "artworks"):
        try:
            rows = json.loads((root / (name + ".json")).read_text())
        except (OSError, ValueError):
            continue
        for row in rows:
            path = row.get("image")
            if path:
                files.add(str(path).strip().replace("\\", "/").lstrip("/"))
    # The original WordPress install also stored paintings as ordinary posts.
    # Explicitly classified portfolio entries must be watermarked on legacy
    # URLs as well as on Wagtail artwork renditions. Editorial images remain clean.
    from .legacy_portfolio import artwork_sources
    try:
        stories = json.loads((root / "stories.json").read_text())
        for row in artwork_sources(stories):
            path = row.get("image")
            if path:
                files.add(str(path).strip().replace("\\", "/").lstrip("/"))
        # The GWR Paint-A-Thon album is explicitly a collection of painting
        # photographs, unlike newsroom, visitor and portrait galleries.
        # Protect its legacy originals and resized WP preview variants.
        from home.journal_source import extract_original_media
        for row in stories:
            if int(row.get("id", 0)) == 2685:
                if row.get("image"):
                    files.add(str(row["image"]).lstrip("/"))
                files.update(extract_original_media(row.get("content")))
    except (OSError, ValueError, TypeError):
        pass
    return frozenset(files)


def is_legacy_artwork(rel):
    rel = rel.lstrip("/")
    if rel in legacy_artwork_files():
        return True
    # WordPress auto-scaled thumbnails of the same original painting.
    normalized = re.sub(r"-\d{2,5}x\d{2,5}(?=\.[^.]+$)", "", rel)
    return normalized in legacy_artwork_files()


def is_artwork_image(image_id):
    from home.models import ArticlePage, ArticlePhoto
    return (
        Artwork.objects.filter(image_id=image_id).exists()
        or ArtworkGalleryImage.objects.filter(image_id=image_id).exists()
        or ArticlePhoto.objects.filter(image_id=image_id, is_artwork_preview=True).exists()
        or ArticlePage.objects.filter(legacy_wp_id=2685, featured_image_id=image_id).exists()
    )


def is_artwork_rendition(rel):
    Rendition = get_image_model().get_rendition_model()
    rendition = Rendition.objects.filter(file="images/" + rel).only("image_id").first()
    # Non-indexed files must not be used to bypass the ownership check.
    if not rendition:
        return None
    return is_artwork_image(rendition.image_id)
