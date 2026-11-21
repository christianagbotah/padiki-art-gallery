"""Transactional Hubtel SMS only, separately authorised from payment credentials.

No bulk/marketing SMS, no passwords in URLs, no messages on unverified
payment, and no sending until Padiki's own merchant SMS config is enabled.
"""
import base64
import json
import logging
import re
from urllib import request as urlrequest, error as urlerror
from django.conf import settings
from .models import Order, TransactionalSMS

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


def send_verified_order_sms(order_id):
    """Best-effort, idempotent notice AFTER independent payment verification."""
    if not is_sms_ready():
        return False
    order = Order.objects.filter(pk=order_id, status__in=("paid", "fulfilled")).first()
    if not order or not order.payment_attempts.filter(status="paid", verified_at__isnull=False).exists():
        return False
    phone = ghana_msisdn(order.phone)
    if not phone:
        log.warning("Padiki verified SMS not sent: invalid Ghana destination for order %s", order.reference)
        return False
    notice, created = TransactionalSMS.objects.get_or_create(
        order=order, event="payment_verified"
    )
    if not created:
        return False
    content = (
        f"Padiki Art Gallery: Payment of GHC {order.subtotal:,.2f} "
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
        if result.get("status") != 0:
            raise ValueError("Hubtel business SMS not accepted")
        notice.status = "sent"
        notice.provider_message_id = str(result.get("messageId") or "")[:120]
        notice.save(update_fields=["status","provider_message_id","updated_at"])
        return True
    except (urlerror.URLError, OSError, ValueError, TypeError) as exc:
        notice.status = "failed"
        notice.last_error = type(exc).__name__
        notice.save(update_fields=["status","last_error","updated_at"])
        log.warning("Padiki transactional SMS not accepted for order %s", order.reference)
        return False
