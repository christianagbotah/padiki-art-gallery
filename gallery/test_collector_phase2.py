import re
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from decimal import Decimal
from django.contrib.auth.models import User
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from PIL import Image
from gallery.models import (Artwork, CollectorWishlist, CollectorProfile, CommissionRequest,
                            CommissionEvent, Order, PaymentAttempt, PublicFormRateLimit)


class CollectorMembershipAndCommissionTests(TestCase):
    def setUp(self):
        self.client = Client(HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https")
        self.art = Artwork.objects.create(
            title="The Art of Heritage",slug="the-art-of-heritage",for_sale=True,
            inventory=1,available=True,price=Decimal("2500.00"))
        self.staff = User.objects.create_superuser(
            username="collectorstaff",email="staff@example.invalid",password="staff-do-not-use")

    def _join_data(self):
        return {
            "full_name":"Amara Collector","email":"amara@example.invalid",
            "password1":"Very-Strong-Padiki#2026","password2":"Very-Strong-Padiki#2026",
            "country":"Ghana","consent":"on","website":"",
        }

    def _commission_data(self):
        return {
            "full_name":"Original Art Client","email":"buyer@example.invalid",
            "phone":"0200000000","project_type":"painting",
            "subject":"An expressive African heritage painting",
            "brief":"Create an original expressive painting about cultural heritage, with earth colours and a bold central figure.",
            "preferred_dimensions":"90 × 120 cm",
            "preferred_palette":"Warm ochre, cream, charcoal",
            "budget_min":"2000.00","budget_max":"4500.00",
            "destination_country":"Ghana",
            "reference_url":"https://example.org/inspiration","consent":"on","website":"",
        }

    def test_anonymous_save_toggle_and_csrf(self):
        url=f"/collector/save/{self.art.slug}/"
        self.assertEqual(self.client.get(url).status_code,405)
        self.assertEqual(self.client.post(url,{"return_to":"/shop/"}).status_code,302)
        self.assertIn(self.art.pk,self.client.session["padiki_saved"])
        r=self.client.get("/collector/saved/")
        self.assertContains(r,self.art.title)
        self.assertNotContains(r,"/media/original_images/")
        self.assertIn("private",r["Cache-Control"])
        self.assertIn("no-store",r["Cache-Control"])
        self.assertEqual(r["X-Robots-Tag"],"noindex, nofollow")
        self.assertEqual(r["Pragma"],"no-cache")
        self.assertEqual(self.client.head("/collector/saved/").status_code,200)
        self.assertEqual(self.client.post("/collector/saved/").status_code,405)
        self.client.post(url,{"return_to":"/collector/saved/"})
        self.assertEqual(self.client.session["padiki_saved"],[])
        protected=Client(enforce_csrf_checks=True,HTTP_HOST="padikiartgallery.com",
                         HTTP_X_FORWARDED_PROTO="https")
        self.assertEqual(protected.post(url).status_code,403)

    def test_registration_refuses_unconfigured_email(self):
        with override_settings(EMAIL_HOST=""):
            r=self.client.get("/collector/join/")
            self.assertContains(r,"Membership registration is being prepared")
            self.assertEqual(self.client.post("/collector/join/",self._join_data()).status_code,302)
            self.assertFalse(User.objects.filter(email="amara@example.invalid").exists())
            self.assertEqual(self.client.get("/collector/reset-password/").status_code,503)

    @override_settings(EMAIL_HOST="smtp.test.invalid", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_verified_join_login_merges_guest_wishlist_and_dashboard(self):
        self.client.post(f"/collector/save/{self.art.slug}/")
        resp=self.client.post("/collector/join/",self._join_data())
        self.assertEqual(resp.status_code,200)
        user=User.objects.get(email="amara@example.invalid")
        self.assertFalse(user.is_active)
        self.assertEqual(user.padiki_collector.email_normalized,"amara@example.invalid")
        self.assertEqual(len(mail.outbox),1)
        link=re.search(r"https://padikiartgallery.com(/collector/activate/[^\s]+)",mail.outbox[-1].body)
        self.assertIsNotNone(link)
        self.assertEqual(self.client.get(link.group(1)).status_code,302)
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertIsNotNone(user.padiki_collector.email_verified_at)
        response=self.client.post("/collector/sign-in/",{
            "email":"amara@example.invalid","password":"Very-Strong-Padiki#2026"})
        self.assertEqual(response.status_code,302)
        self.assertEqual(response["Location"],"/collector/")
        self.assertTrue(CollectorWishlist.objects.filter(user=user,artwork=self.art).exists())
        self.assertContains(self.client.get("/collector/"),"Amara")
        self.assertEqual(self.client.post("/collector/sign-out/").status_code,302)
        self.assertIn(self.client.get("/collector/").status_code,(302,403))

    @override_settings(EMAIL_HOST="smtp.test.invalid", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_duplicate_email_does_not_disclose_identity_or_create_second_account(self):
        self.client.post("/collector/join/",self._join_data())
        before=User.objects.filter(email="amara@example.invalid").count()
        response=self.client.post("/collector/join/",self._join_data())
        self.assertEqual(response.status_code,200)
        self.assertContains(response,"Check your email")
        self.assertEqual(User.objects.filter(email="amara@example.invalid").count(),before)

    def test_anonymous_commission_photo_is_private_and_status_is_audited(self):
        with TemporaryDirectory(prefix="padiki-private-commission-") as tmp, patch(
                "gallery.commissions.PRIVATE_DIR",Path(tmp)):
            im=Image.new("RGB",(300,250),(150,120,100))
            buf=BytesIO()
            im.save(buf,format="PNG")
            form=self._commission_data()
            form["reference_photo"]=SimpleUploadedFile("myroom.png",buf.getvalue(),content_type="image/png")
            r=self.client.post("/commission/",form)
            self.assertEqual(r.status_code,302)
            self.assertEqual(r["Location"],"/commission/received/")
            item=CommissionRequest.objects.get(email="buyer@example.invalid")
            self.assertEqual(item.status,"new")
            path=Path(tmp)/item.private_photo_filename
            self.assertTrue(path.is_file())
            self.assertTrue(path.read_bytes().startswith(b"\xff\xd8"))
            anonymous=self.client.get(f"/ops/commission-photo/{item.reference}/")
            self.assertIn(anonymous.status_code,(302,403,404))
            self.client.force_login(self.staff)
            allowed=self.client.get(f"/ops/commission-photo/{item.reference}/")
            self.assertEqual(allowed.status_code,200)
            self.assertIn("no-store",allowed["Cache-Control"])
            allowed.close()
            response=self.client.post(f"/ops/commissions/{item.reference}/status/",{
                "confirm":item.reference,"status":"reviewing",
                "gallery_notes":"Review size and materials"})
            self.assertEqual(response.status_code,302)
            item.refresh_from_db()
            self.assertEqual(item.status,"reviewing")
            self.assertEqual(item.audit_events.count(),1)
            self.assertEqual(item.audit_events.first().actor,self.staff)
            response=self.client.post(f"/ops/commissions/{item.reference}/status/",{
                "confirm":item.reference,"status":"completed"})
            self.assertEqual(response.status_code,302)
            item.refresh_from_db()
            self.assertEqual(item.status,"reviewing")

    def test_commission_budget_and_reference_url_validation(self):
        data=self._commission_data()
        data["budget_min"]="5000.00"
        data["budget_max"]="1000.00"
        data["reference_url"]="http://example.org/unsafe"
        r=self.client.post("/commission/",data)
        self.assertEqual(r.status_code,200)
        self.assertContains(r,"Maximum budget")
        self.assertContains(r,"HTTPS")
        self.assertEqual(CommissionRequest.objects.count(),0)

    def test_commission_honeypot_and_rate_limit(self):
        data=self._commission_data()
        data["website"]="https://spambot.example.org"
        response=self.client.post("/commission/",data)
        self.assertEqual(response.status_code,200)
        self.assertEqual(CommissionRequest.objects.count(),0)
        # Five attempts per day for a single IP and form scope.
        for _ in range(5):
            self.client.post("/commission/",data)
        r=self.client.post("/commission/",self._commission_data())
        self.assertEqual(r.status_code,302)
        self.assertEqual(CommissionRequest.objects.count(),0)
        self.assertTrue(PublicFormRateLimit.objects.filter(scope="commission-submit").exists())

    def test_staff_only_verified_sales_dashboard_and_csv(self):
        self.assertIn(self.client.get("/ops/insights/").status_code,(302,403))
        self.assertIn(self.client.get("/ops/insights/export/").status_code,(302,403))
        self.client.force_login(self.staff)
        r=self.client.get("/ops/insights/")
        self.assertEqual(r.status_code,200)
        self.assertContains(r,"No verified artwork sales")
        sale=Order.objects.create(
            customer_name="Local Buyer",email="local@example.invalid",
            phone="0200000000",subtotal=Decimal("2500.00"),status="paid")
        PaymentAttempt.objects.create(
            order=sale,amount=Decimal("2500.00"),status="paid",
            verified_at=timezone.now(),paid_at=timezone.now())
        data=self.client.get("/ops/insights/")
        self.assertContains(data,"2,500.00")
        csv=self.client.get("/ops/insights/export/?days=30")
        self.assertEqual(csv.status_code,200)
        self.assertIn("text/csv",csv["Content-Type"])
        self.assertIn(sale.reference,csv.content.decode("utf-8-sig"))
        self.assertNotIn("local@example.invalid",csv.content.decode("utf-8-sig"))

    def test_account_login_rate_limit_uses_hashed_fingerprint(self):
        for _ in range(11):
            self.client.post("/collector/sign-in/",{"email":"unknown@example.invalid","password":"badpw"})
        counters=PublicFormRateLimit.objects.all()
        self.assertGreater(counters.count(),0)
        for c in counters:
            self.assertEqual(len(c.fingerprint),64)
            self.assertNotIn("example.invalid",c.fingerprint)

    @override_settings(EMAIL_HOST="smtp.test.invalid", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_email_verification_can_be_resent_without_account_enumeration(self):
        self.client.post("/collector/join/",self._join_data())
        self.assertEqual(len(mail.outbox),1)
        response=self.client.post("/collector/resend-verification/",{"email":"amara@example.invalid"})
        self.assertEqual(response.status_code,302)
        self.assertEqual(response["Location"],"/collector/check-email/")
        self.assertEqual(len(mail.outbox),2)
        response=self.client.post("/collector/resend-verification/",{"email":"unknown@example.invalid"})
        self.assertEqual(response.status_code,302)
        self.assertEqual(len(mail.outbox),2)

    def test_resend_fails_closed_without_smtp(self):
        with override_settings(EMAIL_HOST=""):
            self.assertEqual(self.client.get("/collector/resend-verification/").status_code,503)
            self.assertFalse(User.objects.filter(is_active=False,username__startswith="collector_").exists())
