"""Staff-only commissioned-artwork case management and status audit."""
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import permission_required
from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from .models import CommissionRequest, CommissionEvent

ALLOWED_TRANSITIONS = {
    "new": {"reviewing", "declined"},
    "reviewing": {"quoted", "declined"},
    "quoted": {"accepted", "declined"},
    "accepted": {"completed", "declined"},
    "declined": set(),
    "completed": set(),
}


@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_commissionrequest", raise_exception=True)
def commission_ops(request):
    status = request.GET.get("status", "")[:20]
    queryset = CommissionRequest.objects.select_related("customer").order_by("-created_at")
    if status in dict(CommissionRequest.STATUS):
        queryset = queryset.filter(status=status)
    records = []
    for item in queryset[:80]:
        records.append({
            "request":item,
            "next_states": sorted(ALLOWED_TRANSITIONS.get(item.status, [])),
            "events":item.audit_events.select_related("actor")[:5],
        })
    response = render(request, "gallery/ops_commissions.html", {
        "records":records, "current_status":status,
        "status_options":CommissionRequest.STATUS,
    })
    response["Cache-Control"] = "private, no-store"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_commissionrequest", raise_exception=True)
@require_POST
def commission_status(request, reference):
    next_state = request.POST.get("status", "")
    if request.POST.get("confirm", "") != reference:
        messages.error(request, "Type the exact commission reference to change its status.")
        return redirect("commission_ops")
    notes = request.POST.get("gallery_notes", "").strip()
    if len(notes) > 4000:
        messages.error(request, "The internal note is too long.")
        return redirect("commission_ops")
    with transaction.atomic():
        item = get_object_or_404(
            CommissionRequest.objects.select_for_update(), reference=reference)
        if next_state not in ALLOWED_TRANSITIONS.get(item.status, set()):
            messages.error(request, "This commission status change is not permitted.")
            return redirect("commission_ops")
        original = item.status
        item.status = next_state
        if notes:
            item.gallery_notes = notes
        item.save(update_fields=["status","gallery_notes","updated_at"])
        CommissionEvent.objects.create(
            request=item, from_status=original,
            to_status=next_state, actor=request.user)
    if settings.EMAIL_HOST:
        try:
            send_mail(
                "Padiki Art Gallery commission update: " + item.reference,
                "Your custom artwork enquiry " + item.reference + " is now marked: "
                + item.get_status_display()
                + ". The gallery will contact you directly with any details or quotation.",
                settings.DEFAULT_FROM_EMAIL, [item.email], fail_silently=False)
        except Exception:
            messages.warning(request, "Status saved, but customer email could not be delivered.")
    messages.success(request, "Commission status updated and recorded in its audit history.")
    return redirect("commission_ops")
