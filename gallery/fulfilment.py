"""Manual, auditable packing and shipping workflow for real original paintings."""
from decimal import Decimal, InvalidOperation
from django.db import transaction
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from .models import Order, OrderFulfilment

TRANSITIONS = {
    "awaiting": {"preparing"},
    "preparing": {"ready", "shipped"},
    "ready": {"collected"},
    "shipped": {"delivered"},
    "collected": set(),
    "delivered": set(),
}

def update_fulfilment(order, actor, next_status, details):
    if not (actor.is_active and actor.is_staff and actor.has_perm("gallery.change_order")):
        return None, "Gallery staff permissions are required."
    with transaction.atomic():
        locked_order = Order.objects.select_for_update().get(pk=order.pk)
        if locked_order.status not in ("paid", "fulfilled"):
            return None, "Verified payment is required before fulfilment."
        if locked_order.refund_requests.exists():
            return None, "This order has a refund record and requires manual review."
        if not locked_order.payment_attempts.filter(status="paid").exists():
            return None, "The payment gateway has not independently verified a payment."
        record, _ = OrderFulfilment.objects.select_for_update().get_or_create(order=locked_order)
        if next_status not in TRANSITIONS.get(record.status, set()):
            return None, f"Cannot move from {record.get_status_display()} to {next_status}."
        if locked_order.fulfilment == "pickup" and next_status in ("shipped", "delivered"):
            return None, "A gallery collection order cannot be dispatched."
        if locked_order.fulfilment == "delivery" and next_status in ("ready", "collected"):
            return None, "A delivery order cannot be marked gallery-collected."
        tracking = (details.get("tracking_number") or "").strip()[:120]
        courier = (details.get("courier_name") or "").strip()[:120]
        url = (details.get("tracking_url") or "").strip()[:250]
        note = (details.get("gallery_note") or "").strip()[:1500]
        if url:
            try:
                URLValidator(schemes=["https"])(url)
            except ValidationError:
                return None, "Use a valid HTTPS tracking link."
        if next_status == "shipped" and not courier:
            return None, "Enter the shipping courier before marking dispatched."
        record.status = next_status
        record.courier_name = courier or record.courier_name
        record.tracking_number = tracking or record.tracking_number
        record.tracking_url = url or record.tracking_url
        record.gallery_note = note or record.gallery_note
        record.updated_by = actor
        if next_status == "shipped":
            record.dispatched_at = timezone.now()
        if next_status in ("collected", "delivered"):
            record.completed_at = timezone.now()
            locked_order.status = "fulfilled"
            locked_order.save(update_fields=["status", "updated_at"])
        record.save()
        return record, ""


def quote_delivery(order, actor, amount):
    """Informational quote only; NEVER add this amount to a paid Hubtel order."""
    if not (actor.is_staff and actor.is_active and actor.has_perm("gallery.change_order")):
        return None, "Gallery staff permissions required."
    if order.fulfilment != "delivery":
        return None, "Delivery quotes do not apply to gallery collection."
    try:
        value = Decimal(str(amount)).quantize(Decimal("0.01"))
    except (TypeError, ValueError, InvalidOperation):
        return None, "Please enter a valid delivery quote."
    if value < Decimal("0.00") or value > Decimal("100000.00"):
        return None, "Delivery quotation outside allowed limits."
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order.pk)
        record, _ = OrderFulfilment.objects.get_or_create(order=order)
        record.shipping_quote = value
        record.updated_by = actor
        record.save(update_fields=["shipping_quote", "updated_by", "updated_at"])
    return record, ""
