"""Restricted, two-step bulk intake for VERIFIED missing artwork content only.

CSV is bounded, previewed and signed; commits revalidate database versions under
row locks. No prices, inventory, images, editions, artist identity or orders.
"""
import csv
import hashlib
import io
import re
import uuid
from datetime import date
from django import forms
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import permission_required
from django.core import signing
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods
from .catalogue_quality import _safe_csv
from .models import Artwork, ArtworkContentChange, ArtworkContentImport

HEADERS = (
    "artwork_slug", "artwork_title", "artwork_code", "record_version",
    "description", "medium", "dimensions", "year",
)
FIELDS = ("description", "medium", "dimensions", "year")
MAX_FILE_BYTES = 180_000
MAX_ROWS = 200
PREVIEW_LIFETIME_SECONDS = 900
SIGN_SALT = "padiki-verified-artwork-intake-v1"


class InvalidIntake(Exception):
    pass


def _version(artwork):
    return hashlib.sha256(
        f"{artwork.pk}:{artwork.slug}:{artwork.updated_at.isoformat()}".encode()
    ).hexdigest()[:24]


def _validate_content(field, value):
    value = value.strip()
    max_length = {
        "description": 3000, "medium": 180, "dimensions": 180, "year": 10,
    }[field]
    if len(value) > max_length:
        raise InvalidIntake(f"{field}: maximum {max_length} characters.")
    if not value:
        return value
    if any(ord(char) < 32 and char not in "\n\t" for char in value):
        raise InvalidIntake(f"{field}: control characters are not allowed.")
    if field in ("medium", "dimensions", "year") and ("\n" in value or "\t" in value):
        raise InvalidIntake(f"{field}: enter a single line.")
    if field == "dimensions":
        if not re.search(r"\d", value) or not re.search(r"\b(?:cm|mm|inches|inch|in)\b", value, re.I):
            raise InvalidIntake("dimensions: provide a measured value with cm, mm or inches.")
    if field == "year":
        fmt = r"(?:c\.\s?)?(?:\d{4})(?:[-–]\d{4})?"
        if not re.fullmatch(fmt, value, re.I):
            raise InvalidIntake("year: use YYYY, c. YYYY or YYYY-YYYY.")
        dates = [int(n) for n in re.findall(r"\d{4}", value)]
        if min(dates) < 1500 or max(dates) > date.today().year + 1 or dates != sorted(dates):
            raise InvalidIntake("year: enter a plausible, verified creation year or period.")
    return value


def _plan(raw_items, lock=False):
    """Validate *all* rows before any write; caller holds atomic transaction on apply."""
    if not raw_items:
        raise InvalidIntake("No artwork rows were provided.")
    if len(raw_items) > MAX_ROWS:
        raise InvalidIntake(f"Maximum {MAX_ROWS} artwork rows per upload.")
    seen = set()
    candidates = []
    all_changes = []
    for idx, entry in enumerate(raw_items, 2):
        slug = str(entry.get("artwork_slug", "")).strip()
        version = str(entry.get("record_version", "")).strip()
        if not slug or slug in seen:
            raise InvalidIntake(f"Row {idx}: empty or duplicate artwork slug.")
        seen.add(slug)
        query = Artwork.objects
        if lock:
            query = query.select_for_update()
        artwork = query.filter(slug=slug).first()
        if not artwork:
            raise InvalidIntake(f"Row {idx}: artwork '{slug}' was not found.")
        if version != _version(artwork):
            raise InvalidIntake(
                f"Row {idx}: '{artwork.title}' changed in Wagtail after this CSV was exported. "
                "Download a fresh template and review your changes again."
            )
        changes = {}
        proposals = entry.get("fields", {})
        if not isinstance(proposals, dict) or set(proposals) != set(FIELDS):
            raise InvalidIntake(f"Row {idx}: unexpected editable columns.")
        for field in FIELDS:
            current = getattr(artwork, field, "") or ""
            current_present = bool(current.strip())
            raw_value = str(proposals.get(field, ""))
            # Excel-safe exported values may carry a protective apostrophe.
            if current and current.lstrip().startswith(("=", "+", "-", "@")) \
                    and raw_value == "'" + current:
                raw_value = current
            candidate = _validate_content(field, raw_value)
            if candidate and current_present and candidate != current:
                raise InvalidIntake(
                    f"Row {idx}: {field} already has a different value. "
                    "Update existing facts directly in the Wagtail editor."
                )
            if candidate and not current_present:
                changes[field] = candidate
        if changes:
            candidates.append({"artwork": artwork, "changes": changes})
            all_changes.append({
                "artwork_slug": artwork.slug,
                "record_version": version,
                "fields": {field: str(proposals.get(field, "")) for field in FIELDS},
            })
    return candidates, all_changes


def _safe_template_text(value):
    """Keep multiline content intact while preventing spreadsheet formula execution."""
    text = str(value if value is not None else "")
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def _csv_rows(upload):
    if not upload or not upload.name.lower().endswith(".csv"):
        raise InvalidIntake("Choose a UTF-8 .csv file exported from this page.")
    if upload.size > MAX_FILE_BYTES:
        raise InvalidIntake("CSV is too large; maximum 180 KB.")
    raw = upload.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise InvalidIntake("CSV is too large; maximum 180 KB.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InvalidIntake("Save the worksheet as UTF-8 CSV before uploading.") from exc
    if "\x00" in text:
        raise InvalidIntake("Null bytes are not permitted in CSV files.")
    try:
        csv_reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
        if csv_reader.fieldnames != list(HEADERS):
            raise InvalidIntake("CSV headers changed. Download a new template without renaming columns.")
        rows = []
        for row in csv_reader:
            if len(rows) >= MAX_ROWS:
                raise InvalidIntake(f"Maximum {MAX_ROWS} rows per upload.")
            if None in row or any(value is None for value in row.values()):
                raise InvalidIntake("CSV row has missing or extra columns.")
            rows.append({
                "artwork_slug": row["artwork_slug"],
                "record_version": row["record_version"],
                "fields": {field: row[field] for field in FIELDS},
            })
        return rows
    except csv.Error as exc:
        raise InvalidIntake("Invalid CSV formatting. Export again in UTF-8 CSV format.") from exc


class PreviewForm(forms.Form):
    file = forms.FileField()
    def clean_file(self):
        upload = self.cleaned_data["file"]
        if upload.size > MAX_FILE_BYTES:
            raise forms.ValidationError("File exceeds the 180 KB limit.")
        return upload


def _render(request, **context):
    context["recent_batches"] = ArtworkContentImport.objects.select_related("actor").order_by("-created_at")[:8]
    # This is an editor's task queue, not a claim that missing facts are known.
    # Restrict quick entry to sale-listed works with at least one absent field.
    quick_artworks = []
    for artwork in Artwork.objects.filter(for_sale=True).select_related(
        "image"
    ).order_by("title", "pk")[:MAX_ROWS]:
        missing = {
            field: not bool((getattr(artwork, field) or "").strip())
            for field in FIELDS
        }
        if any(missing.values()):
            quick_artworks.append({
                "artwork": artwork,
                "missing": missing,
                "count": sum(missing.values()),
                "record_version": _version(artwork),
            })
    context["quick_artworks"] = quick_artworks
    response = render(request, "gallery/catalogue_intake.html", context)
    response["Cache-Control"] = "private, no-store"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@require_GET
@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_artwork", raise_exception=True)
def download_template(request):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="padiki-verified-artwork-intake.csv"'
    response["Cache-Control"] = "private, no-store"
    response["X-Robots-Tag"] = "noindex, nofollow"
    response.write("\ufeff")
    writer = csv.writer(response)
    writer.writerow(HEADERS)
    for item in Artwork.objects.order_by("title", "pk")[:MAX_ROWS]:
        writer.writerow([
            item.slug, _safe_csv(item.title), _safe_csv(item.sku),
            _version(item),
            *(_safe_template_text(getattr(item, field)) for field in FIELDS),
        ])
    return response


@require_http_methods(["GET", "POST"])
@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_artwork", raise_exception=True)
def catalogue_intake(request):
    if request.method == "GET":
        return _render(request, preview_form=PreviewForm())

    mode = request.POST.get("mode")
    if mode in ("preview", "quick_preview"):
        if mode == "preview":
            form = PreviewForm(request.POST, request.FILES)
            if not form.is_valid():
                return _render(request, preview_form=form, error="Select a valid CSV file.")
            try:
                rows = _csv_rows(form.cleaned_data["file"])
            except InvalidIntake as exc:
                return _render(request, preview_form=PreviewForm(), error=str(exc))
        else:
            # Use the same versioned, locked, audit-capable intake pipeline.
            # Browser entry cannot alter images, artists, stock or sale prices.
            rows = [{
                "artwork_slug": request.POST.get("artwork_slug", ""),
                "record_version": request.POST.get("record_version", ""),
                "fields": {field: request.POST.get(field, "") for field in FIELDS},
            }]
        try:
            proposed, signed_rows = _plan(rows)
        except InvalidIntake as exc:
            return _render(request, preview_form=PreviewForm(), error=str(exc))
        if not proposed:
            return _render(
                request, preview_form=PreviewForm(),
                notice="No new information to apply. Existing field values were left untouched."
            )
        token = signing.dumps({
            "user_id": request.user.pk,
            "batch_uuid": str(uuid.uuid4()),
            "rows": signed_rows,
        }, salt=SIGN_SALT, compress=True)
        return _render(request, preview_form=PreviewForm(), changes=proposed, token=token)

    if mode != "apply":
        return _render(request, preview_form=PreviewForm(), error="Unrecognised action.")
    if not request.POST.get("verified") or request.POST.get("confirmation") != "APPLY VERIFIED CONTENT":
        return _render(
            request, preview_form=PreviewForm(),
            error="Tick the verification declaration and type APPLY VERIFIED CONTENT."
        )
    try:
        data = signing.loads(
            request.POST.get("token", ""), salt=SIGN_SALT,
            max_age=PREVIEW_LIFETIME_SECONDS,
        )
        if data.get("user_id") != request.user.pk:
            raise InvalidIntake("This preview belongs to a different staff account.")
        batch_id = uuid.UUID(str(data["batch_uuid"]))
        rows = data["rows"]
        if not isinstance(rows, list):
            raise InvalidIntake("Malformed preview.")
        with transaction.atomic():
            if ArtworkContentImport.objects.filter(batch_uuid=batch_id).exists():
                raise InvalidIntake("This preview was already applied. No duplicate changes were made.")
            plan, _ = _plan(rows, lock=True)
            if not plan:
                raise InvalidIntake("There are no new verified details to save.")
            batch = ArtworkContentImport.objects.create(
                batch_uuid=batch_id, actor=request.user, record_count=len(plan)
            )
            for entry in plan:
                art = entry["artwork"]
                new_values = entry["changes"]
                before = {key: getattr(art, key) or "" for key in new_values}
                for key, value in new_values.items():
                    setattr(art, key, value)
                art.save(update_fields=[*new_values.keys(), "updated_at"])
                ArtworkContentChange.objects.create(
                    batch=batch, artwork=art, artwork_slug=art.slug,
                    before=before, after=new_values,
                )
    except signing.BadSignature:
        return _render(
            request, preview_form=PreviewForm(),
            error="The preview has expired or been altered. Upload the CSV again."
        )
    except (InvalidIntake, ValueError, KeyError, TypeError) as exc:
        return _render(request, preview_form=PreviewForm(), error=str(exc))
    except IntegrityError:
        return _render(
            request, preview_form=PreviewForm(),
            error="The preview was already applied or another change conflicted. Export again."
        )
    messages.success(request, f"Saved verified details for {len(plan)} artwork(s). Audit recorded.")
    return redirect("catalogue_intake")


@require_GET
@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_artwork", raise_exception=True)
def intake_history(request):
    batches = ArtworkContentImport.objects.select_related("actor").prefetch_related("changes").order_by("-created_at")[:100]
    response = render(request, "gallery/catalogue_intake_history.html", {"batches": batches})
    response["Cache-Control"] = "private, no-store"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
