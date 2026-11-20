import json
import logging
import re
from django.contrib import messages
from django.core.cache import cache
from django.http import Http404, HttpResponse, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from .models import Order, PaymentAttempt
from .payments import create_checkout, reconcile_attempt, is_ready
from .reservations import check_reservations

log = logging.getLogger(__name__)

@require_POST
def initiate_hubtel_payment(request, reference, token=None):
    from .order_access import validate_link_token
    if request.session.get("padiki_last_order") != reference and not (token and validate_link_token(reference,token)):
        raise Http404
    order = get_object_or_404(Order, reference=reference)
    if order.status != "confirmed" or order.fulfilment != "pickup":
        messages.error(request, "Gallery confirmation is required before secure payment.")
        return redirect("order_complete", reference=reference)
    if not is_ready():
        messages.error(request, "Online payment is not configured yet. The gallery will contact you.")
        return redirect("order_complete", reference=reference)
    if not cache.add("padiki-pay-init:" + reference, True, timeout=20):
        messages.error(request, "Payment initiation is already underway. Please try again shortly.")
        return redirect("order_complete", reference=reference)
    existing = PaymentAttempt.objects.filter(order=order, status="initiated").order_by("-created_at").first()
    if existing and existing.checkout_url:
        return redirect(existing.checkout_url)
    # Do not create a new payment for an already-paid order.
    if PaymentAttempt.objects.filter(order=order, status="paid").exists():
        messages.success(request, "This order has already been paid.")
        return redirect("order_complete", reference=reference)
    valid_reservation, reservation_error = check_reservations(order)
    if not valid_reservation:
        messages.error(request, reservation_error)
        return redirect("secure_order", reference=reference, token=token) if token else redirect("order_complete", reference=reference)
    if any(not item.artwork or not item.artwork.available or item.artwork.inventory < item.quantity
           for item in order.lines.select_related("artwork")):
        messages.error(request, "One of these artworks is no longer available. Please contact the gallery.")
        return redirect("order_complete", reference=reference)
    attempt = PaymentAttempt.objects.create(order=order, amount=order.subtotal)
    url = create_checkout(attempt)
    if not url:
        # Keep the attempt for audit instead of claiming that the customer paid.
        messages.error(request, "Could not open a payment session. Your order remains unpaid.")
        return redirect("order_complete", reference=reference)
    return redirect(url)

@csrf_exempt
@require_POST
def hubtel_callback(request):
    """Callback is only a signal: independently query Hubtel over Basic-auth status API."""
    if len(request.body) > 16384:
        return HttpResponse(status=413)
    try:
        payload = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return HttpResponse(status=400)
    data = payload.get("Data") or payload.get("data") or {}
    if not isinstance(data, dict):
        return HttpResponse(status=400)
    reference = data.get("ClientReference") or data.get("clientReference")
    if not isinstance(reference, str) or not re.fullmatch(r"PA-[A-F0-9]{24}", reference):
        return HttpResponse(status=400)
    if not PaymentAttempt.objects.filter(reference=reference).exists():
        return HttpResponse(status=404)
    if cache.add("padiki-hubtel-webhook:" + reference, True, timeout=20):
        reconcile_attempt(reference)
    return HttpResponse('{"received":true}', content_type="application/json")
