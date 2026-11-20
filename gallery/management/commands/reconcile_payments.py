from datetime import timedelta
from django.core.management.base import BaseCommand
from django.utils import timezone
from gallery.models import PaymentAttempt, RefundRequest
from gallery.refunds import reconcile_refund, is_refund_ready
from gallery.payments import reconcile_attempt, is_ready

class Command(BaseCommand):
    help = "Reconcile pending Hubtel checkout payments using authenticated provider status lookup."
    def handle(self, *args, **options):
        if not is_ready():
            self.stdout.write("Hubtel merchant credentials not configured; no provider requests made.")
            return
        qs = PaymentAttempt.objects.filter(status="initiated",
            created_at__lte=timezone.now()-timedelta(minutes=5)).order_by("created_at")[:60]
        checked=verified=0
        for attempt in qs:
            checked += 1
            verified += int(reconcile_attempt(attempt.reference))
        self.stdout.write(f"Hubtel status checked: {checked}; verified paid: {verified}")
        if is_refund_ready():
            refunds = RefundRequest.objects.filter(status__in=["submitted", "review"]).order_by("created_at")[:30]
            refunded = sum(int(reconcile_refund(item)) for item in refunds)
            self.stdout.write(f"Refunds reconciled: {refunded}")
