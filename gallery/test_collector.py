from datetime import timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import Client, TestCase, override_settings
from tempfile import TemporaryDirectory
from django.utils import timezone
from django.urls import reverse
from wagtail.images import get_image_model
from .models import (Artwork, ArtworkProvenance, ArtworkReservation, AuthenticityCertificate,
                     Order, OrderLine, PaymentAttempt, OrderFulfilment)
from .certificates import issue_certificate, revoke_certificate
from .fulfilment import update_fulfilment
from .reservations import reserve_for_order, available_quantity, check_reservations
from .order_access import create_link_token
from PIL import Image
from io import BytesIO


class CollectorOperationsTests(TestCase):
    def setUp(self):
        self.media_dir = TemporaryDirectory(prefix="padiki-collector-tests-")
        self.addCleanup(self.media_dir.cleanup)
        self.media_override = override_settings(MEDIA_ROOT=self.media_dir.name)
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)
        self.art = Artwork.objects.create(
            title="A Unique Painting", slug="a-unique-painting",
            artist_name="Sharon Dede Padi", medium="Acrylic on canvas",
            dimensions="70 × 90 cm", year="2025", sku="PAD-ART-029",
            price=Decimal("2100.00"), inventory=1, available=True, for_sale=True)
        preview = Image.new("RGB", (760, 960), (180, 90, 75))
        image_bytes = BytesIO()
        preview.save(image_bytes, "JPEG")
        img = get_image_model().objects.create(title="Art sample",file=ContentFile(image_bytes.getvalue(),name="test-certified.jpg"))
        self.art.image=img
        self.art.save(update_fields=["image", "updated_at"])
        self.admin=get_user_model().objects.create_superuser(
            username="collector-operations", email="operator@example.invalid",password="not-in-use")
        self.client=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        self.client.force_login(self.admin)
        self.buyer=Client(HTTP_HOST="padikiartgallery.com",HTTP_X_FORWARDED_PROTO="https")
        self.order, self.line=self._order("collector1@example.invalid")
    def _order(self,email):
        order=Order.objects.create(customer_name="Collector",
            email=email, phone="0200000000",subtotal=Decimal("2100.00"),
            fulfilment="pickup")
        line=OrderLine.objects.create(order=order,artwork=self.art,
            artwork_title=self.art.title,unit_price=self.art.price,quantity=1)
        return order,line
    def _mark_paid(self, order):
        order.status="paid"
        order.save(update_fields=["status","updated_at"])
        PaymentAttempt.objects.create(order=order,amount=order.subtotal,status="paid",
            payment_method="mobilemoney",verified_at=timezone.now(),
            paid_at=timezone.now(),provider_transaction_id="verified-abc001")
        order.refresh_from_db()

    def test_only_one_order_can_reserve_unique_painting(self):
        second,second_line=self._order("collector2@example.invalid")
        ok,error=reserve_for_order(self.order)
        self.assertTrue(ok,error)
        self.order.status="confirmed"
        self.order.save()
        self.assertEqual(self.art.available_quantity,0)
        self.art.refresh_from_db()
        self.assertFalse(self.art.can_buy)
        ok,error=reserve_for_order(second)
        self.assertFalse(ok)
        self.assertIn("reserved",error)
        self.assertEqual(ArtworkReservation.objects.count(),1)

    def test_payment_in_flight_preserves_hold_after_expiry(self):
        self.assertTrue(reserve_for_order(self.order)[0])
        self.order.status="confirmed"
        self.order.save()
        reservation=ArtworkReservation.objects.get(order_line=self.line)
        reservation.expires_at=timezone.now()-timedelta(hours=3)
        reservation.save(update_fields=["expires_at","updated_at"])
        self.assertTrue(self.art.can_buy)   # expired hold, no charge in flight
        PaymentAttempt.objects.create(order=self.order,amount=self.order.subtotal,status="initiated")
        self.assertFalse(self.art.can_buy)  # payment session prevents oversale
        self.assertTrue(check_reservations(self.order)[0])

    def test_staff_cancel_unpaid_releases_hold(self):
        self.assertTrue(reserve_for_order(self.order)[0])
        self.order.status="confirmed"
        self.order.save()
        response=self.client.post(reverse("ops_cancel_order",args=[self.order.reference]),
                                  {"confirm":self.order.reference})
        self.assertEqual(response.status_code,302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"cancelled")
        self.assertEqual(ArtworkReservation.objects.get(order_line=self.line).state,"released")
        self.assertTrue(self.art.can_buy)

    def test_authentication_issued_only_after_verified_paid_original(self):
        certificate,error=issue_certificate(self.line,self.admin)
        self.assertIsNone(certificate)
        self.assertIn("paid",error)
        self._mark_paid(self.order)
        certificate,error=issue_certificate(self.line,self.admin)
        self.assertEqual(error,"")
        self.assertTrue(certificate.valid)
        repeated,message=issue_certificate(self.line,self.admin)
        self.assertEqual(repeated.pk,certificate.pk)
        self.assertIn("already",message)
        self.assertEqual(AuthenticityCertificate.objects.count(),1)
        certificate.title_snapshot="Tampered title"
        self.assertFalse(certificate.valid)
        certificate.refresh_from_db()
        self.assertTrue(certificate.valid)

    def test_certificate_requires_exact_independently_verified_payment_for_issue_and_pdf(self):
        self.order.status="paid"
        self.order.save(update_fields=["status"])
        attempt=PaymentAttempt.objects.create(
            order=self.order, amount=Decimal("2100.00"),
            status="paid", verified_at=None,
        )
        certificate,error=issue_certificate(self.line,self.admin)
        self.assertIsNone(certificate)
        self.assertIn("Independent",error)
        attempt.verified_at=timezone.now()
        attempt.amount=Decimal("2099.99")
        attempt.save(update_fields=["verified_at","amount"])
        certificate,error=issue_certificate(self.line,self.admin)
        self.assertIsNone(certificate)
        self.assertIn("exact approved",error)
        attempt.amount=Decimal("2100.00")
        attempt.save(update_fields=["amount"])
        certificate,error=issue_certificate(self.line,self.admin)
        self.assertEqual(error,"")
        token=create_link_token(self.order.reference)
        secure=reverse("certificate_pdf",kwargs={
            "reference":self.order.reference, "token":token,
            "cert_reference":certificate.reference,
        })
        attempt.amount=Decimal("2100.01")
        attempt.save(update_fields=["amount"])
        self.assertEqual(self.buyer.get(secure).status_code,404)
        attempt.amount=Decimal("2100.00")
        attempt.verified_at=None
        attempt.save(update_fields=["amount","verified_at"])
        self.assertEqual(self.buyer.get(secure).status_code,404)
        attempt.verified_at=timezone.now()
        attempt.save(update_fields=["verified_at"])
        self.assertEqual(self.buyer.get(secure).status_code,200)

    def test_certificate_public_verification_private_buyer_and_qr_pdf(self):
        self._mark_paid(self.order)
        cert,error=issue_certificate(self.line,self.admin)
        self.assertEqual(error,"")
        public=reverse("verify_certificate",args=[cert.verification_id])
        r=self.buyer.get(public)
        self.assertEqual(r.status_code,200)
        self.assertContains(r,"Gallery-issued record verified")
        self.assertNotContains(r,self.order.email)
        self.assertNotContains(r,self.order.customer_name)
        secure=reverse("certificate_pdf",kwargs={
            "reference":self.order.reference,
            "token":create_link_token(self.order.reference),"cert_reference":cert.reference})
        denied=self.buyer.get(secure.replace(cert.reference,"not-a-certificate"))
        self.assertEqual(denied.status_code,404)
        response=self.buyer.get(secure)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response["Content-Type"],"application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))
        self.assertIn("no-store",response["Cache-Control"])
        self.assertLess(len(response.content),600_000)
        self.assertNotIn(self.order.email.encode(),response.content)
        ok,error=revoke_certificate(cert,self.admin,"The gallery discovered an incorrect attribution")
        self.assertTrue(ok,error)
        self.assertContains(self.buyer.get(public),"Certificate revoked")
        self.assertEqual(self.buyer.get(secure).status_code,404)

    def test_fulfilment_pickup_and_delivery_requires_verified_payment(self):
        record,error=update_fulfilment(self.order,self.admin,"preparing",{})
        self.assertIsNone(record)
        self.assertIn("payment",error.lower())
        self._mark_paid(self.order)
        record,error=update_fulfilment(self.order,self.admin,"preparing",{})
        self.assertEqual(error,"")
        record,error=update_fulfilment(self.order,self.admin,"shipped",{"courier_name":"Some courier"})
        self.assertIsNone(record)
        self.assertIn("collection",error)
        record,error=update_fulfilment(self.order,self.admin,"ready",{})
        self.assertEqual(error,"")
        record,error=update_fulfilment(self.order,self.admin,"collected",{})
        self.assertEqual(error,"")
        self.order.refresh_from_db()
        self.assertEqual(self.order.status,"fulfilled")


    def test_fulfilment_refuses_unverified_or_incorrect_paid_amount(self):
        self.order.status = "paid"
        self.order.save(update_fields=["status"])
        attempt = PaymentAttempt.objects.create(
            order=self.order, amount=Decimal("2100.00"), status="paid",
            verified_at=None,
        )
        record, error = update_fulfilment(
            self.order, self.admin, "preparing", {}
        )
        self.assertIsNone(record)
        self.assertIn("independently verified", error)
        attempt.amount = Decimal("2099.99")
        attempt.verified_at = timezone.now()
        attempt.save(update_fields=["amount", "verified_at"])
        record, error = update_fulfilment(
            self.order, self.admin, "preparing", {}
        )
        self.assertIsNone(record)
        self.assertIn("exact approved payment", error)
        attempt.amount = Decimal("2100.00")
        attempt.save(update_fields=["amount"])
        record, error = update_fulfilment(
            self.order, self.admin, "preparing", {}
        )
        self.assertEqual(error, "")
        self.assertEqual(record.status, "preparing")

    def test_verified_delivery_fulfilment_includes_approved_shipping(self):
        self.order.fulfilment = "delivery"
        self.order.status = "paid"
        self.order.save(update_fields=["fulfilment", "status"])
        OrderFulfilment.objects.create(
            order=self.order, shipping_quote=Decimal("75.50")
        )
        attempt = PaymentAttempt.objects.create(
            order=self.order, amount=Decimal("2100.00"), status="paid",
            verified_at=timezone.now(),
        )
        record, error = update_fulfilment(
            self.order, self.admin, "preparing", {}
        )
        self.assertIsNone(record)
        self.assertIn("exact approved payment", error)
        attempt.amount = Decimal("2175.50")
        attempt.save(update_fields=["amount"])
        record, error = update_fulfilment(
            self.order, self.admin, "preparing", {}
        )
        self.assertEqual(error, "")
        record, error = update_fulfilment(
            self.order, self.admin, "shipped",
            {"courier_name": "Gallery delivery partner"}
        )
        self.assertEqual(error, "")
        self.assertEqual(record.status, "shipped")

    def test_provenance_excludes_unapproved_records(self):
        ArtworkProvenance.objects.create(artwork=self.art,kind="exhibited",
            event_date=timezone.localdate(),heading="Public exhibition",public=True)
        ArtworkProvenance.objects.create(artwork=self.art,kind="condition",
            event_date=timezone.localdate(),heading="Internal inspection",public=False)
        r=self.buyer.get(reverse("artwork_detail",args=[self.art.slug]))
        self.assertContains(r,"Public exhibition")
        self.assertNotContains(r,"Internal inspection")

    def test_wall_preview_does_not_upload_private_room_photos(self):
        r=self.buyer.get(reverse("wall_preview",args=[self.art.slug]))
        self.assertEqual(r.status_code,200)
        self.assertContains(r,"Your room photograph")
        self.assertContains(r,"art-preview")
        self.assertNotContains(r,"/media/original_images/")
        response=self.buyer.post(reverse("wall_preview",args=[self.art.slug]),{"room":"some untrusted data"})
        self.assertEqual(response.status_code,200)
