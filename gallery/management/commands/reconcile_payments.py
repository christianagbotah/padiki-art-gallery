from datetime import timedelta
from django.core.management.base import BaseCommand
from django.utils import timezone
from gallery.models import PaymentAttempt, RefundRequest
from gallery.refunds import reconcile_refund, is_refund_ready
from gallery.payments import reconcile_attempt, is_ready
from gallery.payment_gateways import gateway_ready, verify_gateway_attempt

class Command(BaseCommand):
    help = "Reconcile pending Hubtel, Paystack and Flutterwave checkout payments using provider APIs."
    def handle(self, *args, **options):
        if not any(gateway_ready(g) for g in ("hubtel","paystack","flutterwave")):
            self.stdout.write("Padiki payment providers disabled; no requests made.")
            return
        qs = PaymentAttempt.objects.filter(status="initiated",
            created_at__lte=timezone.now()-timedelta(minutes=5)).order_by("created_at")[:60]
        checked=verified=0
        for attempt in qs:
            checked += 1
            if gateway_ready(attempt.provider):
                verified += int(reconcile_attempt(attempt.reference) if attempt.provider == "hubtel"
                                else verify_gateway_attempt(attempt))
        self.stdout.write(f"Provider checkouts checked: {checked}; independently verified paid: {verified}")
        if is_refund_ready():
            refunds = RefundRequest.objects.filter(status__in=["submitted", "review"]).order_by("created_at")[:30]
            refunded = sum(int(reconcile_refund(item)) for item in refunds)
            self.stdout.write(f"Refunds reconciled: {refunded}")
