"""The immutable amount a collector must approve before a hosted checkout.

Pickup = original artwork subtotal. Delivery = subtotal plus a staff-approved,
nonnegative shipping quote. A missing quote never results in an incomplete charge.
Always compare the resulting Decimal with the provider-confirmed amount.
"""
from decimal import Decimal, InvalidOperation
from .models import OrderFulfilment

MAX_PAYMENT = Decimal("9999999999.99")


def approved_checkout_total(order):
    art = order.subtotal
    if not isinstance(art, Decimal) or not art.is_finite() or art <= 0:
        return None
    if order.fulfilment == "pickup":
        total = art
    elif order.fulfilment == "delivery":
        try:
            quote = order.fulfilment_record.shipping_quote
        except OrderFulfilment.DoesNotExist:
            return None
        if (quote is None or not isinstance(quote, Decimal)
                or not quote.is_finite() or quote < Decimal("0")
                or quote > Decimal("100000.00")):
            return None
        total = art + quote
    else:
        return None
    if not total.is_finite() or total > MAX_PAYMENT:
        return None
    try:
        if total != total.quantize(Decimal("0.01")):
            return None
    except InvalidOperation:
        return None
    return total


def verified_paid_attempt(order):
    """Find a provider-verified payment for the exact approved checkout amount.

    When payment_attempts have been prefetched, do not issue a query for
    each individual order in the staff dashboard or CSV export.
    """
    expected = approved_checkout_total(order)
    if expected is None:
        return None
    for attempt in order.payment_attempts.all():
        if (attempt.status == "paid" and attempt.verified_at is not None
                and attempt.amount == expected):
            return attempt
    return None


def has_verified_checkout_payment(order):
    """A paid status alone never certifies a collection or a sale."""
    return verified_paid_attempt(order) is not None
