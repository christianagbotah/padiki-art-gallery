"""Permission-scoped, read-only action queue on the native Wagtail dashboard.

An order or collector enquiry may exist before SMTP credentials are configured.
Authorized staff need a reliable in-app way to discover outstanding work.
Never expose order or finance counts to users without matching permissions.
"""
from datetime import timedelta

from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone
from wagtail.admin.ui.components import Component

from home.models import ArticlePage, EventPage
from .models import Artwork, Enquiry, Order, PaymentAttempt, RefundRequest
from .checkout_claims import INITIATION_CLAIM
from .wagtail_hooks import _catalogue, _editorial, _enquiries, _finance


def permitted_sections(user):
    """Calculated from the same permissions as each protected destination."""
    if not user.is_authenticated or not user.is_staff or not user.is_active:
        return ()
    return tuple(
        key for key, predicate in (
            ("finance", _finance),
            ("enquiries", _enquiries),
            ("catalogue", _catalogue),
            ("editorial", _editorial),
        ) if predicate(user)
    )


def action_items(user):
    """Count outstanding work only in sections the current user may access."""
    sections = permitted_sections(user)
    rows = []
    if "finance" in sections:
        rows.extend((
            {
                "name": "Purchase requests awaiting gallery confirmation",
                "count": Order.objects.filter(status="pending").count(),
                "url": reverse("finance_ops"),
                "group": "Orders",
            },
            {
                "name": "Refunds awaiting review or provider confirmation",
                "count": RefundRequest.objects.filter(
                    status__in=("requested", "review", "submitted")
                ).count(),
                "url": reverse("finance_ops"),
                "group": "Finance",
            },
            {
                "name": "Uncertain hosted checkout attempts (over one hour)",
                "count": PaymentAttempt.objects.filter(
                    Q(status="initiated") | Q(status="pending", provider_checkout_id=INITIATION_CLAIM),
                    created_at__lt=timezone.now()-timedelta(hours=1),
                ).count(),
                "url": reverse("finance_ops"),
                "group": "Finance",
            },
        ))
    if "enquiries" in sections:
        rows.extend((
            {
                "name": "New collector enquiries",
                "count": Enquiry.objects.filter(status="new").count(),
                "url": reverse("enquiry_ops") + "?status=new",
                "group": "Collectors",
            },
            {
                "name": "Collector follow-ups due",
                "count": Enquiry.objects.exclude(status__in=("converted", "closed"))
                .filter(next_follow_up__lte=timezone.localdate()).count(),
                "url": reverse("enquiry_ops") + "?due=due",
                "group": "Collectors",
            },
        ))
    if "catalogue" in sections:
        sale_list = Artwork.objects.filter(for_sale=True)
        incomplete = sale_list.filter(
            Q(description__isnull=True) | Q(description="") |
            Q(medium__isnull=True) | Q(medium="") |
            Q(dimensions__isnull=True) | Q(dimensions="") |
            Q(year__isnull=True) | Q(year="") |
            Q(sku__isnull=True) | Q(sku="") |
            Q(artist_name__isnull=True) | Q(artist_name="") |
            Q(image__isnull=True)
        ).distinct().count()
        commerce_issues = sale_list.filter(
            Q(image__isnull=True) | Q(price__isnull=True) |
            Q(price__lte=0) | Q(inventory__lte=0) |
            Q(sale_price__isnull=False, sale_price__lte=0) |
            Q(sale_price__isnull=False, sale_price__gte=F("price"))
        ).distinct().count()
        rows.extend((
            {
                "name": "Sale-listed artworks requiring factual content",
                "count": incomplete,
                "url": reverse("catalogue_quality") + "?status=needs_details",
                "group": "Catalogue",
            },
            {
                "name": "Artwork sale setup concerns",
                "count": commerce_issues,
                "url": reverse("catalogue_quality") + "?status=commerce_issues",
                "group": "Catalogue",
            },
        ))
    if "editorial" in sections:
        rows.extend((
            {
                "name": "Published journal entries missing summaries",
                "count": ArticlePage.objects.live().public().filter(summary="").count(),
                "url": reverse("editorial_desk") + "?focus=no_summary",
                "group": "Editorial",
            },
            {
                "name": "Published journal or event pages missing SEO descriptions",
                "count": (
                    ArticlePage.objects.live().public().filter(search_description="").count()
                    + EventPage.objects.live().public().filter(search_description="").count()
                ),
                "url": reverse("editorial_desk") + "?focus=no_seo",
                "group": "Editorial",
            },
        ))
    return rows


class GalleryActionQueuePanel(Component):
    template_name = "gallery/wagtail_action_queue.html"
    order = 155

    class Media:
        css = {"all": ("css/wagtail-ops-queue.css",)}

    def __init__(self, user):
        self.user = user

    def get_context_data(self, parent_context):
        rows = action_items(self.user)
        return {
            "padiki_action_items": rows,
            "padiki_outstanding": sum(row["count"] for row in rows),
            "padiki_has_finance": "finance" in permitted_sections(self.user),
        }
