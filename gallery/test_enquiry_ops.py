from datetime import timedelta
from decimal import Decimal
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from gallery.models import (
    Artwork, Enquiry, EnquiryActivity, Order, OrderLine, OrderFulfilment,
    PaymentAttempt, PublicFormRateLimit
)


class GalleryEnquiryDeskTests(TestCase):
    def setUp(self):
        # Contact's 20-second anti-duplicate cache must not leak between tests.
        cache.clear()
        self.client=Client(HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https")
        self.staff_client=Client(HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https")
        self.staff=User.objects.create_superuser(
            username="leaddesk-staff",email="gallery-staff@example.invalid",password="not-in-use")
        self.staff_client.force_login(self.staff)
        self.nonstaff=User.objects.create_user(
            username="other-lead-reader",email="other@example.invalid",password="not-in-use")
        self.nonstaff_client=Client(HTTP_HOST="padikiartgallery.com", HTTP_X_FORWARDED_PROTO="https")
        self.nonstaff_client.force_login(self.nonstaff)
        self.art=Artwork.objects.create(
            title="Art of Ghana",slug="art-of-ghana",category="culture",
            price=Decimal("1900.00"),for_sale=True,inventory=1,
        )
        self.contact={
            "name":"Artwork Collector","email":"collector@example.invalid",
            "phone":"+233 24 555 6666", "subject":"Artwork enquiry: Art of Ghana",
            "message":"Could you tell me about this original and how it might fit my collection?",
            "artwork_slug":"art-of-ghana",
        }

    def _post(self, enquiry, **changes):
        values={
            "status":enquiry.status,"priority":"normal",
            "assigned_to":str(self.staff.pk),
            "next_follow_up":(timezone.localdate()+timedelta(days=3)).isoformat(),
            "note":"Contact collector to discuss how to acquire this artwork.",
            "contact_channel":"",
            "order_reference":"",
            "confirm":enquiry.reference,
        }
        values.update(changes)
        return self.staff_client.post(f"/ops/enquiries/{enquiry.reference}/update/",values)

    def test_artwork_contact_creates_unpaid_lead_and_links_correct_artwork(self):
        r=self.client.get("/contact/?artwork=art-of-ghana")
        self.assertEqual(r.status_code,200)
        self.assertContains(r,'name="artwork_slug"')
        self.assertContains(r,'value="art-of-ghana"')
        response=self.client.post("/contact/",self.contact)
        self.assertEqual(response.status_code,302)
        item=Enquiry.objects.get(email="collector@example.invalid")
        self.assertEqual(item.source,"artwork")
        self.assertEqual(item.artwork_id,self.art.pk)
        self.assertTrue(item.reference.startswith("PAD-LEAD-"))
        self.assertEqual(item.status,"new")
        self.assertFalse(item.handled)
        self.assertEqual(Order.objects.count(),0)
        self.assertEqual(PaymentAttempt.objects.count(),0)
        self.assertEqual(EnquiryActivity.objects.count(),0)

    def test_public_form_honeypot_and_artwork_slug_fails_safe(self):
        invalid=dict(self.contact,website="https://spam.invalid")
        self.assertEqual(self.client.post("/contact/",invalid).status_code,200)
        self.assertEqual(Enquiry.objects.count(),0)
        valid=dict(self.contact,artwork_slug="non-existent")
        self.assertEqual(self.client.post("/contact/",valid).status_code,302)
        row=Enquiry.objects.get()
        self.assertEqual(row.source,"contact")
        self.assertIsNone(row.artwork_id)

    def test_staff_only_access_and_csrf(self):
        anonymous=self.client.get("/ops/enquiries/")
        self.assertIn(anonymous.status_code,(302,403))
        denied=self.nonstaff_client.get("/ops/enquiries/")
        self.assertIn(denied.status_code,(302,403))
        view=self.staff_client.get("/ops/enquiries/")
        self.assertEqual(view.status_code,200)
        self.assertContains(view,"Enquiry &amp; acquisition desk.")
        self.assertIn("no-store",view["Cache-Control"])
        protected=Client(enforce_csrf_checks=True,HTTP_HOST="padikiartgallery.com",
                         HTTP_X_FORWARDED_PROTO="https")
        row=Enquiry.objects.create(**{k:v for k,v in self.contact.items() if k!="artwork_slug"})
        self.assertEqual(protected.post(
            f"/ops/enquiries/{row.reference}/update/",{"status":"closed"}
        ).status_code,403)
        self.assertIn(self.nonstaff_client.post(
            f"/ops/enquiries/{row.reference}/update/",{"status":"closed"}
        ).status_code,(302,403))

    def test_follow_up_priority_ownership_and_audited_stage_change(self):
        row=Enquiry.objects.create(
            name="Proud Collector",email="collector@example.invalid",
            subject="A painting",message="Interested in this original"
        )
        invalid=self._post(row,status="contacted")
        self.assertEqual(invalid.status_code,302)
        row.refresh_from_db()
        self.assertEqual(row.status,"new")
        response=self._post(row,status="contacted",contact_channel="phone",priority="high")
        self.assertEqual(response.status_code,302)
        row.refresh_from_db()
        self.assertEqual(row.status,"contacted")
        self.assertEqual(row.priority,"high")
        self.assertEqual(row.assigned_to_id,self.staff.pk)
        self.assertEqual(row.next_follow_up,timezone.localdate()+timedelta(days=3))
        self.assertEqual(row.last_contact_channel,"phone")
        audit=row.activities.first()
        self.assertEqual(audit.actor,self.staff)
        self.assertEqual(audit.from_status,"new")
        self.assertEqual(audit.to_status,"contacted")
        self.assertContains(self.staff_client.get("/ops/enquiries/?priority=high"),row.reference)
        self.assertEqual(row.related_order_id,None)

    def test_overdue_filter_and_archive_protection(self):
        overdue=Enquiry.objects.create(
            name="Awaiting Collector",email="waiting@example.invalid",
            message="A brief enquiry",next_follow_up=timezone.localdate()-timedelta(days=2))
        future=Enquiry.objects.create(
            name="Future Appointment",email="future@example.invalid",
            message="Other question",next_follow_up=timezone.localdate()+timedelta(days=7))
        result=self.staff_client.get("/ops/enquiries/?due=due")
        self.assertContains(result,overdue.reference)
        self.assertNotContains(result,future.reference)
        self._post(overdue,status="closed",next_follow_up="")
        overdue.refresh_from_db()
        self.assertTrue(overdue.handled)
        self.assertIsNone(overdue.next_follow_up)
        response=self._post(overdue,status="new",confirm=overdue.reference)
        self.assertEqual(response.status_code,302)
        overdue.refresh_from_db()
        self.assertEqual(overdue.status,"closed")

    def test_sales_conversion_requires_matching_verified_paid_order(self):
        row=Enquiry.objects.create(
            name="Artwork Buyer",email="collector@example.invalid",
            message="Interested in original works",status="qualified"
        )
        order=Order.objects.create(
            customer_name="Artwork Buyer",email="collector@example.invalid",
            phone="0200000000",subtotal=Decimal("1900.00"),status="confirmed"
        )
        self._post(row,status="converted",order_reference=order.reference)
        row.refresh_from_db()
        self.assertEqual(row.status,"qualified")
        order.status="paid";order.save(update_fields=["status"])
        self._post(row,status="converted",order_reference=order.reference)
        row.refresh_from_db()
        self.assertEqual(row.status,"qualified")
        PaymentAttempt.objects.create(
            order=order,amount=Decimal("1900.00"),status="paid",
            verified_at=timezone.now(),paid_at=timezone.now()
        )
        OrderLine.objects.create(order=order,artwork=self.art,artwork_title=self.art.title,
            unit_price=Decimal("1900.00"),quantity=1)
        bad=Order.objects.create(customer_name="Other buyer",email="other@example.invalid",
            phone="0200000000",subtotal=Decimal("1900.00"),status="paid")
        PaymentAttempt.objects.create(order=bad,amount=Decimal("1900.00"),
            status="paid",paid_at=timezone.now(),verified_at=timezone.now())
        self._post(row,status="converted",order_reference=bad.reference)
        row.refresh_from_db()
        self.assertEqual(row.status,"qualified")
        result=self._post(row,status="converted",order_reference=order.reference)
        self.assertEqual(result.status_code,302)
        row.refresh_from_db()
        self.assertEqual(row.status,"converted")
        self.assertEqual(row.related_order_id,order.pk)
        self.assertTrue(row.handled)
        self.assertIsNone(row.next_follow_up)
        self.assertEqual(row.activities.count(),1)
        self.assertEqual(Enquiry.objects.filter(status="converted").count(),1)


    def test_delivery_acquisition_requires_verified_total_including_shipping(self):
        row = Enquiry.objects.create(
            name="Delivery Buyer", email="buyer@example.invalid",
            message="Interested in home delivery", status="qualified",
        )
        order = Order.objects.create(
            customer_name="Delivery Buyer", email="buyer@example.invalid",
            phone="0241234567", subtotal=Decimal("1900.00"),
            fulfilment="delivery", status="paid",
        )
        OrderLine.objects.create(
            order=order, artwork=self.art, artwork_title=self.art.title,
            unit_price=Decimal("1900.00"), quantity=1,
        )
        OrderFulfilment.objects.create(order=order, shipping_quote=Decimal("65.25"))
        attempt = PaymentAttempt.objects.create(
            order=order, amount=Decimal("1900.00"), status="paid",
            paid_at=timezone.now(), verified_at=timezone.now(),
        )
        self._post(row, status="converted", order_reference=order.reference)
        row.refresh_from_db()
        self.assertEqual(row.status, "qualified")
        attempt.amount = Decimal("1965.25")
        attempt.verified_at = None
        attempt.save(update_fields=["amount", "verified_at"])
        self._post(row, status="converted", order_reference=order.reference)
        row.refresh_from_db()
        self.assertEqual(row.status, "qualified")
        attempt.verified_at = timezone.now()
        attempt.save(update_fields=["verified_at"])
        self._post(row, status="converted", order_reference=order.reference)
        row.refresh_from_db()
        self.assertEqual(row.status, "converted")
        self.assertEqual(row.related_order, order)

    def test_unverified_paid_label_does_not_count_as_verified_acquisition(self):
        order = Order.objects.create(
            customer_name="Buyer", email="buyer@example.invalid",
            phone="0241234567", subtotal=Decimal("1900.00"), status="paid",
        )
        PaymentAttempt.objects.create(
            order=order, amount=Decimal("1900.00"), status="paid",
            verified_at=None,
        )
        from gallery.ops_insights import _metrics
        stats = _metrics(timezone.now() - timedelta(days=30))
        self.assertEqual(stats["verified_orders"], 0)
        self.assertEqual(stats["verified_sales"], Decimal("0.00"))

    def test_artwork_specific_enquiry_must_match_artwork_in_paid_order(self):
        wanted=Enquiry.objects.create(name="Artwork Buyer",email="collector@example.invalid",
            message="Interested in this specific canvas",artwork=self.art,source="artwork",status="qualified")
        alternative=Artwork.objects.create(title="Another Original",slug="another-original",
            price=Decimal("2500.00"),for_sale=True,inventory=1)
        paid=Order.objects.create(customer_name="Artwork Buyer",email="collector@example.invalid",
            phone="0200000000",subtotal=Decimal("4400.00"),status="paid")
        PaymentAttempt.objects.create(order=paid,amount=Decimal("4400.00"),status="paid",
            verified_at=timezone.now(),paid_at=timezone.now())
        OrderLine.objects.create(order=paid,artwork=alternative,artwork_title=alternative.title,
            unit_price=Decimal("2500.00"),quantity=1)
        self._post(wanted,status="converted",order_reference=paid.reference)
        wanted.refresh_from_db()
        self.assertEqual(wanted.status,"qualified")
        OrderLine.objects.create(order=paid,artwork=self.art,artwork_title=self.art.title,
            unit_price=Decimal("1900.00"),quantity=1)
        self._post(wanted,status="converted",order_reference=paid.reference)
        wanted.refresh_from_db()
        self.assertEqual(wanted.status,"converted")

    def test_enquiry_pagination_retains_status_filters(self):
        for i in range(25):
            Enquiry.objects.create(name=f"Collector {i:02d}",email=f"collector{i}@example.invalid",
                message="Gallery art enquiry",status="new")
        first=self.staff_client.get("/ops/enquiries/?status=new")
        self.assertEqual(first.status_code,200)
        self.assertContains(first,"page=2")
        self.assertContains(first,"status=new")
        self.assertEqual(len(first.context["rows"]),20)
        second=self.staff_client.get("/ops/enquiries/?status=new&page=2")
        self.assertEqual(second.status_code,200)
        self.assertEqual(len(second.context["rows"]),5)

    def test_same_paid_order_cannot_convert_multiple_enquiries(self):
        order=Order.objects.create(customer_name="Buyer",email="buyer@example.invalid",
            phone="0200000000",subtotal=Decimal("1900.00"),status="paid")
        PaymentAttempt.objects.create(order=order,amount=Decimal("1900.00"),
            status="paid",paid_at=timezone.now(),verified_at=timezone.now())
        OrderLine.objects.create(order=order,artwork=self.art,artwork_title=self.art.title,
            unit_price=Decimal("1900.00"),quantity=1)
        first=Enquiry.objects.create(
            name="Buyer",email="buyer@example.invalid",message="First",status="qualified")
        second=Enquiry.objects.create(
            name="Buyer",email="buyer@example.invalid",message="Second",status="qualified")
        self._post(first,status="converted",order_reference=order.reference)
        self._post(second,status="converted",order_reference=order.reference)
        first.refresh_from_db();second.refresh_from_db()
        self.assertEqual(first.status,"converted")
        self.assertEqual(second.status,"qualified")

    def test_refund_service_request_cannot_be_claimed_as_new_sale(self):
        order=Order.objects.create(
            customer_name="Refunded Buyer",email="refund@example.invalid",
            phone="0200000000",subtotal=Decimal("1900.00"),status="paid"
        )
        PaymentAttempt.objects.create(order=order,amount=Decimal("1900.00"),
            status="paid",verified_at=timezone.now(),paid_at=timezone.now())
        row=Enquiry.objects.create(
            name="Refunded Buyer",email="refund@example.invalid",
            source="refund",related_order=order,status="qualified",
            message="Customer asking for a refund."
        )
        self._post(row,status="converted",order_reference=order.reference)
        row.refresh_from_db()
        self.assertEqual(row.status,"qualified")
        self.assertEqual(row.related_order_id,order.pk)
        page=self.staff_client.get("/ops/enquiries/?source=refund")
        self.assertContains(page,row.reference)
        self.assertContains(page,"Refund or service enquiry")

    def test_untrusted_html_escaped_and_no_public_lead_endpoint(self):
        row=Enquiry.objects.create(
            name="Outside Visitor",email="hello@example.invalid",
            subject="<script>alert('x')</script>",
            message="Text <img src=x onerror=alert(1)> that should never execute."
        )
        rendered=self.staff_client.get("/ops/enquiries/").content.decode()
        self.assertNotIn("<script>alert('x')</script>",rendered)
        self.assertIn("&lt;script&gt;",rendered)
        self.assertNotIn("<img src=x onerror=",rendered)
        self.assertIn("&lt;img",rendered)
        self.assertEqual(self.client.get("/ops/enquiries/").status_code,302)
        self.assertNotIn(row.email,self.client.get("/shop/").content.decode())

    def test_insights_count_only_verified_linked_acquisitions(self):
        row=Enquiry.objects.create(name="Buyer",email="buyer@example.invalid",
            message="Inquiry about artwork",status="qualified")
        self._post(row,status="contacted",contact_channel="phone")
        self.assertEqual(self.staff_client.get("/ops/insights/").status_code,200)
        response=self.staff_client.get("/ops/insights/")
        self.assertContains(response,"Follow-ups due / overdue")
        self.assertContains(response,"Leads linked to verified paid acquisitions")
        self.assertContains(response,"Collector enquiry desk")
