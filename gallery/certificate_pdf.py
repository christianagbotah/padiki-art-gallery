"""Generates a single-page premium PDF certificate, with a protected artwork preview.

The document contains NO buyer PII and NO full resolution original painting.
Public QR points to a read-only verification page.
"""
from io import BytesIO
from pathlib import Path
from PIL import Image
import qrcode
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from django.urls import reverse
from django.conf import settings
from django.utils.timezone import localtime
from .protected_media import apply_watermark

_FONT_ROOT = Path("/usr/share/fonts")
_SERIF = _FONT_ROOT / "liberation-serif" / "LiberationSerif-Regular.ttf"
_SERIF_BOLD = _FONT_ROOT / "liberation-serif" / "LiberationSerif-Bold.ttf"
_SANS = _FONT_ROOT / "dejavu-sans-fonts" / "DejaVuSans.ttf"
if _SERIF.exists():
    pdfmetrics.registerFont(TTFont("PadikiSerif", str(_SERIF)))
    pdfmetrics.registerFont(TTFont("PadikiSerifBold", str(_SERIF_BOLD)))
if _SANS.exists():
    pdfmetrics.registerFont(TTFont("PadikiSans", str(_SANS)))

SERIF = "PadikiSerif" if _SERIF.exists() else "Times-Roman"
SERIF_BOLD = "PadikiSerifBold" if _SERIF_BOLD.exists() else "Times-Bold"
SANS = "PadikiSans" if _SANS.exists() else "Helvetica"


def create_certificate_pdf(cert):
    buffer = BytesIO()
    width, height = A4
    c = canvas.Canvas(buffer, pagesize=A4, pageCompression=1)
    c.setTitle("Padiki Art Gallery - Certificate " + cert.reference)
    c.setAuthor("Padiki Art Gallery")
    c.setSubject("Gallery-issued certificate of authenticity for " + cert.title_snapshot)

    cream = HexColor("#F8F5EE")
    dark = HexColor("#1B221D")
    gold = HexColor("#A48652")
    grey = HexColor("#716D65")
    c.setFillColor(cream)
    c.rect(0, 0, width, height, stroke=0, fill=1)
    c.setStrokeColor(gold)
    c.setLineWidth(1.2)
    c.rect(25, 25, width-50, height-50, stroke=1, fill=0)
    c.setLineWidth(.35)
    c.rect(32, 32, width-64, height-64, stroke=1, fill=0)
    c.setFillColor(dark)
    c.setFont(SERIF_BOLD, 30)
    c.drawCentredString(width/2, height-102, "PADIKI")
    c.setFont(SANS, 9.4)
    c.setFillColor(gold)
    c.drawCentredString(width/2, height-124, "A R T   G A L L E R Y     ·     A C C R A")
    c.setStrokeColor(gold)
    c.line(90, height-140, width-90, height-140)
    c.setFillColor(dark)
    c.setFont(SERIF, 25)
    c.drawCentredString(width/2, height-189, "Certificate of Authenticity")
    c.setFillColor(grey)
    c.setFont(SANS, 9)
    c.drawCentredString(width/2, height-207, "A GALLERY-ISSUED RECORD OF AN ORIGINAL ARTWORK")

    photo_top = height - 235
    photo_height = 235
    photo_width = 330
    left = (width-photo_width)/2
    try:
        rendition = cert.artwork.image.get_rendition("width-650")
        with rendition.file.open("rb") as fd:
            image = Image.open(fd)
            protected = apply_watermark(image)
            protected.thumbnail((850, 650))
            photo_buffer = BytesIO()
            protected.save(photo_buffer, format="JPEG", quality=75)
            photo_buffer.seek(0)
            iw, ih = protected.size
            scale = min(photo_width/iw, photo_height/ih)
            render_w, render_h = iw*scale, ih*scale
            c.drawImage(ImageReader(photo_buffer), (width-render_w)/2,
                        photo_top-render_h, render_w, render_h, mask="auto")
    except (OSError, ValueError):
        c.setStrokeColor(gold)
        c.rect(left, photo_top-photo_height, photo_width, photo_height, stroke=1,fill=0)
        c.setFont(SERIF, 20)
        c.setFillColor(grey)
        c.drawCentredString(width/2, photo_top-120, "Original artwork")
    c.setStrokeColor(HexColor("#D4C7AC"))
    c.line(76, 319, width-76, 319)
    rows = [
        ("ARTWORK", cert.title_snapshot),
        ("ARTIST", cert.artist_snapshot),
        ("MEDIUM", cert.medium_snapshot),
        ("DIMENSIONS", cert.dimensions_snapshot),
        ("YEAR", cert.year_snapshot or "Not recorded"),
        ("GALLERY REFERENCE", cert.sku_snapshot or "Not assigned"),
    ]
    start_y = 298
    for idx, (label, value) in enumerate(rows):
        y = start_y - idx*26
        c.setFillColor(grey)
        c.setFont(SANS, 8)
        c.drawString(74, y, label)
        c.setFillColor(dark)
        c.setFont(SERIF, 13)
        val = str(value)
        while pdfmetrics.stringWidth(val, SERIF, 13) > 320 and len(val) > 15:
            val = val[:-4].rstrip() + "..."
        c.drawString(210, y-1, val)

    c.setStrokeColor(gold)
    c.line(74, 135, width-74, 135)
    c.setFillColor(grey)
    c.setFont(SANS, 8.6)
    c.drawString(74, 116, "CERTIFICATE NO.")
    c.setFillColor(dark)
    c.setFont(SERIF_BOLD, 12.5)
    c.drawString(74, 100, cert.reference)
    c.setFillColor(grey)
    c.setFont(SANS, 8)
    c.drawString(74, 78, "Issued: " + localtime(cert.issued_at).strftime("%d %B %Y"))
    verify_url = (
        settings.WAGTAILADMIN_BASE_URL.rstrip("/") +
        reverse("verify_certificate", kwargs={"verification_id": cert.verification_id})
    )
    qr = qrcode.make(verify_url).get_image().convert("RGB")
    c.drawImage(ImageReader(qr), width-161, 52, width=91, height=91)
    c.setFont(SANS, 6.5)
    c.setFillColor(grey)
    c.drawCentredString(width-116, 44, "SCAN TO VERIFY")
    c.setFillColor(grey)
    c.setFont(SANS, 7.5)
    c.drawCentredString(width/2, 35, "Verification confirms the gallery record; reproduction rights are not conveyed.")
    c.showPage()
    c.save()
    buffer.seek(0)
    return buffer
