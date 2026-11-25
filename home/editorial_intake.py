"""Human-verified journal and event metadata intake, saved only as Wagtail drafts.

No generated facts and no automatic publication. Signed, versioned previews and
per-page editorial permissions keep existing and unpublished work intact.
"""
import csv
import hashlib
import io
import re
import uuid

from django import forms
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core import signing
from django.db import transaction
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.html import strip_tags
from django.views.decorators.http import require_GET, require_http_methods
from wagtail.models import Page

from .editorial_ops import _set_private, _safe_csv, can_access
from .models import ArticlePage, EventPage

HEADERS = (
    "page_type", "page_id", "title", "record_version",
    "source_excerpt", "summary", "search_description",
)
FIELDS = ("summary", "search_description")
MAX_ROWS = 150
MAX_BYTES = 180_000
LIFETIME = 15 * 60
SALT = "padiki-human-verified-editorial-drafts-v1"


class InvalidEditorialDraft(Exception):
    pass


class UploadForm(forms.Form):
    file = forms.FileField()

    def clean_file(self):
        file = self.cleaned_data["file"]
        if file.size > MAX_BYTES:
            raise forms.ValidationError("CSV exceeds the 180 KB limit.")
        if not file.name.lower().endswith(".csv"):
            raise forms.ValidationError("Upload the CSV from this worksheet.")
        return file


def _version(page):
    fields = (
        page.pk, page.slug, page.latest_revision_id, page.live_revision_id,
        page.last_published_at, page.has_unpublished_changes,
    )
    return hashlib.sha256(":".join(str(value) for value in fields).encode()).hexdigest()[:24]


def _kind(page):
    return "article" if isinstance(page, ArticlePage) else "event"


def _may_edit(user, page):
    return user.is_authenticated and user.is_active and user.is_staff and (
        user.is_superuser or page.permissions_for_user(user).can_edit()
    )


def _read_rows(upload):
    if not upload or not upload.name.lower().endswith(".csv") or upload.size > MAX_BYTES:
        raise InvalidEditorialDraft("Choose a CSV exported from this worksheet (maximum 180 KB).")
    raw = upload.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise InvalidEditorialDraft("The uploaded CSV is too large.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InvalidEditorialDraft("Save the file as UTF-8 CSV.") from exc
    if "\x00" in text:
        raise InvalidEditorialDraft("Invalid character in CSV.")
    try:
        reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
        if reader.fieldnames != list(HEADERS):
            raise InvalidEditorialDraft("Column names differ from the template. Download a fresh CSV.")
        rows = []
        for row in reader:
            if len(rows) >= MAX_ROWS:
                raise InvalidEditorialDraft(f"Maximum {MAX_ROWS} editorial records per upload.")
            if None in row or any(value is None for value in row.values()):
                raise InvalidEditorialDraft("CSV row has missing or extra cells.")
            rows.append(row)
        return rows
    except csv.Error as exc:
        raise InvalidEditorialDraft("Invalid CSV formatting.") from exc


def _clean_copy(field, value):
    text = str(value or "").strip()
    if any(ord(ch) < 32 or ch in "<>" for ch in text):
        raise InvalidEditorialDraft(f"{field}: single-line plain text only (no HTML or control characters).")
    if not text:
        return ""
    if field == "summary" and not 30 <= len(text) <= 600:
        raise InvalidEditorialDraft("Summary must be 30–600 characters when provided.")
    if field == "search_description" and not 50 <= len(text) <= 160:
        raise InvalidEditorialDraft("SEO description must be 50–160 characters when provided.")
    if re.match(r"^https?://\S+$", text, re.I):
        raise InvalidEditorialDraft(f"{field}: write original factual copy, not a URL.")
    return text


def _plan(rows, user, *, lock=False):
    if not rows:
        raise InvalidEditorialDraft("No rows found in the CSV.")
    if len(rows) > MAX_ROWS:
        raise InvalidEditorialDraft(f"Maximum {MAX_ROWS} rows.")
    seen = set()
    proposed = []
    signed_rows = []
    for line, row in enumerate(rows, 2):
        try:
            page_id = int(str(row.get("page_id", "")))
        except (ValueError, TypeError) as exc:
            raise InvalidEditorialDraft(f"Row {line}: invalid Wagtail page ID.") from exc
        if page_id <= 0 or page_id in seen:
            raise InvalidEditorialDraft(f"Row {line}: duplicate or invalid page ID.")
        seen.add(page_id)
        base = Page.objects
        if lock:
            base = base.select_for_update()
        page_base = base.filter(pk=page_id, live=True).first()
        if not page_base:
            raise InvalidEditorialDraft(f"Row {line}: published page no longer exists.")
        page = page_base.specific
        if not isinstance(page, (ArticlePage, EventPage)):
            raise InvalidEditorialDraft(f"Row {line}: only journal and event pages can be updated.")
        if not page.get_view_restrictions().count() == 0:
            raise InvalidEditorialDraft(f"Row {line}: restricted page requires individual review.")
        if not _may_edit(user, page):
            raise InvalidEditorialDraft(f"Row {line}: you cannot edit this page.")
        if page.has_unpublished_changes:
            raise InvalidEditorialDraft(f"Row {line}: '{page.title}' has unpublished edits. Finish those in Wagtail first.")
        if (_kind(page) != row.get("page_type") or
                _safe_csv(page.title) != str(row.get("title")) or
                _version(page) != row.get("record_version")):
            raise InvalidEditorialDraft(
                f"Row {line}: '{page.title}' changed in Wagtail. Download a fresh worksheet."
            )
        changes = {}
        for field in FIELDS:
            existing = (getattr(page, field, "") or "").strip()
            value = str(row.get(field, ""))
            # The generated template escapes Excel formula-shaped content.
            if existing and existing.lstrip().startswith(("=", "+", "-", "@")):
                if value == "'" + existing:
                    value = existing
            candidate = _clean_copy(field, value)
            if existing and candidate and candidate != existing:
                raise InvalidEditorialDraft(
                    f"Row {line}: {field} already has different content. Edit it directly in Wagtail."
                )
            if candidate and not existing:
                changes[field] = candidate
        if changes:
            proposed.append({"page": page, "changes": changes})
            signed_rows.append({key: row[key] for key in HEADERS})
    return proposed, signed_rows


def _quick_worklist(user):
    """Human-editor-only unpublished-draft queue; no source content inferred."""
    pages = list(ArticlePage.objects.live().public().order_by("pk")[:MAX_ROWS])
    pages.extend(EventPage.objects.live().public().order_by("pk")[:MAX_ROWS])
    ready = []
    for page in pages:
        if (page.has_unpublished_changes or
                page.get_view_restrictions().exists() or not _may_edit(user, page)):
            continue
        missing_summary = not bool((page.summary or "").strip())
        missing_seo = not bool((page.search_description or "").strip())
        if not (missing_summary or missing_seo):
            continue
        source = " ".join(strip_tags(page.body or "").split())[:350]
        ready.append({
            "page":page, "kind":_kind(page),
            "record_version":_version(page),
            "missing_summary":missing_summary,
            "missing_seo":missing_seo,
            "source_excerpt":source,
            "missing_count":int(missing_summary) + int(missing_seo),
        })
    return ready[:MAX_ROWS]


def _render(request, **kwargs):
    context = {"form": UploadForm(), "quick_rows": _quick_worklist(request.user)}
    context.update(kwargs)
    response = render(request, "home/editorial_intake.html", context)
    return _set_private(response)


@require_GET
@staff_member_required(login_url="/admin/login/")
def editorial_intake_template(request):
    if not can_access(request.user):
        return HttpResponseForbidden("Editorial permission required.")
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="padiki-editorial-verified-worksheet.csv"'
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(HEADERS)
    pages = list(ArticlePage.objects.live().public().order_by("pk")[:MAX_ROWS])
    pages += list(EventPage.objects.live().public().order_by("pk")[:MAX_ROWS - len(pages)])
    for page in pages:
        if not _may_edit(request.user, page) or page.has_unpublished_changes:
            continue
        source = strip_tags(page.body or "").strip()
        source_excerpt = _safe_csv(" ".join(source.split())[:350])
        writer.writerow((
            _kind(page), page.pk, _safe_csv(page.title), _version(page),
            source_excerpt,
            _safe_csv(page.summary or ""),
            _safe_csv(page.search_description or ""),
        ))
    return _set_private(response)


@require_http_methods(["GET", "POST"])
@staff_member_required(login_url="/admin/login/")
def editorial_intake(request):
    if not can_access(request.user):
        return HttpResponseForbidden("Editorial permission required.")
    if request.method == "GET":
        return _render(request)
    mode = request.POST.get("mode")
    if mode in ("preview", "quick_preview"):
        if mode == "preview":
            form = UploadForm(request.POST, request.FILES)
            if not form.is_valid():
                return _render(request, error="Choose a valid UTF-8 CSV worksheet.")
            try:
                rows = _read_rows(form.cleaned_data["file"])
            except InvalidEditorialDraft as exc:
                return _render(request, error=str(exc))
        else:
            # The page identity/title/source come from Wagtail, not a browser
            # post. Version and per-page permissions are rechecked by _plan.
            try:
                page_id = int(request.POST.get("page_id", ""))
            except (ValueError, TypeError):
                return _render(request, error="Select a valid journal or event page.")
            base = Page.objects.filter(pk=page_id, live=True).first() if page_id > 0 else None
            page = base.specific if base else None
            if not isinstance(page, (ArticlePage, EventPage)):
                return _render(request, error="Only published journal and event pages can be reviewed.")
            rows = [{
                "page_type":_kind(page),
                "page_id":str(page.pk),
                "title":_safe_csv(page.title),
                "record_version":request.POST.get("record_version", ""),
                "source_excerpt":"",
                "summary":request.POST.get("summary", ""),
                "search_description":request.POST.get("search_description", ""),
            }]
        try:
            proposed, signed = _plan(rows, request.user)
            if not proposed:
                return _render(request, notice="No new fields were supplied. Nothing changed.")
            token = signing.dumps(
                {"user_id":request.user.pk, "nonce":str(uuid.uuid4()), "rows":signed},
                salt=SALT, compress=True,
            )
            return _render(request, changes=proposed, token=token)
        except InvalidEditorialDraft as exc:
            return _render(request, error=str(exc))
    if mode != "apply":
        return _render(request, error="Unrecognised action.")
    if request.POST.get("verified") != "yes" or request.POST.get("confirmation") != "SAVE EDITORIAL DRAFTS":
        return _render(request, error="Confirm the verified sources and type SAVE EDITORIAL DRAFTS.")
    try:
        data = signing.loads(request.POST.get("token", ""), salt=SALT, max_age=LIFETIME)
        if data.get("user_id") != request.user.pk:
            raise InvalidEditorialDraft("Preview belongs to another editor.")
        if not isinstance(data.get("rows"), list):
            raise InvalidEditorialDraft("Invalid preview content.")
        with transaction.atomic():
            proposed, _ = _plan(data["rows"], request.user, lock=True)
            if not proposed:
                raise InvalidEditorialDraft("No pending verified edits remain.")
            for record in proposed:
                page = record["page"]
                for field, value in record["changes"].items():
                    setattr(page, field, value)
                page.save_revision(user=request.user)
    except signing.BadSignature:
        return _render(request, error="Preview expired or was altered; return to the worksheet and preview again.")
    except (InvalidEditorialDraft, ValueError) as exc:
        return _render(request, error=str(exc))
    messages.success(
        request,
        f"Saved {len(proposed)} verified editorial draft(s). Review and publish each one in Wagtail; the public site was not changed.",
    )
    return redirect(reverse("editorial_desk"))
