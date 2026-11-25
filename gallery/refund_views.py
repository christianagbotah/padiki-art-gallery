"""Staff-only finance operations and verified refund callback."""
import json
import re
from django.contrib import messages
from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import permission_required
from django.http import HttpResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from .models import Order, PaymentAttempt, RefundRequest, Enquiry
from .refunds import start_refund, reconcile_refund, is_refund_ready, refund_eligibility
from .gateway_refunds import gateway_refund_ready
from .payments import is_ready
from .payment_gateways import gateway_ready
from .transactional_sms import is_sms_ready
from .order_access import link_for_order
from .reservations import reserve_for_order, release_order_reservations
from .order_amounts import approved_checkout_total
from .checkout_claims import INITIATION_CLAIM

@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_order",raise_exception=True)
def finance_ops(request):
    orders = Order.objects.prefetch_related("payment_attempts", "refund_requests", "lines__artwork", "lines__authenticity_certificate", "fulfilment_record", "sms_notices", "stock_incident").order_by("-created_at")[:100]
    pending = RefundRequest.objects.exclude(status__in=["succeeded","failed"]).select_related("order").order_by("-created_at")[:50]
    results=[]
    for order in orders:
        attempt=next((a for a in order.payment_attempts.all() if a.status in ("paid","refunded")),None)
        eligible, reason=refund_eligibility(attempt) if attempt else (False, "No verified payment")
        results.append({"order":order, "attempt":attempt, "eligible":eligible,"reason":reason,
                        "stock_incident":getattr(order, "stock_incident", None),
                        "refund_ready": (is_refund_ready() if attempt and attempt.provider == "hubtel"
                                         else gateway_refund_ready(attempt.provider) if attempt else False),
                        "refund":next(iter(order.refund_requests.all()),None),
                        "fulfilment":getattr(order, "fulfilment_record", None),
                        "lines":list(order.lines.all()),
                        "holds":list(order.lines.filter(reservation__state="active").select_related("reservation")),
                        "payment_link":link_for_order(order) if order.status=="confirmed" else "",
                        "payable_total":approved_checkout_total(order),
                        "payment_needs_review": next((
                            a for a in order.payment_attempts.all()
                            if a.status=="pending"
                            and a.provider_checkout_id==INITIATION_CLAIM
                        ), None),
                        "can_edit_delivery_quote":(
                            order.fulfilment == "delivery"
                            and order.status in ("pending","confirmed","paid")
                            and not any(a.status in ("pending","initiated","paid","refunded")
                                        for a in order.payment_attempts.all())
                            and (getattr(order, "fulfilment_record", None) is None
                                 or getattr(order.fulfilment_record, "status", "awaiting")
                                    not in ("shipped","collected","delivered"))
                        )})
    response = render(request,"gallery/finance_ops.html",{
        "rows":results,"pending_refunds":pending,
        "refund_enquiries":Enquiry.objects.filter(source="refund").order_by("-created_at")[:30],
        "payment_ready":is_ready(),
        "gateway_status": [(name, gateway_ready(code)) for code,name in PaymentAttempt.PROVIDERS],
        "sms_ready": is_sms_ready(),
        "refund_status": [(name, is_refund_ready() if code == "hubtel" else gateway_refund_ready(code))
                          for code,name in PaymentAttempt.PROVIDERS]
    })
    response["Cache-Control"] = "private, no-store, max-age=0"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response

@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_order", raise_exception=True)
@require_POST
def confirm_gallery_order(request, reference):
    if request.POST.get("confirm") != reference:
        messages.error(request,"Enter the exact order reference before confirming the artwork sale.")
        return redirect("finance_ops")
    with transaction.atomic():
        order=get_object_or_404(Order.objects.select_for_update(),reference=reference)
        if order.status not in ("pending","confirmed"):
            messages.error(request,"Only pending orders can be confirmed.")
            return redirect("finance_ops")
        total=sum((line.total for line in order.lines.all()),0)
        if not total or total!=order.subtotal:
            messages.error(request,"Order total does not match stored items.")
            return redirect("finance_ops")
        valid, reason = reserve_for_order(order)
        if not valid:
            messages.error(request, reason)
            return redirect("finance_ops")
        if order.status != "confirmed":
            order.status = "confirmed"
            order.save(update_fields=["status", "updated_at"])
    if any(gateway_ready(code) for code, _ in PaymentAttempt.PROVIDERS) and settings.EMAIL_HOST:
        try:
            payable = approved_checkout_total(order)
            if payable is None:
                instruction = (
                    "The gallery is preparing your protective packing and shipping "
                    "quotation. No payment is due until the approved full total "
                    "appears on your private order page: " + link_for_order(order)
                )
            else:
                instruction = (
                    "The complete amount approved for secure payment is ₵" +
                    format(payable, ",.2f") +
                    ". Review the itemized amount and pay using your private order link: " +
                    link_for_order(order)
                )
            send_mail("Padiki Gallery: artwork order " + order.reference,
              "Your artwork order has been confirmed by Padiki Art Gallery. " +
              instruction +
              "\nThis is not a payment receipt. We will confirm payment only after the selected provider verifies it.",
              settings.DEFAULT_FROM_EMAIL, [order.email], fail_silently=False)
        except Exception:
            messages.warning(request,"Order confirmed but the customer email could not be delivered.")
    messages.success(request,"Artwork availability confirmed. Payment access link is now available in the finance desk.")
    return redirect("finance_ops")

@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_order",raise_exception=True)
@require_POST
def cancel_unpaid_order(request, reference):
    if request.POST.get("confirm") != reference:
        messages.error(request,"Enter the exact order reference before cancelling.")
        return redirect("finance_ops")
    with transaction.atomic():
        order=get_object_or_404(Order.objects.select_for_update(),reference=reference)
        if order.status not in ("pending","confirmed"):
            messages.error(request,"Paid or fulfilled orders cannot be cancelled here.")
            return redirect("finance_ops")
        if order.payment_attempts.filter(
                Q(status__in=("initiated","paid")) |
                Q(status="pending",provider_checkout_id=INITIATION_CLAIM)
        ).exists():
            messages.error(request,"Reconcile the payment session before cancelling or releasing the artwork.")
            return redirect("finance_ops")
        released,reason=release_order_reservations(order)
        if not released:
            messages.error(request,reason)
            return redirect("finance_ops")
        order.status="cancelled"
        order.save(update_fields=["status","updated_at"])
    messages.success(request,"Unpaid order cancelled and held artworks returned to availability.")
    return redirect("finance_ops")

@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_order",raise_exception=True)
@require_POST
def request_refund(request,reference):
    order=get_object_or_404(Order,reference=reference)
    if request.POST.get("confirm") != order.reference:
        messages.error(request,"Enter the exact order reference to authorise a refund.")
        return redirect("finance_ops")
    attempt=PaymentAttempt.objects.filter(order=order,status="paid").order_by("-created_at").first()
    if not attempt:
        messages.error(request,"No independently verified payment exists for this order.")
        return redirect("finance_ops")
    provider_order_id=(request.POST.get("provider_order_id") or attempt.provider_order_id).strip()
    refund,error=start_refund(order,attempt,request.POST.get("reason",""),
                              provider_order_id,request.user)
    if error:
        messages.error(request,error)
    elif refund:
        messages.info(request,"The refund request is recorded for provider verification or staff review. "
                               "Do not send the refund again without checking the merchant account.")
    return redirect("finance_ops")

@csrf_exempt
@require_POST
def hubtel_refund_callback(request):
    if len(request.body)>16384:
        return HttpResponse(status=413)
    try:
        payload=json.loads(request.body)
    except (ValueError,UnicodeDecodeError):
        return HttpResponse(status=400)
    if not isinstance(payload,dict):
        return HttpResponse(status=400)
    data=payload.get("Data") or payload.get("data") or {}
    if not isinstance(data,dict):
        return HttpResponse(status=400)
    order_id=data.get("orderId") or data.get("OrderId")
    if not isinstance(order_id,str) or not re.fullmatch(r"[A-Za-z0-9]{8,128}",order_id):
        return HttpResponse(status=400)
    refund=RefundRequest.objects.filter(provider_order_id=order_id).select_related("attempt","order").first()
    if not refund:
        return HttpResponse(status=404)
    # An untrusted provider callback can only trigger a read-only authenticated
    # lookup. It can never, by itself, change the order or refund to succeeded.
    reconcile_refund(refund)
    return HttpResponse('{"received":true}',content_type="application/json")
