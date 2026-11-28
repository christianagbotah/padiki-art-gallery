"""Collector identity, consented saved works and secure account recovery."""
import secrets
import uuid
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.db import transaction, IntegrityError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode, url_has_allowed_host_and_scheme
from django.views.decorators.http import require_safe, require_POST
from .collector_forms import CollectorJoinForm, CollectorSignInForm
from .models import Artwork, CollectorProfile, CollectorWishlist, Order, CommissionRequest
from .rate_controls import allow_request

SAVED_LIMIT = 50


def _safe_return(request, default="collector_saved"):
    target = request.POST.get("return_to", "") or request.GET.get("next", "")
    if target and target.startswith("/") and not target.startswith("//") and url_has_allowed_host_and_scheme(
            target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return target
    return reverse(default)


def _session_saved(request):
    raw = request.session.get("padiki_saved", [])
    if not isinstance(raw, list):
        return []
    ids = []
    for item in raw[:SAVED_LIMIT]:
        if isinstance(item, int) and item > 0 and item not in ids:
            ids.append(item)
    return ids


def _merge_saved(request, user):
    # Transfer only guest enquiries whose submitted email matches the verified account.
    refs=request.session.get("padiki_commission_refs",[])
    if isinstance(refs,list) and refs:
        CommissionRequest.objects.filter(
            reference__in=refs[:8],customer__isnull=True,
            email__iexact=user.email,
        ).update(customer=user)
        request.session.pop("padiki_commission_refs",None)
    # Claim earlier appointment enquiries from this browser only when the
    # visitor email matches the verified collector account.
    refs=request.session.get("padiki_viewing_refs",[])
    if isinstance(refs,list) and refs:
        from .models import GalleryViewingRequest
        GalleryViewingRequest.objects.filter(
            reference__in=refs[:10],customer__isnull=True,
            email__iexact=user.email,
        ).update(customer=user)
        request.session.pop("padiki_viewing_refs",None)
    for artwork_id in _session_saved(request):
        if Artwork.objects.filter(pk=artwork_id).exists():
            CollectorWishlist.objects.get_or_create(user=user, artwork_id=artwork_id)
    request.session.pop("padiki_saved", None)


def account_join(request):
    if request.user.is_authenticated:
        return redirect("collector_home")
    ready = bool(settings.EMAIL_HOST)
    if request.method == "POST":
        if not ready:
            messages.error(request, "Account registration is temporarily unavailable. Gallery email verification must be configured first.")
            return redirect("collector_join")
        if not allow_request(request, "collector-join", limit=4, seconds=3600):
            messages.error(request, "Too many account requests. Please try again later.")
            return redirect("collector_join")
        form = CollectorJoinForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data["email"]
            name = form.cleaned_data["full_name"].strip()
            # Do not disclose whether this email is already registered.
            try:
                with transaction.atomic():
                    if User.objects.filter(email__iexact=email).exists():
                        user = None
                    else:
                        parts=name.split(" ", 1)
                        user = User.objects.create_user(
                            username="collector_" + uuid.uuid4().hex[:25],
                            email=email, password=form.cleaned_data["password1"],
                            first_name=parts[0][:150],
                            last_name=parts[1][:150] if len(parts)>1 else "",
                            is_active=False,
                        )
                        CollectorProfile.objects.create(
                            user=user, email_normalized=email,
                            country=form.cleaned_data["country"].strip(),
                        )
            except IntegrityError:
                user = None
            if user:
                uid = urlsafe_base64_encode(force_bytes(user.pk))
                token = default_token_generator.make_token(user)
                url = settings.WAGTAILADMIN_BASE_URL.rstrip("/") + reverse(
                    "collector_activate", kwargs={"uidb64":uid,"token":token})
                try:
                    send_mail(
                        "Verify your Padiki Art Gallery collector account",
                        "Welcome to Padiki Art Gallery. Verify your email and activate your collector account:\n"
                        + url + "\n\nThis link expires after one day. If you did not register, ignore this email.",
                        settings.DEFAULT_FROM_EMAIL, [email], fail_silently=False,
                    )
                except Exception:
                    # Never leave an unusable, inactive account that blocks retries.
                    user.delete()
                    messages.error(request, "We could not deliver a verification email. Please contact the gallery.")
                    return redirect("collector_join")
            return render(request, "gallery/collector_check_email.html", status=200)
    else:
        form = CollectorJoinForm()
    response = render(request, "gallery/collector_join.html", {"form":form, "registration_ready":ready})
    response["Cache-Control"] = "private, no-store"
    return response


def account_activate(request, uidb64, token):
    try:
        user_id = force_str(urlsafe_base64_decode(uidb64))
        user = User.objects.select_related("padiki_collector").get(pk=user_id)
    except (ValueError, TypeError, OverflowError, UnicodeDecodeError, User.DoesNotExist):
        raise Http404
    if user.is_active or not default_token_generator.check_token(user, token):
        raise Http404
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=user.pk)
        if user.is_active or not default_token_generator.check_token(user, token):
            raise Http404
        user.is_active = True
        user.save(update_fields=["is_active"])
        CollectorProfile.objects.update_or_create(
            user=user, defaults={"email_verified_at":timezone.now()})
    # Avoid automatic authenticated logins from email links; request password normally.
    messages.success(request, "Your email is verified. Sign in to your collector account.")
    return redirect("collector_login")


def resend_verification(request):
    if not settings.EMAIL_HOST:
        return render(request, "gallery/collector_mail_unavailable.html", status=503)
    if request.method == "POST":
        if not allow_request(request, "collector-resend", limit=3, seconds=3600):
            messages.error(request, "Please wait before requesting another verification email.")
            return redirect("collector_resend")
        email=(request.POST.get("email") or "").strip().lower()[:254]
        from django.core.validators import validate_email
        from django.core.exceptions import ValidationError
        try:
            validate_email(email)
        except ValidationError:
            email=""
        if email:
            user=User.objects.filter(email__iexact=email, is_active=False).first()
            if user and CollectorProfile.objects.filter(user=user, email_verified_at__isnull=True).exists():
                uid=urlsafe_base64_encode(force_bytes(user.pk))
                token=default_token_generator.make_token(user)
                link=settings.WAGTAILADMIN_BASE_URL.rstrip("/")+reverse(
                    "collector_activate",kwargs={"uidb64":uid,"token":token})
                try:
                    send_mail("Verify your Padiki Art Gallery collector account",
                        "Use this private, one-day link to verify your Padiki Art Gallery collector account:\n"+link,
                        settings.DEFAULT_FROM_EMAIL,[email],fail_silently=False)
                except Exception:
                    messages.warning(request,"We were unable to deliver the verification email.")
        return redirect("collector_check_email")
    return render(request,"gallery/collector_resend.html")


def account_login(request):
    if request.user.is_authenticated:
        return redirect("collector_home")
    form = CollectorSignInForm(request.POST or None)
    if request.method == "POST":
        if not allow_request(request, "collector-login-ip", limit=18, seconds=900):
            messages.error(request, "Too many sign-in attempts. Please try again later.")
        elif form.is_valid():
            email = form.cleaned_data["email"]
            if not allow_request(request, "collector-login", limit=8, seconds=900, identity=email):
                messages.error(request, "Too many sign-in attempts. Please try again later.")
            else:
                candidate = User.objects.filter(email__iexact=email).order_by("pk").first()
                authenticated = authenticate(
                    request, username=candidate.username if candidate else "__unknown_collector__",
                    password=form.cleaned_data["password"]
                )
                if authenticated and authenticated.is_active:
                    login(request, authenticated)
                    _merge_saved(request, authenticated)
                    return redirect(_safe_return(request, "collector_home"))
                messages.error(request, "Incorrect credentials, or your email has not been verified.")
    response = render(request, "gallery/collector_login.html", {"form":form})
    response["Cache-Control"] = "private, no-store"
    return response


@login_required(login_url="/collector/sign-in/")
def account_home(request):
    all_saved = CollectorWishlist.objects.filter(user=request.user)
    saved_total = all_saved.count()
    saved = all_saved.select_related("artwork__image")[:8]
    orders = Order.objects.filter(collector=request.user).prefetch_related("lines")[:20]
    commissions = CommissionRequest.objects.filter(customer=request.user)[:20]
    from .order_access import link_for_order
    order_rows=[{"order":order,"link":link_for_order(order)} for order in orders]
    from .models import GalleryViewingRequest
    viewings=GalleryViewingRequest.objects.filter(customer=request.user).select_related("artwork").order_by("-created_at")[:20]
    response = render(request, "gallery/collector_home.html",
                      {"saved":saved,"saved_total":saved_total, "order_rows":order_rows, "commissions":commissions,"viewings":viewings})
    response["Cache-Control"] = "private, no-store"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@require_POST
def account_logout(request):
    if request.user.is_authenticated:
        logout(request)
    return redirect("collector_login")


@require_safe
def saved_artworks(request):
    if request.user.is_authenticated:
        artwork_list = Artwork.objects.filter(
            collector_wishes__user=request.user).select_related("image").order_by("-collector_wishes__created_at")[:SAVED_LIMIT]
    else:
        artwork_list = Artwork.objects.filter(pk__in=_session_saved(request)).select_related("image")
    response = render(request, "gallery/collector_saved.html", {"artworks":artwork_list})
    # Wishlists are personal to the browser session/account; don't allow
    # caches or crawlers to treat this view as public collection content.
    response["Cache-Control"] = "private, no-store, max-age=0"
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Pragma"] = "no-cache"
    return response


@require_POST
def toggle_saved(request, slug):
    artwork = get_object_or_404(Artwork, slug=slug)
    if request.user.is_authenticated:
        wish = CollectorWishlist.objects.filter(user=request.user, artwork=artwork)
        if wish.exists():
            wish.delete()
            messages.success(request, "Artwork removed from your saved collection.")
        elif CollectorWishlist.objects.filter(user=request.user).count() < SAVED_LIMIT:
            CollectorWishlist.objects.get_or_create(user=request.user, artwork=artwork)
            messages.success(request, "Saved to your private collection.")
        else:
            messages.error(request, "Your saved collection can hold up to 50 artworks.")
    else:
        saved = _session_saved(request)
        if artwork.pk in saved:
            saved.remove(artwork.pk)
            messages.success(request, "Artwork removed from your saved collection.")
        elif len(saved) < SAVED_LIMIT:
            saved.append(artwork.pk)
            messages.success(request, "Saved on this device. Create an account to keep it across devices.")
        else:
            messages.error(request, "Your saved collection can hold up to 50 artworks.")
        request.session["padiki_saved"] = saved
        request.session.modified = True
    return redirect(_safe_return(request))


class SecureCollectorPasswordReset:
    """Custom wrapper around Django's built-in email-only reset view."""
    @staticmethod
    def view(request):
        from django.contrib.auth.views import PasswordResetView
        if not settings.EMAIL_HOST:
            return render(request, "gallery/collector_mail_unavailable.html", status=503)
        if request.method == "POST" and not allow_request(request, "collector-reset", limit=4, seconds=3600):
            messages.error(request, "Please wait before requesting another recovery email.")
            return redirect("collector_reset")
        return PasswordResetView.as_view(
            template_name="gallery/collector_password_reset.html",
            email_template_name="gallery/emails/password_reset.txt",
            subject_template_name="gallery/emails/password_reset_subject.txt",
            success_url="/collector/check-email/",
        )(request)
