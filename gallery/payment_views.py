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
    """Legacy endpoint, now backed by the shared multi-provider anti-double-pay logic."""
    from .multi_gateway_views import start_gateway
    return start_gateway(request, "hubtel", reference, token)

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
    if not isinstance(payload, dict):
        return HttpResponse(status=400)
    data = payload.get("Data") or payload.get("data") or {}
    if not isinstance(data, dict):
        return HttpResponse(status=400)
    reference = data.get("ClientReference") or data.get("clientReference")
    if not isinstance(reference, str) or not re.fullmatch(r"PA-[A-F0-9]{24}", reference):
        return HttpResponse(status=400)
    if not PaymentAttempt.objects.filter(reference=reference,provider="hubtel").exists():
        return HttpResponse(status=404)
    if cache.add("padiki-hubtel-webhook:" + reference, True, timeout=20):
        reconcile_attempt(reference)
    return HttpResponse('{"received":true}', content_type="application/json")
