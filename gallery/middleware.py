class ArtworkProtectionHeadersMiddleware:
    """Defence-in-depth for this gallery; cannot prevent OS-level screenshots."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("Permissions-Policy", "display-capture=()")
        response.setdefault("X-Permitted-Cross-Domain-Policies", "none")
        return response
