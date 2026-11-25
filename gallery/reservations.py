"""Original artwork availability holds.

Each confirmed order reserves its own paintings for 48 hours. An initiated Hubtel
checkout keeps its reservation held until a human reconciles the payment, preventing
double sales after the visible expiry time. Locks are acquired consistently by
ascending artwork ID to avoid competing confirmations.
"""
from datetime import timedelta
from django.db import models, transaction
from django.utils import timezone
from .models import Artwork, ArtworkReservation, Order
from .checkout_claims import INITIATION_CLAIM

HOLD_HOURS = 48

def _payment_in_flight(res):
    return any(
        att.status == "initiated" or (
            att.status == "pending" and att.provider_checkout_id == INITIATION_CLAIM
        )
        for att in res.order_line.order.payment_attempts.all()
    )

def available_quantity(artwork, exclude_order_id=None, now=None):
    now = now or timezone.now()
    reservations = (
        ArtworkReservation.objects.filter(artwork=artwork, state="active")
        .select_related("order_line__order")
        .prefetch_related("order_line__order__payment_attempts")
    )
    reserved = 0
    for res in reservations:
        if res.order_line.order_id == exclude_order_id:
            continue
        if res.expires_at > now or _payment_in_flight(res):
            reserved += res.quantity
    return max(0, artwork.inventory - reserved)

def check_reservations(order):
    now = timezone.now()
    for line in order.lines.select_related("artwork"):
        if line.artwork_id is None:
            return False, "An artwork was removed from the gallery."
        try:
            reservation = line.reservation
        except ArtworkReservation.DoesNotExist:
            return False, "The gallery must reserve the artwork before payment."
        if reservation.state != "active" or reservation.quantity != line.quantity:
            return False, "The artwork reservation is no longer valid."
        if (reservation.expires_at <= now
                and not order.payment_attempts.filter(
                    models.Q(status="initiated") |
                    models.Q(status="pending", provider_checkout_id=INITIATION_CLAIM)
                ).exists()):
            return False, "The artwork reservation expired. Ask the gallery to renew it."
    return True, ""

def validate_checkout_reservations_locked(order):
    """Final pre-provider gate; caller holds the order lock.

    Lock physical artworks in ascending order so new stock confirmations cannot
    race this claim across a reservation's expiry boundary. Do not expire an
    already initiated/uncertain provider session; those are deliberately held
    until independently reconciled.
    """
    lines = list(order.lines.select_related("artwork").order_by("artwork_id", "pk"))
    if not lines or any(not line.artwork_id or line.quantity < 1 for line in lines):
        return False, "The order must contain valid, reserved artworks."
    ids = sorted(set(line.artwork_id for line in lines))
    if len(ids) != len(lines):
        return False, "Each original artwork must appear once in the order."
    artworks = {
        art.pk: art for art in Artwork.objects.select_for_update()
        .filter(pk__in=ids).order_by("pk")
    }
    valid, reason = check_reservations(order)
    if not valid:
        return False, reason
    for line in lines:
        art = artworks.get(line.artwork_id)
        if (art is None or not art.available or not art.for_sale
                or art.inventory < line.quantity):
            return False, "An original artwork is no longer available for sale."
        # Even if stale/corrupted overlapping holds exist, never start another
        # merchant request with insufficient uncommitted physical inventory.
        if available_quantity(art, exclude_order_id=order.pk) < line.quantity:
            return False, f"{art.title} is already reserved or sold."
    return True, ""


def reserve_for_order(order):
    """Must be called only within a transaction, after locking the order."""
    if order.status not in ("pending", "confirmed"):
        return False, "Only unpaid orders may reserve original paintings."
    lines = list(order.lines.select_related("artwork").order_by("artwork_id", "pk"))
    if not lines:
        return False, "The order contains no artworks."
    artwork_ids = sorted(set(line.artwork_id for line in lines if line.artwork_id))
    if len(artwork_ids) != len(lines):
        return False, "An original artwork can only appear once per order."
    artworks = {
        art.pk: art for art in
        Artwork.objects.select_for_update().filter(pk__in=artwork_ids).order_by("pk")
    }
    now = timezone.now()
    expiry = now + timedelta(hours=HOLD_HOURS)
    for line in lines:
        art = artworks.get(line.artwork_id)
        if not art or not art.for_sale or not art.available or art.selling_price is None:
            return False, "One of the artworks is unavailable for purchase."
        if line.quantity < 1 or line.quantity > 20:
            return False, "An artwork has an invalid order quantity."
        if available_quantity(art, exclude_order_id=order.pk, now=now) < line.quantity:
            return False, f"{art.title} has already been reserved or sold."
    for line in lines:
        reservation, _ = ArtworkReservation.objects.update_or_create(
            order_line=line, defaults={
                "artwork_id": line.artwork_id, "quantity": line.quantity,
                "state": "active", "expires_at": expiry,
            }
        )
    return True, ""

def consume_order_reservations(order):
    """Called by the authenticated payment reconciliation transaction."""
    return ArtworkReservation.objects.filter(
        order_line__order=order, state="active"
    ).update(state="consumed")

def release_order_reservations(order):
    """Manually release an unpaid order; never release if checkout is in flight."""
    if order.payment_attempts.filter(
            models.Q(status="initiated") |
            models.Q(status="pending", provider_checkout_id=INITIATION_CLAIM)
    ).exists():
        return False, "A payment session is still in progress; reconcile it first."
    ArtworkReservation.objects.filter(
        order_line__order=order, state="active"
    ).update(state="released")
    return True, ""
