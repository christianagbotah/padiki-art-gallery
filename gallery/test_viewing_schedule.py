from datetime import time, timedelta
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.utils import timezone
from gallery.models import (
    Artwork, GalleryViewingRequest, GalleryViewingWindow, GalleryViewingBlackout,
    GalleryViewingEvent,
)
from gallery.viewing_schedule import evaluate_viewing_window


class GalleryScheduleRulesTests(TestCase):
    def setUp(self):
        self.client = Client(HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https")
        self.staff = User.objects.create_superuser(
            username="schedule-staff", email="schedule@example.invalid", password="test-not-live"
        )
        self.gallery_staff = Client(HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https")
        self.gallery_staff.force_login(self.staff)
        self.future = timezone.localdate() + timedelta(days=8)
        self.weekday = self.future.weekday()

    def _request(self, mode="gallery", date=None, at="10:00"):
        response = self.client.post("/viewing/", {
            "name": "Art Lover",
            "email": "artlover@example.invalid",
            "phone": "+233 244 555 333",
            "mode": mode,
            "preferred_date": (date or self.future).isoformat(),
            "preferred_time": at,
            "number_of_guests": "1",
            "consent": "on",
        })
        return response

    def _create(self, mode="gallery", at="10:00"):
        response=self._request(mode=mode,at=at)
        self.assertEqual(response.status_code,302)
        return GalleryViewingRequest.objects.latest("created_at")

    def _confirm(self,booking, url=""):
        return self.gallery_staff.post(f"/ops/viewings/{booking.reference}/decision/", {
            "status":"confirmed","confirm":booking.reference,
            "meeting_url":url,
        })

    def test_no_configured_hours_accept_tentative_requests_without_publishing_hours(self):
        ok, _=evaluate_viewing_window("gallery", self.future, time(12,0))
        self.assertTrue(ok)
        page=self.client.get("/viewing/")
        self.assertNotContains(page,"Times the gallery can consider.")
        booking=self._create()
        self.assertEqual(booking.status,"requested")
        self.assertEqual(GalleryViewingWindow.objects.count(),0)

    def test_gallery_window_locks_unlisted_days_and_outside_hours(self):
        GalleryViewingWindow.objects.create(
            mode="gallery",weekday=self.weekday,
            start_time=time(10,0),end_time=time(13,0),enabled=True
        )
        page=self.client.get("/viewing/")
        self.assertContains(page,"Times the gallery can consider.")
        self.assertContains(page,"10:00")
        self.assertEqual(self._request(at="10:00").status_code,302)
        too_late=self._request(at="12:00")
        self.assertEqual(too_late.status_code,200)
        self.assertContains(too_late,"outside the gallery")
        self.assertEqual(GalleryViewingRequest.objects.count(),1)
        # Virtual requests are independent of in-gallery windows.
        self.assertEqual(self._request(mode="virtual",at="14:00").status_code,302)
        tomorrow=self.future+timedelta(days=1)
        self.assertContains(self._request(date=tomorrow),"outside the gallery")

    def test_full_day_and_partial_closures_block_matching_modes(self):
        GalleryViewingBlackout.objects.create(date=self.future,mode="gallery")
        rejected=self._request(mode="gallery")
        self.assertEqual(rejected.status_code,200)
        self.assertContains(rejected,"unavailable on this date")
        # Separate online viewing can still be requested.
        self.assertEqual(self._request(mode="virtual").status_code,302)
        GalleryViewingBlackout.objects.filter(mode="gallery").delete()
        GalleryViewingBlackout.objects.create(
            date=self.future,mode="all",start_time=time(10,30),end_time=time(11,0)
        )
        # 10:00 to 11:30 overlaps the partial closure.
        self.assertContains(self._request(at="10:00"),"closure overlaps")
        self.assertEqual(self._request(at="12:00").status_code,302)

    def test_disabled_rules_do_not_enforce_hours_or_closures(self):
        GalleryViewingWindow.objects.create(
            mode="gallery",weekday=self.weekday,
            start_time=time(8,0),end_time=time(9,30),enabled=False
        )
        GalleryViewingBlackout.objects.create(
            mode="all",date=self.future,active=False
        )
        self.assertEqual(self._request(at="14:00").status_code,302)

    def test_staff_approval_rechecks_new_closure_after_submission(self):
        booking=self._create()
        GalleryViewingBlackout.objects.create(date=self.future,mode="all")
        result=self._confirm(booking)
        self.assertEqual(result.status_code,302)
        booking.refresh_from_db()
        self.assertEqual(booking.status,"requested")
        self.assertEqual(GalleryViewingEvent.objects.count(),0)
        GalleryViewingBlackout.objects.all().delete()
        self._confirm(booking)
        booking.refresh_from_db()
        self.assertEqual(booking.status,"confirmed")

    def test_invalid_admin_windows_raise_clean_validation_errors(self):
        invalid=GalleryViewingWindow(
            mode="gallery", weekday=self.weekday,
            start_time=time(14,0), end_time=time(12,0)
        )
        with self.assertRaises(ValidationError):
            invalid.full_clean()
        partial=GalleryViewingBlackout(
            mode="gallery",date=self.future,start_time=time(11,0)
        )
        with self.assertRaises(ValidationError):
            partial.full_clean()

    def test_invalid_mode_and_midnight_crossing_rejected(self):
        allowed,_=evaluate_viewing_window("invalid",self.future,time(10,0))
        self.assertFalse(allowed)
        allowed,_=evaluate_viewing_window("gallery",self.future,time(23,30))
        self.assertFalse(allowed)

    def test_staff_calendar_shows_managed_windows_and_closures(self):
        GalleryViewingWindow.objects.create(
            mode="gallery",weekday=self.weekday,
            start_time=time(9,0),end_time=time(17,0)
        )
        GalleryViewingBlackout.objects.create(date=self.future,mode="all")
        response=self.gallery_staff.get("/ops/viewings/")
        self.assertEqual(response.status_code,200)
        self.assertContains(response,"Manage your viewing calendar")
        self.assertContains(response,"Upcoming closures")
        self.assertContains(response,"Edit weekly windows")

    def test_confirmed_calendar_file_is_private_and_contains_no_contacts_or_meeting_secrets(self):
        owner=User.objects.create_user(
            "schedule-collector",email="collector@example.invalid",
            password="Strong-Padiki-Visitor!2026"
        )
        booking=GalleryViewingRequest.objects.create(
            customer=owner,name="Collector Name",email=owner.email,
            phone="+233244555333",mode="virtual",
            preferred_date=self.future,preferred_time=time(10,0),
            status="confirmed",meeting_url="https://meet.example.org/private-password-link",
            visit_instructions="Secret join instructions"
        )
        url=f"/viewing/request/{booking.reference}/calendar.ics"
        self.assertEqual(self.client.get(url).status_code,404)
        self.client.force_login(owner)
        response=self.client.get(url)
        self.assertEqual(response.status_code,200)
        self.assertIn("text/calendar",response["Content-Type"])
        self.assertIn("no-store",response["Cache-Control"])
        payload=response.content.decode("utf-8")
        self.assertIn("BEGIN:VCALENDAR\r\n",payload)
        self.assertIn("DTSTART:",payload)
        self.assertIn(booking.reference,payload)
        self.assertNotIn("meet.example.org",payload)
        self.assertNotIn("Collector Name",payload)
        self.assertNotIn(owner.email,payload)
        self.assertNotIn("Secret join instructions",payload)
        self.assertIn("UID:",payload)

    def test_pending_viewing_calendar_cannot_be_downloaded(self):
        booking=self._create()
        self.assertEqual(
            self.client.get(f"/viewing/request/{booking.reference}/calendar.ics").status_code,
            404
        )

    def test_confirmation_cannot_ignore_weekly_staff_schedule(self):
        booking=self._create(at="10:00")
        GalleryViewingWindow.objects.create(
            mode="gallery",weekday=self.weekday,
            start_time=time(15,0),end_time=time(18,0)
        )
        self._confirm(booking)
        booking.refresh_from_db()
        self.assertEqual(booking.status,"requested")
        self.assertEqual(GalleryViewingEvent.objects.count(),0)

    def test_staff_can_open_native_wagtail_schedule_editors(self):
        for route in (
            '/admin/snippets/gallery/galleryviewingwindow/',
            '/admin/snippets/gallery/galleryviewingblackout/',
        ):
            response=self.gallery_staff.get(route)
            self.assertEqual(response.status_code,200,route)
        self.assertIn(
            self.client.get('/admin/snippets/gallery/galleryviewingwindow/').status_code,
            (302,403)
        )
