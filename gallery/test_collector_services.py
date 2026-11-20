from datetime import timedelta
from decimal import Decimal
from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone
from gallery.models import (
    CollectorProfile, CommissionRequest, CommissionMessage, CommissionEvent,
)


class CollectorServicesTests(TestCase):
    def setUp(self):
        self.owner=User.objects.create_user(
            "memberowner",email="owner@example.invalid",password="Strong-Padiki-Owner!2026",
            first_name="Member",last_name="Collector")
        self.owner_profile=CollectorProfile.objects.create(
            user=self.owner,email_normalized=self.owner.email,
            email_verified_at=timezone.now(),country="Ghana")
        self.other=User.objects.create_user(
            "memberother",email="other@example.invalid",password="Strong-Padiki-Other!2026")
        CollectorProfile.objects.create(
            user=self.other,email_normalized=self.other.email,
            email_verified_at=timezone.now())
        self.staff=User.objects.create_superuser(
            "gallery-staff",email="staff@example.invalid",password="not-in-use")
        self.client=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        self.client.force_login(self.owner)
        self.other_client=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        self.other_client.force_login(self.other)
        self.staff_client=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        self.staff_client.force_login(self.staff)
        self.case=CommissionRequest.objects.create(
            customer=self.owner,full_name="Member Collector",
            email=self.owner.email,phone="0200000000",project_type="painting",
            subject="Personalised heritage art",brief="A painterly vision of cultural pride and home.",
            status="reviewing")

    def test_profile_updates_name_contact_preferences_without_email_change(self):
        response=self.client.post("/collector/settings/",{
            "full_name":"Member New Surname","phone":"+233 20 000 0000",
            "country":"Ghana","preferred_contact":"whatsapp","marketing_opt_in":"on",
        })
        self.assertEqual(response.status_code,302)
        self.owner.refresh_from_db()
        self.owner_profile.refresh_from_db()
        self.assertEqual(self.owner.first_name,"Member")
        self.assertEqual(self.owner.last_name,"New Surname")
        self.assertEqual(self.owner.email,"owner@example.invalid")
        self.assertEqual(self.owner_profile.preferred_contact,"whatsapp")
        self.assertTrue(self.owner_profile.marketing_opt_in)
        self.assertEqual(self.other_client.get("/collector/settings/").status_code,200)
        self.assertNotContains(self.other_client.get("/collector/settings/"),"owner@example.invalid")
        self.assertIn("no-store",self.client.get("/collector/settings/")["Cache-Control"])

    def test_invalid_phone_or_whatsapp_choice_does_not_modify_profile(self):
        response=self.client.post("/collector/settings/",{
            "full_name":"Changed Name","phone":"",
            "country":"Ghana","preferred_contact":"whatsapp",
        })
        self.assertEqual(response.status_code,200)
        self.assertContains(response,"required for phone")
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.last_name,"Collector")

    def test_owner_data_export_contains_only_own_records(self):
        response=self.client.get("/collector/export.json")
        self.assertEqual(response.status_code,200)
        self.assertIn("attachment",response["Content-Disposition"])
        self.assertIn("no-store",response["Cache-Control"])
        payload=response.json()
        self.assertEqual(payload["collector"]["email"],"owner@example.invalid")
        self.assertEqual(payload["commissions"][0]["reference"],self.case.reference)
        self.assertNotIn("provider_transaction_id",str(payload))
        other_payload=self.other_client.get("/collector/export.json").json()
        self.assertEqual(other_payload["commissions"],[])
        guest=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        self.assertEqual(guest.get("/collector/export.json").status_code,302)

    def test_password_change_requires_old_password_and_preserves_login(self):
        failed=self.client.post("/collector/change-password/",{
            "old_password":"wrong-old","new_password1":"Brand-New-Padiki-Password!2026",
            "new_password2":"Brand-New-Padiki-Password!2026",
        })
        self.assertEqual(failed.status_code,200)
        changed=self.client.post("/collector/change-password/",{
            "old_password":"Strong-Padiki-Owner!2026",
            "new_password1":"Brand-New-Padiki-Password!2026",
            "new_password2":"Brand-New-Padiki-Password!2026",
        })
        self.assertEqual(changed.status_code,302)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password("Brand-New-Padiki-Password!2026"))
        self.assertEqual(self.client.get("/collector/settings/").status_code,200)

    def test_private_case_does_not_leak_to_other_collector_or_anonymous(self):
        private_url=f"/commission/case/{self.case.reference}/"
        self.assertEqual(self.client.get(private_url).status_code,200)
        self.assertIn("no-store",self.client.get(private_url)["Cache-Control"])
        self.assertEqual(self.other_client.get(private_url).status_code,404)
        stranger=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        self.assertEqual(stranger.get(private_url).status_code,404)
        self.assertEqual(stranger.post(private_url+"message/",{"message":"Attempt to intrude into a case"}).status_code,404)
        self.assertEqual(self.case.conversation.count(),0)

    def test_customer_and_gallery_messages_are_private_and_roles_are_server_set(self):
        path=f"/commission/case/{self.case.reference}/message/"
        post=self.client.post(path,{
            "message":"Could the canvas use a softer background?",
            "from_gallery":"1",
        })
        self.assertEqual(post.status_code,302)
        message=self.case.conversation.first()
        self.assertFalse(message.from_gallery)
        self.assertEqual(message.sender,self.owner)
        post=self.staff_client.post(path,{"message":"Yes, we can discuss the palette with you."})
        self.assertEqual(post.status_code,302)
        self.assertTrue(self.case.conversation.last().from_gallery)
        self.assertContains(self.client.get(f"/commission/case/{self.case.reference}/"),"softer background")
        self.assertEqual(self.other_client.get(f"/commission/case/{self.case.reference}/").status_code,404)

    def test_nonbinding_quote_requires_valid_amount_scope_and_expiry(self):
        url=f"/ops/commissions/{self.case.reference}/status/"
        invalid=self.staff_client.post(url,{
            "status":"quoted","confirm":self.case.reference,
            "quote_amount":"0.00","quote_scope":"too short",
            "quote_valid_until":(timezone.localdate()-timedelta(days=1)).isoformat(),
        })
        self.assertEqual(invalid.status_code,302)
        self.case.refresh_from_db()
        self.assertEqual(self.case.status,"reviewing")
        valid=self.staff_client.post(url,{
            "status":"quoted","confirm":self.case.reference,
            "quote_amount":"5700.00",
            "quote_scope":"A hand-painted original acrylic canvas, unframed, excluding insured international shipping.",
            "quote_valid_until":(timezone.localdate()+timedelta(days=21)).isoformat(),
        })
        self.assertEqual(valid.status_code,302)
        self.case.refresh_from_db()
        self.assertEqual(self.case.status,"quoted")
        self.assertEqual(self.case.quote_amount,Decimal("5700.00"))
        self.assertEqual(self.case.audit_events.count(),1)
        case_page=self.client.get(f"/commission/case/{self.case.reference}/")
        self.assertContains(case_page,"5,700.00")
        self.assertContains(case_page,"not an invoice")
        self.assertNotContains(self.other_client.get("/collector/"),"5700")

    def test_closed_case_replies_blocked_for_both_parties(self):
        self.case.status="completed"
        self.case.save(update_fields=["status"])
        url=f"/commission/case/{self.case.reference}/message/"
        self.assertEqual(self.client.post(url,{"message":"Can I reopen this artwork conversation?"}).status_code,302)
        self.assertEqual(self.case.conversation.count(),0)
        self.assertEqual(self.staff_client.post(url,{"message":"Further discussion should start anew."}).status_code,302)
        self.assertEqual(self.case.conversation.count(),0)

    def test_gallery_commission_desk_renders_quote_and_message_controls(self):
        response=self.staff_client.get("/ops/commissions/")
        self.assertEqual(response.status_code,200)
        self.assertContains(response,self.case.reference)
        self.assertContains(response,"Prepare a private, non-binding estimate")
        self.assertContains(response,"Private client conversation")
        self.assertIn(self.other_client.get("/ops/commissions/").status_code,(302,403))

    def test_guest_case_access_bound_to_submission_session(self):
        guest=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        post=guest.post("/commission/",{
            "full_name":"Guest Art Collector","email":"guest@example.invalid",
            "phone":"0200000000","project_type":"painting",
            "subject":"New heritage artwork",
            "brief":"Please design a unique work for my family that draws on artistic heritage and meaningful colour.",
            "consent":"on",
        })
        self.assertEqual(post.status_code,302)
        case=CommissionRequest.objects.get(email="guest@example.invalid")
        private_url=f"/commission/case/{case.reference}/"
        self.assertEqual(guest.get(private_url).status_code,200)
        self.assertEqual(guest.get("/commission/received/").status_code,200)
        self.assertEqual(guest.get(private_url).status_code,200)
        another=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        self.assertEqual(another.get(private_url).status_code,404)
        self.assertEqual(self.client.get(private_url).status_code,404)
        self.assertEqual(guest.post(private_url+"message/",{
            "message":"Can you please update me about my project?",
        }).status_code,302)
        self.assertEqual(case.conversation.count(),1)
