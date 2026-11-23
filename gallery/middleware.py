class ArtworkProtectionHeadersMiddleware:
    """Defence-in-depth for this gallery; cannot prevent OS-level screenshots."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("Permissions-Policy", "display-capture=()")
        response.setdefault("X-Permitted-Cross-Domain-Policies", "none")
        return response

class CanonicalHostRedirectMiddleware:
    """Unify public GET/HEAD URLs when www requests reach Django.

    Cloudflare DNS and its www redirect must also be configured; middleware
    cannot redirect traffic served by a separate legacy WordPress origin.
    Do not redirect POST webhooks or checkouts, which could lose request bodies.
    """
    canonical_host = "padikiartgallery.com"
    alternate_host = "www.padikiartgallery.com"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (request.method in {"GET", "HEAD"}
                and request.get_host().split(":", 1)[0].lower() == self.alternate_host):
            from django.http import HttpResponsePermanentRedirect
            return HttpResponsePermanentRedirect(
                "https://" + self.canonical_host + request.get_full_path()
            )
        return self.get_response(request)

