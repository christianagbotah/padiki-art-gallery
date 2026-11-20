from datetime import timedelta
from django.core.management.base import BaseCommand
from django.utils import timezone
from gallery.models import PaymentAttempt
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
