"""Public image proxy: only low-resolution, permanently watermarked image pixels leave the VPS.

The media storage URL is not a filesystem alias. Originals stay private, including newly
uploaded CMS images. Both current renditions and legacy WordPress image URLs are protected.
"""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import logging
import os
import re
import tempfile

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden
from django.views.decorators.http import require_GET
from PIL import Image, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError
from .image_policy import is_artwork_rendition, is_legacy_artwork

log = logging.getLogger(__name__)
LEGACY_ROOT = Path("/home/lightworld/websites/padikiartgallery/wp-content/uploads")
APP_MEDIA_ROOT = Path(settings.MEDIA_ROOT)
CACHE_ROOT = APP_MEDIA_ROOT / "_watermarked_public"
ALLOWED = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}
FONT_PATHS = (
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
PUBLIC_MAX_WIDTH = 1200
PUBLIC_MAX_HEIGHT = 1200
MAX_SOURCE_BYTES = 28 * 1024 * 1024
VERSION = "padiki-classified-v1"

def source_for(root, rel):
    if not rel or "\x00" in rel or "\\" in rel or rel.startswith("/"):
        raise Http404
    source = (root / rel).resolve()
    if not source.is_relative_to(root.resolve()) or source.suffix.lower() not in ALLOWED:
        raise Http404
    if not source.is_file() or source.stat().st_size > MAX_SOURCE_BYTES:
        raise Http404
    return source

def _font(size):
    for path in FONT_PATHS:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()

def apply_watermark(original):
    """A repeating diagonal ownership mark baked into every delivered bitmap."""
    if hasattr(ImageOps, "exif_transpose"):
        original = ImageOps.exif_transpose(original)
    original.thumbnail((PUBLIC_MAX_WIDTH, PUBLIC_MAX_HEIGHT), Image.Resampling.LANCZOS)
    if original.mode in ("RGBA", "LA", "P"):
        rgba = original.convert("RGBA")
        background = Image.new("RGBA", rgba.size, (246, 243, 235, 255))
        original = Image.alpha_composite(background, rgba).convert("RGB")
    elif original.mode != "RGB":
        original = original.convert("RGB")
    width, height = original.size
    if width < 1 or height < 1:
        raise ValueError("Empty source image")
    overlay_size = int(max(width, height) * 1.8)
    text = "PADIKI ART GALLERY"
    copyright_text = "COPYRIGHT PROTECTED  •  NOT FOR REPRODUCTION"
    font = _font(max(13, min(53, int(min(width, height) * .064))))
    smallfont = _font(max(10, min(25, int(min(width, height) * .032))))
    layer = Image.new("RGBA", (overlay_size, overlay_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    step_y = max(85, int(height * .28))
    y = -overlay_size
    while y < 2 * overlay_size:
        x = -overlay_size
        while x < 2 * overlay_size:
            draw.text((x, y), text, font=font,
                      fill=(255, 255, 255, 108), stroke_width=1,
                      stroke_fill=(30, 26, 18, 100))
            draw.text((x + 10, y + font.size + 5), copyright_text, font=smallfont,
                      fill=(255, 255, 255, 80), stroke_width=1,
                      stroke_fill=(28, 23, 18, 75))
            x += max(180, int(width * .64))
        y += step_y
    layer = layer.rotate(24, Image.Resampling.BICUBIC, expand=False)
    left = (overlay_size - width) // 2
    top = (overlay_size - height) // 2
    layer = layer.crop((left, top, left + width, top + height))
    stamped = Image.alpha_composite(original.convert("RGBA"), layer)
    # Permanent attribution at the bottom, not just a removable CSS overlay.
    band_h = max(20, int(height * .058))
    band = Image.new("RGBA", (width, band_h), (21, 24, 20, 183))
    band_draw = ImageDraw.Draw(band)
    footer = "PADIKI ART GALLERY  •  ACCRA, GHANA  •  © ALL RIGHTS RESERVED"
    band_draw.text((max(7, int(width * .018)), max(2, (band_h - smallfont.size) // 2)),
                   footer, font=smallfont, fill=(255, 255, 255, 230))
    stamped.alpha_composite(band, (0, height - band_h))
    return stamped.convert("RGB")

def clean_editorial_preview(original):
    """Naturally coloured, unwatermarked portrait, press, event and journal photos."""
    original = ImageOps.exif_transpose(original)
    original.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
    if original.mode in ("RGBA", "LA", "P"):
        foreground = original.convert("RGBA")
        background = Image.new("RGBA", original.size, (246, 243, 235, 255))
        original = Image.alpha_composite(background, foreground).convert("RGB")
    return original.convert("RGB")

def protected_image(request, kind, rel):
    if request.method not in ("GET", "HEAD"):
        return HttpResponse(status=405)
    if kind == "original_images":
        # Originals never reach public visitors. Authenticated CMS editors alone can
        # inspect the pristine file while working on an artwork.
        if not (request.user.is_authenticated and request.user.is_staff):
            return HttpResponseForbidden("Original artwork files are private.")
        src = source_for(APP_MEDIA_ROOT / "original_images", rel)
        response = FileResponse(src.open("rb"), as_attachment=False)
        response["Cache-Control"] = "private, no-store, max-age=0"
        response["X-Robots-Tag"] = "noindex, noimageindex"
        response["X-Content-Type-Options"] = "nosniff"
        return response
    if kind not in ("images", "legacy"):
        raise Http404
    src = source_for(APP_MEDIA_ROOT / "images" if kind == "images" else LEGACY_ROOT, rel)
    if kind == "images":
        protected = is_artwork_rendition(rel)
        if protected is None:
            raise Http404
    else:
        protected = is_legacy_artwork(rel)
    signature = "|".join((VERSION, kind, "art" if protected else "editorial", rel,
                           str(src.stat().st_size), str(src.stat().st_mtime_ns)))
    cache_name = sha256(signature.encode()).hexdigest() + ".jpg"
    CACHE_ROOT.mkdir(mode=0o750, parents=True, exist_ok=True)
    cached = CACHE_ROOT / cache_name
    if not cached.is_file():
        tmp_name = None
        try:
            with Image.open(src) as image:
                # Pillow rejects dangerous compression bombs before pixel decoding.
                if image.width * image.height > 46_000_000:
                    raise ValueError("Image exceeds safe processing pixel count")
                stamped = apply_watermark(image) if protected else clean_editorial_preview(image)
                with tempfile.NamedTemporaryFile(mode="wb", dir=CACHE_ROOT, suffix=".jpg", delete=False) as tmp:
                    tmp_name = tmp.name
                    stamped.save(tmp, "JPEG", quality=75 if protected else 85,
                                 optimize=True, progressive=True,
                                 subsampling="4:2:0", exif=b"")
            os.chmod(tmp_name, 0o644)
            os.replace(tmp_name, cached)
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            log.warning("Artwork preview cannot be prepared (%s): %s", kind, type(exc).__name__)
            raise Http404 from exc
        finally:
            if tmp_name and os.path.exists(tmp_name):
                os.unlink(tmp_name)
    response = HttpResponse(content_type="image/jpeg")
    response["X-Accel-Redirect"] = "/__padiki_watermark_cache/" + cache_name
    response["Cache-Control"] = "public, max-age=3600"
    response["X-Content-Type-Options"] = "nosniff"
    # Search engines may index public photos and visibly watermarked previews.
    # Full-resolution original files always remain private.
    response["Content-Disposition"] = "inline"
    return response

def wagtail_media(request, kind, rel):
    return protected_image(request, kind, rel)

def legacy_image(request, rel):
    return protected_image(request, "legacy", rel)
