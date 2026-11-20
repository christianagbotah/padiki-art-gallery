from datetime import timedelta
from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone
from gallery.models import (
    Artwork, GalleryViewingRequest, GalleryViewingEvent,
    GalleryViewingCalendarLock, Order, PaymentAttempt,
)


class PrivateGalleryViewingsTests(TestCase):
    def setUp(self):
        self.staff=User.objects.create_superuser(
            "viewing-staff", email="galleryadmin@example.invalid",
            password="unused-gallery-password")
        self.collector=User.objects.create_user(
            "viewing-collector", email="collector@example.invalid",
            password="Strong-Viewing-Password!2026",
            first_name="Private",last_name="Collector"
        )
        self.other=User.objects.create_user(
            "other-collector", email="other@example.invalid",
            password="Strong-Viewing-Other!2026"
        )
        self.artwork=Artwork.objects.create(
            title="Heritage Original",slug="heritage-original",
            inventory=1,available=True,for_sale=True,
        )
        self.visitor=Client(
            HTTP_HOST="padikiartgallery.com",
            HTTP_X_FORWARDED_PROTO="https",
        )
        self.staff_client=Client(
            HTTP_HOST="padikiartgallery.com",
            HTTP_X_FORWARDED_PROTO="https",
        )
        self.staff_client.force_login(self.staff)
        self.other_client=Client(
            HTTP_HOST="padikiartgallery.com",
            HTTP_X_FORWARDED_PROTO="https",
        )
        self.other_client.force_login(self.other)

    def _form(self, when=None, time="14:00", **overrides):
        data={
            "name":"Art Collector",
            "email":"visitor@example.invalid",
            "phone":"+233 24 444 4444",
            "mode":"gallery",
            "artwork":str(self.artwork.pk),
            "preferred_date":(when or timezone.localdate()+timedelta(days=7)).isoformat(),
            "preferred_time":time,
            "number_of_guests":"2",
            "message":"I would like to learn about the heritage paintings and their history.",
            "consent":"on",
        }
        data.update(overrides)
        return data

    def _create(self, **kwargs):
        response=self.visitor.post("/viewing/", self._form(**kwargs))
        self.assertEqual(response.status_code,302)
        self.assertEqual(response["Location"],"/viewing/received/")
        return GalleryViewingRequest.objects.order_by("-created_at").first()

    def _decide(self,reference,status,client=None):
        client=client or self.staff_client
        return client.post(f"/ops/viewings/{reference}/decision/",{
            "confirm":reference,
            "status":status,
            "staff_note":"Appointment checked by gallery staff",
        })

    def test_public_form_persists_unconfirmed_request_with_no_charge(self):
        page=self.visitor.get("/viewing/")
        self.assertEqual(page.status_code,200)
        self.assertContains(page,"not a published opening hour")
        self.assertContains(page,"Request a viewing")
        booking=self._create()
        self.assertEqual(booking.status,"requested")
        self.assertTrue(booking.reference.startswith("PAD-VIEW-"))
        self.assertEqual(booking.artwork,self.artwork)
        self.assertEqual(booking.number_of_guests,2)
        self.assertEqual(Order.objects.count(),0)
        self.assertEqual(PaymentAttempt.objects.count(),0)
        self.assertEqual(self.visitor.get(f"/viewing/request/{booking.reference}/").status_code,200)
        self.assertIn("no-store",self.visitor.get(f"/viewing/request/{booking.reference}/")["Cache-Control"])
        self.assertContains(self.visitor.get("/viewing/received/"),"not yet a confirmed appointment")

    def test_guest_reference_alone_does_not_grant_access(self):
        booking=self._create()
        stranger=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        self.assertEqual(stranger.get(f"/viewing/request/{booking.reference}/").status_code,404)
        self.assertEqual(stranger.post(f"/viewing/request/{booking.reference}/cancel/").status_code,404)
        self.assertEqual(self.other_client.get(f"/viewing/request/{booking.reference}/").status_code,404)

    def test_authenticated_collector_matches_verified_email_for_request(self):
        self.visitor.force_login(self.collector)
        bad=self.visitor.post("/viewing/",self._form(email="another@example.invalid"))
        self.assertEqual(bad.status_code,200)
        self.assertContains(bad,"associated with your collector account")
        self.assertEqual(GalleryViewingRequest.objects.count(),0)
        booking=self._create(email=self.collector.email)
        self.assertEqual(booking.customer,self.collector)
        self.assertContains(self.visitor.get("/collector/"),"Your gallery viewings")
        self.assertEqual(self.other_client.get(f"/viewing/request/{booking.reference}/").status_code,404)

    def test_staff_can_confirm_and_prevents_overlapping_private_viewings(self):
        first=self._create()
        second=self._create(time="14:30")
        third=self._create(time="15:30")
        self.assertEqual(self._decide(first.reference,"confirmed").status_code,302)
        first.refresh_from_db()
        self.assertEqual(first.status,"confirmed")
        self.assertIsNotNone(first.confirmed_at)
        self.assertEqual(first.audit_events.count(),1)
        self._decide(second.reference,"confirmed")
        second.refresh_from_db()
        self.assertEqual(second.status,"requested")  # 30 min overlap
        self._decide(third.reference,"confirmed")
        third.refresh_from_db()
        self.assertEqual(third.status,"confirmed")  # exactly 90 min apart
        self.assertTrue(GalleryViewingCalendarLock.objects.filter(name="padiki").exists())

    def test_staff_confirmation_in_past_is_blocked(self):
        past=GalleryViewingRequest.objects.create(
            name="Backdated visitor",email="backdated@example.invalid",phone="0200000000",
            mode="gallery",preferred_date=timezone.localdate()-timedelta(days=1),
            preferred_time="14:00",number_of_guests=1,
        )
        self._decide(past.reference,"confirmed")
        past.refresh_from_db()
        self.assertEqual(past.status,"requested")

    def test_only_authorized_gallery_staff_can_change_calendar(self):
        booking=self._create()
        denied=self.other_client.get("/ops/viewings/")
        self.assertIn(denied.status_code,(302,403))
        self.assertIn(self.other_client.post(
            f"/ops/viewings/{booking.reference}/decision/",{
                "confirm":booking.reference,"status":"confirmed"
            }).status_code,(302,403))
        booking.refresh_from_db()
        self.assertEqual(booking.status,"requested")
        screen=self.staff_client.get("/ops/viewings/")
        self.assertEqual(screen.status_code,200)
        self.assertContains(screen,booking.reference)
        self.assertContains(screen,"Confirm appointment")
        self.assertIn("no-store",screen["Cache-Control"])

    def test_visitor_can_cancel_and_audit_records_cancellation(self):
        booking=self._create()
        self._decide(booking.reference,"confirmed")
        result=self.visitor.post(f"/viewing/request/{booking.reference}/cancel/")
        self.assertEqual(result.status_code,302)
        booking.refresh_from_db()
        self.assertEqual(booking.status,"cancelled")
        self.assertEqual(booking.audit_events.count(),2)
        self.assertEqual(booking.audit_events.first().to_status,"cancelled")
        self.assertIn("Cancelled",self.visitor.get(f"/viewing/request/{booking.reference}/").content.decode())
        self._decide(booking.reference,"confirmed")
        booking.refresh_from_db()
        self.assertEqual(booking.status,"cancelled")

    def test_virtual_viewing_needs_secure_join_url_and_remains_private(self):
        booking=self._create()
        booking.mode="virtual"
        booking.save(update_fields=["mode"])
        self._decide(booking.reference,"confirmed")
        booking.refresh_from_db()
        self.assertEqual(booking.status,"requested")
        invalid=self.staff_client.post(f"/ops/viewings/{booking.reference}/decision/",{
            "status":"confirmed","confirm":booking.reference,
            "meeting_url":"http://unsafe.example.invalid/room",
        })
        self.assertEqual(invalid.status_code,302)
        booking.refresh_from_db()
        self.assertEqual(booking.status,"requested")
        valid=self.staff_client.post(f"/ops/viewings/{booking.reference}/decision/",{
            "status":"confirmed","confirm":booking.reference,
            "meeting_url":"https://meet.example.org/private-room",
            "visit_instructions":"Please join five minutes ahead of time.",
        })
        self.assertEqual(valid.status_code,302)
        booking.refresh_from_db()
        self.assertEqual(booking.status,"confirmed")
        self.assertEqual(booking.meeting_url,"https://meet.example.org/private-room")
        private=self.visitor.get(f"/viewing/request/{booking.reference}/")
        self.assertContains(private,"Join your secure viewing")
        self.assertContains(private,"Please join five minutes ahead")
        self.assertIn("no-store",private["Cache-Control"])
        stranger=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        self.assertEqual(stranger.get(f"/viewing/request/{booking.reference}/").status_code,404)
        self.assertNotIn("meet.example.org",stranger.get("/viewing/").content.decode())

    def test_guest_viewing_claimed_after_sign_in_only_for_matching_email(self):
        booking=self._create(email=self.collector.email)
        self.assertIsNone(booking.customer_id)
        signed=self.visitor.post("/collector/sign-in/",{
            "email":self.collector.email,"password":"Strong-Viewing-Password!2026",
        })
        self.assertEqual(signed.status_code,302)
        booking.refresh_from_db()
        self.assertEqual(booking.customer_id,self.collector.pk)
        self.assertContains(self.visitor.get("/collector/"),"Your gallery viewings")
        self.assertEqual(self.other_client.get(f"/viewing/request/{booking.reference}/").status_code,404)

    def test_no_fake_viewing_when_requested_date_outside_valid_range(self):
        for date in (timezone.localdate(),timezone.localdate()+timedelta(days=121)):
            response=self.visitor.post("/viewing/",self._form(when=date))
            self.assertEqual(response.status_code,200)
            self.assertContains(response,"future date")
        self.assertEqual(GalleryViewingRequest.objects.count(),0)

    def test_rate_limit_and_honeypot(self):
        values=self._form(website="https://robot.example.invalid")
        for _ in range(5):
            page=self.visitor.post("/viewing/",values)
            self.assertEqual(page.status_code,200)
        self.assertEqual(GalleryViewingRequest.objects.count(),0)
        blocked=self.visitor.post("/viewing/",self._form())
        self.assertEqual(blocked.status_code,302)
        self.assertEqual(GalleryViewingRequest.objects.count(),0)

    def test_viewing_confirmation_and_completion_stay_separate(self):
        booking=self._create()
        self._decide(booking.reference,"confirmed")
        self._decide(booking.reference,"completed")
        booking.refresh_from_db()
        self.assertEqual(booking.status,"confirmed") # future visit cannot be completed early
        self.assertEqual(booking.audit_events.count(),1)

    def test_private_url_does_not_appear_in_sitemap(self):
        booking=self._create()
        public=self.visitor.get("/sitemap.xml")
        self.assertEqual(public.status_code,200)
        self.assertIn("/viewing/",public.content.decode())
        self.assertNotIn(booking.reference,public.content.decode())
        robots=self.visitor.get("/robots.txt")
        self.assertContains(robots,"Disallow: /viewing/request/")
