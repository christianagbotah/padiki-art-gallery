"""Gallery viewing requests, private status tracking and staff calendar controls.

A visitor's chosen date/time is a *preference*, not guaranteed availability.
Only gallery staff can confirm it. A single lock row serializes approvals so
two gallery sessions cannot approve overlapping private viewings.
"""
from datetime import datetime, timedelta, timezone as utc_timezone
from zoneinfo import ZoneInfo
from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import permission_required
from django.core.mail import send_mail
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from .models import (
    Artwork, GalleryViewingRequest, GalleryViewingEvent, GalleryViewingCalendarLock,
)
from .rate_controls import allow_request
from .viewing_forms import GalleryViewingForm
from .viewing_schedule import (evaluate_viewing_window, configured_weekly_windows,
                               upcoming_closures)

HOLD_GAP_MINUTES = 90
VIEWING_STATES = {
    "requested": {"confirmed", "declined", "cancelled"},
    "confirmed": {"completed", "cancelled"},
    "declined": set(),
    "cancelled": set(),
    "completed": set(),
}


def _viewer_can_access(request, booking):
    user = request.user
    if user.is_authenticated and user.is_active:
        if user.is_staff and user.has_perm("gallery.change_galleryviewingrequest"):
            return True
        return booking.customer_id == user.pk
    refs = request.session.get("padiki_viewing_refs", [])
    return (booking.customer_id is None and isinstance(refs, list)
            and booking.reference in refs[:10])


def _send_notice(booking, message):
    if not settings.EMAIL_HOST:
        return False
    try:
        send_mail(
            "Padiki Art Gallery viewing request " + booking.reference,
            message, settings.DEFAULT_FROM_EMAIL, [booking.email], fail_silently=False
        )
        return True
    except Exception:
        return False


def request_viewing(request):
    if request.method == "POST":
        if not allow_request(request, "viewing-request", limit=5, seconds=86400):
            messages.error(request, "You have reached today's viewing-request limit. Please contact the gallery directly.")
            return redirect("viewing_request")
        form = GalleryViewingForm(request.POST)
        if form.is_valid():
            values = form.cleaned_data
            user = request.user if request.user.is_authenticated else None
            if user and user.is_active and not user.is_staff and values["email"] != user.email.lower():
                form.add_error("email", "Use the email associated with your collector account.")
            else:
                booking = GalleryViewingRequest.objects.create(
                    customer=user, artwork=values["artwork"],
                    name=values["name"], email=values["email"], phone=values["phone"],
                    mode=values["mode"], preferred_date=values["preferred_date"],
                    preferred_time=values["preferred_time"],
                    number_of_guests=values["number_of_guests"],
                    message=values["message"].strip(),
                )
                if not user:
                    refs=request.session.get("padiki_viewing_refs", [])
                    if not isinstance(refs, list):
                        refs=[]
                    request.session["padiki_viewing_refs"] = (
                        [booking.reference] +
                        [ref for ref in refs if isinstance(ref,str) and ref != booking.reference]
                    )[:10]
                    request.session.modified=True
                if settings.EMAIL_HOST:
                    _send_notice(booking,
                        "Thank you for requesting a private viewing with Padiki Art Gallery. "
                        "Your request " + booking.reference +
                        " is awaiting gallery confirmation. Do not travel before receiving confirmation.")
                    try:
                        send_mail(
                            "New Padiki viewing request " + booking.reference,
                            "A viewing request needs review. Open the restricted gallery Viewing Desk.",
                            settings.DEFAULT_FROM_EMAIL,
                            [settings.SHOP_NOTIFICATION_EMAIL], fail_silently=False)
                    except Exception:
                        pass
                request.session["padiki_viewing_last"] = booking.reference
                return redirect("viewing_received")
    else:
        initial = {}
        if request.user.is_authenticated:
            initial = {
                "name":(request.user.first_name+" "+request.user.last_name).strip(),
                "email":request.user.email,
            }
        artwork_slug=request.GET.get("artwork", "")[:260]
        if artwork_slug:
            artwork=Artwork.objects.filter(slug=artwork_slug).first()
            if artwork:
                initial["artwork"]=artwork
        form=GalleryViewingForm(initial=initial)
    hero_artwork=Artwork.objects.filter(image__isnull=False).order_by("-featured","-created_at").first()
    windows=configured_weekly_windows()
    response=render(request, "gallery/viewing_request.html", {
        "form":form, "hero_artwork":hero_artwork,
        "weekly_windows":windows, "has_hours":bool(windows),
    })
    response["Cache-Control"]="private, no-store"
    return response


def viewing_received(request):
    reference=request.session.pop("padiki_viewing_last", "")
    if not reference:
        return redirect("viewing_request")
    response=render(request, "gallery/viewing_received.html", {"reference":reference})
    response["Cache-Control"]="private, no-store"
    response["X-Robots-Tag"]="noindex, nofollow"
    return response


def viewing_status(request, reference):
    booking=get_object_or_404(
        GalleryViewingRequest.objects.select_related("artwork__image"), reference=reference)
    if not _viewer_can_access(request, booking):
        raise Http404
    response=render(request, "gallery/viewing_status.html", {
        "booking":booking,
        "can_cancel":booking.status in ("requested", "confirmed"),
    })
    response["Cache-Control"]="private, no-store"
    response["X-Robots-Tag"]="noindex, nofollow"
    return response


def _ics_escape(value):
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")


@require_GET
def confirmed_calendar(request, reference):
    """Private one-off calendar file, never an externally accessible ICS feed."""
    booking=get_object_or_404(GalleryViewingRequest,reference=reference)
    if not _viewer_can_access(request, booking):
        raise Http404
    if booking.status not in ("confirmed", "completed"):
        raise Http404
    local=datetime.combine(booking.preferred_date,booking.preferred_time).replace(
        tzinfo=ZoneInfo("Africa/Accra")
    )
    start=local.astimezone(utc_timezone.utc)
    end=(local+timedelta(minutes=HOLD_GAP_MINUTES)).astimezone(utc_timezone.utc)
    issued=timezone.now().astimezone(utc_timezone.utc)
    status_url="https://padikiartgallery.com/viewing/request/"+booking.reference+"/"
    summary="Padiki Art Gallery - Private Viewing"
    description=("Open your private request page for confirmed details: " +status_url)
    location=("Virtual art viewing (join link in private booking)"
              if booking.mode=="virtual" else "Padiki Art Gallery, Accra, Ghana")
    # This calendar entry intentionally excludes the private virtual meeting URL,
    # phone, email and visitor name so forwarding a file cannot reveal them.
    lines=[
        "BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//Padiki Art Gallery//Private Viewing//EN",
        "CALSCALE:GREGORIAN","METHOD:PUBLISH","BEGIN:VEVENT",
        "UID:"+booking.reference+"@padikiartgallery.com",
        "DTSTAMP:"+issued.strftime("%Y%m%dT%H%M%SZ"),
        "DTSTART:"+start.strftime("%Y%m%dT%H%M%SZ"),
        "DTEND:"+end.strftime("%Y%m%dT%H%M%SZ"),
        "SUMMARY:"+_ics_escape(summary),
        "DESCRIPTION:"+_ics_escape(description),
        "LOCATION:"+_ics_escape(location),
        "STATUS:CONFIRMED", "END:VEVENT", "END:VCALENDAR","",
    ]
    response=HttpResponse("\r\n".join(lines),content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"]='attachment; filename="padiki-private-viewing.ics"'
    response["Cache-Control"]="private, no-store, max-age=0"
    response["X-Robots-Tag"]="noindex, nofollow"
    return response


@require_POST
def viewing_cancel(request, reference):
    booking=get_object_or_404(GalleryViewingRequest, reference=reference)
    if not _viewer_can_access(request, booking):
        raise Http404
    if not allow_request(request,"viewing-cancel",limit=6,seconds=3600):
        messages.error(request, "Too many requests. Please contact the gallery.")
        return redirect("viewing_status",reference=reference)
    with transaction.atomic():
        locked=GalleryViewingRequest.objects.select_for_update().get(pk=booking.pk)
        if locked.status not in ("requested", "confirmed"):
            messages.error(request, "This appointment cannot be cancelled online.")
            return redirect("viewing_status",reference=reference)
        was=locked.status
        locked.status="cancelled"
        locked.save(update_fields=["status", "updated_at"])
        GalleryViewingEvent.objects.create(
            request=locked,from_status=was,to_status="cancelled",
            actor=request.user if request.user.is_authenticated else None,
            note="Cancelled from private visitor page")
    messages.success(request,"Your appointment request has been cancelled.")
    return redirect("viewing_status",reference=reference)


def _conflicts(booking):
    """Compare local Ghana preferred times; all formats share one gallery appointment calendar."""
    start=datetime.combine(booking.preferred_date, booking.preferred_time)
    for existing in GalleryViewingRequest.objects.filter(
        status="confirmed",preferred_date=booking.preferred_date,
    ).exclude(pk=booking.pk).only("preferred_time","preferred_date"):
        other=datetime.combine(existing.preferred_date, existing.preferred_time)
        if abs(start-other) < timedelta(minutes=HOLD_GAP_MINUTES):
            return True
    return False


@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_galleryviewingrequest",raise_exception=True)
def viewing_ops(request):
    date_filter=(request.GET.get("date") or "")[:10]
    status_filter=(request.GET.get("status") or "")[:16]
    bookings=GalleryViewingRequest.objects.select_related(
        "artwork", "decided_by").order_by("preferred_date","preferred_time","pk")
    if date_filter:
        try:
            date=datetime.strptime(date_filter,"%Y-%m-%d").date()
        except ValueError:
            date_filter=""
        else:
            bookings=bookings.filter(preferred_date=date)
    if status_filter in dict(GalleryViewingRequest.STATUS):
        bookings=bookings.filter(status=status_filter)
    results=list(bookings[:100])
    today=timezone.localdate()
    summary={
        "awaiting": GalleryViewingRequest.objects.filter(status="requested").count(),
        "confirmed": GalleryViewingRequest.objects.filter(status="confirmed",preferred_date__gte=today).count(),
        "past": GalleryViewingRequest.objects.filter(status="completed").count(),
    }
    response=render(request,"gallery/viewing_ops.html",{
        "bookings":results,"status_filter":status_filter,
        "date_filter":date_filter,"status_options":GalleryViewingRequest.STATUS,
        "summary":summary,"today":today,
        "weekly_windows":configured_weekly_windows(),
        "upcoming_closures":upcoming_closures(today),
    })
    response["Cache-Control"]="private, no-store"
    response["X-Robots-Tag"]="noindex, nofollow"
    return response


@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_galleryviewingrequest",raise_exception=True)
@require_POST
def viewing_decision(request, reference):
    target=(request.POST.get("status") or "")[:16]
    if request.POST.get("confirm") != reference:
        messages.error(request,"Enter the exact viewing reference to confirm the change.")
        return redirect("viewing_ops")
    note=(request.POST.get("staff_note") or "").strip()[:500]
    meeting_url=(request.POST.get("meeting_url") or "").strip()
    visitor_instructions=(request.POST.get("visit_instructions") or "").strip()[:500]
    if target not in ("confirmed","declined","completed","cancelled"):
        messages.error(request,"Invalid appointment status.")
        return redirect("viewing_ops")
    with transaction.atomic():
        # Serialises schedule approvals across simultaneous Gunicorn processes.
        GalleryViewingCalendarLock.objects.select_for_update().get_or_create(name="padiki")
        booking=get_object_or_404(
            GalleryViewingRequest.objects.select_for_update(),reference=reference)
        if target not in VIEWING_STATES.get(booking.status,set()):
            messages.error(request,"This viewing state cannot change in that direction.")
            return redirect("viewing_ops")
        if target == "confirmed":
            allowed, reason = evaluate_viewing_window(
                booking.mode, booking.preferred_date, booking.preferred_time
            )
            if not allowed:
                messages.error(request, "This viewing conflicts with the gallery schedule: " + reason)
                return redirect("viewing_ops")
            if booking.mode == "virtual":
                if not meeting_url or len(meeting_url) > 400:
                    messages.error(request,"Supply the secure HTTPS virtual meeting link before confirming.")
                    return redirect("viewing_ops")
                try:
                    URLValidator(schemes=["https"])(meeting_url)
                except ValidationError:
                    messages.error(request,"Virtual meeting links must be a valid HTTPS URL.")
                    return redirect("viewing_ops")
            requested=datetime.combine(booking.preferred_date,booking.preferred_time)
            now=datetime.combine(timezone.localdate(),timezone.localtime().time().replace(tzinfo=None))
            if requested <= now:
                messages.error(request,"The proposed date and time have passed. Ask the visitor for a new request.")
                return redirect("viewing_ops")
            if _conflicts(booking):
                messages.error(request,"Another confirmed private viewing overlaps this time. Choose a different request.")
                return redirect("viewing_ops")
        if target == "completed":
            if booking.preferred_date > timezone.localdate():
                messages.error(request,"A future gallery appointment cannot be marked completed.")
                return redirect("viewing_ops")
        previous=booking.status
        booking.status=target
        booking.decided_by=request.user
        booking.staff_note=note
        if target=="confirmed":
            booking.confirmed_at=timezone.now()
            booking.meeting_url=meeting_url if booking.mode == "virtual" else ""
            booking.visit_instructions=visitor_instructions
        booking.save(update_fields=[
            "status","decided_by","staff_note","meeting_url","visit_instructions",
            "confirmed_at","updated_at"
        ])
        GalleryViewingEvent.objects.create(
            request=booking,from_status=previous,to_status=target,
            actor=request.user,note=note)
    if target=="confirmed":
        details=(
            "Your Padiki Art Gallery viewing request " + reference + " has been confirmed.\n"
            "Mode: " + booking.get_mode_display() + "\n"
            "Date: " + booking.preferred_date.isoformat() + "\n"
            "Time: " + booking.preferred_time.strftime("%H:%M") + " GMT (Accra).\n"
            + ("Private meeting link: " + booking.meeting_url + "\n" if booking.meeting_url else "")
            + ("Visit instructions: " + booking.visit_instructions + "\n" if booking.visit_instructions else "")
            + "Contact the gallery if you have any questions."
        )
    else:
        details="Your Padiki Art Gallery viewing request " + reference + " is now: " + booking.get_status_display()+". Please contact us for any questions."
    if settings.EMAIL_HOST and not _send_notice(booking,details):
        messages.warning(request,"The appointment was updated but email notification could not be sent.")
    messages.success(request,"Viewing request updated and entered in the audit history.")
    return redirect("viewing_ops")
