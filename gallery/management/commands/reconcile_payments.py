"""Reconcile verified gallery payments and deliver queued receipts safely."""
from datetime import timedelta
from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone
from gallery.models import PaymentAttempt, RefundRequest
from gallery.refunds import reconcile_refund, is_refund_ready
from gallery.gateway_refunds import gateway_refund_ready
from gallery.payments import reconcile_attempt
from gallery.checkout_claims import INITIATION_CLAIM
from gallery.payment_gateways import gateway_ready, verify_gateway_attempt
from gallery.transactional_sms import dispatch_queued_sms, is_sms_ready


class Command(BaseCommand):
    help = "Reconcile Hubtel/Paystack/Flutterwave payments and dispatch verified order SMS."

    def handle(self, *args, **options):
        if any(gateway_ready(g) for g in ("hubtel", "paystack", "flutterwave")):
            qs = PaymentAttempt.objects.filter(
                Q(status="initiated") |
                Q(status="pending", provider_checkout_id=INITIATION_CLAIM),
                created_at__lte=timezone.now()-timedelta(minutes=5)
            ).order_by("-created_at")[:60]
            checked = verified = 0
            for attempt in qs:
                if not gateway_ready(attempt.provider):
                    continue
                checked += 1
                verified += int(reconcile_attempt(attempt.reference) if attempt.provider == "hubtel"
                                else verify_gateway_attempt(attempt))
            self.stdout.write(
                f"Provider checkouts checked (including uncertain initiations): {checked}; independently verified paid: {verified}"
            )
        else:
            self.stdout.write("Padiki payment providers disabled; no payment requests made.")

        if is_refund_ready() or any(gateway_refund_ready(g) for g in ("paystack", "flutterwave")):
            refunds = RefundRequest.objects.filter(
                status__in=["submitted", "review"]
            ).order_by("created_at")[:30]
            refunded = sum(int(reconcile_refund(item)) for item in refunds)
            self.stdout.write(f"Refunds reconciled: {refunded}")

        if is_sms_ready():
            self.stdout.write(f"Verified order SMS accepted: {dispatch_queued_sms(limit=25)}")
        else:
            self.stdout.write("Padiki transactional SMS disabled; no SMS requests made.")
