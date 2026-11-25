"""Padiki transactional Hubtel SMS with a durable, one-message outbox.

Payment settlement only queues the SMS inside its DB transaction. The payment
webhook never waits on the SMS network. Failed/ambiguous submissions are held
for staff review rather than automatically retried and potentially duplicated.
"""
import base64
import json
import logging
import re
from urllib import request as urlrequest, error as urlerror
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from .models import Order, TransactionalSMS
from .order_amounts import verified_paid_attempt

log = logging.getLogger(__name__)
SMS_API = "https://sms.hubtel.com/v1/messages/send"


def is_sms_ready():
    return bool(
        getattr(settings, "HUBTEL_SMS_ENABLED", False)
        and getattr(settings, "HUBTEL_SMS_CLIENT_ID", "")
        and getattr(settings, "HUBTEL_SMS_CLIENT_SECRET", "")
        and re.fullmatch(r"[A-Za-z0-9]{1,11}", getattr(settings, "HUBTEL_SMS_SENDER", ""))
    )


def ghana_msisdn(value):
    phone = re.sub(r"[\s\-()]", "", value or "")
    match = re.fullmatch(r"(?:\+?233|0)([235]\d{8})", phone)
    return "233" + match.group(1) if match else None


def _verified_sms_target(order_id):
    if not is_sms_ready():
        return None
    order = Order.objects.filter(pk=order_id, status__in=("paid", "fulfilled")).first()
    if not order or verified_paid_attempt(order) is None:
        return None
    from .settlement_stock import has_stock_incident
    if has_stock_incident(order):
        # A routine receipt implies normal processing; an actual stock conflict
        # must be handled personally by the gallery rather than with auto-SMS.
        return None
    phone = ghana_msisdn(order.phone)
    if not phone:
        log.warning("Padiki verified SMS skipped: invalid Ghana destination for order %s", order.reference)
        return None
    return order, phone


def queue_verified_order_sms(order_id):
    """Atomically record the notification without performing external I/O."""
    target = _verified_sms_target(order_id)
    if not target:
        return False
    order, _ = target
    _, created = TransactionalSMS.objects.get_or_create(
        order=order, event="payment_verified"
    )
    return created


def send_verified_order_sms(order_id):
    """Submit one verified receipt with a durable at-most-once claim.

    The database claim commits BEFORE the external HTTP request. A worker crash
    or ambiguous response therefore leaves the notice held for staff review,
    instead of silently retrying and potentially double-texting the collector.
    """
    target = _verified_sms_target(order_id)
    if not target:
        return False
    order, phone = target
    paid = verified_paid_attempt(order)
    if paid is None:
        return False
    verified_amount = paid.amount
    with transaction.atomic():
        notice, _ = TransactionalSMS.objects.get_or_create(
            order=order, event="payment_verified"
        )
        notice = TransactionalSMS.objects.select_for_update().get(pk=notice.pk)
        if notice.status != "pending":
            return False
        # Conservative one-way claim. A timeout or worker termination cannot
        # automatically resubmit an SMS with an unknown delivery outcome.
        notice.status = "failed"
        notice.last_error = "Awaiting Hubtel acknowledgement; check before retry"
        notice.save(update_fields=["status", "last_error", "updated_at"])

    content = (
        f"Padiki Art Gallery: Payment of ₵{verified_amount:,.2f} "
        f"for artwork order {order.reference} has been verified. "
        "The gallery will contact you about collection or delivery."
    )
    auth = base64.b64encode(
        (settings.HUBTEL_SMS_CLIENT_ID + ":" + settings.HUBTEL_SMS_CLIENT_SECRET).encode()
    ).decode("ascii")
    request = urlrequest.Request(
        SMS_API, method="POST",
        data=json.dumps({"From": settings.HUBTEL_SMS_SENDER, "To": phone,
                         "Content": content}).encode("utf-8"),
        headers={"Authorization": "Basic " + auth, "Content-Type": "application/json",
                 "Accept": "application/json"},
    )
    try:
        with urlrequest.urlopen(request, timeout=12) as response:
            result = json.loads(response.read(12000).decode("utf-8"))
        if not isinstance(result, dict) or result.get("status") != 0:
            raise ValueError("Hubtel business SMS not accepted")
        TransactionalSMS.objects.filter(pk=notice.pk, status="failed").update(
            status="sent", provider_message_id=str(result.get("messageId") or "")[:120],
            last_error="", updated_at=timezone.now()
        )
        return True
    except (urlerror.URLError, OSError, ValueError, TypeError) as exc:
        TransactionalSMS.objects.filter(pk=notice.pk, status="failed").update(
            last_error=type(exc).__name__, updated_at=timezone.now()
        )
        log.warning("Padiki transactional SMS not accepted for order %s", order.reference)
        return False


def dispatch_queued_sms(*, limit=25):
    """Process pending receipts outside payment callbacks; returns accepted count."""
    if not is_sms_ready():
        return 0
    order_ids = list(TransactionalSMS.objects.filter(
        event="payment_verified", status="pending"
    ).order_by("created_at").values_list("order_id", flat=True)[:limit])
    return sum(int(send_verified_order_sms(order_id)) for order_id in order_ids)
