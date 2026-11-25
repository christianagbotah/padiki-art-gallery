#!/usr/bin/env python3
"""Build a shareable, artwork-free Padiki brand preview from the official logo.

Use only the owner's existing Padiki brand mark. No unlicensed paintings,
photographs, visitor details, or private originals are used in this file.
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[1]
BRAND = ROOT / "padiki/static/brand"
OUT = BRAND / "padiki-social.jpg"
W, H = 1200, 630

def font(family, size):
    locations = {
        "serif": (
            "/usr/share/fonts/truetype/liberation2/LiberationSerif-Regular.ttf",
            "/usr/share/fonts/liberation-serif/LiberationSerif-Regular.ttf",
            "/usr/share/fonts/dejavu/DejaVuSerif.ttf",
        ),
        "sans": (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/dejavu/DejaVuSans.ttf",
        ),
    }
    for name in locations[family]:
        if Path(name).exists():
            return ImageFont.truetype(name, size)
    return ImageFont.load_default()

def main():
    img = Image.new("RGB", (W, H), "#171714")
    draw = ImageDraw.Draw(img)
    # Restrained heritage framing: fine gold trim and subtle edge accents.
    draw.rounded_rectangle((37, 37, W - 38, H - 38),
                           radius=14, outline="#766448", width=2)
    draw.line((76, 84, 160, 84), fill="#C7A46A", width=5)
    draw.line((W - 160, H - 84, W - 76, H - 84),
              fill="#C7A46A", width=5)
    # The original brand art is placed on a clean, warm card so black marks
    # remain legible. No painting is made available as an unprotected original.
    draw.rounded_rectangle((88, 144, 402, 466), radius=18, fill="#F5F0E7")
    logo = Image.open(BRAND / "padiki-logo.png").convert("RGBA")
    logo.thumbnail((252, 248), Image.Resampling.LANCZOS)
    x = 245 - logo.width // 2
    y = 305 - logo.height // 2
    img.paste(logo, (x, y), logo)
    ivory = "#F7F1E4"
    gold = "#C7A46A"
    draw.text((466, 178), "PADIKI", font=font("serif", 95), fill=ivory,
              stroke_width=0)
    draw.text((470, 294), "A R T   G A L L E R Y",
              font=font("sans", 22), fill=gold)
    draw.line((470, 350, 1046, 350), fill="#67573F", width=2)
    draw.text((470, 375), "Original African art.", font=font("serif", 39),
              fill=ivory)
    draw.text((470, 431), "Stories without borders.", font=font("serif", 37),
              fill=ivory)
    draw.text((471, 513), "ACCRA, GHANA  •  PADIKIARTGALLERY.COM",
              font=font("sans", 15), fill=gold)
    img.save(OUT, "JPEG", quality=88, optimize=True, subsampling=0)
    print(f"Built {OUT.name}: {W}×{H}, {OUT.stat().st_size} bytes")

if __name__ == "__main__":
    main()
