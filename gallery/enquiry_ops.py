"""Restricted gallery acquisition-enquiry desk, without simulated sales or automail."""
from datetime import timedelta
from urllib.parse import urlencode
from django import forms
from django.core.paginator import Paginator
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import permission_required
from django.contrib.auth.models import User
from django.db import transaction, IntegrityError
from django.db.models import Q, Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from .models import Enquiry, EnquiryActivity, Order
from .order_amounts import has_verified_checkout_payment

CLOSED = {"converted","closed"}
STEPS = {
    "new": {"contacted","qualified","closed"},
    "contacted": {"qualified","awaiting_client","closed"},
    "qualified": {"contacted","awaiting_client","converted","closed"},
    "awaiting_client": {"contacted","qualified","converted","closed"},
    "converted": set(),
    "closed": set(),
}

class EnquiryUpdateForm(forms.Form):
    status = forms.ChoiceField(choices=Enquiry.STATUSES)
    priority = forms.ChoiceField(choices=Enquiry.PRIORITIES)
    assigned_to = forms.CharField(max_length=14, required=False)
    contact_channel = forms.ChoiceField(choices=Enquiry.CHANNELS,required=False)
    next_follow_up = forms.DateField(required=False,
                                    widget=forms.DateInput(attrs={"type":"date"}))
    note = forms.CharField(max_length=1000,required=False,
                           widget=forms.Textarea(attrs={"rows":3}))
    order_reference = forms.CharField(max_length=40,required=False)
    confirm = forms.CharField(max_length=40)

    def clean_next_follow_up(self):
        value=self.cleaned_data.get("next_follow_up")
        if value and not (timezone.localdate()-timedelta(days=30) <= value <=
                          timezone.localdate()+timedelta(days=365)):
            raise forms.ValidationError("Choose a follow-up date within the past 30 days or next year.")
        return value


@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_enquiry",raise_exception=True)
def enquiry_ops(request):
    status=(request.GET.get("status") or "")[:20]
    source=(request.GET.get("source") or "")[:12]
    priority=(request.GET.get("priority") or "")[:8]
    due=(request.GET.get("due") or "")[:12]
    q=(request.GET.get("q") or "").strip()[:100]
    queryset=Enquiry.objects.select_related(
        "artwork", "related_order", "assigned_to"
    ).order_by("-created_at", "-pk")
    if status in dict(Enquiry.STATUSES):
        queryset=queryset.filter(status=status)
    if source in dict(Enquiry.SOURCES):
        queryset=queryset.filter(source=source)
    if priority in dict(Enquiry.PRIORITIES):
        queryset=queryset.filter(priority=priority)
    if due=="due":
        queryset=queryset.exclude(status__in=CLOSED).filter(
            next_follow_up__lte=timezone.localdate()
        )
    elif due=="unscheduled":
        queryset=queryset.exclude(status__in=CLOSED).filter(
            next_follow_up__isnull=True
        )
    if q:
        queryset=queryset.filter(
            Q(reference__icontains=q)|Q(name__icontains=q)|
            Q(email__icontains=q)|Q(subject__icontains=q)
        )
    page_obj=Paginator(queryset, 20).get_page(request.GET.get("page"))
    rows=[]
    for item in page_obj:
        rows.append({
            "item":item,
            "next_states":[key for key,_ in Enquiry.STATUSES
                if key in STEPS.get(item.status,set())
                and not (item.source=="refund" and key=="converted")],
            "activities":item.activities.select_related("actor")[:5],
            "is_due":item.next_follow_up is not None
              and item.next_follow_up <= timezone.localdate() and item.status not in CLOSED,
        })
    open_enquiries=Enquiry.objects.exclude(status__in=CLOSED)
    users=[u for u in User.objects.filter(is_staff=True,is_active=True).order_by("first_name","username")
           if u.has_perm("gallery.change_enquiry")]
    context={
        "rows":rows,
        "page_obj":page_obj,
        "page_query":urlencode({k:v for k,v in {
            "status":status, "source":source, "priority":priority, "due":due, "q":q
        }.items() if v}),
        "status_options":Enquiry.STATUSES,
        "source_options":Enquiry.SOURCES,
        "priority_options":Enquiry.PRIORITIES,
        "channel_options":Enquiry.CHANNELS,
        "statuses":STEPS,
        "current_status":status,
        "current_source":source,
        "current_priority":priority,
        "current_due":due,
        "current_query":q,
        "staff_users":users,
        "today":timezone.localdate(),
        "new_total":Enquiry.objects.filter(status="new").count(),
        "open_total":open_enquiries.count(),
        "due_total":open_enquiries.filter(next_follow_up__lte=timezone.localdate()).count(),
        "converted_total":Enquiry.objects.filter(status="converted").count(),
        "refund_total":open_enquiries.filter(source="refund").count(),
    }
    response=render(request,"gallery/enquiry_ops.html",context)
    response["Cache-Control"]="private, no-store"
    response["X-Robots-Tag"]="noindex, nofollow"
    return response


@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_enquiry",raise_exception=True)
@require_POST
def enquiry_update(request, reference):
    form=EnquiryUpdateForm(request.POST)
    if not form.is_valid() or form.cleaned_data.get("confirm") != reference:
        messages.error(request,"Enter the exact enquiry reference and valid follow-up details.")
        return redirect("enquiry_ops")
    data=form.cleaned_data
    with transaction.atomic():
        item=get_object_or_404(
            Enquiry.objects.select_for_update(),reference=reference
        )
        old=item.status
        target=data["status"]
        if target != old and target not in STEPS.get(old,set()):
            messages.error(request,"This status change is not permitted. Closed enquiries cannot be reopened.")
            return redirect("enquiry_ops")
        if old in CLOSED:
            messages.error(request,"This enquiry is closed. Its audit history is preserved.")
            return redirect("enquiry_ops")
        assignee=None
        assignee_id=data["assigned_to"]
        if assignee_id:
            if not assignee_id.isdecimal():
                messages.error(request,"Choose an authorised gallery team member.")
                return redirect("enquiry_ops")
            assignee=User.objects.filter(pk=int(assignee_id),is_staff=True,is_active=True).first()
            if not assignee or not assignee.has_perm("gallery.change_enquiry"):
                messages.error(request,"Only authorised enquiry staff may be assigned.")
                return redirect("enquiry_ops")
        if target=="contacted" and old!=target and not data["contact_channel"]:
            messages.error(request,"Select how contact was made before recording a contacted lead.")
            return redirect("enquiry_ops")
        if item.source=="refund" and target=="converted":
            messages.error(request,"A refund enquiry cannot be counted as a new acquisition.")
            return redirect("enquiry_ops")
        order=None
        if target=="converted":
            if not data["order_reference"]:
                messages.error(request,"A verified paid order is required before recording an acquisition.")
                return redirect("enquiry_ops")
            order=Order.objects.filter(reference=data["order_reference"]).first()
            if not order or order.status not in ("paid","fulfilled") or (
                order.email.casefold()!=item.email.casefold()
            ) or not has_verified_checkout_payment(order):
                messages.error(request,"Order email and independently verified paid status must match the enquiry.")
                return redirect("enquiry_ops")
            from .settlement_stock import has_stock_incident
            if has_stock_incident(order):
                messages.error(request, "Payment was verified but the artwork allocation needs finance review; this is not yet a completed acquisition.")
                return redirect("enquiry_ops")
            lines=list(order.lines.all())
            if not lines or sum((line.total for line in lines),0)!=order.subtotal:
                messages.error(request,"A verified sale must include reconciled artwork lines and subtotal.")
                return redirect("enquiry_ops")
            if item.artwork_id and not any(line.artwork_id==item.artwork_id for line in lines):
                messages.error(request,"The verified order does not contain the artwork requested in this enquiry.")
                return redirect("enquiry_ops")
            if order.refund_requests.filter(status="succeeded").exists():
                messages.error(request,"A refunded order cannot be counted as a new acquisition.")
                return redirect("enquiry_ops")
            # Avoid claiming a different collector's sale as multiple converted leads.
            if Enquiry.objects.filter(status="converted",related_order=order).exclude(pk=item.pk).exists():
                messages.error(request,"This acquisition is already linked to another converted enquiry.")
                return redirect("enquiry_ops")
        item.status=target
        item.priority=data["priority"]
        item.assigned_to=assignee
        item.next_follow_up=None if target in CLOSED else data["next_follow_up"]
        item.handled=target in CLOSED
        if target=="converted":
            item.related_order=order
        if data["contact_channel"]:
            item.last_contact_channel=data["contact_channel"]
            item.last_contacted_at=timezone.now()
        if data["note"]:
            item.internal_notes=data["note"]
        try:
            with transaction.atomic():
                item.save(update_fields=[
                    "status","priority","assigned_to","next_follow_up","handled","related_order",
                    "last_contact_channel","last_contacted_at","internal_notes","updated_at"
                ])
        except IntegrityError:
            messages.error(request,"Another enquiry already references this acquisition. Refresh the desk.")
            return redirect("enquiry_ops")
        EnquiryActivity.objects.create(
            enquiry=item,from_status=old,to_status=target,
            actor=request.user,note=data["note"],channel=data["contact_channel"]
        )
    messages.success(request,"Enquiry updated and an audit entry was recorded. No email or payment was sent.")
    return redirect("enquiry_ops")
