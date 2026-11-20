"""Refresh imported editorial page markup without WordPress/Elementor CSS."""
import json
import re
from pathlib import Path
from django.utils.html import strip_tags
from django.utils.html import escape
from home.models import StandardPage

source = {p["slug"]:p for p in json.loads(Path("var/legacy/pages.json").read_text())}
for old,new in [("company-profile","about"),("meet-padiki","meet-padiki"),
                ("privacy-policy","privacy-policy"),("tales-and-brushstrokes","tales-and-brushstrokes")]:
    obj = StandardPage.objects.filter(slug=new).first()
    if not obj or old not in source:
        continue
    original=source[old].get("content") or ""
    original=re.sub(r"<(style|script)\b[^>]*>.*?</\1>", "", original, flags=re.I|re.S)
    original=re.sub(r"<!--.*?-->", "", original, flags=re.S)
    original=re.sub(r"\[[^\]]{0,150}\]", "", original)
    original=re.sub(r"<br\s*/?>", "\n", original, flags=re.I)
    original=re.sub(r"</(?:p|div|h[1-6]|li|section|article)>", "\n", original, flags=re.I)
    lines = [re.sub(r"\s+", " ",strip_tags(line)).strip() for line in original.splitlines()]
    lines = [line for line in lines if line and len(line)<10000 and not line.startswith(".elementor-")]
    if lines:
        content="".join("<p>"+escape(line)+"</p>" for line in lines)
        obj.body = content[:50000]
        obj.save_revision().publish()
        print("cleaned",new,len(content),"chars", len(lines),"paragraphs")
