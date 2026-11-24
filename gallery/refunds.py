"""Hubtel MoMo full-order refund workflow, intentionally disabled without Padiki credentials.

Documents supplied by owner (Hubtel refund API, revised 12 Oct 2026): full refund by
provider OrderId, no amount parameter, only eligible Mobile Money, within 45 days,
minimum original amount 1 cedi, with IP whitelisting. Callback is NOT proof:
transaction status is independently checked before declaring a refund completed.
"""
from datetime import timedelta
from decimal import Decimal
import logging
import re
from urllib.parse import quote
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from .models import Order, PaymentAttempt, RefundEvent, RefundRequest
from .payments import credentials_ready, _request, status_lookup, amount_matches
from .order_amounts import approved_checkout_total

log = logging.getLogger(__name__)
REFUNDABLE_METHODS = {"mobilemoney", "mobile_money", "momo"}

def is_refund_ready():
    return credentials_ready() and getattr(settings, "HUBTEL_REFUND_ENABLED", False)

def refund_eligibility(attempt):
    if not attempt or attempt.status != "paid" or not attempt.verified_at:
        return False, "No independently verified payment"
    if attempt.amount <= 0 or attempt.amount != approved_checkout_total(attempt.order):
        return False, "Verified payment and approved order total do not match"
    if attempt.provider in ("paystack", "flutterwave"):
        from .gateway_refunds import gateway_refund_ready
        if not gateway_refund_ready(attempt.provider):
            return False, "Provider refunds require separate gallery merchant authorization"
        if attempt.order.status not in ("paid", "fulfilled"):
            return False, "The order is not eligible for a refund"
        if not re.fullmatch(r"[0-9]{1,20}", attempt.provider_transaction_id or ""):
            return False, "Missing verified provider transaction ID"
        return True, ""
    if attempt.provider != "hubtel":
        return False, "Unsupported payment provider"
    if attempt.order.status not in ("paid", "fulfilled", "refund_pending"):
        return False, "The order is not paid"
    if (attempt.payment_method or "").strip().lower() not in REFUNDABLE_METHODS:
        return False, "Automated refunds are documented for Mobile Money only"
    if attempt.amount < Decimal("1.00"):
        return False, "Hubtel does not accept refunds under ₵1.00"
    paid_at = attempt.paid_at or attempt.verified_at
    if not paid_at or timezone.now() - paid_at > timedelta(days=45):
        return False, "This payment is outside Hubtel's 45-day refund period"
    return True, ""

def start_refund(order, attempt, reason, provider_order_id, requester):
    if attempt.provider in ("paystack", "flutterwave"):
        from .gateway_refunds import start_gateway_refund
        return start_gateway_refund(order, attempt, reason, requester)
    if not is_refund_ready():
        return None, "Padiki's refund gateway is not enabled"
    if not re.fullmatch(r"[A-Za-z0-9]{8,128}", provider_order_id or ""):
        return None, "Enter the exact Hubtel OrderId shown on the merchant transaction"
    if attempt.order_id != order.pk:
        return None, "Payment and order mismatch"
    if not reason or len(reason.strip()) < 10 or len(reason) > 1000:
        return None, "Provide a detailed refund reason (10 to 1,000 characters)"
    with transaction.atomic():
        locked_order = Order.objects.select_for_update().get(pk=order.pk)
        locked_attempt = PaymentAttempt.objects.select_for_update().get(pk=attempt.pk)
        ok, message = refund_eligibility(locked_attempt)
        if not ok:
            return None, message
        existing = RefundRequest.objects.filter(attempt=locked_attempt).first()
        if existing:
            return existing, "Refund has already been initiated; duplicate requests are blocked"
        refund = RefundRequest.objects.create(order=locked_order, attempt=locked_attempt,
            amount=locked_attempt.amount, provider_order_id=provider_order_id,
            reason=reason.strip(), requested_by=requester, status="requested")
        RefundEvent.objects.create(refund=refund,kind="requested",
                                   detail="Explicitly authorised by gallery staff")
    # First persist the unique request, then submit the single full refund.
    url = ("https://refund-api.hubtel.com/refund/" +
           quote(settings.HUBTEL_COLLECTION_ACCOUNT, safe="") + "/order/" +
           quote(provider_order_id, safe=""))
    callback = settings.WAGTAILADMIN_BASE_URL.rstrip("/") + "/payments/hubtel/refund-callback/"
    result = _request(url, method="POST", data={"callbackUrl": callback})
    code = str((result or {}).get("responseCode", ""))
    provider_id = str(((result or {}).get("data") or {}).get("orderId", ""))
    with transaction.atomic():
        refund = RefundRequest.objects.select_for_update().get(pk=refund.pk)
        refund.provider_code = code[:20]
        refund.submitted_at = timezone.now()
        if code == "0001" and provider_id == provider_order_id:
            refund.status = "submitted"
            locked_order = Order.objects.select_for_update().get(pk=order.pk)
            locked_order.status = "refund_pending"
            locked_order.save(update_fields=["status","updated_at"])
        elif code in ("3000","4000","4509"):
            refund.status = "failed"
        else:
            # 4515 indicates in progress; unknown/network error is also not a
            # reason to retry automatically because Hubtel may have received it.
            refund.status = "review"
        refund.save(update_fields=["status","submitted_at","provider_code","updated_at"])
        RefundEvent.objects.create(refund=refund,kind="provider_response",
                                   detail="Code: " + (code or "no response"))
    return refund, ""

def reconcile_refund(refund):
    if refund.attempt.provider in ("paystack", "flutterwave"):
        from .gateway_refunds import reconcile_gateway_refund
        return reconcile_gateway_refund(refund)
    if not is_refund_ready() or refund.status not in ("submitted","review"):
        return False
    data = status_lookup(refund.attempt.reference)
    if (not data or str(data.get("status", "")).lower() != "refunded"
            or not amount_matches(data, refund.amount)):
        return False
    # The specific original payment must match, no mixing transactions.
    tid = str(data.get("transactionId", ""))
    if refund.attempt.provider_transaction_id and tid != refund.attempt.provider_transaction_id:
        log.error("Refund verification mismatch with original transaction")
        return False
    with transaction.atomic():
        latest = RefundRequest.objects.select_for_update().get(pk=refund.pk)
        attempt = PaymentAttempt.objects.select_for_update().get(pk=latest.attempt_id)
        order = Order.objects.select_for_update().get(pk=latest.order_id)
        if latest.status == "succeeded":
            return True
        if latest.status not in ("submitted","review") or attempt.status != "paid":
            return False
        latest.status = "succeeded"
        latest.verified_at = timezone.now()
        latest.provider_external_transaction_id = str(data.get("externalTransactionId", ""))[:128]
        latest.save(update_fields=["status","verified_at","provider_external_transaction_id","updated_at"])
        attempt.status = "refunded"
        attempt.save(update_fields=["status","updated_at"])
        order.status = "refunded"
        order.save(update_fields=["status","updated_at"])
        # Do not automatically restock unique artworks: the artwork may already
        # have been collected or delivered. The gallery confirms its return first.
        RefundEvent.objects.create(refund=latest,kind="verified",
                                   detail="Status API confirmed Refunded")
    return True
