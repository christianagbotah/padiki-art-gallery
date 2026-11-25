"""Authenticated issuance and privacy-preserving verification of original-art certificates."""
import hashlib
import json
import secrets
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from .models import Artwork, AuthenticityCertificate, OrderLine
from .order_amounts import has_verified_checkout_payment

SIGNATURE_SALT = "padiki-gallery-art-authenticity-v1"


def signed_fields(cert):
    return json.dumps({
        "reference": cert.reference,
        "verification_id": str(cert.verification_id),
        "order_line_id": cert.order_line_id,
        "artwork_id": cert.artwork_id,
        "title": cert.title_snapshot,
        "artist": cert.artist_snapshot,
        "medium": cert.medium_snapshot,
        "dimensions": cert.dimensions_snapshot,
        "year": cert.year_snapshot,
        "sku": cert.sku_snapshot,
        "issuer_id": cert.issuer_id,
        "issued_at": cert.issued_at.isoformat(),
    }, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sign_certificate(cert):
    return salted_hmac(SIGNATURE_SALT, signed_fields(cert), algorithm="sha256").hexdigest()


def verify_signature(cert):
    if not cert.issue_signature or cert.revoked_at:
        return False
    return secrets.compare_digest(sign_certificate(cert), cert.issue_signature)


def issue_certificate(line, issuer):
    """Only finance-authorised staff can call this. Never self-issues on order checkout."""
    with transaction.atomic():
        current = OrderLine.objects.select_for_update().select_related("order", "artwork").get(pk=line.pk)
        order = current.order
        if not issuer.is_active or not issuer.is_staff or not issuer.has_perm("gallery.change_order"):
            return None, "Gallery staff approval is required to issue certificates."
        existing = AuthenticityCertificate.objects.filter(order_line=current).first()
        if existing:
            return existing, "A certificate has already been issued for this artwork."
        if order.status not in ("paid", "fulfilled"):
            return None, "Only verified, paid original artworks are eligible."
        if not has_verified_checkout_payment(order):
            return None, "Independent verification of the exact approved payment total is required."
        from .settlement_stock import has_stock_incident
        if has_stock_incident(order):
            return None, "Physical artwork allocation requires finance review before issuing authenticity documentation."
        if order.refund_requests.exists():
            return None, "The order has an associated refund; review it first."
        artwork = current.artwork
        if not artwork or not artwork.image or current.quantity != 1:
            return None, "A uniquely identified, photographed original is required."
        if not artwork.medium.strip() or not artwork.dimensions.strip() or not artwork.artist_name.strip():
            return None, "Complete the artist, medium and dimensions in the artwork CMS first."
        cert = AuthenticityCertificate(
            reference="PAD-AUTH-" + timezone.now().strftime("%Y") + "-" + secrets.token_hex(5).upper(),
            order_line=current,
            artwork=artwork,
            title_snapshot=artwork.title,
            artist_snapshot=artwork.artist_name,
            medium_snapshot=artwork.medium,
            dimensions_snapshot=artwork.dimensions,
            year_snapshot=artwork.year,
            sku_snapshot=artwork.sku,
            issuer=issuer,
        )
        cert.save()
        cert.issue_signature = sign_certificate(cert)
        cert.save(update_fields=["issue_signature"])
        return cert, ""


def revoke_certificate(cert, issuer, reason):
    if not issuer.is_active or not issuer.is_staff or not issuer.has_perm("gallery.change_order"):
        return False, "Gallery staff approval is required."
    if len(reason.strip()) < 10 or len(reason) > 1000:
        return False, "A detailed revocation reason (10–1,000 characters) is required."
    with transaction.atomic():
        locked = AuthenticityCertificate.objects.select_for_update().get(pk=cert.pk)
        if locked.revoked_at:
            return False, "Certificate already revoked."
        locked.revoked_at = timezone.now()
        locked.revoked_reason = reason.strip()
        locked.save(update_fields=["revoked_at", "revoked_reason"])
    return True, ""
