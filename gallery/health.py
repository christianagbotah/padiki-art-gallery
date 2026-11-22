"""Minimal, safe liveness/DB-readiness signal for external uptime monitoring."""
import logging

from django.db import DatabaseError, connection
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

log = logging.getLogger(__name__)


@require_http_methods(["GET", "HEAD"])
def healthz(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            ok = cursor.fetchone() == (1,)
    except (DatabaseError, OSError) as exc:
        ok = False
        log.warning("Padiki database readiness check failed (%s)", type(exc).__name__)
    response = JsonResponse(
        {"status": "ok" if ok else "unavailable"},
        status=200 if ok else 503,
    )
    response["Cache-Control"] = "no-store, max-age=0"
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["X-Content-Type-Options"] = "nosniff"
    return response
