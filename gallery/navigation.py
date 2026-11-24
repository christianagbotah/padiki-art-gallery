"""One source of truth for desktop/mobile active navigation.

This is intentionally path-based: Wagtail article/event pages are nested under
their index URL, whereas artwork pages use a separate `/artwork/<slug>/` route.
Use full slash-delimited prefixes so unrelated paths cannot match by accident.
No database lookups, cookies, provider calls, or client-side timing involved.
"""

SECTION_PREFIXES = (
    ("finance", ("/ops/finance/", "/ops/insights/", "/ops/refund/",
                 "/ops/confirm/", "/ops/cancel/", "/ops/delivery-quote/",
                 "/ops/fulfilment/")),
    ("launch", ("/ops/readiness/", "/ops/editorial/")),
    ("catalogue", ("/ops/catalogue/", "/ops/certificate/")),
    ("enquiries", ("/ops/enquiries/",)),
    ("viewings", ("/ops/viewings/", "/viewing/")),
    ("commission", ("/ops/commissions/", "/commission/")),
    ("artworks", ("/artworks/", "/artwork/", "/preview-on-wall/",
                  "/art-finder/", "/verify-artwork/")),
    ("shop", ("/shop/",)),
    ("collections", ("/collections/",)),
    ("exhibitions", ("/exhibitions/",)),
    ("about", ("/about/",)),
    ("journal", ("/journal/",)),
    ("events", ("/events/",)),
    ("contact", ("/contact/",)),
    ("collector", ("/collector/",)),
    ("bag", ("/cart/", "/checkout/", "/order/", "/payments/")),
)


def active_section(path):
    """Return the matching primary navigation section, or an empty string."""
    path = str(path or "/")
    if path == "/":
        return "home"
    for section, prefixes in SECTION_PREFIXES:
        if any(path == prefix[:-1] or path.startswith(prefix) for prefix in prefixes):
            return section
    return ""


def mobile_dock_section(path, section=None):
    """Highlight only a mobile shortcut relevant to this route."""
    section = section if section is not None else active_section(path)
    if section == "home":
        return "home"
    if section in ("artworks", "shop", "collections", "exhibitions"):
        return "explore"
    if str(path or "").startswith("/collector/saved"):
        return "saved"
    if section == "viewings":
        return "visit"
    if section == "bag":
        return "bag"
    return ""


def navigation_context(request):
    section = active_section(request.path_info)
    return {"nav_section": section,
            "nav_dock_section": mobile_dock_section(request.path_info, section)}
