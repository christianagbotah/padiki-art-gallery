"""Explicit, one-shot merchant-authorized full refunds for Paystack/Flutterwave.

All refund POSTs are OFF unless provider checkout is live and a separate
merchant refund permission flag is enabled. Never retry an ambiguous POST.
Every result must be independently retrieved and matched to the exact payment.
"""
from decimal import Decimal, InvalidOperation
import logging
import re
from urllib.parse import quote
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from .models import Order, PaymentAttempt, RefundRequest, RefundEvent
from .payment_gateways import _api, _amount_as_subunit, gateway_ready
from .order_amounts import approved_checkout_total

log = logging.getLogger(__name__)
FINAL_FLUTTERWAVE = frozenset((
    "completed-momo", "completed-bank-transfer", "completed-mpgs",
    "completed-offline", "completed-preauth"
))

def gateway_refund_ready(provider):
    flags = {"paystack": "PAYSTACK_REFUND_ENABLED",
             "flutterwave": "FLUTTERWAVE_REFUND_ENABLED"}
    flag = flags.get(provider)
    return bool(flag and gateway_ready(provider) and getattr(settings, flag, False))

def _as_amount(value):
    """Compare refund money EXACTLY, without rounding a provider discrepancy away.

    Decimal equality accepts 250 and 250.00 as the same monetary amount but
    never treats 250.004 as a refund of 250.00. Non-finite provider values
    cannot become authenticated financial evidence.
    """
    try:
        if isinstance(value, bool):
            return None
        amount = Decimal(str(value))
        if not amount.is_finite() or amount < Decimal("0"):
            return None
        return amount
    except (TypeError, ValueError, InvalidOperation):
        return None

def _numeric_id(value):
    s = str(value or "")
    return s if re.fullmatch(r"[0-9]{1,20}", s) else None

def _paystack_tx_matches(value, attempt):
    """Paystack may return a transaction ID or a transaction object."""
    if isinstance(value, dict):
        tid = value.get("id")
        ref = value.get("reference")
        return bool((_numeric_id(tid) == attempt.provider_transaction_id
                     or (not tid and ref == attempt.reference))
                    and (not ref or ref == attempt.reference))
    return _numeric_id(value) == attempt.provider_transaction_id

def _claim_refund(order, attempt, reason, requester):
    """Commit intent and prevent another refund before any external API call."""
    with transaction.atomic():
        locked_order = Order.objects.select_for_update().get(pk=order.pk)
        paid = PaymentAttempt.objects.select_for_update().get(pk=attempt.pk)
        if paid.order_id != locked_order.pk or paid.status != "paid" or not paid.verified_at:
            return None, "No independently verified payment is available"
        if locked_order.status not in ("paid", "fulfilled"):
            return None, "The order is not eligible for a new refund"
        if paid.amount != approved_checkout_total(locked_order) or paid.amount <= 0:
            return None, "The verified payment and order totals do not match"
        if not _numeric_id(paid.provider_transaction_id):
            return None, "The provider transaction ID is not verified"
        existing = RefundRequest.objects.filter(attempt=paid).first()
        if existing:
            return existing, "A refund request already exists. Do not submit again."
        refund = RefundRequest.objects.create(
            order=locked_order, attempt=paid, amount=paid.amount,
            provider_order_id="", reason=reason.strip(), requested_by=requester,
            status="requested",
            provider_refund_reference="PADRF-" + paid.reference[3:],
        )
        # Prevent packing, delivery or another payment operation during refund review.
        locked_order.status = "refund_pending"
        locked_order.save(update_fields=["status", "updated_at"])
        RefundEvent.objects.create(refund=refund, kind="requested",
                                   detail="Staff-authorized full refund; external request not yet acknowledged")
    return refund, ""

def start_gateway_refund(order, attempt, reason, requester):
    provider = attempt.provider
    if not gateway_refund_ready(provider):
        return None, "The selected refund provider is not approved or enabled"
    if not isinstance(reason, str) or not (10 <= len(reason.strip()) <= 1000):
        return None, "Provide a detailed refund reason (10 to 1,000 characters)"
    if attempt.order_id != order.pk:
        return None, "Payment and order mismatch"
    refund, error = _claim_refund(order, attempt, reason, requester)
    if error:
        return refund, error
    # Only the *first* creator of the record may submit. A held/requested
    # record cannot be resubmitted, even after a network timeout or a crash.
    if refund.status != "requested":
        return refund, "A refund request already exists. Do not submit again."
    # Persist the one-way claim BEFORE the POST. Unknown outcomes always
    # require read-only lookup or manual merchant dashboard investigation.
    with transaction.atomic():
        current = RefundRequest.objects.select_for_update().get(pk=refund.pk)
        if current.status != "requested" or current.submitted_at is not None:
            return current, "Refund already submitted or under review"
        current.status = "review"
        current.submitted_at = timezone.now()
        current.save(update_fields=["status", "submitted_at", "updated_at"])

    if provider == "paystack":
        payload = _api("paystack", "/refund", {
            "transaction": attempt.reference, "currency": "GHS",
            "reference": refund.provider_refund_reference,
            "merchant_note": "Padiki original artwork order " + order.reference,
            "customer_note": "Full refund for your Padiki Art Gallery purchase",
        })
    else:
        payload = _api("flutterwave", "/v3/transactions/" +
                       attempt.provider_transaction_id + "/refund", {
            "comments": "Padiki original artwork order " + order.reference,
        })
    accepted = False
    provider_id = ""
    if provider == "paystack" and isinstance(payload, dict) and payload.get("status") is True:
        data = payload.get("data") or {}
        if isinstance(data, dict):
            accepted = (
                data.get("reference") == refund.provider_refund_reference
                and str(data.get("currency") or "").upper() == "GHS"
                and data.get("amount") == _amount_as_subunit(refund.amount)
                and _paystack_tx_matches(data.get("transaction"), attempt)
            )
            provider_id = _numeric_id(data.get("id")) or ""
    elif provider == "flutterwave" and isinstance(payload, dict) and payload.get("status") == "success":
        data = payload.get("data") or {}
        if isinstance(data, dict):
            accepted = (
                _numeric_id(data.get("tx_id")) == attempt.provider_transaction_id
                and _as_amount(data.get("amount_refunded")) == refund.amount
            )
            provider_id = _numeric_id(data.get("id")) or ""
    with transaction.atomic():
        current = RefundRequest.objects.select_for_update().get(pk=refund.pk)
        if accepted and provider_id:
            current.status = "submitted"
            current.provider_refund_id = provider_id
            current.provider_code = "accepted"
        else:
            # A malformed success response is NOT enough to mark funds refunded,
            # but the provider may still have processed the request.
            current.provider_code = "review"
        current.save(update_fields=["status", "provider_code", "provider_refund_id", "updated_at"])
        RefundEvent.objects.create(
            refund=current, kind="provider_response",
            detail="Provider acknowledged refund" if accepted and provider_id
                   else "Provider outcome uncertain. Review account before any further action"
        )
    return current, ""

def _paystack_refund_status(refund):
    from .models import PaymentAttempt
    query = "/refund?reference=" + quote(refund.provider_refund_reference, safe="")
    payload = _api("paystack", query)
    if not payload or payload.get("status") is not True:
        return None
    rows = payload.get("data")
    if not isinstance(rows, list):
        return None
    matching = [r for r in rows if isinstance(r, dict)
                and r.get("reference") == refund.provider_refund_reference]
    if len(matching) != 1:
        return None
    data = matching[0]
    if (str(data.get("currency") or "").upper() != "GHS"
        or data.get("amount") != _amount_as_subunit(refund.amount)
        or not _paystack_tx_matches(data.get("transaction"), refund.attempt)):
        return None
    rid = _numeric_id(data.get("id"))
    if not rid or (refund.provider_refund_id and rid != refund.provider_refund_id):
        return None
    return data.get("status"), rid

def _flutterwave_refund_status(refund):
    rid = _numeric_id(refund.provider_refund_id)
    if not rid:
        return None
    payload = _api("flutterwave", "/v3/refunds/" + rid)
    if not isinstance(payload, dict) or payload.get("status") != "success":
        return None
    data = payload.get("data")
    if not isinstance(data, dict):
        return None
    if (_numeric_id(data.get("id")) != rid
        or _numeric_id(data.get("tx_id") or data.get("transaction_id") or data.get("TransactionId"))
           != refund.attempt.provider_transaction_id
        or _as_amount(data.get("amount_refunded") if "amount_refunded" in data
                      else data.get("AmountRefunded")) != refund.amount):
        return None
    # Provider refund payload may omit currency. Reverify the original sale
    # independently, including exact currency, amount and reference.
    sale = _api("flutterwave", "/v3/transactions/" +
                refund.attempt.provider_transaction_id + "/verify")
    if not isinstance(sale, dict) or sale.get("status") != "success":
        return None
    original = sale.get("data")
    if not isinstance(original, dict):
        return None
    if (original.get("tx_ref") != refund.attempt.reference
        or str(original.get("currency") or "").upper() != "GHS"
        or _as_amount(original.get("amount")) != refund.attempt.amount):
        return None
    return data.get("status"), rid

def reconcile_gateway_refund(refund):
    if (refund.status not in ("submitted", "review")
        or not gateway_refund_ready(refund.attempt.provider)):
        return False
    provider = refund.attempt.provider
    result = (_paystack_refund_status(refund) if provider == "paystack"
              else _flutterwave_refund_status(refund))
    if not result:
        return False
    state, refund_id = result
    success = (state == "processed" if provider == "paystack"
               else state in FINAL_FLUTTERWAVE)
    if not success:
        if state in ("failed", "needs-attention", "cancelled"):
            with transaction.atomic():
                current = RefundRequest.objects.select_for_update().get(pk=refund.pk)
                if current.status in ("submitted", "review"):
                    current.status = "review"
                    current.provider_code = str(state)[:20]
                    current.save(update_fields=["status", "provider_code", "updated_at"])
            # No retry or automatic order release; staff review is required.
        return False
    with transaction.atomic():
        current = RefundRequest.objects.select_for_update().get(pk=refund.pk)
        attempt = PaymentAttempt.objects.select_for_update().get(pk=current.attempt_id)
        order = Order.objects.select_for_update().get(pk=current.order_id)
        if current.status == "succeeded":
            return True
        if (current.status not in ("submitted", "review") or attempt.status != "paid"
            or order.status != "refund_pending"):
            return False
        current.status = "succeeded"
        current.provider_refund_id = refund_id
        current.provider_code = str(state)[:20]
        current.verified_at = timezone.now()
        current.save(update_fields=["status","provider_refund_id","provider_code",
                                    "verified_at","updated_at"])
        attempt.status = "refunded"
        attempt.save(update_fields=["status", "updated_at"])
        order.status = "refunded"
        order.save(update_fields=["status", "updated_at"])
        # Never restock original art without return inspection.
        RefundEvent.objects.create(refund=current, kind="verified",
            detail="Provider refund status independently confirmed as " + str(state)[:60])
    return True
