"""Hubtel Online Checkout. Live charges disabled until gallery merchant credentials are configured.

Every paid transition comes from authenticated provider status lookup, never from browser
return or unverified webhook. Reference/amount checked and replay-safe.
"""
import base64
from decimal import Decimal, InvalidOperation
import json
import logging
from urllib import request as urlrequest, parse as urlparse, error as urlerror
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from .models import Order, PaymentAttempt

log = logging.getLogger(__name__)

def is_ready():
    return all(getattr(settings, attr, "") for attr in
               ("HUBTEL_API_ID", "HUBTEL_API_KEY", "HUBTEL_COLLECTION_ACCOUNT"))

def _request(url, method="GET", data=None):
    basic = base64.b64encode((settings.HUBTEL_API_ID + ":" + settings.HUBTEL_API_KEY).encode()).decode()
    content = json.dumps(data).encode() if data is not None else None
    req = urlrequest.Request(url, data=content, method=method, headers={
        "Authorization": "Basic " + basic, "Content-Type": "application/json",
        "Accept": "application/json"})
    try:
        with urlrequest.urlopen(req, timeout=15) as response:
            result = json.loads(response.read(200000).decode())
            if not isinstance(result, dict):
                raise ValueError("Invalid payment provider response")
            return result
    except (urlerror.HTTPError, urlerror.URLError, ValueError, TimeoutError) as exc:
        log.warning("Hubtel request failed: %s", type(exc).__name__)
        return None

def create_checkout(attempt):
    if not is_ready():
        return None
    order = attempt.order
    if order.status != "confirmed" or order.fulfilment != "pickup":
        return None
    base = settings.WAGTAILADMIN_BASE_URL.rstrip("/")
    body = {
        "totalAmount": float(order.subtotal),
        "description": "Padiki Art Gallery order " + order.reference,
        "clientReference": attempt.reference,
        "callbackUrl": base + "/payments/hubtel/callback/",
        "returnUrl": base + "/order/" + order.reference + "/confirmed/",
        "cancellationUrl": base + "/order/" + order.reference + "/confirmed/",
        "merchantAccountNumber": settings.HUBTEL_COLLECTION_ACCOUNT,
        "payeeName": order.customer_name, "payeeEmail": order.email,
    }
    response = _request("https://payproxyapi.hubtel.com/items/initiate", method="POST", data=body)
    if not response or response.get("responseCode") != "0000":
        return None
    details = response.get("data") or {}
    url = details.get("checkoutUrl", "")
    if not (isinstance(url, str) and url.startswith("https://pay.hubtel.com/") and len(url) < 500):
        return None
    attempt.checkout_url = url
    attempt.provider_checkout_id = str(details.get("checkoutId", ""))[:128]
    attempt.status = "initiated"
    attempt.save(update_fields=["checkout_url", "provider_checkout_id", "status", "updated_at"])
    return url

def reconcile_attempt(reference):
    """Server-to-server validation; never trusts a callback claim or return query string."""
    if not is_ready():
        return False
    attempt = PaymentAttempt.objects.filter(reference=reference).select_related("order").first()
    if not attempt:
        return False
    if attempt.status == "paid":
        return True
    if attempt.status not in ("initiated", "pending"):
        return False
    url = ("https://api-txnstatus.hubtel.com/transactions/" +
           urlparse.quote(settings.HUBTEL_COLLECTION_ACCOUNT, safe="") +
           "/status?clientReference=" + urlparse.quote(reference, safe=""))
    response = _request(url)
    if not response or response.get("responseCode") != "0000":
        return False
    data = response.get("data") or {}
    if (str(data.get("clientReference", "")) != reference or
            str(data.get("status", "")).lower() != "paid"):
        return False
    try:
        provider_amount = Decimal(str(data.get("amount"))).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        return False
    with transaction.atomic():
        current = PaymentAttempt.objects.select_for_update().select_related("order").get(pk=attempt.pk)
        order = Order.objects.select_for_update().get(pk=current.order_id)
        if current.status == "paid":
            return True
        if (current.status not in ("initiated", "pending") or
                current.amount != provider_amount or order.subtotal != provider_amount or
                order.status not in ("confirmed", "paid")):
            log.error("Payment reconciliation mismatch: %s", reference)
            return False
        current.status = "paid"
        current.provider_transaction_id = str(data.get("transactionId", ""))[:128]
        current.verified_at = timezone.now()
        current.save(update_fields=["status", "provider_transaction_id", "verified_at", "updated_at"])
        order.status = "paid"
        order.payment_reference = current.provider_transaction_id or reference
        order.save(update_fields=["status", "payment_reference", "updated_at"])
        # Original works normally have stock=1. Decrement only on first verified payment.
        # Mark paid regardless of stock conflict: money must never be ignored.
        from .models import Artwork
        for line in order.lines.select_related("artwork"):
            if line.artwork_id:
                artwork = Artwork.objects.select_for_update().get(pk=line.artwork_id)
                artwork.inventory = max(0, artwork.inventory - line.quantity)
                if artwork.inventory == 0:
                    artwork.available = False
                artwork.save(update_fields=["inventory", "available", "updated_at"])
    return True
