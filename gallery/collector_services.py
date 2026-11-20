"""Private collector settings, data export and commission case follow-up."""
import logging
from django.conf import settings
from django.core.mail import send_mail
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db import transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from .collector_service_forms import CollectorSettingsForm, CommissionReplyForm
from .models import (
    CollectorProfile, CollectorWishlist, CommissionRequest, CommissionMessage, Order,
)
from .rate_controls import allow_request

log=logging.getLogger(__name__)


@login_required(login_url="/collector/sign-in/")
def collector_settings(request):
    profile, _ = CollectorProfile.objects.get_or_create(user=request.user)
    if request.method == "POST":
        if not allow_request(request, "collector-profile", limit=12, seconds=3600, identity=str(request.user.pk)):
            messages.error(request, "Too many profile changes. Please try again later.")
            return redirect("collector_settings")
        form = CollectorSettingsForm(request.POST)
        if form.is_valid():
            name = form.cleaned_data["full_name"].split(" ", 1)
            with transaction.atomic():
                person = User.objects.select_for_update().get(pk=request.user.pk)
                saved_profile = CollectorProfile.objects.select_for_update().get(user=person)
                person.first_name = name[0][:150]
                person.last_name = name[1][:150] if len(name)>1 else ""
                person.save(update_fields=["first_name","last_name"])
                saved_profile.phone = form.cleaned_data["phone"]
                saved_profile.country = form.cleaned_data["country"]
                saved_profile.preferred_contact = form.cleaned_data["preferred_contact"]
                saved_profile.marketing_opt_in = form.cleaned_data["marketing_opt_in"]
                saved_profile.save(update_fields=[
                    "phone","country","preferred_contact","marketing_opt_in","updated_at"
                ])
            messages.success(request, "Your collector preferences were updated.")
            return redirect("collector_settings")
    else:
        form = CollectorSettingsForm(initial={
            "full_name": (request.user.first_name+" "+request.user.last_name).strip(),
            "phone":profile.phone,"country":profile.country,
            "preferred_contact":profile.preferred_contact,
            "marketing_opt_in":profile.marketing_opt_in,
        })
    response = render(request, "gallery/collector_settings.html",{
        "form":form, "account_email":request.user.email, "profile":profile,
    })
    response["Cache-Control"]="private, no-store"
    response["X-Robots-Tag"]="noindex, nofollow"
    return response


@login_required(login_url="/collector/sign-in/")
def collector_change_password(request):
    from django.contrib.auth.views import PasswordChangeView
    if request.method == "POST" and not allow_request(
            request,"collector-password",limit=10,seconds=3600,identity=str(request.user.pk)):
        messages.error(request,"Too many password attempts. Please try again later.")
        return redirect("collector_settings")
    view=PasswordChangeView.as_view(
        template_name="gallery/collector_change_password.html",
        success_url="/collector/settings/?password_updated=1"
    )
    response=view(request)
    response["Cache-Control"]="private, no-store"
    response["X-Robots-Tag"]="noindex, nofollow"
    return response


@login_required(login_url="/collector/sign-in/")
@require_GET
def collector_data_export(request):
    user = request.user
    profile = CollectorProfile.objects.filter(user=user).first()
    orders = Order.objects.filter(collector=user).prefetch_related("lines")
    commissions = CommissionRequest.objects.filter(customer=user).prefetch_related("conversation")
    payload={
        "exported_at":timezone.now().isoformat(),
        "collector":{
            "name":(user.first_name+" "+user.last_name).strip(),
            "email":user.email,
            "phone":profile.phone if profile else "",
            "country":profile.country if profile else "",
            "preferred_contact":profile.preferred_contact if profile else "email",
            "marketing_opt_in":profile.marketing_opt_in if profile else False,
            "email_verified_at":profile.email_verified_at.isoformat() if profile and profile.email_verified_at else None,
        },
        "saved_artworks":[{
            "title":wish.artwork.title,
            "slug":wish.artwork.slug,
            "saved_at":wish.created_at.isoformat(),
        } for wish in CollectorWishlist.objects.filter(user=user).select_related("artwork")],
        "orders":[{
            "reference":order.reference,
            "status":order.status,
            "fulfilment":order.fulfilment,
            "subtotal_cedis":str(order.subtotal),
            "placed_at":order.created_at.isoformat(),
            "artworks":[{
                "title":line.artwork_title,"quantity":line.quantity,
                "unit_price_cedis":str(line.unit_price),
            } for line in order.lines.all()],
        } for order in orders],
        "commissions":[{
            "reference":case.reference,
            "subject":case.subject,
            "status":case.status,
            "brief":case.brief,
            "quote_cedis":str(case.quote_amount) if case.quote_amount else None,
            "quote_scope":case.quote_scope,
            "quote_valid_until":case.quote_valid_until.isoformat() if case.quote_valid_until else None,
            "created_at":case.created_at.isoformat(),
            "conversation":[{
                "from_gallery":msg.from_gallery,"message":msg.body,
                "created_at":msg.created_at.isoformat(),
            } for msg in case.conversation.all()],
        } for case in commissions],
    }
    response=JsonResponse(payload,json_dumps_params={"ensure_ascii":False,"indent":2})
    response["Content-Disposition"]='attachment; filename="padiki-my-collector-data.json"'
    response["Cache-Control"]="private, no-store, max-age=0"
    response["X-Robots-Tag"]="noindex, nofollow"
    response["X-Content-Type-Options"]="nosniff"
    return response


def _can_access_case(request, case):
    user = request.user
    if user.is_authenticated and user.is_active:
        if user.is_staff and user.has_perm("gallery.change_commissionrequest"):
            return True
        return case.customer_id == user.pk
    # Anonymous guests have access only in the original submission session.
    # A reference alone never grants access.
    refs=request.session.get("padiki_commission_refs", [])
    return case.customer_id is None and isinstance(refs,list) and case.reference in refs[:8]


def commission_case(request, reference):
    case=get_object_or_404(CommissionRequest.objects.select_related("customer"), reference=reference)
    if not _can_access_case(request,case):
        raise Http404
    thread = case.conversation.select_related("sender").all()[:100]
    response = render(request, "gallery/commission_case.html",{
        "case":case,"thread":thread,"form":CommissionReplyForm(),
        "can_reply":case.status not in ("completed","declined"),
        "quote_expired":bool(case.quote_valid_until and case.quote_valid_until < timezone.localdate()),
    })
    response["Cache-Control"]="private, no-store"
    response["X-Robots-Tag"]="noindex, nofollow"
    return response


@require_POST
def commission_reply(request, reference):
    case=get_object_or_404(CommissionRequest,reference=reference)
    if not _can_access_case(request,case):
        raise Http404
    if case.status in ("completed","declined"):
        messages.error(request,"This commission is closed. Please contact the gallery for a new request.")
        return redirect("commission_case",reference=reference)
    if not allow_request(request,"commission-reply",limit=15,seconds=3600,
                         identity=str(case.pk)):
        messages.error(request,"Message limit reached. Please try again later.")
        return redirect("commission_case",reference=reference)
    form=CommissionReplyForm(request.POST)
    if not form.is_valid():
        messages.error(request,"Please provide a valid 10–2,000 character message.")
        return redirect("commission_case",reference=reference)
    is_gallery=(request.user.is_authenticated and request.user.is_active
                and request.user.is_staff and request.user.has_perm("gallery.change_commissionrequest"))
    with transaction.atomic():
        locked=CommissionRequest.objects.select_for_update().get(pk=case.pk)
        if locked.status in ("completed","declined"):
            messages.error(request,"This commission has been closed.")
            return redirect("commission_case",reference=reference)
        CommissionMessage.objects.create(
            request=locked,
            sender=request.user if request.user.is_authenticated else None,
            from_gallery=is_gallery,
            body=form.cleaned_data["message"].strip()
        )
    messages.success(request,"Your message has been added to the private conversation.")
    if settings.EMAIL_HOST:
        recipient=case.email if is_gallery else settings.SHOP_NOTIFICATION_EMAIL
        title="Padiki commission conversation: " + case.reference
        if is_gallery:
            details=("The gallery has replied to your custom artwork enquiry. "
                + ("Sign in to your collector account and open the case from your dashboard."
                   if case.customer_id else
                   "Return to the original browser session used to submit the request, or contact the gallery."))
        else:
            details="A new client message is available in the restricted commission desk."
        try:
            send_mail(title, details, settings.DEFAULT_FROM_EMAIL, [recipient], fail_silently=False)
        except Exception:
            log.warning("Commission notification email delivery failed for case %s",case.reference)
    if is_gallery:
        return redirect("commission_ops")
    return redirect("commission_case",reference=reference)
