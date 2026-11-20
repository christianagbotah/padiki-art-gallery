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


@lru_cache(maxsize=1)
def legacy_artwork_files():
    root = Path("/home/lightworld/webapps/padiki-wagtail/var/legacy")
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
    return frozenset(files)


def is_legacy_artwork(rel):
    rel = rel.lstrip("/")
    if rel in legacy_artwork_files():
        return True
    # WordPress auto-scaled thumbnails of the same original painting.
    normalized = re.sub(r"-\d{2,5}x\d{2,5}(?=\.[^.]+$)", "", rel)
    return normalized in legacy_artwork_files()


def is_artwork_image(image_id):
    return (
        Artwork.objects.filter(image_id=image_id).exists()
        or ArtworkGalleryImage.objects.filter(image_id=image_id).exists()
    )


def is_artwork_rendition(rel):
    Rendition = get_image_model().get_rendition_model()
    rendition = Rendition.objects.filter(file="images/" + rel).only("image_id").first()
    # Non-indexed files must not be used to bypass the ownership check.
    if not rendition:
        return None
    return is_artwork_image(rendition.image_id)
