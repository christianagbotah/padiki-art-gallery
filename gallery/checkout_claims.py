"""Durable at-most-once claim for externally submitted hosted checkout requests.

The merchant may accept an initiation POST even when our connection times out.
Do not blindly send it a second time (or create another provider session).
A reserved PaymentAttempt remains status="pending" for compatibility with old
orders but has a persistent marker until a successful hosted URL or independent
provider status verification. This uses the existing model; no DB migration.
"""
from django.db import transaction

from .models import Order, PaymentAttempt
from .order_amounts import approved_checkout_total

INITIATION_CLAIM = "PADIKI_PROVIDER_INITIATION_UNCERTAIN"


def is_claimed_pending(attempt):
    return (attempt.status == "pending"
            and attempt.provider_checkout_id == INITIATION_CLAIM)


def claim_checkout(attempt):
    """Commit merchant POST intent under an order lock *before* any network I/O."""
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=attempt.order_id)
        current = PaymentAttempt.objects.select_for_update().get(pk=attempt.pk)
        if (order.status != "confirmed" or current.status != "pending"
                or current.checkout_url or current.provider_checkout_id
                or current.amount <= 0
                or current.amount != approved_checkout_total(order)):
            return False
        # A payment against a different attempt may already be in progress.
        other = PaymentAttempt.objects.filter(order=order).exclude(pk=current.pk)
        if (other.filter(status__in=("initiated","paid","refunded")).exists()
                or other.filter(status="pending",
                                provider_checkout_id=INITIATION_CLAIM).exists()):
            return False
        # An expired hold may have been legitimately reassigned to a different
        # collector after the earlier page-level check. Recheck inventory and
        # reservations under the same database transaction/physical art locks
        # BEFORE the durable marker makes an external merchant POST legal.
        from .reservations import validate_checkout_reservations_locked
        valid, _reason = validate_checkout_reservations_locked(order)
        if not valid:
            return False
        current.provider_checkout_id = INITIATION_CLAIM
        current.save(update_fields=["provider_checkout_id","updated_at"])
    attempt.provider_checkout_id = INITIATION_CLAIM
    return True


def finalize_checkout(attempt, checkout_url, external_checkout_id=""):
    """Persist a hosted URL only if the attempt is STILL unresolved.

    A fast authenticated provider callback can settle an attempt before the
    initiation HTTP request returns. Never change paid/refunded/cancelled back
    into initiated when that slower response arrives.
    """
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=attempt.order_id)
        current = PaymentAttempt.objects.select_for_update().get(pk=attempt.pk)
        if (not is_claimed_pending(current) or order.status != "confirmed"
                or current.amount != approved_checkout_total(order)):
            return None
        current.checkout_url = checkout_url
        current.provider_checkout_id = str(external_checkout_id or "")[:128]
        current.status = "initiated"
        current.save(update_fields=["checkout_url", "provider_checkout_id",
                                    "status", "updated_at"])
        attempt.checkout_url = current.checkout_url
        attempt.provider_checkout_id = current.provider_checkout_id
        attempt.status = current.status
    return checkout_url
