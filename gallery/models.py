from decimal import Decimal
import uuid
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.text import slugify
from modelcluster.models import ClusterableModel
from modelcluster.fields import ParentalKey
from wagtail.models import Orderable
from wagtail.admin.panels import FieldPanel, InlinePanel, MultiFieldPanel
from wagtail.snippets.models import register_snippet
from wagtail.contrib.settings.models import BaseSiteSetting, register_setting
from wagtail.search import index

CATEGORY_CHOICES = [
    ("abstract", "Abstract Art"),
    ("animal", "Animal Abstracts"),
    ("realism", "Realism"),
    ("child_art", "Child Art"),
    ("culture", "Culture & Heritage"),
    ("feminism", "Feminism"),
    ("nature", "Plants & Nature"),
    ("slavery", "Freedom & Heritage"),
    ("other", "Other Works"),
]

@register_snippet
class Artwork(index.Indexed, ClusterableModel):
    title = models.CharField(max_length=240)
    slug = models.SlugField(max_length=260, unique=True)
    subtitle = models.CharField(max_length=255, blank=True)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=30, choices=CATEGORY_CHOICES, default="other", db_index=True)
    image = models.ForeignKey("wagtailimages.Image", null=True, blank=True, related_name="+", on_delete=models.SET_NULL)
    artist_name = models.CharField(max_length=170, default="Sharon Dede Padi")
    edition_details = models.CharField(max_length=120, blank=True, help_text="Original, edition number, or print run (if applicable)")
    medium = models.CharField(max_length=180, blank=True)
    dimensions = models.CharField(max_length=180, blank=True, help_text="e.g. 60 × 90 cm")
    year = models.CharField(max_length=10, blank=True)
    sku = models.CharField(max_length=80, blank=True)
    price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    sale_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    for_sale = models.BooleanField(default=True, db_index=True)
    available = models.BooleanField(default=True, db_index=True)
    inventory = models.PositiveIntegerField(default=1, help_text="Quantity available for sale; originals normally 1.")
    featured = models.BooleanField(default=False, db_index=True)
    legacy_wp_id = models.PositiveIntegerField(null=True, blank=True, unique=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    panels = [
        MultiFieldPanel([FieldPanel("title"), FieldPanel("slug"), FieldPanel("subtitle"), FieldPanel("description"),
                         FieldPanel("image"), InlinePanel("detail_images", label="Additional artwork images")], heading="Artwork presentation"),
        MultiFieldPanel([FieldPanel("category"), FieldPanel("artist_name"), FieldPanel("edition_details"), FieldPanel("medium"), FieldPanel("dimensions"), FieldPanel("year"), FieldPanel("sku")], heading="Details"),
        MultiFieldPanel([FieldPanel("for_sale"), FieldPanel("available"), FieldPanel("inventory"),
                         FieldPanel("price"), FieldPanel("sale_price"), FieldPanel("featured")], heading="Shop & availability"),
    ]
    search_fields = [index.SearchField("title", partial_match=True), index.SearchField("description"), index.FilterField("category")]
    class Meta:
        ordering = ["-featured", "-created_at"]
        verbose_name_plural = "Artworks"
    def __str__(self):
        return self.title
    @property
    def selling_price(self):
        """Never advertise a zero/negative amount or an invalid promotion."""
        if self.price is None or self.price <= 0:
            return None
        if self.sale_price is not None:
            if self.sale_price <= 0:
                return None
            if self.sale_price < self.price:
                return self.sale_price
        return self.price
    @property
    def on_sale(self):
        return (self.price is not None and self.price > 0
                and self.sale_price is not None and 0 < self.sale_price < self.price)
    @property
    def can_buy(self):
        price = self.selling_price
        return (self.for_sale and self.available and price is not None
                and price > 0 and self.available_quantity > 0)

    def clean(self):
        """Protect Wagtail editors from publishing an invalid asking price."""
        super().clean()
        errors = {}
        if self.price is not None and self.price <= 0:
            errors["price"] = "Enter a positive asking price or leave it blank until verified."
        if self.sale_price is not None:
            if self.sale_price <= 0:
                errors["sale_price"] = "A special price must be greater than zero."
            elif self.price is None or self.price <= 0:
                errors["sale_price"] = "Set a valid regular price before adding a special price."
            elif self.sale_price >= self.price:
                errors["sale_price"] = "A special price must be lower than the regular price."
        if errors:
            raise ValidationError(errors)
    @property
    def available_quantity(self):
        from .reservations import available_quantity
        return available_quantity(self)
    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.title)[:250] or ("art-" + uuid.uuid4().hex[:12])
        super().save(*args, **kwargs)

class ArtworkGalleryImage(Orderable):
    artwork = ParentalKey(Artwork, related_name="detail_images", on_delete=models.CASCADE)
    image = models.ForeignKey("wagtailimages.Image", related_name="+", on_delete=models.CASCADE)
    caption = models.CharField(max_length=255, blank=True)
    panels = [FieldPanel("image"), FieldPanel("caption")]

@register_snippet
class Order(models.Model):
    STATUS = [("pending", "Awaiting confirmation"), ("confirmed", "Confirmed – awaiting payment"),
              ("paid", "Paid / verified"), ("fulfilled", "Fulfilled"), ("refund_pending", "Refund pending"), ("refunded", "Refund verified"), ("cancelled", "Cancelled")]
    reference = models.CharField(max_length=40, unique=True, editable=False)
    collector = models.ForeignKey("auth.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="padiki_orders")
    customer_name = models.CharField(max_length=200)
    email = models.EmailField()
    phone = models.CharField(max_length=40)
    fulfilment = models.CharField(max_length=15, choices=[("pickup", "Gallery collection"), ("delivery", "Delivery")], default="pickup")
    delivery_address = models.TextField(blank=True)
    customer_note = models.TextField(blank=True)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=20, choices=STATUS, default="pending", db_index=True)
    payment_reference = models.CharField(max_length=160, blank=True)
    admin_note = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    panels = [FieldPanel("customer_name"), FieldPanel("email"), FieldPanel("phone"), FieldPanel("fulfilment"),
              FieldPanel("delivery_address"), FieldPanel("customer_note"), FieldPanel("status", read_only=True),
              FieldPanel("payment_reference", read_only=True), FieldPanel("admin_note")]
    class Meta:
        ordering = ["-created_at"]
    def __str__(self):
        return f"{self.reference} — {self.customer_name}"
    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = "PAD-" + timezone.now().strftime("%y%m%d") + "-" + uuid.uuid4().hex[:8].upper()
        super().save(*args, **kwargs)

class OrderLine(models.Model):
    order = models.ForeignKey(Order, related_name="lines", on_delete=models.CASCADE)
    artwork = models.ForeignKey(Artwork, related_name="order_lines", null=True, on_delete=models.SET_NULL)
    artwork_title = models.CharField(max_length=255)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    quantity = models.PositiveIntegerField(default=1)
    panels = [FieldPanel("order"), FieldPanel("artwork"), FieldPanel("artwork_title"), FieldPanel("unit_price"), FieldPanel("quantity")]
    def __str__(self):
        return f"{self.artwork_title} × {self.quantity} ({self.order.reference})"
    @property
    def total(self):
        return self.unit_price * self.quantity

@register_snippet
class Enquiry(models.Model):
    """Incoming visitor leads; neither a sales order nor a verified payment."""
    SOURCES = [
        ("contact", "General contact"),
        ("artwork", "Artwork enquiry"),
        ("refund", "Refund or service enquiry"),
    ]
    STATUSES = [
        ("new", "New"),
        ("contacted", "Contacted"),
        ("qualified", "Qualified opportunity"),
        ("awaiting_client", "Awaiting collector"),
        ("converted", "Verified acquisition linked"),
        ("closed", "Closed without acquisition"),
    ]
    PRIORITIES = [("normal", "Normal"), ("high", "High"), ("low", "Low")]
    CHANNELS = [("", "No contact recorded"), ("phone", "Phone"),
                ("email", "Email"), ("whatsapp", "WhatsApp"),
                ("in_person", "In-person")]
    reference = models.CharField(max_length=40, unique=True, null=True, blank=True, editable=False)
    name = models.CharField(max_length=150)
    email = models.EmailField()
    phone = models.CharField(max_length=40, blank=True)
    subject = models.CharField(max_length=180, blank=True)
    message = models.TextField()
    source = models.CharField(max_length=12, choices=SOURCES, default="contact", db_index=True)
    artwork = models.ForeignKey(Artwork, related_name="purchase_enquiries", null=True, blank=True,
                                on_delete=models.SET_NULL)
    related_order = models.ForeignKey("gallery.Order", related_name="purchase_enquiries",
                                      null=True, blank=True, on_delete=models.SET_NULL)
    status = models.CharField(max_length=20, choices=STATUSES, default="new", db_index=True)
    priority = models.CharField(max_length=8, choices=PRIORITIES, default="normal")
    assigned_to = models.ForeignKey("auth.User", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="padiki_assigned_enquiries")
    next_follow_up = models.DateField(null=True, blank=True, db_index=True)
    last_contacted_at = models.DateTimeField(null=True, blank=True)
    last_contact_channel = models.CharField(max_length=12, choices=CHANNELS, blank=True)
    internal_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    handled = models.BooleanField(default=False)
    panels = [
        MultiFieldPanel([FieldPanel("reference", read_only=True),FieldPanel("name", read_only=True),
                         FieldPanel("email", read_only=True),FieldPanel("phone", read_only=True),
                         FieldPanel("source", read_only=True),FieldPanel("artwork", read_only=True),
                         FieldPanel("subject", read_only=True),FieldPanel("message", read_only=True)],
                        heading="Original customer enquiry"),
        MultiFieldPanel([FieldPanel("status", read_only=True),FieldPanel("priority", read_only=True),
                         FieldPanel("assigned_to", read_only=True),FieldPanel("related_order", read_only=True),
                         FieldPanel("next_follow_up", read_only=True),
                         FieldPanel("last_contacted_at", read_only=True),
                         FieldPanel("last_contact_channel", read_only=True),
                         FieldPanel("internal_notes", read_only=True),
                         FieldPanel("handled", read_only=True)],
                        heading="Lead workflow — update in Enquiry Desk for audit history"),
    ]
    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "Enquiries"
        indexes = [models.Index(fields=["status", "next_follow_up"])]
        constraints = [models.UniqueConstraint(fields=["related_order"], condition=models.Q(status="converted"), name="padiki_unique_paid_lead_conversion")]
    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = "PAD-LEAD-" + timezone.now().strftime("%y%m%d") + "-" + uuid.uuid4().hex[:8].upper()
        super().save(*args, **kwargs)
    def __str__(self):
        return (self.reference or "Lead") + " · " + self.name


class EnquiryActivity(models.Model):
    enquiry = models.ForeignKey(Enquiry, related_name="activities", on_delete=models.CASCADE)
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20)
    actor = models.ForeignKey("auth.User", null=True, blank=True, on_delete=models.SET_NULL)
    note = models.TextField(max_length=1000, blank=True)
    channel = models.CharField(max_length=12, choices=Enquiry.CHANNELS, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-created_at", "-pk"]
    def __str__(self):
        return f"{self.enquiry.reference} · {self.from_status} → {self.to_status}"

@register_setting
class GallerySettings(BaseSiteSetting):
    announcement = models.CharField(max_length=180, blank=True, default="Original African art, rooted in heritage.")
    hero_title = models.CharField(max_length=170, default="Art that carries a story.")
    hero_subtitle = models.TextField(blank=True, default="Explore original paintings celebrating the beauty, power and heritage of Africa.")
    hero_image = models.ForeignKey("wagtailimages.Image", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    about_image = models.ForeignKey("wagtailimages.Image", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    email = models.EmailField(default="padikiartgallery@gmail.com")
    phone = models.CharField(max_length=50, default="+233 243 634 924")
    address = models.CharField(max_length=200, default="Labadi Beach Road, near Jokers, Accra, Ghana")
    instagram_url = models.URLField(blank=True)
    facebook_url = models.URLField(blank=True)
    tiktok_url = models.URLField(blank=True)
    youtube_url = models.URLField(blank=True)
    footer_message = models.TextField(blank=True, default="An independent Ghanaian gallery celebrating stories told in colour.")
    panels = [MultiFieldPanel([FieldPanel("announcement"), FieldPanel("hero_title"), FieldPanel("hero_subtitle"),
                               FieldPanel("hero_image"), FieldPanel("about_image")], heading="Homepage"),
              MultiFieldPanel([FieldPanel("email"), FieldPanel("phone"), FieldPanel("address")], heading="Contact details"),
              MultiFieldPanel([FieldPanel("instagram_url"), FieldPanel("facebook_url"), FieldPanel("tiktok_url"),
                               FieldPanel("youtube_url"), FieldPanel("footer_message")], heading="Social & footer")]

@register_snippet
class PaymentAttempt(models.Model):
    STATUS = [("pending", "Ready for checkout"), ("initiated", "Hosted checkout initiated"),
              ("paid", "Payment independently verified"), ("refunded", "Refund independently verified"), ("failed", "Failed"), ("cancelled", "Cancelled")]
    PROVIDERS = [("hubtel", "Hubtel"), ("paystack", "Paystack"), ("flutterwave", "Flutterwave")]
    provider = models.CharField(max_length=20, choices=PROVIDERS, default="hubtel", db_index=True)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="payment_attempts")
    reference = models.CharField(max_length=32, unique=True, editable=False)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=16, choices=STATUS, default="pending", db_index=True)
    checkout_url = models.URLField(max_length=500, blank=True)
    provider_checkout_id = models.CharField(max_length=128, blank=True)
    provider_transaction_id = models.CharField(max_length=128, blank=True)
    provider_order_id = models.CharField(max_length=128, blank=True, help_text="Hubtel OrderId for refund - never assume this is a checkoutId")
    payment_method = models.CharField(max_length=60, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    panels = [FieldPanel(name, read_only=True) for name in ("order", "amount", "status",
              "provider", "provider_checkout_id", "provider_transaction_id", "provider_order_id",
              "payment_method", "paid_at", "verified_at")]
    class Meta:
        ordering = ["-created_at"]
    def __str__(self):
        return f"{self.reference}: {self.get_status_display()}"
    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = "PA-" + uuid.uuid4().hex[:24].upper()
        super().save(*args, **kwargs)


class PaymentStockIncident(models.Model):
    """Immutable exception: provider money verified but artwork allocation unsafe.

    This does not deny that the customer paid. It prevents the payment from
    silently consuming nonexistent or already-promised originals and requires
    a gallery-led refund or investigated resolution outside automatic checkout.
    """
    order = models.OneToOneField(
        Order, related_name="stock_incident", on_delete=models.PROTECT
    )
    attempt = models.ForeignKey(
        PaymentAttempt, related_name="stock_incidents", on_delete=models.PROTECT
    )
    reason = models.CharField(max_length=50)
    details = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.order.reference}: verified payment requires stock review"


class RefundRequest(models.Model):
    """One audited full refund per independently verified gallery payment."""
    STATUS = [
        ("requested", "Awaiting provider submission"),
        ("submitted", "Provider pending confirmation"),
        ("review", "Manual review required"),
        ("failed", "Provider rejected"),
        ("succeeded", "Provider independently verified"),
    ]
    order = models.ForeignKey(Order, related_name="refund_requests", on_delete=models.PROTECT)
    attempt = models.OneToOneField(PaymentAttempt, related_name="refund_request", on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    provider_order_id = models.CharField(max_length=128, help_text="Hubtel original OrderId (not a checkout ID)")
    provider_refund_reference = models.CharField(max_length=80, blank=True, help_text="Unique Paystack refund reference")
    provider_refund_id = models.CharField(max_length=128, blank=True, help_text="Provider-issued Paystack or Flutterwave refund ID")
    reason = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS, default="requested", db_index=True)
    provider_code = models.CharField(max_length=20, blank=True)
    provider_external_transaction_id = models.CharField(max_length=128, blank=True)
    requested_by = models.ForeignKey("auth.User", null=True, blank=True, on_delete=models.SET_NULL)
    submitted_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    panels = [FieldPanel("order"), FieldPanel("attempt"), FieldPanel("amount"),
              FieldPanel("provider_order_id"), FieldPanel("provider_refund_reference", read_only=True),
              FieldPanel("provider_refund_id", read_only=True), FieldPanel("reason"), FieldPanel("status"),
              FieldPanel("provider_code"), FieldPanel("verified_at")]
    class Meta:
        ordering = ["-created_at"]
    def __str__(self):
        return f"{self.order.reference}: {self.get_status_display()}"


class RefundEvent(models.Model):
    refund = models.ForeignKey(RefundRequest, related_name="events", on_delete=models.CASCADE)
    kind = models.CharField(max_length=60)
    detail = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["created_at"]

class ArtworkReservation(models.Model):
    """Reservation tied to a confirmed original-artwork order line."""
    order_line = models.OneToOneField(OrderLine, on_delete=models.PROTECT, related_name="reservation")
    artwork = models.ForeignKey(Artwork, on_delete=models.PROTECT, related_name="reservations")
    quantity = models.PositiveIntegerField(default=1)
    state = models.CharField(max_length=12, choices=[
        ("active", "Active"), ("consumed", "Converted into sale"),
        ("released", "Released")], default="active", db_index=True)
    expires_at = models.DateTimeField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        indexes = [models.Index(fields=["artwork", "state", "expires_at"])]
    def __str__(self):
        return f"{self.artwork.title} — {self.order_line.order.reference} ({self.state})"


class OrderFulfilment(models.Model):
    STATUS = [
        ("awaiting", "Awaiting verified payment"),
        ("preparing", "Preparing / packing"),
        ("ready", "Ready for gallery collection"),
        ("shipped", "Dispatched"),
        ("collected", "Collected by buyer"),
        ("delivered", "Delivered"),
    ]
    order = models.OneToOneField(Order, on_delete=models.PROTECT, related_name="fulfilment_record")
    status = models.CharField(max_length=15, choices=STATUS, default="awaiting")
    shipping_quote = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    courier_name = models.CharField(max_length=120, blank=True)
    tracking_number = models.CharField(max_length=120, blank=True)
    tracking_url = models.URLField(blank=True)
    gallery_note = models.TextField(blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    updated_by = models.ForeignKey("auth.User", null=True, blank=True, on_delete=models.SET_NULL)
    updated_at = models.DateTimeField(auto_now=True)
    def __str__(self):
        return f"{self.order.reference} — {self.get_status_display()}"


@register_snippet
class ArtworkProvenance(models.Model):
    KINDS = [
        ("created", "Created by artist"), ("exhibited", "Exhibited"),
        ("documented", "Documented provenance"), ("condition", "Condition report"),
        ("restored", "Restoration"), ("other", "Other provenance"),
    ]
    artwork = models.ForeignKey(Artwork, on_delete=models.CASCADE, related_name="provenance_events")
    kind = models.CharField(max_length=16, choices=KINDS)
    event_date = models.DateField()
    heading = models.CharField(max_length=180)
    description = models.TextField(blank=True)
    public = models.BooleanField(default=False)
    recorded_by = models.ForeignKey("auth.User", null=True, blank=True, on_delete=models.SET_NULL)
    recorded_at = models.DateTimeField(auto_now_add=True)
    panels = [FieldPanel("artwork"), FieldPanel("kind"), FieldPanel("event_date"),
              FieldPanel("heading"), FieldPanel("description"), FieldPanel("public")]
    class Meta:
        ordering = ["event_date", "pk"]
    def __str__(self):
        return f"{self.artwork.title} – {self.heading}"


class AuthenticityCertificate(models.Model):
    """Gallery-issued declaration for a paid original; not an NFT or title transfer."""
    reference = models.CharField(max_length=35, unique=True, editable=False)
    verification_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    order_line = models.OneToOneField(OrderLine, on_delete=models.PROTECT, related_name="authenticity_certificate")
    artwork = models.ForeignKey(Artwork, on_delete=models.PROTECT, related_name="issued_certificates")
    title_snapshot = models.CharField(max_length=240)
    artist_snapshot = models.CharField(max_length=170)
    medium_snapshot = models.CharField(max_length=180)
    dimensions_snapshot = models.CharField(max_length=180)
    year_snapshot = models.CharField(max_length=15, blank=True)
    sku_snapshot = models.CharField(max_length=80, blank=True)
    issue_signature = models.CharField(max_length=64, editable=False)
    issuer = models.ForeignKey("auth.User", on_delete=models.PROTECT)
    issued_at = models.DateTimeField(default=timezone.now)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.TextField(blank=True)
    class Meta:
        ordering = ["-issued_at"]
    def __str__(self):
        return f"{self.reference} — {self.title_snapshot}"
    @property
    def valid(self):
        from .certificates import verify_signature
        return self.revoked_at is None and verify_signature(self)

class CollectorProfile(models.Model):
    """Limited customer profile. Staff/admin users do not use this storefront profile."""
    user = models.OneToOneField('auth.User', related_name='padiki_collector', on_delete=models.CASCADE)
    email_normalized = models.EmailField(max_length=254, unique=True, null=True, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    country = models.CharField(max_length=80, blank=True)
    preferred_contact = models.CharField(max_length=10, default="email", choices=[("email", "Email"), ("phone", "Phone"), ("whatsapp", "WhatsApp")])
    marketing_opt_in = models.BooleanField(default=False)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.user.email


class CollectorWishlist(models.Model):
    user = models.ForeignKey('auth.User', related_name='padiki_wishlist', on_delete=models.CASCADE)
    artwork = models.ForeignKey(Artwork, related_name='collector_wishes', on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['user','artwork'], name='padiki_unique_collector_wish')]
        ordering = ['-created_at']


@register_snippet
class CommissionRequest(models.Model):
    STATUS = [
        ('new', 'New enquiry'), ('reviewing','Under review'),
        ('quoted','Quotation prepared'), ('accepted','Commission accepted'),
        ('declined','Declined'), ('completed','Completed'),
    ]
    reference = models.CharField(max_length=32, unique=True, editable=False)
    customer = models.ForeignKey('auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='padiki_commissions')
    full_name = models.CharField(max_length=180)
    email = models.EmailField()
    phone = models.CharField(max_length=40)
    project_type = models.CharField(max_length=30, choices=[
        ('painting','Original painting'), ('portrait','Portrait'),
        ('mural','Wall or mural'), ('corporate','Corporate / hospitality art'),
        ('other','Other custom artwork'),
    ])
    subject = models.CharField(max_length=180)
    brief = models.TextField()
    preferred_dimensions = models.CharField(max_length=120, blank=True)
    preferred_palette = models.CharField(max_length=160, blank=True)
    budget_min = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    budget_max = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    desired_date = models.DateField(null=True, blank=True)
    destination_country = models.CharField(max_length=100, blank=True)
    reference_url = models.URLField(blank=True)
    private_photo_filename = models.CharField(max_length=80, blank=True, editable=False)
    status = models.CharField(max_length=20, choices=STATUS, default='new', db_index=True)
    gallery_notes = models.TextField(blank=True)
    quote_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    quote_scope = models.TextField(blank=True)
    quote_valid_until = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    panels = [
        MultiFieldPanel([FieldPanel('full_name', read_only=True), FieldPanel('email', read_only=True),
                         FieldPanel('phone', read_only=True), FieldPanel('subject', read_only=True),
                         FieldPanel('brief', read_only=True)], heading='Submitted details'),
        MultiFieldPanel([FieldPanel('project_type', read_only=True), FieldPanel('preferred_dimensions', read_only=True),
                         FieldPanel('preferred_palette', read_only=True),FieldPanel('budget_min', read_only=True),
                         FieldPanel('budget_max', read_only=True), FieldPanel('desired_date', read_only=True),
                         FieldPanel('destination_country', read_only=True),
                         FieldPanel('reference_url', read_only=True)], heading='Commission preferences'),
        MultiFieldPanel([FieldPanel('status', read_only=True), FieldPanel('gallery_notes'),
                         FieldPanel('quote_amount', read_only=True), FieldPanel('quote_scope', read_only=True),
                         FieldPanel('quote_valid_until', read_only=True)], heading='Gallery workflow — update in Commission Operations to preserve audit history'),
    ]
    class Meta:
        ordering = ['-created_at']
    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = 'PAD-COM-' + timezone.now().strftime('%y%m%d') + '-' + uuid.uuid4().hex[:7].upper()
        super().save(*args, **kwargs)
    def __str__(self):
        return f'{self.reference} · {self.subject}'


class PublicFormRateLimit(models.Model):
    """Per-client counters without storing IP addresses or raw email addresses."""
    scope = models.CharField(max_length=32)
    fingerprint = models.CharField(max_length=64)
    window_started = models.DateTimeField(default=timezone.now)
    attempts = models.PositiveIntegerField(default=0)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["scope", "fingerprint"], name="padiki_unique_rate_gate")]

class CommissionEvent(models.Model):
    request = models.ForeignKey(CommissionRequest, on_delete=models.CASCADE, related_name='audit_events')
    from_status = models.CharField(max_length=20)
    to_status = models.CharField(max_length=20)
    actor = models.ForeignKey('auth.User', null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ['-created_at']

class CommissionMessage(models.Model):
    """A private dialogue. Gallery-only workflow notes stay in gallery_notes."""
    request = models.ForeignKey(CommissionRequest, on_delete=models.CASCADE, related_name="conversation")
    sender = models.ForeignKey('auth.User', null=True, blank=True, on_delete=models.SET_NULL)
    from_gallery = models.BooleanField(default=False)
    body = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ['created_at', 'pk']
    def __str__(self):
        return f'{self.request.reference} · {"Gallery" if self.from_gallery else "Collector"}'


@register_snippet
class GalleryViewingRequest(models.Model):
    """An enquiry for a private visit. A preferred time is never a confirmed slot."""
    STATUS = [
        ("requested", "Awaiting gallery confirmation"),
        ("confirmed", "Confirmed by gallery"),
        ("declined", "Unavailable / declined"),
        ("cancelled", "Cancelled"),
        ("completed", "Visit completed"),
    ]
    MODES = [
        ("gallery", "Visit the gallery in Accra"),
        ("virtual", "Virtual artwork viewing"),
    ]
    reference = models.CharField(max_length=35, unique=True, editable=False)
    customer = models.ForeignKey("auth.User", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="padiki_viewing_requests")
    artwork = models.ForeignKey(Artwork, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="viewing_requests")
    name = models.CharField(max_length=160)
    email = models.EmailField()
    phone = models.CharField(max_length=40)
    mode = models.CharField(max_length=12, choices=MODES)
    preferred_date = models.DateField(db_index=True)
    preferred_time = models.TimeField()
    number_of_guests = models.PositiveSmallIntegerField(default=1)
    message = models.TextField(blank=True)
    status = models.CharField(max_length=15, choices=STATUS, default="requested", db_index=True)
    staff_note = models.TextField(blank=True)
    meeting_url = models.URLField(max_length=400, blank=True, help_text="Private virtual appointment link; confirmed bookings only")
    visit_instructions = models.CharField(max_length=500, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey("auth.User", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="padiki_viewing_decisions")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    panels = [
        MultiFieldPanel([
            FieldPanel("reference", read_only=True), FieldPanel("name", read_only=True),
            FieldPanel("email", read_only=True), FieldPanel("phone", read_only=True),
            FieldPanel("artwork", read_only=True),
        ], heading="Visitor details"),
        MultiFieldPanel([
            FieldPanel("mode", read_only=True), FieldPanel("preferred_date", read_only=True),
            FieldPanel("preferred_time", read_only=True), FieldPanel("number_of_guests", read_only=True),
            FieldPanel("message", read_only=True),
        ], heading="Requested visit"),
        MultiFieldPanel([
            FieldPanel("status", read_only=True), FieldPanel("staff_note", read_only=True),
            FieldPanel("confirmed_at", read_only=True),FieldPanel("meeting_url", read_only=True),
            FieldPanel("visit_instructions", read_only=True),
        ], heading="Gallery operations — approve in Viewing Desk to preserve audit"),
    ]
    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["preferred_date", "status"])]
    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = "PAD-VIEW-" + timezone.now().strftime("%y%m%d") + "-" + uuid.uuid4().hex[:8].upper()
        super().save(*args, **kwargs)
    def __str__(self):
        return self.reference + " · " + self.name


class GalleryViewingEvent(models.Model):
    request = models.ForeignKey(GalleryViewingRequest, on_delete=models.CASCADE, related_name="audit_events")
    from_status = models.CharField(max_length=15)
    to_status = models.CharField(max_length=15)
    actor = models.ForeignKey("auth.User", null=True, blank=True, on_delete=models.SET_NULL)
    note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-created_at", "-id"]


class GalleryViewingCalendarLock(models.Model):
    """Single-row transaction lock serializes staff slot approvals across workers."""
    name = models.CharField(max_length=24, primary_key=True, default="padiki", editable=False)
    class Meta:
        verbose_name = "Internal gallery viewing calendar lock"


@register_snippet
class GalleryViewingWindow(models.Model):
    """Optional per-mode weekly request windows, in Ghana local time.

    Zero active rows for a mode means the gallery has not configured
    public request hours for that mode; requests stay tentative.
    """
    WEEKDAYS = [(0, "Monday"), (1, "Tuesday"), (2, "Wednesday"),
                (3, "Thursday"), (4, "Friday"), (5, "Saturday"),
                (6, "Sunday")]
    mode = models.CharField(max_length=12, choices=GalleryViewingRequest.MODES)
    weekday = models.PositiveSmallIntegerField(choices=WEEKDAYS)
    start_time = models.TimeField()
    end_time = models.TimeField()
    enabled = models.BooleanField(default=True)
    note = models.CharField(max_length=120, blank=True)
    panels = [FieldPanel("mode"), FieldPanel("weekday"),
              FieldPanel("start_time"), FieldPanel("end_time"),
              FieldPanel("enabled"), FieldPanel("note")]
    class Meta:
        ordering = ["mode", "weekday", "start_time"]
        verbose_name = "Viewing weekly window"
        verbose_name_plural = "Viewing weekly windows"
    def clean(self):
        from django.core.exceptions import ValidationError
        super().clean()
        if self.start_time and self.end_time and self.start_time >= self.end_time:
            raise ValidationError({"end_time": "End time must be later than start time."})
    def __str__(self):
        return f"{self.get_mode_display()} · {self.get_weekday_display()} {self.start_time:%H:%M}–{self.end_time:%H:%M}"


@register_snippet
class GalleryViewingBlackout(models.Model):
    """An exceptional closure for a full date or a local interval."""
    MODES = [("all", "Both viewing formats")] + GalleryViewingRequest.MODES
    date = models.DateField(db_index=True)
    mode = models.CharField(max_length=12, choices=MODES, default="all")
    start_time = models.TimeField(null=True, blank=True, help_text="Leave both times empty to close the entire day.")
    end_time = models.TimeField(null=True, blank=True)
    reason = models.CharField(max_length=160, blank=True, help_text="Internal note, not shown to visitors.")
    active = models.BooleanField(default=True)
    panels = [FieldPanel("date"), FieldPanel("mode"),
              FieldPanel("start_time"), FieldPanel("end_time"),
              FieldPanel("reason"), FieldPanel("active")]
    class Meta:
        ordering = ["-date", "start_time"]
        verbose_name = "Viewing closure"
        verbose_name_plural = "Viewing closures"
    def clean(self):
        from django.core.exceptions import ValidationError
        super().clean()
        if bool(self.start_time) != bool(self.end_time):
            raise ValidationError("Enter both start and end times, or leave both blank for a full-day closure.")
        if self.start_time and self.end_time and self.start_time >= self.end_time:
            raise ValidationError({"end_time": "Closure end time must be later than its start."})
    def __str__(self):
        return f"{self.date:%d %b %Y} · {self.get_mode_display()}" + (
            f" {self.start_time:%H:%M}–{self.end_time:%H:%M}"
            if self.start_time and self.end_time else " · All day"
        )


@register_snippet
class CuratedExhibition(ClusterableModel):
    """Editorial viewing room curated by Padiki staff, never fabricated automatically."""
    title = models.CharField(max_length=190)
    slug = models.SlugField(max_length=210, unique=True)
    eyebrow = models.CharField(max_length=95, blank=True, default="An online viewing room")
    introduction = models.TextField(max_length=750, blank=True)
    curator_story = models.TextField(blank=True, help_text="Tell visitors why these works belong together. Plain text is preserved with paragraphs.")
    cover_artwork = models.ForeignKey(Artwork, null=True, blank=True, related_name="exhibition_covers", on_delete=models.SET_NULL,
                                     help_text="Only a catalogue artwork may be the cover; previews stay watermarked.")
    curator_credit = models.CharField(max_length=140, blank=True)
    seo_description = models.CharField(max_length=300, blank=True)
    is_published = models.BooleanField(default=False, db_index=True,
                                       help_text="Draft by default. Visible only after publication AND at least one selected artwork.")
    featured = models.BooleanField(default=False)
    published_on = models.DateField(null=True, blank=True,
                                    help_text="Optional release date; future dates keep it unpublished until reached.")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    panels = [
        MultiFieldPanel([FieldPanel("title"), FieldPanel("slug"), FieldPanel("eyebrow"),
                         FieldPanel("introduction"), FieldPanel("curator_story"), FieldPanel("curator_credit"),
                         FieldPanel("cover_artwork")], heading="Exhibition identity & editorial narrative"),
        InlinePanel("selected_artworks", label="Artwork in viewing room", min_num=1,
                    help_text="Select real catalogue works, drag into storytelling order and add personal curator notes."),
        MultiFieldPanel([FieldPanel("seo_description"), FieldPanel("is_published"),
                         FieldPanel("published_on"), FieldPanel("featured")], heading="Visibility and search appearance"),
    ]
    class Meta:
        ordering = ["-featured", "-created_at"]
        verbose_name = "Online viewing room"
        verbose_name_plural = "Online viewing rooms"
    def clean(self):
        from django.core.exceptions import ValidationError
        super().clean()
        if self.is_published and not self.introduction.strip():
            raise ValidationError({"introduction": "A published viewing room needs a truthful introduction."})
    def __str__(self):
        return self.title


class ExhibitionArtwork(Orderable):
    exhibition = ParentalKey(CuratedExhibition, on_delete=models.CASCADE, related_name="selected_artworks")
    artwork = models.ForeignKey(Artwork, related_name="curated_exhibition_entries", on_delete=models.CASCADE)
    curator_note = models.TextField(blank=True, max_length=600,
                                   help_text="Optional context about this work in the exhibition; never invent artist provenance.")
    panels = [FieldPanel("artwork"), FieldPanel("curator_note")]
    class Meta(Orderable.Meta):
        verbose_name = "Selected artwork"
        verbose_name_plural = "Selected artworks"
    def __str__(self):
        return f"{self.exhibition.title}: {self.artwork.title}"


class ArtworkContentImport(models.Model):
    """Permanent audit header for staff-attested content-only CSV updates."""
    batch_uuid = models.UUIDField(unique=True, editable=False)
    actor = models.ForeignKey("auth.User", null=True, on_delete=models.SET_NULL,
                              related_name="padiki_artwork_content_imports")
    record_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class ArtworkContentChange(models.Model):
    """Per-artwork before/after values; not editable in Wagtail snippets."""
    batch = models.ForeignKey(ArtworkContentImport, on_delete=models.PROTECT,
                              related_name="changes")
    artwork = models.ForeignKey(Artwork, null=True, on_delete=models.SET_NULL,
                                related_name="content_import_changes")
    artwork_slug = models.SlugField(max_length=260)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class TransactionalSMS(models.Model):
    """Delivery log of customer-approved transactional order SMS only."""
    STATES = [("pending", "Queued"), ("sent", "Accepted by SMS provider"), ("failed", "Send failed")]
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="sms_notices")
    event = models.CharField(max_length=35)
    status = models.CharField(max_length=12, choices=STATES, default="pending")
    provider_message_id = models.CharField(max_length=120, blank=True)
    last_error = models.CharField(max_length=180, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        constraints = [models.UniqueConstraint(fields=["order", "event"], name="padiki_one_sms_per_order_event")]
        ordering = ["-created_at"]
