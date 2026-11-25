"""Physical original reconciliation under an authenticated payment settlement lock.

A real provider-paid transaction must be recorded even if a legacy/corrupted
reservation is no longer fulfilable. Never turn that money into a silent
oversale or an automatic certificate, shipping task, or reassuring SMS.
"""
from .models import Artwork, ArtworkReservation, PaymentStockIncident
from .reservations import available_quantity


def has_stock_incident(order):
    return PaymentStockIncident.objects.filter(order_id=order.pk).exists()


def inspect_settlement_allocation_locked(order):
    """Return (locked artwork map, error code, safe staff-only reason).

    Caller MUST hold the order row lock and remain in transaction.atomic().
    Artwork locks are taken in PK order, matching gallery confirmation and
    checkout initiation. An expired hold is valid here ONLY when an existing
    externally initiated payment keeps it in flight; it is not valid for
    starting a fresh checkout (guarded separately in checkout_claims).
    """
    lines = list(order.lines.order_by("artwork_id", "pk"))
    if not lines:
        return {}, "empty_order", "Paid order contains no artwork lines."
    if any(not line.artwork_id or line.quantity <= 0 for line in lines):
        return {}, "invalid_line", "Paid order has a missing artwork or invalid quantity."
    ids = sorted(set(line.artwork_id for line in lines))
    if len(ids) != len(lines):
        return {}, "duplicate_original", "An original appears more than once in the paid order."
    artworks = {
        art.pk: art for art in Artwork.objects.select_for_update()
        .filter(pk__in=ids).order_by("pk")
    }
    reservations = {
        r.order_line_id: r
        for r in ArtworkReservation.objects.filter(order_line_id__in=[l.pk for l in lines])
    }
    for line in lines:
        art = artworks.get(line.artwork_id)
        if art is None:
            return artworks, "missing_original", f"Line #{line.pk}: original no longer exists."
        held = reservations.get(line.pk)
        if (held is None or held.state != "active" or held.artwork_id != line.artwork_id
                or held.quantity != line.quantity):
            return artworks, "invalid_hold", f"Line #{line.pk}: original's hold is missing, released, or mismatched."
        if not art.for_sale or not art.available or art.inventory < line.quantity:
            return artworks, "inventory_unavailable", f"Artwork #{art.pk}: physical sale stock is unavailable."
        if available_quantity(art, exclude_order_id=order.pk) < line.quantity:
            return artworks, "competing_hold", f"Artwork #{art.pk}: another buyer has reserved the remaining stock."
    return artworks, "", ""
