"""Gallery-managed calendar rules; no hours are invented or published without configuration."""
from datetime import datetime, timedelta
from django.db.models import Q
from .models import GalleryViewingWindow, GalleryViewingBlackout

DURATION_MINUTES = 90


def schedule_is_configured(mode):
    return GalleryViewingWindow.objects.filter(mode=mode, enabled=True).exists()


def evaluate_viewing_window(mode, day, start_time):
    """Return (allowed, reason) for a 90-minute requested viewing interval.

    No active weekly windows means no *advertised* hours are configured;
    an enquiry may be received provisionally, but is never confirmed automatically.
    Active blackout rows take priority over weekly availability.
    """
    if mode not in ("gallery", "virtual"):
        return False, "Select a valid viewing format."
    start = datetime.combine(day, start_time)
    end = start + timedelta(minutes=DURATION_MINUTES)
    # A visit cannot cross midnight.
    if end.date() != day:
        return False, "Choose an earlier time so the viewing ends on the same day."

    configured = schedule_is_configured(mode)
    if configured:
        windows = GalleryViewingWindow.objects.filter(
            mode=mode, weekday=day.weekday(), enabled=True
        )
        allowed = any(
            datetime.combine(day, w.start_time) <= start
            and end <= datetime.combine(day, w.end_time)
            for w in windows
        )
        if not allowed:
            return False, "This time is outside the gallery's currently configured viewing windows. Please choose another."

    blocks = GalleryViewingBlackout.objects.filter(
        active=True, date=day
    ).filter(Q(mode="all") | Q(mode=mode))
    for block in blocks:
        if block.start_time is None or block.end_time is None:
            return False, "The gallery is unavailable on this date. Please choose another."
        b_start = datetime.combine(day, block.start_time)
        b_end = datetime.combine(day, block.end_time)
        if start < b_end and b_start < end:
            return False, "A gallery closure overlaps that time. Please choose another."
    return True, ""


def configured_weekly_windows():
    return list(GalleryViewingWindow.objects.filter(enabled=True).order_by(
        "mode", "weekday", "start_time"
    ))


def upcoming_closures(today):
    return GalleryViewingBlackout.objects.filter(
        active=True, date__gte=today
    ).order_by("date", "start_time")[:12]
