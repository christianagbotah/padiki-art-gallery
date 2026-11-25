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
from .models import Artwork, Order, Enquiry, PaymentAttempt, RefundRequest, TransactionalSMS
from .payment_gateways import gateway_ready
from .gateway_refunds import gateway_refund_ready
from .refunds import is_refund_ready
from .transactional_sms import is_sms_ready
from .checkout_claims import INITIATION_CLAIM


BACKUP_DIRECTORY = Path("/home/lightworld/backups/padiki-wagtail")
BACKUP_MAX_AGE = timedelta(hours=36)
RESTORE_STATUS_FILE = Path("/home/lightworld/webapps/padiki-wagtail/var/restore-rehearsal.json")
RESTORE_MAX_AGE = timedelta(days=30)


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


def readiness_snapshot():
    """Structured facts and action items for the authenticated gallery team."""
    sale_list = Artwork.objects.filter(for_sale=True)
    sale_count = sale_list.count()
    missing = {
        "Artwork story": sale_list.filter(Q(description__isnull=True) | Q(description__exact="")).count(),
        "Medium / technique": sale_list.filter(Q(medium__isnull=True) | Q(medium__exact="")).count(),
        "Physical dimensions": sale_list.filter(Q(dimensions__isnull=True) | Q(dimensions__exact="")).count(),
        "Creation year / period": sale_list.filter(Q(year__isnull=True) | Q(year__exact="")).count(),
        "Main artwork image": sale_list.filter(image__isnull=True).count(),
        "Price": sale_list.filter(Q(price__isnull=True) | Q(price__lte=0)).count(),
        "Special price invalid": sale_list.filter(
            sale_price__isnull=False, sale_price__lte=0
        ).count(),
    }
    incomplete_count = sale_list.filter(
        Q(description__exact="") | Q(medium__exact="") |
        Q(dimensions__exact="") | Q(year__exact="") | Q(image__isnull=True) |
        Q(price__isnull=True) | Q(price__lte=0) |
        Q(sale_price__isnull=False, sale_price__lte=0)
    ).distinct().count()
    enabled = {name: gateway_ready(name) for name in ("hubtel","paystack","flutterwave")}
    refunds = {"hubtel": is_refund_ready(),
               "paystack": gateway_refund_ready("paystack"),
               "flutterwave": gateway_refund_ready("flutterwave")}
    smtp = bool(settings.EMAIL_HOST) and settings.EMAIL_BACKEND != "django.core.mail.backends.console.EmailBackend"
    journal = ArticlePage.objects.live().public()
    events = EventPage.objects.live().public()
    # The Wagtail depth-1 root is an internal routing node, not a public page.
    all_pages = Page.objects.live().public().exclude(depth=1)
    backup = latest_backup_status()
    restore = latest_restore_status()
    verified_sales = PaymentAttempt.objects.filter(status__in=("paid", "refunded"), verified_at__isnull=False).count()

    cards = [
        {"title":"Artwork catalogue", "status": "needs_work" if incomplete_count else "ready",
         "result": f"{sale_count} listed artworks · {incomplete_count} need content",
         "detail":"Gallery staff must verify historical facts and complete missing artwork fields.",
         "link":"/ops/catalogue/", "action":"Review artwork content"},
        {"title":"Journal & events", "status": "needs_work" if (
            journal.filter(summary="").exists() or
            events.filter(search_description="").exists()) else "ready",
         "result": f"{journal.count()} live stories · {events.count()} events",
         "detail":"Review photo-only WordPress archives and undated historical event records without inventing facts.",
         "link":"/ops/editorial/", "action":"Review editorial content"},
        {"title":"Online payment checkout", "status": "ready" if any(enabled.values()) else "blocked",
         "result": f"{sum(enabled.values())} of 3 providers enabled",
         "detail":"Merchant credentials, provider account approval and small-value controlled tests are needed.",
         "link":"/ops/finance/", "action":"Open finance desk"},
        {"title":"Refund processing", "status": "ready" if any(refunds.values()) else "blocked",
         "result": f"{sum(refunds.values())} of 3 providers enabled",
         "detail":"Separate merchant refund permissions and real provider verification are required.",
         "link":"/ops/finance/", "action":"Review refund controls"},
        {"title":"Customer email", "status":"ready" if smtp else "blocked",
         "result":"SMTP configured" if smtp else "SMTP delivery not configured",
         "detail":"Configure the gallery's own verified sending domain and test order email delivery.",
         "link":"/ops/finance/", "action":"Review order operations"},
        {"title":"Transactional SMS", "status":"ready" if is_sms_ready() else "blocked",
         "result":"Sender approved and enabled" if is_sms_ready() else "SMS sender not enabled",
         "detail":"Use Padiki-specific Hubtel credentials and an approved business sender ID.",
         "link":"/ops/finance/", "action":"Review SMS status"},
        {"title":"Database backups", "status":"ready" if backup["ok"] else "needs_work",
         "result":backup["label"],
         "detail":"Recent dump is present, but backup freshness alone does not prove recoverability.",
         "link":"/admin/", "action":"Return to CMS"},
        {"title":"Disaster recovery rehearsal", "status":"ready" if restore["ok"] else "needs_work",
         "result":restore["label"],
         "detail":"A successful isolated restore, schema validation and verified temporary database removal are required at least every 30 days. Production data is never overwritten.",
         "link":"#restore-proof", "action":"Read restoration guidance"},
    ]
    outstanding = [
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
        "journals_missing_summary":journal.filter(summary="").count(),
        "journals_missing_image":journal.filter(featured_image__isnull=True).count(),
        "events_missing_seo":events.filter(search_description="").count(),
        "pages_missing_seo":all_pages.filter(search_description="").count(),
        "live_pages":all_pages.count(),
        "verified_sales":verified_sales,
        "outstanding":outstanding,
        "ready_count":sum(row["status"]=="ready" for row in cards),
        "needs_work_count":sum(row["status"]=="needs_work" for row in cards),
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
