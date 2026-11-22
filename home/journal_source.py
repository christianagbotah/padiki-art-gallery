"""Conservative recovery of original WordPress journal text and image paths.

Never trusts a remote image URL or fabricates captions, dates or editorial prose.
Uses only upload files physically present in Padiki's read-only legacy media tree.
"""
import html
import re
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit
from pathlib import PurePosixPath

_STRIP_NON_ARTICLE = re.compile(
    r"<(style|script|noscript)\b[^>]*>.*?</\1\s*>", re.I | re.S
)
_ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
_ALLOWED_HOSTS = {"padikiartgallery.com", "www.padikiartgallery.com"}
_ALLOWED_CDN = {"i0.wp.com", "i1.wp.com", "i2.wp.com", "i3.wp.com"}


def without_embedded_styles(markup):
    """Remove WordPress/Elementor styles and scripts, including their content."""
    return _STRIP_NON_ARTICLE.sub("", markup or "")


def media_upload_path(url):
    """Accept only an image path owned by the original Padiki WordPress media host."""
    if not url or len(url) > 2200:
        return None
    try:
        parsed = urlsplit(html.unescape(url).strip())
        hostname = (parsed.hostname or "").lower()
        if parsed.scheme and parsed.scheme not in {"http", "https"}:
            return None
        if hostname and hostname not in (_ALLOWED_HOSTS | _ALLOWED_CDN):
            return None
        if not hostname and parsed.netloc:
            return None
        path = unquote(parsed.path)
        if hostname in _ALLOWED_CDN:
            if not path.startswith("/www.padikiartgallery.com/wp-content/uploads/"):
                return None
        elif not path.startswith("/wp-content/uploads/"):
            return None
        rel = path.split("/wp-content/uploads/", 1)[1]
        segments = PurePosixPath(rel).parts
        if not rel or any(part in ("..", ".") for part in segments) or chr(92) in rel:
            return None
        if PurePosixPath(rel).suffix.lower() not in _ALLOWED_EXTENSIONS:
            return None
        return rel
    except ValueError:
        return None


class _OriginalMediaParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.urls = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            url = attrs.get("href")
        elif tag in ("img", "amp-img"):
            url = attrs.get("data-url") or attrs.get("src")
        else:
            return
        item = media_upload_path(url)
        if item and item not in self.urls:
            self.urls.append(item)


def extract_original_media(markup):
    parser = _OriginalMediaParser()
    parser.feed(markup or "")
    parser.close()
    return parser.urls
