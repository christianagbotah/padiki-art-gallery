"""Staff-only production launch readiness checks.

Observational only: never sends SMS, emails, payments or refunds, never
rewrites artwork history, and never discloses credential values to HTML.
"""
import json
from datetime import timedelta, datetime, timezone as datetime_timezone
from pathlib import Path

from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import permission_required
from django.db.models import Q
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET
from wagtail.models import Page

from home.models import ArticlePage, EventPage
from .models import Artwork, Order, Enquiry, PaymentAttempt, RefundRequest, TransactionalSMS, PaymentStockIncident
from .order_amounts import has_verified_checkout_payment
from .payment_gateways import gateway_ready
from .gateway_refunds import gateway_refund_ready
from .refunds import is_refund_ready
from .transactional_sms import is_sms_ready
from .checkout_claims import INITIATION_CLAIM


BACKUP_DIRECTORY = Path("/home/lightworld/backups/padiki-wagtail")
BACKUP_MAX_AGE = timedelta(hours=36)
RESTORE_STATUS_FILE = Path("/home/lightworld/webapps/padiki-wagtail/var/restore-rehearsal.json")
RESTORE_MAX_AGE = timedelta(days=30)
MEDIA_BACKUP_MAX_AGE = timedelta(days=8)
MEDIA_RESTORE_STATUS_FILE = Path("/home/lightworld/webapps/padiki-wagtail/var/media-restore-rehearsal.json")


def latest_restore_status():
    """Read private evidence of a completed isolated restore; never trust backup presence alone."""
    missing = {"ok": False, "label": "An isolated database restore has not been verified in the last 30 days"}
    try:
        if RESTORE_STATUS_FILE.is_symlink() or not RESTORE_STATUS_FILE.is_file():
            return missing
        info = json.loads(RESTORE_STATUS_FILE.read_text(encoding="utf-8")[:2048])
        if (info.get("status") != "passed" or
                info.get("restored_schema") is not True or
                info.get("isolated_database_removed") is not True):
            return missing
        timestamp = datetime.fromisoformat(info["verified_at"].replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            return missing
        age = timezone.now() - timestamp
        if not timedelta(0) <= age <= RESTORE_MAX_AGE:
            return missing
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return missing
    return {"ok": True, "label": "Isolated database restore verified within 30 days"}


def latest_backup_status():
    """Report freshness only; no backup path or archive is publicly exposed."""
    try:
        backups = BACKUP_DIRECTORY.glob("pg-*.dump")
        newest = max((p.stat().st_mtime for p in backups if p.is_file()), default=None)
    except OSError:
        newest = None
    if newest is None:
        return {"ok": False, "label": "No readable backup found"}
    age = timezone.now() - datetime.fromtimestamp(newest, tz=datetime_timezone.utc)
    fresh = timedelta(0) <= age <= BACKUP_MAX_AGE
    return {
        "ok": fresh,
        "label": "Recent database backup found" if fresh
                 else "Latest backup is outside the expected 36-hour freshness window",
    }


def latest_media_recovery_status():
    """A fresh media archive AND isolated restore are required for a green card.

    Only a private, root-run restore rehearsal writes the success marker.
    This reads small metadata files; never streams a large private art archive
    during staff page rendering or exposes its path/checksum to the browser.
    """
    failure = {
        "ok": False,
        "label": "Artwork media recovery requires a fresh verified source archive",
    }
    try:
        archives = (
            p for p in BACKUP_DIRECTORY.glob("media-*.tar.gz")
            if p.is_file() and not p.is_symlink()
        )
        latest = max(archives, key=lambda p: p.stat().st_mtime, default=None)
        if latest is None or latest.stat().st_size <= 0:
            return failure
        age = timezone.now() - datetime.fromtimestamp(
            latest.stat().st_mtime, tz=datetime_timezone.utc
        )
        if not timedelta(0) <= age <= MEDIA_BACKUP_MAX_AGE:
            return failure
        checksum = latest.with_name(latest.name + ".sha256")
        if checksum.is_symlink() or not checksum.is_file():
            return failure
        if MEDIA_RESTORE_STATUS_FILE.is_symlink() or not MEDIA_RESTORE_STATUS_FILE.is_file():
            return failure
        status = json.loads(MEDIA_RESTORE_STATUS_FILE.read_text(encoding="utf-8")[:2048])
        verified = datetime.fromisoformat(status["verified_at"].replace("Z", "+00:00"))
        if verified.tzinfo is None:
            return failure
        marker_age = timezone.now() - verified
        if not timedelta(0) <= marker_age <= MEDIA_BACKUP_MAX_AGE:
            return failure
        if (status.get("status") != "passed" or
            status.get("archive_name") != latest.name or
            status.get("source_bytes_matched") is not True or
            status.get("isolated_copy_removed") is not True):
            return failure
        # Record must claim the same digest that the verifier checked.
        digest = status.get("archive_sha256")
        if not isinstance(digest, str) or len(digest) != 64:
            return failure
        sidecar = checksum.read_text(encoding="utf-8")[:256]
        if not sidecar.startswith(digest + "  " + latest.name):
            return failure
    except (OSError, TypeError, ValueError, KeyError, AttributeError):
        return failure
    return {
        "ok": True,
        "label": "Original artwork media isolated restore verified within 8 days",
    }


def readiness_snapshot():
    """Structured facts and action items for the authenticated gallery team."""
    sale_list = list(Artwork.objects.filter(for_sale=True).only(
        "id", "image", "description", "medium", "dimensions", "year",
        "price", "sale_price"
    ))
    sale_count = len(sale_list)

    def absent(value):
        return value is None or (isinstance(value, str) and not value.strip())

    def flags(art):
        return {
            "Artwork story": absent(art.description),
            "Medium / technique": absent(art.medium),
            "Physical dimensions": absent(art.dimensions),
            "Creation year / period": absent(art.year),
            "Main artwork image": art.image_id is None,
            "Price": art.price is None or art.price <= 0,
            "Special price invalid": art.sale_price is not None and (
                art.sale_price <= 0 or (
                    art.price is not None and art.sale_price >= art.price
                )
            ),
        }

    issues = [flags(art) for art in sale_list]
    missing = {
        field: sum(row[field] for row in issues)
        for field in (
            "Artwork story", "Medium / technique", "Physical dimensions",
            "Creation year / period", "Main artwork image", "Price",
            "Special price invalid",
        )
    }
    incomplete_count = sum(any(row.values()) for row in issues)
    enabled = {name: gateway_ready(name) for name in ("hubtel","paystack","flutterwave")}
    refunds = {"hubtel": is_refund_ready(),
               "paystack": gateway_refund_ready("paystack"),
               "flutterwave": gateway_refund_ready("flutterwave")}
    smtp = bool(settings.EMAIL_HOST) and settings.EMAIL_BACKEND == (
        "django.core.mail.backends.smtp.EmailBackend"
    )
    journal = ArticlePage.objects.live().public()
    events = EventPage.objects.live().public()
    # The Wagtail depth-1 root is an internal routing node, not a public page.
    all_pages = Page.objects.live().public().exclude(depth=1)

    # Wagtail's blank string queries miss whitespace-only migrated WordPress
    # content. Count genuine field presence, not merely nonempty bytes.
    journal_missing_summaries = sum(
        not (value or "").strip() for value in journal.values_list("summary", flat=True)
    )
    events_missing_seo = sum(
        not (value or "").strip() for value in events.values_list("search_description", flat=True)
    )
    pages_missing_seo = sum(
        not (value or "").strip() for value in all_pages.values_list("search_description", flat=True)
    )
    backup = latest_backup_status()
    restore = latest_restore_status()
    media_recovery = latest_media_recovery_status()
    verified_sales = sum(
        has_verified_checkout_payment(order)
        for order in Order.objects.filter(
            status__in=("paid", "fulfilled", "refund_pending"),
            stock_incident__isnull=True,
        ).select_related("fulfilment_record").prefetch_related("payment_attempts")
    )
    configured_gateway_count = sum(enabled.values())
    configured_refund_count = sum(refunds.values())
    sms_configured = is_sms_ready()

    cards = [
        {"title":"Artwork catalogue", "status": "needs_work" if incomplete_count else "ready",
         "result": f"{sale_count} listed artworks · {incomplete_count} need content",
         "detail":"Gallery staff must verify historical facts and complete missing artwork fields.",
         "link":"/ops/catalogue/", "action":"Review artwork content"},
        {"title":"Journal & events", "status": "needs_work" if (
            journal_missing_summaries or events_missing_seo) else "ready",
         "result": f"{journal.count()} live stories · {events.count()} events",
         "detail":"Review photo-only WordPress archives and undated historical event records without inventing facts.",
         "link":"/ops/editorial/", "action":"Review editorial content"},
        {"title":"Online payment checkout", "status": "configured" if configured_gateway_count else "blocked",
         "result": f"{configured_gateway_count} of 3 providers enabled · live transaction certification outstanding"
                   if configured_gateway_count else "0 of 3 providers enabled",
         "detail":"Provider configuration alone does not prove a working live checkout. Verify merchant approval, a controlled real transaction and independently confirmed settlement before sign-off.",
         "link":"/ops/finance/", "action":"Open finance desk"},
        {"title":"Refund processing", "status": "configured" if configured_refund_count else "blocked",
         "result": f"{configured_refund_count} of 3 refund routes enabled · live refund certification outstanding"
                   if configured_refund_count else "0 of 3 refund routes enabled",
         "detail":"A configured refund endpoint is not evidence of a returned payment. Obtain merchant approval and verify a controlled real refund through the original provider.",
         "link":"/ops/finance/", "action":"Review refund controls"},
        {"title":"Customer email", "status":"configured" if smtp else "blocked",
         "result":"SMTP transport configured · delivery certification outstanding" if smtp else "SMTP delivery not configured",
         "detail":"A host and SMTP backend alone do not prove delivery. Verify domain authentication and receipt of an authorised customer test email.",
         "link":"/ops/finance/", "action":"Review order operations"},
        {"title":"Transactional SMS", "status":"configured" if sms_configured else "blocked",
         "result":"SMS configured · delivery certification outstanding" if sms_configured else "SMS sender not enabled",
         "detail":"Use Padiki-specific Hubtel credentials, confirm sender approval and independently verify receipt of an authorised real test SMS.",
         "link":"/ops/finance/", "action":"Review SMS status"},
        {"title":"Database backups", "status":"ready" if backup["ok"] else "needs_work",
         "result":backup["label"],
         "detail":"Recent dump is present, but backup freshness alone does not prove recoverability.",
         "link":"/admin/", "action":"Return to CMS"},
        {"title":"Disaster recovery rehearsal", "status":"ready" if restore["ok"] else "needs_work",
         "result":restore["label"],
         "detail":"A successful isolated restore, schema validation and verified temporary database removal are required at least every 30 days. Production data is never overwritten.",
         "link":"#restore-proof", "action":"Read restoration guidance"},
        {"title":"Artwork media recovery",
         "status":"ready" if media_recovery["ok"] else "needs_work",
         "result":media_recovery["label"],
         "detail":"Original artwork image files and legacy records must be present in a fresh private archive, checksum-verified and restored into a temporary isolated folder without overwriting originals. Independent off-server backup still requires verification.",
         "link":"#restore-proof", "action":"Read recovery requirements"},
    ]
    outstanding = [
        {"title":"Provider-paid stock allocation exceptions", "count":PaymentStockIncident.objects.count()},
        {"title":"Unconfirmed gallery orders", "count":Order.objects.filter(status="pending").count()},
        {"title":"Pending refund review", "count":RefundRequest.objects.filter(status__in=("requested","review","submitted")).count()},
        {"title":"Failed/uncertain SMS notices", "count":TransactionalSMS.objects.filter(status="failed").count()},
        {"title":"New collector enquiries", "count":Enquiry.objects.filter(status="new").count()},
        {"title":"Old initiated / uncertain checkouts (over 1 hour)",
         "count":PaymentAttempt.objects.filter(
             Q(status="initiated") |
             Q(status="pending", provider_checkout_id=INITIATION_CLAIM),
             created_at__lt=timezone.now()-timedelta(hours=1)
         ).count()},
    ]
    return {
        "cards": cards, "missing_fields": missing, "listed_artworks":sale_count,
        "incomplete_artworks": incomplete_count,
        "total_artworks":Artwork.objects.count(),
        "journals_missing_summary":journal_missing_summaries,
        "journals_missing_image":journal.filter(featured_image__isnull=True).count(),
        "events_missing_seo":events_missing_seo,
        "pages_missing_seo":pages_missing_seo,
        "live_pages":all_pages.count(),
        "verified_sales":verified_sales,
        "outstanding":outstanding,
        "ready_count":sum(row["status"]=="ready" for row in cards),
        "needs_work_count":sum(row["status"] in ("needs_work", "configured") for row in cards),
        "configured_count":sum(row["status"]=="configured" for row in cards),
        "blocked_count":sum(row["status"]=="blocked" for row in cards),
        "evaluated_at":timezone.now(),
    }


@require_GET
@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_order",raise_exception=True)
def launch_readiness(request):
    response = render(request, "gallery/launch_readiness.html", readiness_snapshot())
    response["Cache-Control"] = "private, no-store, max-age=0"
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Pragma"] = "no-cache"
    return response
