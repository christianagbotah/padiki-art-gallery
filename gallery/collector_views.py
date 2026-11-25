"""Collector services: public certificate verification and staff issuance/fulfilment."""
import logging
from django.conf import settings
from django.core.mail import send_mail
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import permission_required
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST
from .certificates import issue_certificate, revoke_certificate
from .certificate_pdf import create_certificate_pdf
from .fulfilment import quote_delivery, update_fulfilment
from .models import AuthenticityCertificate, Order, OrderLine, OrderFulfilment
from .order_access import validate_link_token, link_for_order
from .order_amounts import approved_checkout_total, has_verified_checkout_payment

log = logging.getLogger(__name__)


@require_GET
def verify_certificate(request, verification_id):
    cert = get_object_or_404(
        AuthenticityCertificate.objects.select_related("artwork__image", "order_line"),
        verification_id=verification_id,
    )
    response = render(request, "gallery/verify_certificate.html", {
        "cert": cert, "verified": cert.valid,
    })
    response["Cache-Control"] = "public, max-age=120"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@require_GET
def certificate_pdf(request, reference, token, cert_reference):
    if not validate_link_token(reference, token):
        raise Http404
    cert = get_object_or_404(
        AuthenticityCertificate.objects.select_related("artwork__image", "order_line__order"),
        reference=cert_reference, order_line__order__reference=reference,
    )
    if not cert.valid or cert.order_line.order.status not in ("paid","fulfilled"):
        raise Http404
    if not has_verified_checkout_payment(cert.order_line.order):
        raise Http404
    from .settlement_stock import has_stock_incident
    if has_stock_incident(cert.order_line.order):
        raise Http404
    pdf = create_certificate_pdf(cert)
    response = HttpResponse(pdf.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{cert.reference}.pdf"'
    response["Content-Length"] = str(len(pdf.getvalue()))
    response["Cache-Control"] = "private, no-store, max-age=0"
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_order", raise_exception=True)
@require_POST
def issue_authenticity(request, order_reference, line_id):
    if request.POST.get("confirm") != order_reference:
        messages.error(request, "Type the order reference before issuing an authenticity record.")
        return redirect("finance_ops")
    line = get_object_or_404(OrderLine, pk=line_id, order__reference=order_reference)
    certificate, error = issue_certificate(line, request.user)
    if error:
        messages.error(request, error)
    else:
        messages.success(request, f"Certificate {certificate.reference} issued and recorded.")
    return redirect("finance_ops")


@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_order", raise_exception=True)
@require_POST
def revoke_authenticity(request, cert_reference):
    cert = get_object_or_404(AuthenticityCertificate, reference=cert_reference)
    if request.POST.get("confirm") != cert_reference:
        messages.error(request, "Type the exact certificate number to revoke it.")
        return redirect("finance_ops")
    _, error = revoke_certificate(cert, request.user, request.POST.get("reason", ""))
    if error:
        messages.error(request, error)
    else:
        messages.success(request, "The certificate has been revoked; public verification reflects this.")
    return redirect("finance_ops")


@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_order", raise_exception=True)
@require_POST
def set_fulfilment(request, order_reference):
    order = get_object_or_404(Order, reference=order_reference)
    if request.POST.get("confirm") != order.reference:
        messages.error(request, "Enter the order reference before changing fulfilment.")
        return redirect("finance_ops")
    record, error = update_fulfilment(order, request.user, request.POST.get("next_status"), request.POST)
    if error:
        messages.error(request, error)
    else:
        messages.success(request, f"Fulfilment updated: {record.get_status_display()}.")
    return redirect("finance_ops")


@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_order", raise_exception=True)
@require_POST
def set_delivery_quote(request, order_reference):
    order = get_object_or_404(Order, reference=order_reference)
    if request.POST.get("confirm") != order.reference:
        messages.error(request, "Enter the order reference before updating delivery quotation.")
        return redirect("finance_ops")
    record, error = quote_delivery(order, request.user, request.POST.get("shipping_quote"))
    if error:
        messages.error(request, error)
    else:
        messages.success(request, "Approved delivery amount is now included in the collector's total checkout price.")
        total = approved_checkout_total(order)
        if settings.EMAIL_HOST and order.status == "confirmed" and total is not None:
            try:
                send_mail(
                    "Padiki Art Gallery: approved delivery quotation " + order.reference,
                    "The gallery has approved a delivery quotation of ₵" +
                    format(record.shipping_quote, ",.2f") +
                    ". Your complete artwork and delivery total is ₵" +
                    format(total, ",.2f") +
                    ". Review your private order and available secure payment options: " +
                    link_for_order(order) +
                    "\nThis message is not a payment receipt. Artwork is dispatched only after provider verification.",
                    settings.DEFAULT_FROM_EMAIL, [order.email], fail_silently=False,
                )
            except Exception:
                log.warning("Delivery quotation email failed for order %s", order.reference)
                messages.warning(request, "Quote saved, but the collector email could not be delivered.")
    return redirect("finance_ops")
