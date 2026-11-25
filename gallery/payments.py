"""Padiki-only Hubtel Online Checkout (hosted redirect) and authenticated settlement.

References: User-provided Hubtel Online Checkout and Transaction Status documents
(last revised 12 Oct 2026). All outgoing financial operations default DISABLED.
Never reuse Variety Groceries' merchant credentials for the gallery.
"""
import base64
from datetime import datetime
from decimal import Decimal, InvalidOperation
import json
import logging
import re
from urllib import request as urlrequest, parse as urlparse, error as urlerror
from django.conf import settings
from django.db import DatabaseError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from .models import Order, PaymentAttempt, PaymentStockIncident
from .order_amounts import approved_checkout_total, has_verified_checkout_payment
from .checkout_claims import (claim_checkout, finalize_checkout,
                              is_claimed_pending, INITIATION_CLAIM)
from .checkout_urls import safe_hosted_checkout_url

log = logging.getLogger(__name__)
HOSTS = frozenset({
    "payproxyapi.hubtel.com", "api-txnstatus.hubtel.com", "refund-api.hubtel.com"
})


class _NoHubtelRedirect(urlrequest.HTTPRedirectHandler):
    """Never forward a merchant Basic-auth request across HTTP redirects."""
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


_HUBTEL_OPENER = urlrequest.build_opener(_NoHubtelRedirect)

def credentials_ready():
    return all(getattr(settings, attr, "") for attr in
               ("HUBTEL_API_ID", "HUBTEL_API_KEY", "HUBTEL_COLLECTION_ACCOUNT"))

def is_ready():
    return credentials_ready() and getattr(settings, "HUBTEL_LIVE_ENABLED", False)

def _request(url, method="GET", data=None):
    parsed = urlparse.urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc not in HOSTS
            or parsed.fragment):
        log.error("Rejected unexpected payment provider destination")
        return None
    if not credentials_ready():
        return None
    basic = base64.b64encode(
        (settings.HUBTEL_API_ID + ":" + settings.HUBTEL_API_KEY).encode()
    ).decode()
    body = json.dumps(data).encode() if data is not None else None
    req = urlrequest.Request(url, data=body, method=method,
                             headers={"Authorization": "Basic " + basic,
                                      "Content-Type": "application/json",
                                      "Accept": "application/json"})
    try:
        with _HUBTEL_OPENER.open(req, timeout=15) as response:
            result = json.loads(response.read(200000).decode())
            if not isinstance(result, dict):
                raise ValueError("Unexpected Hubtel response")
            return result
    except urlerror.HTTPError as exc:
        log.warning("Hubtel %s returned HTTP %s", method, exc.code)
    except (urlerror.URLError, ValueError, TimeoutError, OSError) as exc:
        log.warning("Hubtel request error: %s", type(exc).__name__)
    return None

def clean_description(value):
    return re.sub(r"[^A-Za-z0-9 ]+", " ", value).strip()[:150]

def create_checkout(attempt):
    if not is_ready():
        return None
    order = attempt.order
    if (attempt.provider != "hubtel" or attempt.status != "pending"
            or order.status != "confirmed"
            or attempt.amount <= 0 or attempt.amount != approved_checkout_total(order)):
        return None
    if not claim_checkout(attempt):
        return None
    base = settings.WAGTAILADMIN_BASE_URL.rstrip("/")
    body = {
        "totalAmount": float(attempt.amount.quantize(Decimal("0.01"))),
        "description": clean_description("Padiki artwork order " + order.reference),
        "clientReference": attempt.reference,
        "callbackUrl": base + "/payments/hubtel/callback/",
        "returnUrl": base + "/payments/hubtel/return/" + attempt.reference + "/",
        "cancellationUrl": base + "/payments/hubtel/return/" + attempt.reference + "/",
        "merchantAccountNumber": settings.HUBTEL_COLLECTION_ACCOUNT,
        "payeeName": order.customer_name,
        "payeeMobileNumber": order.phone,
        "payeeEmail": order.email,
    }
    response = _request("https://payproxyapi.hubtel.com/items/initiate",
                        method="POST", data=body)
    if not response or response.get("responseCode") != "0000":
        return None
    details = response.get("data") or {}
    checkout_url = details.get("checkoutUrl", "")
    ref = details.get("clientReference")
    # Ref mismatch means provider response cannot be bound to this order.
    if ref != attempt.reference:
        log.error("Hubtel checkout reference mismatch")
        return None
    if not safe_hosted_checkout_url("hubtel", checkout_url):
        return None
    return finalize_checkout(attempt, checkout_url, details.get("checkoutId", ""))

def status_lookup(reference):
    if not credentials_ready() or not re.fullmatch(r"PA-[A-F0-9]{24}", reference):
        return None
    url = ("https://api-txnstatus.hubtel.com/transactions/" +
           urlparse.quote(settings.HUBTEL_COLLECTION_ACCOUNT, safe="") +
           "/status?clientReference=" + urlparse.quote(reference, safe=""))
    response = _request(url)
    if not response or response.get("responseCode") != "0000":
        return None
    data = response.get("data") or {}
    return data if isinstance(data, dict) and str(data.get("clientReference", "")) == reference else None

def amount_matches(data, amount):
    try:
        actual = Decimal(str(data.get("amount")))
        return actual.is_finite() and actual == amount
    except (InvalidOperation, ValueError, TypeError):
        return False

def reconcile_attempt(reference):
    """Never trust browser return URLs or webhook success without authenticated status."""
    if not is_ready():
        return False
    attempt = PaymentAttempt.objects.filter(reference=reference).select_related("order").first()
    if not attempt or attempt.provider != "hubtel":
        return False
    if attempt.status == "paid":
        return has_verified_checkout_payment(attempt.order)
    if attempt.status != "initiated" and not is_claimed_pending(attempt):
        return False
    data = status_lookup(reference)
    if not data or str(data.get("status", "")).lower() != "paid":
        return False
    if not amount_matches(data, attempt.amount):
        log.error("Hubtel payment amount mismatch: %s", reference)
        return False
    currency = (str(data.get("currencyCode") or "GHS")).upper()
    if currency != "GHS":
        log.error("Unexpected Hubtel currency for %s", reference)
        return False
    return settle_verified_payment(
        attempt, provider_transaction_id=str(data.get("transactionId", ""))[:128],
        provider_order_id=str(data.get("orderId", ""))[:128],
        payment_method=str(data.get("paymentMethod", "")).strip().lower()[:60],
        paid_at=parse_datetime(str(data.get("date", ""))),
    )

def settle_verified_payment(attempt, *, provider_transaction_id, provider_order_id="",
                            payment_method="", paid_at=None):
    """ONE settlement path for all providers; never called before remote verification.

    Locks the payment, the order, and each physical original. Repeated callbacks
    cannot mark an order twice or decrement inventory twice.
    """
    if not provider_transaction_id or len(str(provider_transaction_id)) > 128:
        return False
    if paid_at and timezone.is_naive(paid_at):
        paid_at = timezone.make_aware(paid_at)
    with transaction.atomic():
        # All checkout/refund/reservation paths acquire order BEFORE attempt.
        # This avoids opposite lock order deadlocks against checkout claims.
        parent_order_id = PaymentAttempt.objects.only("order_id").get(pk=attempt.pk).order_id
        order = Order.objects.select_for_update().get(pk=parent_order_id)
        current = PaymentAttempt.objects.select_for_update().get(pk=attempt.pk)
        if current.status == "paid":
            return (current.verified_at is not None
                    and current.amount == approved_checkout_total(order))
        if ((current.status != "initiated" and not is_claimed_pending(current))
                or order.status != "confirmed"
                or approved_checkout_total(order) != current.amount):
            log.warning("Payment state inconsistent for %s", current.reference)
            return False
        if PaymentAttempt.objects.filter(order=order,status__in=["paid","refunded"]).exclude(pk=current.pk).exists():
            log.error("Refusing second paid attempt against order %s",order.reference)
            return False
        if PaymentAttempt.objects.filter(provider=current.provider,
                provider_transaction_id=str(provider_transaction_id)).exclude(pk=current.pk).exists():
            log.error("Duplicate external provider transaction ID")
            return False
        # A provider-paid original may be missing a legacy hold, already sold,
        # or now reserved elsewhere. This is still real money: record the
        # verified transaction, but never claim physical stock was allocated.
        from .settlement_stock import inspect_settlement_allocation_locked
        locked_artworks, stock_code, stock_reason = inspect_settlement_allocation_locked(order)
        current.status = "paid"
        if current.provider_checkout_id == INITIATION_CLAIM:
            current.provider_checkout_id = ""
        current.provider_transaction_id = str(provider_transaction_id)[:128]
        if current.provider == "hubtel" and re.fullmatch(r"[A-Za-z0-9]{8,128}", provider_order_id or ""):
            current.provider_order_id = provider_order_id
        current.payment_method = str(payment_method or "").strip().lower()[:60]
        current.paid_at = paid_at or timezone.now()
        current.verified_at = timezone.now()
        current.save(update_fields=["status", "provider_transaction_id", "provider_order_id",
                                    "provider_checkout_id", "payment_method", "paid_at",
                                    "verified_at", "updated_at"])
        order.status = "paid"
        order.payment_reference = current.provider_transaction_id
        order.save(update_fields=["status", "payment_reference", "updated_at"])
        if stock_code:
            PaymentStockIncident.objects.create(
                order=order, attempt=current, reason=stock_code,
                details=stock_reason[:500],
            )
            log.error(
                "Verified payment for %s needs physical original review: %s",
                order.reference, stock_code
            )
            # Do not consume a hold or decrement ANY original in a partially
            # conflicted multi-artwork order. Gallery staff must investigate
            # and pursue a refund or documented manual resolution.
        else:
            from .reservations import consume_order_reservations
            consume_order_reservations(order)
            for line in order.lines.order_by("artwork_id", "pk"):
                artwork = locked_artworks[line.artwork_id]
                artwork.inventory -= line.quantity
                if artwork.inventory == 0:
                    artwork.available = False
                artwork.save(update_fields=["inventory", "available", "updated_at"])
        # Queue an optional SMS in the SAME transaction as settlement. No network
        # request runs in a provider callback; the reconciliation timer dispatches.
        if not stock_code:
            from .transactional_sms import queue_verified_order_sms
            try:
                # The outbox is optional: an SMS storage fault must not unwind a
                # financial settlement already authenticated with the provider.
                with transaction.atomic():
                    queue_verified_order_sms(order.pk)
            except DatabaseError:
                log.exception("Padiki SMS outbox unavailable for verified order %s", order.reference)
    return True
