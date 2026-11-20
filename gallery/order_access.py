"""Thirty-day, tamper-evident customer order access links.

Only orders verified by Padiki staff gain a payment link. The link contains no
customer personal data; it expires and is never a proof of payment.
"""
from django.core import signing
from django.urls import reverse
from django.conf import settings

SALT = "padiki-artwork-order-link-v1"
MAX_AGE = 30 * 24 * 3600

def create_link_token(reference):
    return signing.TimestampSigner(salt=SALT).sign(reference)

def validate_link_token(reference,token):
    try:
        value = signing.TimestampSigner(salt=SALT).unsign(token, max_age=MAX_AGE)
        return value == reference
    except (signing.BadSignature, signing.SignatureExpired):
        return False

def link_for_order(order):
    return settings.WAGTAILADMIN_BASE_URL.rstrip("/") + reverse(
        "secure_order",kwargs={"reference":order.reference,
                                "token":create_link_token(order.reference)}
    )
