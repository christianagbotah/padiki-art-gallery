"""Multi-gateway hosted checkout selection, authenticated reconciliation and webhooks."""
import hashlib
import hmac
import json
import logging
import re
import time
from datetime import timedelta
from urllib.parse import urlsplit
from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from .models import Order, PaymentAttempt
from .order_access import validate_link_token
from .reservations import check_reservations
from .payment_gateways import (available_gateways, gateway_ready,
                               initiate_checkout, verify_gateway_attempt)
from .payments import create_checkout, reconcile_attempt
from .order_amounts import approved_checkout_total, has_verified_checkout_payment
from .checkout_claims import is_claimed_pending

log = logging.getLogger(__name__)
VALID_REFERENCE = re.compile(r"PA-[A-F0-9]{24}\Z")


def _session_access(request, reference, token):
    return request.session.get("padiki_last_order") == reference or (
        bool(token) and validate_link_token(reference, token)
    )


def _verify_paystack_webhook(raw, headers):
    """Support Paystack's timestamped v2 signature and legacy HMAC separately."""
    modern = headers.get("paystack-signature", "")
    if modern:
        secret = getattr(settings, "PAYSTACK_WEBHOOK_SECRET", "")
        if not secret or len(modern) > 1000:
            return False
        timestamp = None
        signatures = []
        for part in modern.split(","):
            key, sep, value = part.strip().partition("=")
            if not sep:
                continue
            if key == "t":
                if timestamp is not None or not re.fullmatch(r"\d{1,12}", value):
                    return False
                timestamp = int(value)
            elif key == "v1":
                kid, delimiter, hex_signature = value.partition(":")
                if delimiter and kid.startswith("whk_") and re.fullmatch(r"[0-9a-f]{128}", hex_signature):
                    signatures.append(hex_signature)
        if timestamp is None or abs(int(time.time()) - timestamp) > 300 or not signatures:
            return False
        expected = hmac.new(secret.encode(), str(timestamp).encode() + b"." + raw,
                            hashlib.sha512).hexdigest()
        return any(hmac.compare_digest(expected, provided) for provided in signatures)
    legacy = headers.get("x-paystack-signature", "")
    if not re.fullmatch(r"[0-9a-f]{128}", legacy):
        return False
    secret = getattr(settings, "PAYSTACK_SECRET_KEY", "")
    return bool(secret and hmac.compare_digest(
        hmac.new(secret.encode(), raw, hashlib.sha512).hexdigest(), legacy
    ))


def _safe_started(attempt):
    if not attempt.checkout_url or attempt.status != "initiated":
        return False
    parsed = urlsplit(attempt.checkout_url)
    hosts = {
        "hubtel": {"pay.hubtel.com"},
        "paystack": {"checkout.paystack.com", "paystack.com"},
        "flutterwave": {"checkout.flutterwave.com", "flutterwave.com"},
    }
    return (parsed.scheme == "https" and parsed.hostname in hosts.get(attempt.provider,set())
            and not parsed.username and not parsed.password)


def _order_redirect(request, reference, token=None):
    if token:
        return redirect("secure_order", reference=reference, token=token)
    return redirect("order_complete", reference=reference)


@require_POST
def start_gateway(request, provider, reference, token=None):
    if provider not in ("hubtel","paystack","flutterwave"):
        raise Http404
    if not _session_access(request, reference, token):
        raise Http404
    order = get_object_or_404(Order, reference=reference)
    if order.status != "confirmed":
        messages.error(request, "Gallery confirmation is required before secure payment.")
        return _order_redirect(request, reference, token)
    if approved_checkout_total(order) is None:
        messages.error(request, "Your delivery quotation must be approved before secure payment.")
        return _order_redirect(request, reference, token)
    if not gateway_ready(provider):
        messages.error(request, "This payment provider is not yet enabled for Padiki.")
        return _order_redirect(request, reference, token)
    if not cache.add("padiki-checkout-gateway:" + reference, True, timeout=15):
        messages.error(request, "A checkout is already being prepared for this order.")
        return _order_redirect(request, reference, token)

    valid, reason = check_reservations(order)
    if not valid:
        messages.error(request, reason)
        return _order_redirect(request, reference, token)
    with transaction.atomic():
        locked = Order.objects.select_for_update().get(pk=order.pk)
        if locked.status != "confirmed":
            messages.error(request, "This order is no longer awaiting payment.")
            return _order_redirect(request, reference, token)
        payable = approved_checkout_total(locked)
        if payable is None:
            messages.error(request, "A complete delivery quotation is required before checkout.")
            return _order_redirect(request, reference, token)
        if locked.payment_attempts.filter(status__in=("paid","refunded")).exists():
            messages.error(request, "This order has already been processed.")
            return _order_redirect(request, reference, token)
        prior = locked.payment_attempts.filter(
            status__in=("initiated","pending")
        ).order_by("-created_at").first()
        if prior and is_claimed_pending(prior):
            messages.warning(request, "An earlier payment request may have reached the provider. The gallery is checking its status; do not start another payment.")
            return _order_redirect(request, reference, token)
        if prior and prior.status == "initiated":
            if prior.provider != provider:
                messages.error(request, "This order already has a checkout with another provider. Resume that session or contact the gallery before switching.")
                return _order_redirect(request, reference, token)
            if not _safe_started(prior):
                messages.error(request, "Existing checkout needs gallery review; do not pay twice.")
                return _order_redirect(request, reference, token)
            if token:
                request.session["padiki_payment_token_" + prior.reference] = token
            messages.info(request, "Returning to the existing secure checkout; another charge has not been created.")
            return redirect(prior.checkout_url)
        if prior and prior.provider != provider:
            if prior.created_at > timezone.now() - timedelta(minutes=2):
                messages.error(request, "A different provider checkout is being prepared. Try again after a short interval.")
                return _order_redirect(request, reference, token)
            # Pending with no hosted URL was never shown to the buyer; mark
            # the abandoned initiation failed before allowing a new provider.
            if prior.checkout_url:
                messages.error(request, "The earlier checkout needs gallery review before switching.")
                return _order_redirect(request, reference, token)
            prior.status = "failed"
            prior.save(update_fields=["status", "updated_at"])
            prior = None
        attempt = prior or PaymentAttempt.objects.create(
            order=locked, amount=payable, provider=provider
        )
    # The network request is outside the DB transaction; reference is reused
    # for a safe retry instead of creating multiple sessions.
    if attempt.amount != approved_checkout_total(Order.objects.get(pk=order.pk)):
        messages.error(request, "The approved payment total changed. Contact the gallery.")
        return _order_redirect(request, reference, token)
    url = create_checkout(attempt) if provider == "hubtel" else initiate_checkout(attempt)
    if not url:
        messages.error(request, "Checkout could not be confirmed. Do not retry payment initiation; the gallery will reconcile the provider request first.")
        return _order_redirect(request, reference, token)
    if token:
        request.session["padiki_payment_token_" + attempt.reference] = token
    return redirect(url)


@require_POST
def check_order_payment(request, reference, token=None):
    """On-demand, authenticated status refresh. Never starts a new charge.

    A collector can retry after delayed callbacks while the scheduled
    reconciler independently handles pending payments in the background.
    """
    if not _session_access(request, reference, token):
        raise Http404
    order = get_object_or_404(Order, reference=reference)
    if order.status in ("paid", "fulfilled"):
        if has_verified_checkout_payment(order):
            messages.success(request, "Your payment has already been verified.")
        else:
            messages.warning(request, "The gallery is reviewing payment evidence. This status is not a payment receipt.")
        return _order_redirect(request, reference, token)
    if order.status != "confirmed":
        messages.info(request, "There is no payment awaiting verification for this order.")
        return _order_redirect(request, reference, token)
    attempt = order.payment_attempts.filter(
        status__in=("initiated","pending")
    ).order_by("-created_at").first()
    if attempt is not None and attempt.status == "pending" and not is_claimed_pending(attempt):
        attempt = None
    if attempt is None:
        messages.info(request, "No checkout payment is awaiting verification.")
        return _order_redirect(request, reference, token)
    if not gateway_ready(attempt.provider):
        messages.warning(request, "Payment verification is temporarily unavailable. Please contact the gallery.")
        return _order_redirect(request, reference, token)
    # Avoid repeated provider requests from rapid taps; background reconciliation
    # still runs even if this visitor has closed the page.
    if not cache.add("padiki-manual-payment-check:" + attempt.reference, True, timeout=20):
        messages.info(request, "A recent status check is still in progress. Please try again shortly.")
        return _order_redirect(request, reference, token)
    verified = (reconcile_attempt(attempt.reference) if attempt.provider == "hubtel"
                else verify_gateway_attempt(attempt))
    order.refresh_from_db()
    if verified and order.status in ("paid", "fulfilled"):
        messages.success(request, "Payment verified. Thank you for collecting with Padiki.")
    else:
        messages.info(request, "Payment is not yet confirmed. If you completed checkout, please allow time for the provider to confirm it. Do not pay again.")
    return _order_redirect(request, reference, token)


@require_GET
def gateway_return(request, provider, reference):
    """A browser return is untrusted; perform an authenticated provider lookup."""
    if provider not in ("hubtel","paystack","flutterwave") or not VALID_REFERENCE.fullmatch(reference):
        raise Http404
    attempt = get_object_or_404(PaymentAttempt.objects.select_related("order"),
                                reference=reference, provider=provider)
    token = request.session.get("padiki_payment_token_" + reference)
    if request.session.get("padiki_last_order") != attempt.order.reference and not (
        token and validate_link_token(attempt.order.reference, token)
    ):
        # Never disclose a private order by a bare provider reference.
        raise Http404
    if (attempt.status == "initiated" or is_claimed_pending(attempt)) and cache.add(
        "padiki-gateway-return:" + reference, True, timeout=10
    ):
        if provider == "hubtel":
            reconcile_attempt(attempt.reference)
        else:
            tid = request.GET.get("transaction_id", "") if provider == "flutterwave" else None
            verify_gateway_attempt(attempt, transaction_id=tid)
    return _order_redirect(request, attempt.order.reference, token)


@csrf_exempt
@require_POST
def gateway_webhook(request, provider):
    """Authenticate signature, then verify via provider API, never trust the POST."""
    if provider not in ("paystack","flutterwave") or not gateway_ready(provider):
        return HttpResponse(status=404)
    raw = request.body
    if len(raw) > 16384:
        return HttpResponse(status=413)
    if provider == "paystack":
        valid_signature = _verify_paystack_webhook(raw, request.headers)
    else:
        supplied = request.headers.get("verif-hash", "")
        valid_signature = bool(supplied and hmac.compare_digest(
            settings.FLUTTERWAVE_WEBHOOK_HASH, supplied
        ))
    if not valid_signature:
        return HttpResponse(status=403)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return HttpResponse(status=400)
    if not isinstance(payload, dict):
        return HttpResponse(status=400)
    data = payload.get("data") or {}
    if not isinstance(data, dict):
        return HttpResponse(status=400)
    ref = data.get("reference") if provider == "paystack" else data.get("tx_ref")
    if not isinstance(ref, str) or not VALID_REFERENCE.fullmatch(ref):
        return HttpResponse(status=400)
    attempt = PaymentAttempt.objects.select_related("order").filter(
        reference=ref, provider=provider
    ).first()
    if not attempt:
        return HttpResponse(status=404)
    # Provider events are hints only; status must be authenticated with the API.
    if attempt.status == "initiated" or is_claimed_pending(attempt):
        if provider == "paystack":
            verify_gateway_attempt(attempt)
        else:
            tid = data.get("id")
            verify_gateway_attempt(attempt, transaction_id=tid)
    return HttpResponse('{"received":true}',content_type="application/json")
