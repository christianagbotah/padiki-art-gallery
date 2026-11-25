"""Private staff revenue and catalogue intelligence. No invented sales."""
import csv
from datetime import timedelta
from decimal import Decimal
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import permission_required
from django.db.models import Count, Sum
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from .order_amounts import verified_paid_attempt
from .models import Artwork, Order, OrderLine, RefundRequest, CommissionRequest, CollectorWishlist, CollectorProfile, GalleryViewingRequest, Enquiry

PERIODS = {7:"7 days",30:"30 days",90:"90 days",365:"12 months"}
FINANCIAL_STATES = ("paid","fulfilled","refund_pending")


def _period(request):
    try:
        days=int(request.GET.get("days","30"))
    except (ValueError,TypeError):
        days=30
    if days not in PERIODS:
        days=30
    return days, timezone.now()-timedelta(days=days)


def _metrics(since):
    orders=Order.objects.filter(created_at__gte=since)
    statuses=dict(orders.values_list("status").annotate(n=Count("id")))
    # The dashboard must use the *same* verified, exact approved amount
    # gate as fulfilment and acquisition conversion. A manually set "paid"
    # status or a gateway amount mismatch must never inflate sales.
    candidates=orders.filter(status__in=FINANCIAL_STATES).select_related(
        "fulfilment_record"
    ).prefetch_related("payment_attempts")
    financial=[]
    from .models import PaymentStockIncident
    candidates = list(candidates)
    incident_ids = set(PaymentStockIncident.objects.filter(
        order_id__in=[order.pk for order in candidates]
    ).values_list("order_id", flat=True))
    for order in candidates:
        attempt=verified_paid_attempt(order)
        if attempt is not None and order.pk not in incident_ids:
            financial.append((order, attempt))
    financial_ids=[order.pk for order, _ in financial]
    paid_count=len(financial)
    # Count each verified order once. Distinct paid attempts on one order
    # must not silently double-count the same artwork acquisition.
    paid_total=sum((attempt.amount for _, attempt in financial),Decimal("0.00"))
    refunds=RefundRequest.objects.filter(
        verified_at__gte=since, status="succeeded")
    refunds_total=refunds.aggregate(value=Sum("amount"))["value"] or Decimal("0.00")
    commissions=CommissionRequest.objects.filter(created_at__gte=since)
    # Visitor relationships are separate from verified transaction values.
    leads=Enquiry.objects.filter(created_at__gte=since).exclude(source="refund")
    pipeline_open=Enquiry.objects.exclude(status__in=["closed","converted"])
    verified_lead_acquisitions=Enquiry.objects.filter(
        status="converted",related_order_id__in=financial_ids,
        related_order__status__in=["paid","fulfilled"],
    ).distinct()
    # Count order-line quantities only from payment-verified, non-refunded orders.
    top_sales=list(
        OrderLine.objects.filter(order_id__in=financial_ids)
        .values("artwork_title").annotate(qty=Sum("quantity"))
        .order_by("-qty","artwork_title")[:6]
    )
    top_saved=list(
        Artwork.objects.filter(collector_wishes__isnull=False)
        .annotate(saves=Count("collector_wishes"))
        .order_by("-saves","title").values("title","slug","saves")[:6]
    )
    daily={}
    for order, attempt in financial:
        day=timezone.localdate(order.created_at).isoformat()
        daily[day]=daily.get(day,Decimal("0.00"))+attempt.amount
    last_days=[timezone.localdate()-timedelta(days=i) for i in range(13,-1,-1)]
    bars=[{"label":day.strftime("%d %b"),"value":daily.get(day.isoformat(),Decimal("0"))} for day in last_days]
    ceiling=max((b["value"] for b in bars),default=Decimal("0"))
    for b in bars:
        b["height"] = max(2,int(b["value"]/ceiling*100)) if ceiling else 2
    return {
        "order_total":orders.count(), "status_counts":statuses,
        "verified_orders":paid_count, "verified_sales":paid_total,
        "paid_stock_exceptions":len(incident_ids),
        "verified_refunds":refunds_total,
        "enquiry_leads":leads.count(),
        "enquiries_new":Enquiry.objects.filter(status="new").count(),
        "enquiries_follow_up_due":pipeline_open.filter(next_follow_up__lte=timezone.localdate()).count(),
        "enquiries_verified_conversions":verified_lead_acquisitions.count(),
        "commissions_total":commissions.count(),
        "commissions_pending":commissions.filter(status__in=["new","reviewing"]).count(),
        "viewing_requests":GalleryViewingRequest.objects.filter(created_at__gte=since).count(),
        "viewings_awaiting":GalleryViewingRequest.objects.filter(status="requested").count(),
        "wishlist_saves":CollectorWishlist.objects.count(),
        "collector_accounts":CollectorProfile.objects.filter(
            email_verified_at__isnull=False).count(),
        "top_sales":top_sales,"top_saved":top_saved,"bars":bars,
        "has_sales":ceiling>0,
        "artwork_stock":Artwork.objects.filter(available=True,inventory__gt=0).count(),
    }


@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_order",raise_exception=True)
def sales_insights(request):
    days,since=_period(request)
    context=_metrics(since)
    context.update({"days":days,"periods":PERIODS,"as_of":timezone.now()})
    response=render(request,"gallery/ops_insights.html",context)
    response["Cache-Control"]="private, no-store"
    response["X-Robots-Tag"]="noindex, nofollow"
    return response


@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_order",raise_exception=True)
def export_sales_csv(request):
    days,since=_period(request)
    response=HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"]=f'attachment; filename="padiki-finance-{days}days.csv"'
    response["Cache-Control"]="private, no-store"
    response["X-Robots-Tag"]="noindex, nofollow"
    response.write("\ufeff")  # Excel UTF-8 BOM
    writer=csv.writer(response)
    writer.writerow(["Order reference","Placed UTC","Fulfilment","Order status",
                     "Verified provider payment","Artwork subtotal (cedis)",
                     "Approved delivery (cedis)","Verified collection (cedis)"])
    for order in Order.objects.filter(created_at__gte=since).select_related(
            "fulfilment_record").prefetch_related(
            "payment_attempts").order_by("-created_at"):
        paid=(verified_paid_attempt(order) if order.status in FINANCIAL_STATES
              else None)
        verified=paid is not None
        fulfilment=getattr(order,"fulfilment_record",None)
        shipping=(fulfilment.shipping_quote if fulfilment and order.fulfilment=="delivery"
                  else None)
        writer.writerow([order.reference,order.created_at.isoformat(),order.fulfilment,
                         order.status,"YES" if verified else "NO",
                         str(order.subtotal) if verified else "0.00",
                         str(shipping) if verified and shipping is not None else "0.00",
                         str(paid.amount) if verified else "0.00"])
    return response
