"""Shared fail-closed allowlist for hosted payment redirects.

Reject explicit/alternate ports, user-info, fragments, backslashes and control
characters, including from persisted legacy checkout URLs resumed later.
Payment provider APIs can only supply destinations on their exact own hosts.
"""
from urllib.parse import urlsplit

HOSTED_CHECKOUT_HOSTS = {
    "hubtel": frozenset({"pay.hubtel.com"}),
    "paystack": frozenset({"checkout.paystack.com", "paystack.com"}),
    "flutterwave": frozenset({"checkout.flutterwave.com", "flutterwave.com"}),
}


def safe_hosted_checkout_url(provider, url):
    if not isinstance(url, str) or not 1 <= len(url) <= 500:
        return False
    if any(ord(ch) <= 32 or ord(ch) == 127 or ch == "\\" for ch in url):
        return False
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and parsed.netloc in HOSTED_CHECKOUT_HOSTS.get(provider, ())
        and not parsed.fragment
    )
