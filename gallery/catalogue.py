"""Curated public art discovery with defensive filters and reservation-aware stock.

The gallery keeps original paintings available to explore even after they sell.
Filtering by "available to acquire" uses the exact inventory holds that prevent
duplicate sale at checkout, not a guessed label.
"""
from decimal import Decimal
from urllib.parse import urlencode
from django import forms
from django.db.models import Case, DecimalField, Exists, F, IntegerField, OuterRef, Q, Subquery, Sum, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone
from .models import Artwork, ArtworkReservation, CATEGORY_CHOICES, PaymentAttempt
from .checkout_claims import INITIATION_CLAIM


SORTS = [
    ("recent", "Featured / recent"),
    ("price", "Price: low to high"),
    ("price-desc", "Price: high to low"),
    ("title", "Title A–Z"),
    ("oldest", "Oldest first"),
]


class CatalogueFilterForm(forms.Form):
    q = forms.CharField(required=False, max_length=100, label="Search paintings")
    category = forms.ChoiceField(
        required=False, label="Collection",
        choices=[("", "All collections")] + CATEGORY_CHOICES,
    )
    artist = forms.CharField(required=False, max_length=170, label="Artist")
    medium = forms.CharField(required=False, max_length=100, label="Medium or material")
    min_price = forms.DecimalField(
        required=False, min_value=Decimal("0"), max_value=Decimal("9999999999"),
        decimal_places=2, label="Minimum price (₵)",
    )
    max_price = forms.DecimalField(
        required=False, min_value=Decimal("0"), max_value=Decimal("9999999999"),
        decimal_places=2, label="Maximum price (₵)",
    )
    availability = forms.ChoiceField(
        required=False, choices=[
            ("", "All artworks"),
            ("ready", "Available to acquire"),
        ], label="Availability",
    )
    sort = forms.ChoiceField(required=False, choices=SORTS,
                              initial="recent", label="Sort by")

    def clean(self):
        values = super().clean()
        lo, hi = values.get("min_price"), values.get("max_price")
        if lo is not None and hi is not None and lo > hi:
            self.add_error("max_price", "Maximum price must be at least the minimum.")
        return values


def filtered_catalogue(query_params):
    """Return (queryset, form, chosen filters, paging query string).

    Invalid filter input does not expand to arbitrary queries and cannot
    inject sorting/HTML. A separate invalid flag keeps the user informed.
    """
    form = CatalogueFilterForm(query_params)
    valid = form.is_valid()
    data = form.cleaned_data if valid else {}
    queryset = Artwork.objects.filter(for_sale=True).select_related("image")
    if not valid:
        queryset = queryset.none()

    term = (data.get("q") or "").strip()
    if term:
        queryset = queryset.filter(
            Q(title__icontains=term) | Q(subtitle__icontains=term)
            | Q(description__icontains=term) | Q(artist_name__icontains=term)
            | Q(medium__icontains=term) | Q(sku__icontains=term)
        )

    category = data.get("category") or ""
    if category:
        queryset = queryset.filter(category=category)

    artist = (data.get("artist") or "").strip()
    if artist:
        queryset = queryset.filter(artist_name__icontains=artist)

    medium = (data.get("medium") or "").strip()
    if medium:
        queryset = queryset.filter(medium__icontains=medium)

    effective = Case(
        # Historic/incorrect admin prices must not become negative or free
        # purchase offers through filtering, sorting, or checkout.
        When(Q(price__isnull=True) | Q(price__lte=0), then=Value(None)),
        When(sale_price__isnull=False, sale_price__lte=0, then=Value(None)),
        When(sale_price__isnull=False, sale_price__lt=F("price"), then=F("sale_price")),
        default=F("price"), output_field=DecimalField(max_digits=12, decimal_places=2)
    )
    queryset = queryset.annotate(catalogue_price=effective)
    min_price, max_price = data.get("min_price"), data.get("max_price")
    if min_price is not None:
        queryset = queryset.filter(catalogue_price__gte=min_price)
    if max_price is not None:
        queryset = queryset.filter(catalogue_price__lte=max_price)

    if data.get("availability") == "ready":
        # Subquery avoids summing reservation rows multiple times when an
        # order has several initiated gateway payment attempts.
        in_flight = PaymentAttempt.objects.filter(
            order_id=OuterRef("order_line__order_id")
        ).filter(
            Q(status="initiated") |
            Q(status="pending", provider_checkout_id=INITIATION_CLAIM)
        )
        holds = (
            ArtworkReservation.objects.filter(artwork_id=OuterRef("pk"), state="active")
            .annotate(payment_in_flight=Exists(in_flight))
            .filter(Q(expires_at__gt=timezone.now()) | Q(payment_in_flight=True))
            .order_by()
            .values("artwork_id")
            .annotate(total_held=Sum("quantity"))
            .values("total_held")[:1]
        )
        queryset = queryset.annotate(
            catalogue_held=Coalesce(Subquery(holds), Value(0), output_field=IntegerField())
        ).filter(
            available=True, inventory__gt=F("catalogue_held"),
            catalogue_price__gt=0,
        )

    sort = data.get("sort") or "recent"
    if sort == "price":
        queryset = queryset.order_by(F("catalogue_price").asc(nulls_last=True), "title", "pk")
    elif sort == "price-desc":
        queryset = queryset.order_by(F("catalogue_price").desc(nulls_last=True), "title", "pk")
    elif sort == "title":
        queryset = queryset.order_by("title", "pk")
    elif sort == "oldest":
        queryset = queryset.order_by("created_at", "pk")
    else:
        queryset = queryset.order_by("-featured", "-created_at", "pk")

    chosen = {}
    for key in ("q", "category", "artist", "medium", "min_price", "max_price",
                "availability", "sort"):
        value = data.get(key)
        if value is not None and value != "" and not (key == "sort" and value == "recent"):
            chosen[key] = str(value)
    paging_query = urlencode(chosen)
    return queryset, form, chosen, paging_query, valid
