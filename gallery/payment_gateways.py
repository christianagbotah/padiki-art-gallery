"""Padiki merchant-scoped hosted checkouts for Paystack and Flutterwave.

No browser or webhook payload is evidence of payment; authoritative provider
verification must match reference, amount, GHS and customer before settlement.
"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
import logging
import re
from urllib import error as urlerror, request as urlrequest, parse as urlparse
from django.conf import settings
from .models import PaymentAttempt
from .payments import settle_verified_payment
from .order_amounts import approved_checkout_total
from .checkout_claims import claim_checkout, is_claimed_pending

log = logging.getLogger(__name__)

class _NoRedirect(urlrequest.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None

_API_OPENER = urlrequest.build_opener(_NoRedirect)
API_HOST = {
    "paystack": "api.paystack.co",
    "flutterwave": "api.flutterwave.com",
}
REDIRECT_HOSTS = {
    "paystack": {"checkout.paystack.com", "paystack.com"},
    "flutterwave": {"checkout.flutterwave.com", "flutterwave.com"},
}


def gateway_ready(provider):
    if provider == "hubtel":
        from .payments import is_ready
        return is_ready()
    if provider == "paystack":
        return bool(getattr(settings, "PAYSTACK_LIVE_ENABLED", False)
                    and getattr(settings, "PAYSTACK_SECRET_KEY", ""))
    if provider == "flutterwave":
        return bool(getattr(settings, "FLUTTERWAVE_LIVE_ENABLED", False)
                    and getattr(settings, "FLUTTERWAVE_SECRET_KEY", "")
                    and getattr(settings, "FLUTTERWAVE_WEBHOOK_HASH", ""))
    return False


def available_gateways():
    return [(code, name) for code, name in PaymentAttempt.PROVIDERS
            if gateway_ready(code)]


def _secret(provider):
    return (settings.PAYSTACK_SECRET_KEY if provider == "paystack"
            else settings.FLUTTERWAVE_SECRET_KEY)


def _api(provider, path, data=None):
    """Only predeclared fixed HTTPS API hosts; never follow arbitrary redirects."""
    if provider not in API_HOST or not path.startswith("/") or "//" in path:
        return None
    url = "https://" + API_HOST[provider] + path
    request = urlrequest.Request(
        url, data=json.dumps(data).encode() if data is not None else None,
        method="POST" if data is not None else "GET",
        headers={
            "Authorization": "Bearer " + _secret(provider),
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
    )
    try:
        with _API_OPENER.open(request, timeout=12) as response:
            result = json.loads(response.read(120000).decode("utf-8"))
        return result if isinstance(result, dict) else None
    except urlerror.HTTPError as exc:
        log.warning("%s payment API returned HTTP %s", provider, exc.code)
    except (urlerror.URLError, OSError, TypeError, ValueError):
        log.warning("%s payment API unavailable", provider)
    return None


def _valid_checkout_url(provider, url):
    if not isinstance(url, str) or len(url) > 500:
        return False
    parsed = urlparse.urlsplit(url)
    return (parsed.scheme == "https" and parsed.hostname in REDIRECT_HOSTS[provider]
            and not parsed.username and not parsed.password and not parsed.fragment)


def _amount_as_subunit(amount):
    return int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def initiate_checkout(attempt):
    """Create hosted provider page, or return None without charging the visitor."""
    provider = attempt.provider
    if provider not in ("paystack","flutterwave") or not gateway_ready(provider):
        return None
    order = attempt.order
    if (attempt.status != "pending" or order.status != "confirmed"
            or attempt.amount != approved_checkout_total(order) or attempt.amount <= 0):
        return None
    if not claim_checkout(attempt):
        return None
    base = settings.WAGTAILADMIN_BASE_URL.rstrip("/")
    returned = base + "/payments/" + provider + "/return/" + attempt.reference + "/"
    if provider == "paystack":
        sent = {
            "email": order.email,
            "amount": _amount_as_subunit(attempt.amount),
            "currency": "GHS",
            "reference": attempt.reference,
            "callback_url": returned,
            "metadata": {"gallery": "Padiki Art Gallery", "order": order.reference},
        }
        payload = _api(provider, "/transaction/initialize", sent)
        if not payload or payload.get("status") is not True:
            return None
        response = payload.get("data") or {}
        url = response.get("authorization_url")
        if response.get("reference") != attempt.reference:
            return None
        external_id = response.get("access_code", "")
    else:
        sent = {
            "tx_ref": attempt.reference,
            "amount": str(attempt.amount.quantize(Decimal("0.01"))),
            "currency": "GHS",
            "redirect_url": returned,
            "payment_options": "card,ghanamobilemoney",
            "customer": {"email": order.email, "name": order.customer_name,
                         "phonenumber": order.phone},
            "customizations": {"title": "Padiki Art Gallery",
                               "description": "Original artwork order " + order.reference},
        }
        payload = _api(provider, "/v3/payments", sent)
        if not payload or payload.get("status") != "success":
            return None
        response = payload.get("data") or {}
        url = response.get("link")
        external_id = ""
    if not _valid_checkout_url(provider, url):
        log.warning("%s hosted checkout returned a disallowed URL", provider)
        return None
    attempt.checkout_url = url
    attempt.provider_checkout_id = str(external_id)[:128]
    attempt.status = "initiated"
    attempt.save(update_fields=["checkout_url", "provider_checkout_id", "status", "updated_at"])
    return url


def verify_gateway_attempt(attempt, transaction_id=None):
    """Fetch provider status and check transaction identity and exact amount."""
    provider = attempt.provider
    if (provider not in ("paystack","flutterwave") or not gateway_ready(provider)
            or not (attempt.status in ("initiated","paid")
                    or is_claimed_pending(attempt))):
        return False
    if attempt.status == "paid":
        return True
    if provider == "paystack":
        payload = _api("paystack","/transaction/verify/" +
                       urlparse.quote(attempt.reference,safe=""))
        if not payload or payload.get("status") is not True:
            return False
        data = payload.get("data") or {}
        if data.get("status") != "success" or data.get("reference") != attempt.reference:
            return False
        amount = data.get("amount")
        if isinstance(amount,bool) or not isinstance(amount,int):
            return False
        if amount != _amount_as_subunit(attempt.amount):
            return False
        tx_id = str(data.get("id") or "")
        method = str(data.get("channel") or "")[:60]
        customer = data.get("customer") or {}
    else:
        tid = str(transaction_id or attempt.provider_transaction_id or "")
        if tid and not re.fullmatch(r"\d{1,20}", tid):
            return False
        path = ("/v3/transactions/" + tid + "/verify" if tid
                else "/v3/transactions/verify_by_reference?tx_ref=" +
                     urlparse.quote(attempt.reference, safe=""))
        payload = _api("flutterwave", path)
        if not payload or payload.get("status") != "success":
            return False
        data = payload.get("data") or {}
        if data.get("status") != "successful" or data.get("tx_ref") != attempt.reference:
            return False
        try:
            amount = Decimal(str(data.get("amount")))
            if amount != attempt.amount:
                return False
        except (InvalidOperation, TypeError, ValueError):
            return False
        tx_id = str(data.get("id") or "")
        if not re.fullmatch(r"\d{1,20}", tx_id) or (tid and tx_id != tid):
            return False
        method = str(data.get("payment_type") or "")[:60]
        customer = data.get("customer") or {}
    if (str(data.get("currency") or "").upper() != "GHS"
            or not re.fullmatch(r"[A-Za-z0-9_./-]{1,128}", tx_id)):
        return False
    if isinstance(customer,dict) and customer.get("email") and (
        str(customer["email"]).strip().casefold() != attempt.order.email.strip().casefold()
    ):
        return False
    return settle_verified_payment(attempt, provider_transaction_id=tx_id,
                                   payment_method=method)
