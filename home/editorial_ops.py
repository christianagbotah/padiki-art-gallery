"""Private, read-only Wagtail editorial field-presence review."""
import csv
from django.contrib.admin.views.decorators import staff_member_required
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import render
from django.urls import reverse
from django.utils.html import strip_tags
from django.views.decorators.http import require_GET
from .models import ArticlePage, EventPage

FOCUSES = (
    ("needs_attention", "Needs editorial review"),
    ("photo_only", "Photo-only archives"),
    ("undated_events", "Events without verified dates"),
    ("no_summary", "Stories missing summaries"),
    ("no_seo", "Entries missing SEO descriptions"),
    ("no_cover", "Entries without a cover image"),
    ("all", "All editorial records"),
)

def can_access(user):
    if not user.is_authenticated or not user.is_staff:
        return False
    if user.is_superuser or user.has_perm("home.change_articlepage") or user.has_perm("home.change_eventpage"):
        return True
    # Wagtail grants scoped Page permissions, not necessarily Django model permissions.
    pages = list(ArticlePage.objects.live().only("id", "path", "depth"))
    pages.extend(EventPage.objects.live().only("id", "path", "depth"))
    return any(page.permissions_for_user(user).can_edit() for page in pages)

def _safe_csv(value):
    raw = str(value or "").replace("\r", " ").replace("\n", " ").strip()
    return "'" + raw if raw.startswith(("=", "+", "-", "@")) else raw

def review_data(search="", focus="needs_attention"):
    search = (search or "").strip()[:100]
    focus = focus if focus in dict(FOCUSES) else "needs_attention"
    articles = ArticlePage.objects.live().public().select_related("featured_image").annotate(
        photo_count=Count("story_photos")
    ).order_by("-published_on", "-first_published_at", "-id")
    events = EventPage.objects.live().public().select_related("featured_image").order_by(
        "-first_published_at", "-id"
    )
    result = []
    totals = {
        "articles": 0, "photo_only": 0, "no_summary": 0,
        "no_cover": 0, "no_seo": 0, "events": 0, "undated_events": 0,
        "events_missing_summary": 0,
    }
    for article in articles:
        totals["articles"] += 1
        no_summary = not bool((article.summary or "").strip())
        no_body = not bool(strip_tags(article.body or "").strip())
        no_cover = not article.featured_image_id
        no_seo = not bool((article.search_description or "").strip())
        photo_only = no_summary and no_body and (not no_cover or article.photo_count > 0)
        if no_summary:
            totals["no_summary"] += 1
        if photo_only:
            totals["photo_only"] += 1
        if no_cover:
            totals["no_cover"] += 1
        if no_seo:
            totals["no_seo"] += 1
        flags = []
        if photo_only:
            flags.append("Original photo-only archive")
        elif no_summary:
            flags.append("No editor-written summary")
        if no_cover:
            flags.append("No cover photograph")
        if no_seo:
            flags.append("No SEO description")
        if no_body and not photo_only:
            flags.append("No article body")
        result.append({
            "kind": "article", "kind_label":article.get_editorial_kind_display(),
            "title":article.title, "published_on":article.published_on,
            "image":article.featured_image, "photo_count":article.photo_count,
            "flags":flags, "editor_url":reverse("wagtailadmin_pages:edit", args=[article.pk]),
            "public_url":article.url, "source_id":article.legacy_wp_id,
            "photo_only":photo_only, "no_summary":no_summary,
            "no_cover":no_cover, "no_seo":no_seo, "undated_event":False,
        })
    for event in events:
        totals["events"] += 1
        no_date = event.event_date is None
        no_summary = not bool((event.summary or "").strip())
        no_cover = not event.featured_image_id
        no_seo = not bool((event.search_description or "").strip())
        if no_date:
            totals["undated_events"] += 1
        if no_summary:
            totals["events_missing_summary"] += 1
        if no_cover:
            totals["no_cover"] += 1
        if no_seo:
            totals["no_seo"] += 1
        flags = []
        if no_date:
            flags.append("No verified event date")
        if no_summary:
            flags.append("No event summary")
        if no_cover:
            flags.append("No cover photograph")
        if no_seo:
            flags.append("No SEO description")
        result.append({
            "kind":"event", "kind_label":"Event record",
            "title":event.title, "published_on":event.event_date,
            "image":event.featured_image, "photo_count":0, "flags":flags,
            "editor_url":reverse("wagtailadmin_pages:edit", args=[event.pk]),
            "public_url":event.url, "source_id":event.legacy_wp_id,
            "photo_only":False, "no_summary":no_summary,
            "no_cover":no_cover, "no_seo":no_seo, "undated_event":no_date,
        })
    if search:
        term = search.casefold()
        result = [row for row in result if term in row["title"].casefold()
                  or term in row["kind_label"].casefold()
                  or term in str(row["source_id"] or "")]
    if focus == "needs_attention":
        result = [row for row in result if row["flags"]]
    elif focus == "photo_only":
        result = [row for row in result if row["photo_only"]]
    elif focus == "undated_events":
        result = [row for row in result if row["undated_event"]]
    elif focus == "no_summary":
        result = [row for row in result if row["kind"] == "article" and row["no_summary"]]
    elif focus == "no_cover":
        result = [row for row in result if row["no_cover"]]
    elif focus == "no_seo":
        result = [row for row in result if row["no_seo"]]
    return focus, search, totals, result

def _set_private(response):
    response["Cache-Control"] = "private, no-store, max-age=0"
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Pragma"] = "no-cache"
    return response

@require_GET
@staff_member_required(login_url="/admin/login/")
def editorial_desk(request):
    if not can_access(request.user):
        return HttpResponseForbidden("Editorial review permission required.")
    focus, search, totals, rows = review_data(
        request.GET.get("q", ""), request.GET.get("focus", "")
    )
    page = Paginator(rows, 15).get_page(request.GET.get("page"))
    response = render(request, "home/editorial_desk.html", {
        "items":page, "focus":focus, "search":search,
        "filter_options":FOCUSES, "totals":totals, "total_matching":len(rows),
    })
    return _set_private(response)

@require_GET
@staff_member_required(login_url="/admin/login/")
def editorial_export(request):
    if not can_access(request.user):
        return HttpResponseForbidden("Editorial review permission required.")
    focus, search, totals, rows = review_data(
        request.GET.get("q", ""), request.GET.get("focus", "")
    )
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="padiki-editorial-review.csv"'
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(("Kind", "Title", "Section", "Publication / event date",
                     "Has cover", "Gallery photos", "Has SEO description", "Review flags",
                     "Original WordPress ID", "Public URL", "Wagtail edit URL"))
    for row in rows:
        writer.writerow((
            row["kind"], _safe_csv(row["title"]), _safe_csv(row["kind_label"]),
            row["published_on"].isoformat() if row["published_on"] else "",
            "Yes" if row["image"] else "No", row["photo_count"],
            "No" if row["no_seo"] else "Yes",
            _safe_csv("; ".join(row["flags"])), row["source_id"] or "",
            "https://padikiartgallery.com" + (row["public_url"] or ""),
            "https://padikiartgallery.com" + row["editor_url"],
        ))
    return _set_private(response)
