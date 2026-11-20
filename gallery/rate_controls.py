"""Database-backed abuse controls. Never store visitor IP addresses or password inputs."""
import hashlib
import ipaddress
from datetime import timedelta
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from .models import PublicFormRateLimit


def visitor_ip(request):
    # Cloudflare-origin Nginx is restricted at the firewall, but still validate.
    for header in ("HTTP_CF_CONNECTING_IP", "HTTP_X_REAL_IP", "REMOTE_ADDR"):
        candidate = (request.META.get(header) or "").split(",")[0].strip()
        try:
            return str(ipaddress.ip_address(candidate))
        except ValueError:
            continue
    return "unknown"


def allow_request(request, scope, limit=6, seconds=900, identity=""):
    """Count one request and allow while below the given per-scope rate window.

    Lock the row to avoid concurrent forms bypassing a process-local cache.
    """
    scope = scope[:32]
    ip = visitor_ip(request)
    base = f"{ip}|{identity.strip().casefold()[:180]}" if identity else ip
    digest = hashlib.sha256((settings.SECRET_KEY + "|" + scope + "|" + base).encode()).hexdigest()
    now = timezone.now()
    with transaction.atomic():
        counter, _ = PublicFormRateLimit.objects.select_for_update().get_or_create(
            scope=scope, fingerprint=digest,
            defaults={"window_started": now, "attempts": 0},
        )
        if counter.window_started <= now - timedelta(seconds=seconds):
            counter.window_started = now
            counter.attempts = 0
        if counter.attempts >= limit:
            return False
        counter.attempts += 1
        counter.save(update_fields=["window_started", "attempts"])
    return True
