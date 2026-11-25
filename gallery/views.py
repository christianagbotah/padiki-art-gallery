from decimal import Decimal
import logging
import ipaddress
from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.core.mail import send_mail
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from urllib.parse import urlencode
from django.views.decorators.http import require_POST
from .forms import CheckoutForm, ContactForm
from .rate_controls import allow_request
from .catalogue import filtered_catalogue
from .models import Artwork, CATEGORY_CHOICES, Enquiry, Order, OrderLine
from .order_amounts import approved_checkout_total
from .checkout_claims import INITIATION_CLAIM, is_claimed_pending

logger = logging.getLogger(__name__)

def _safe_cart_quantity(value):
    """Limit untrusted session quantities before converting to an integer."""
    if isinstance(value, bool):
        return 0
    token = str(value)
    if not (token.isascii() and token.isdecimal() and 1 <= len(token) <= 3):
        return 0
    qty = int(token)
    return qty if 1 <= qty <= 20 else 0


def _cart_snapshot(request):
    """Show both purchasable selections and held/sold originals.

    Do not silently disappear a painting from the collector's bag merely
    because another order reserved it. Only valid, currently purchasable
    quantities contribute to the checkout amount.
    """
    raw = request.session.get("padiki_cart", {})
    if not isinstance(raw, dict):
        raw = {}
    ids = [int(key) for key in list(raw)[:100]
           if isinstance(key, str) and key.isascii()
           and key.isdecimal() and 1 <= len(key) <= 18]
    items, unavailable, subtotal = [], [], Decimal("0.00")
    for artwork in Artwork.objects.filter(id__in=ids).select_related("image"):
        requested = _safe_cart_quantity(raw.get(str(artwork.pk), 0))
        if not requested:
            continue
        stock = artwork.available_quantity
        if (not artwork.for_sale or not artwork.available
                or stock < 1 or artwork.selling_price is None):
            unavailable.append({
                "artwork": artwork, "quantity": requested,
                "reason": ("Currently reserved by another collector" if (
                    artwork.for_sale and artwork.available and artwork.inventory > 0
                    and artwork.selling_price is not None
                ) else "Not currently available for acquisition"),
            })
            continue
        qty = min(requested, stock)
        price = artwork.selling_price
        total = price * qty
        items.append({
            "artwork": artwork, "quantity": qty,
            "requested_quantity": requested, "adjusted": qty < requested,
            "available_quantity": stock, "total": total,
        })
        subtotal += total
    return items, subtotal, unavailable


def _cart_items(request):
    items, subtotal, _ = _cart_snapshot(request)
    return items, subtotal

def shop(request):
    artworks, filter_form, chosen, paging_query, valid = filtered_catalogue(request.GET)
    if not valid:
        artworks = artworks.none()
    page = Paginator(artworks, 12).get_page(request.GET.get("page"))
    artist_names = list(
        Artwork.objects.filter(for_sale=True).exclude(artist_name="")
        .order_by("artist_name").values_list("artist_name", flat=True).distinct()[:100]
    )
    category_links = []
    for key, label in [("", "All Artworks")] + CATEGORY_CHOICES:
        target = {**chosen}
        if key:
            target["category"] = key
        else:
            target.pop("category", None)
        category_links.append({
            "key": key, "label": label,
            "url": reverse("shop") + ("?" + urlencode(target) if target else ""),
        })
    return render(request, "gallery/shop.html", {
        "artworks": page, "categories": CATEGORY_CHOICES,
        "current_category": chosen.get("category", ""),
        "query": chosen.get("q", ""), "sort": chosen.get("sort", "recent"),
        "filter_form": filter_form, "catalogue_valid": valid,
        "catalogue_filters": chosen,
        "catalogue_filtered": bool(chosen) or not valid or page.number > 1,
        "active_refinements": any(chosen.get(key) for key in (
            "artist", "medium", "min_price", "max_price", "availability"
        )),
        "artist_names": artist_names, "category_links": category_links,
        "paging_query": paging_query,
    })

def artworks_archive(request):
    """Editorial catalogue, including works not currently offered for sale.

    The shop intentionally stays separate and only shows sale-listed pieces.
    """
    from django.http import QueryDict
    params = request.GET
    q = (params.get("q") or "").strip()[:100]
    category = (params.get("category") or "")[:30]
    status = (params.get("status") or "all")[:15]
    sort = (params.get("sort") or "curated")[:20]
    allowed = dict(CATEGORY_CHOICES)
    if category and category not in allowed:
        category = ""
    if status not in ("all", "for_sale", "display"):
        status = "all"
    if sort not in ("curated", "name", "oldest"):
        sort = "curated"
    works = Artwork.objects.filter(image__isnull=False).select_related("image")
    if category:
        works = works.filter(category=category)
    if status == "for_sale":
        works = works.filter(for_sale=True)
    elif status == "display":
        works = works.filter(for_sale=False)
    if q:
        works = works.filter(
            Q(title__icontains=q) | Q(description__icontains=q)
            | Q(artist_name__icontains=q) | Q(category__icontains=q)
        )
    ordering = ("title", "pk") if sort == "name" else (
        "created_at", "pk") if sort == "oldest" else (
        "-featured", "-created_at", "pk")
    works = works.order_by(*ordering)
    page = Paginator(works, 16).get_page(params.get("page"))
    chosen = {"q":q, "category":category, "status":status, "sort":sort}
    base_filters = {key:value for key,value in chosen.items()
                    if value and not (key=="status" and value=="all")
                    and not (key=="sort" and value=="curated")}
    counts = Artwork.objects.filter(image__isnull=False)
    collections = []
    for code, label in CATEGORY_CHOICES:
        count = counts.filter(category=code).count()
        if count:
            query = {**base_filters, "category":code}
            collections.append({"code":code, "name":label, "count":count,
                                "url":reverse("artworks_archive") + "?" + urlencode(query)})
    return render(request, "gallery/artworks_archive.html", {
        "artworks":page, "chosen":chosen,
        "collections":collections,
        "filtered":bool(base_filters) or page.number > 1,
        "paging_query":urlencode(base_filters),
        "count_all":counts.count(),
        "count_display":counts.filter(for_sale=False).count(),
        "count_for_sale":counts.filter(for_sale=True).count(),
    })


def collections(request):
    groups = []
    for key, label in CATEGORY_CHOICES:
        qs = Artwork.objects.filter(category=key, image__isnull=False).select_related("image")
        if qs.exists():
            groups.append({"slug": key, "label": label, "count": qs.count(), "image": qs.exclude(image=None).first()})
    return render(request, "gallery/collections.html", {"groups": groups})

def wall_preview(request, slug):
    artwork = get_object_or_404(Artwork.objects.select_related("image"), slug=slug)
    return render(request, "gallery/wall_preview.html", {"artwork": artwork})

def artwork_detail(request, slug):
    artwork = get_object_or_404(Artwork.objects.select_related("image"), slug=slug)
    related = Artwork.objects.filter(category=artwork.category, available=True).exclude(pk=artwork.pk).select_related("image")[:4]
    public_history = artwork.provenance_events.filter(public=True).order_by("event_date")
    return render(request, "gallery/artwork_detail.html", {"artwork": artwork, "related": related, "public_history": public_history})

@require_POST
def add_to_cart(request, pk):
    artwork = get_object_or_404(Artwork, pk=pk)
    if not artwork.can_buy:
        messages.error(request, "This piece is currently unavailable for purchase.")
        return redirect("artwork_detail", slug=artwork.slug)
    quantity = _safe_cart_quantity(request.POST.get("quantity", ""))
    if not quantity:
        return HttpResponseBadRequest("Invalid quantity; select a number from 1 to 20.")
    cart = request.session.get("padiki_cart", {})
    if not isinstance(cart, dict):
        cart = {}
    current = _safe_cart_quantity(cart.get(str(pk), 0))
    stock = artwork.available_quantity
    if current + quantity > stock:
        messages.warning(
            request, f"Only {stock} of {artwork.title} "
            "currently available. Adjust your quantity before adding."
        )
        return redirect("artwork_detail", slug=artwork.slug)
    if current + quantity > 20:
        messages.error(request, "You can request up to 20 of each artwork.")
        return redirect("artwork_detail", slug=artwork.slug)
    cart[str(pk)] = current + quantity
    request.session["padiki_cart"] = cart
    request.session.modified = True
    messages.success(request, f"{artwork.title} was added to your collection bag.")
    return redirect("cart")


@require_POST
def update_cart(request, pk):
    """Adjust a bag selection, without reserving or silently changing its price."""
    quantity = _safe_cart_quantity(request.POST.get("quantity", ""))
    if not quantity:
        return HttpResponseBadRequest("Invalid quantity; select a number from 1 to 20.")
    cart = request.session.get("padiki_cart", {})
    if not isinstance(cart, dict) or not _safe_cart_quantity(cart.get(str(pk), 0)):
        messages.error(request, "That artwork is no longer in your collection bag.")
        return redirect("cart")
    artwork = get_object_or_404(Artwork, pk=pk)
    if not artwork.can_buy:
        messages.error(
            request, "This artwork is no longer available for acquisition. "
            "You can remove it or browse other original works."
        )
        return redirect("cart")
    stock = artwork.available_quantity
    if quantity > stock:
        messages.warning(request, f"Only {stock} of {artwork.title} currently available.")
        return redirect("cart")
    cart[str(pk)] = quantity
    request.session["padiki_cart"] = cart
    request.session.modified = True
    messages.success(request, f"Collection bag updated: {artwork.title} × {quantity}.")
    return redirect("cart")

@require_POST
def remove_from_cart(request, pk):
    cart = request.session.get("padiki_cart", {})
    if isinstance(cart, dict):
        cart.pop(str(pk), None)
        request.session["padiki_cart"] = cart
        request.session.modified = True
    return redirect("cart")

def cart_view(request):
    items, subtotal, unavailable = _cart_snapshot(request)
    response = render(request, "gallery/cart.html", {
        "cart_items": items, "subtotal": subtotal,
        "unavailable_items": unavailable,
        "quantities_need_review": any(entry["adjusted"] for entry in items),
    })
    response["Cache-Control"] = "private, no-store, max-age=0"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response

def checkout(request):
    items, subtotal = _cart_items(request)
    if not items:
        messages.error(request, "There are no currently available artworks to request. Please review your collection bag.")
        return redirect("cart")
    # A quantity displayed as a smaller available number must not silently
    # become an order line. Require an explicit bag update first, on both
    # GET and POST, even if the other selected originals remain available.
    if any(entry.get("adjusted", False) for entry in items):
        messages.warning(request,
            "Artwork availability changed. Please update the highlighted "
            "quantity in your collection bag before placing a purchase request.")
        return redirect("cart")
    if request.method == "POST":
        form = CheckoutForm(request.POST)
        if form.is_valid() and request.user.is_authenticated and form.cleaned_data["email"].strip().lower() != request.user.email.strip().lower():
            form.add_error("email", "Please use your verified collector email address while signed in.")
        if form.is_valid():
            if not cache.add("padiki-checkout:" + request.session.session_key, "1", timeout=8):
                messages.error(request, "Your order is being processed. Please avoid submitting twice.")
                return redirect("cart")
            with transaction.atomic():
                for entry in items:
                    artwork = Artwork.objects.select_for_update().get(pk=entry["artwork"].pk)
                    if not artwork.can_buy or artwork.available_quantity < entry["quantity"]:
                        messages.error(request, "An artwork is no longer available in the requested quantity.")
                        return redirect("cart")
                    if artwork.selling_price != entry["artwork"].selling_price:
                        messages.error(request, "An artwork price changed. Please review the updated collection bag before requesting.")
                        return redirect("cart")
                order = Order.objects.create(
                    collector=request.user if request.user.is_authenticated else None,
                    customer_name=form.cleaned_data["customer_name"],
                    email=form.cleaned_data["email"], phone=form.cleaned_data["phone"],
                    fulfilment=form.cleaned_data["fulfilment"],
                    delivery_address=form.cleaned_data["delivery_address"],
                    customer_note=form.cleaned_data["customer_note"], subtotal=subtotal)
                OrderLine.objects.bulk_create([OrderLine(order=order,
                    artwork=entry["artwork"], artwork_title=entry["artwork"].title,
                    unit_price=entry["artwork"].selling_price, quantity=entry["quantity"])
                    for entry in items])
            request.session["padiki_cart"] = {}
            request.session["padiki_last_order"] = order.reference
            request.session.modified = True
            if settings.EMAIL_HOST:
                try:
                    from .order_access import link_for_order
                    send_mail("Padiki artwork order " + order.reference,
                        f"New gallery order {order.reference}\nCustomer: {order.customer_name}\nEmail: {order.email}\nPhone: {order.phone}\nAmount: ₵{order.subtotal:,.2f}\nView in Wagtail administration.",
                        settings.DEFAULT_FROM_EMAIL, [settings.SHOP_NOTIFICATION_EMAIL], fail_silently=False)
                    send_mail("Your Padiki Art Gallery order " + order.reference,
                        f"Thank you for your interest in our artwork. Your reference is {order.reference}.\nTotal: ₵{order.subtotal:,.2f}.\nThis is a purchase request, not a payment confirmation. Our gallery will contact you to confirm availability and payment or collection arrangements.\n\nKeep your private 30-day order status link:\n{link_for_order(order)}\nAnyone with this link can see your private order details. Keep it confidential.",
                        settings.DEFAULT_FROM_EMAIL, [order.email], fail_silently=False)
                except Exception:
                    logger.exception("Order %s created but notification mail failed", order.reference)
            return redirect("order_complete", reference=order.reference)
    else:
        form = CheckoutForm()
    response = render(request, "gallery/checkout.html", {
        "form": form, "cart_items": items, "subtotal": subtotal,
    })
    # The private collection bag and any validation errors must never be
    # stored by intermediary caches or indexed by search engines.
    response["Cache-Control"] = "private, no-store, max-age=0"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response

def order_complete(request, reference):
    if request.session.get("padiki_last_order") != reference:
        raise Http404
    from .payments import is_ready
    from .payment_gateways import available_gateways, gateway_ready
    from .multi_gateway_views import _safe_started
    order = get_object_or_404(Order, reference=reference)
    # A page read never calls a payment provider; only the authenticated
    # customer status POST, the return/webhook, or scheduled reconciliation does.
    current = order.payment_attempts.filter(
        Q(status="initiated") | Q(status="pending", provider_checkout_id=INITIATION_CLAIM)
    ).order_by("-created_at").first()
    resume_attempt = (
        current if current and current.status == "initiated"
        and _safe_started(current) and gateway_ready(current.provider)
        else None
    )
    from .order_access import link_for_order
    from .order_amounts import has_verified_checkout_payment
    payment_verified = has_verified_checkout_payment(order) if order.status in ("paid", "fulfilled") else False
    response = render(request, "gallery/order_complete.html", {
        "order": order,
        "payment_verified": payment_verified,
        "stock_incident": getattr(order, "stock_incident", None),
        "private_order_url": link_for_order(order),
        "hubtel_ready": is_ready(), "available_gateways": available_gateways(),
        "payment_started": current is not None and order.status != "paid",
        "payment_review": bool(current and is_claimed_pending(current)),
        "resume_attempt": resume_attempt,
        "payable_total": approved_checkout_total(order),
        "fulfilment_record": getattr(order, "fulfilment_record", None),
        "certificates": [getattr(line,"authenticity_certificate",None) for line in order.lines.all()],
    })
    response["Cache-Control"] = "private, no-store, max-age=0"
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Referrer-Policy"] = "no-referrer"
    response["Pragma"] = "no-cache"
    return response

def secure_order(request, reference, token):
    from .order_access import validate_link_token
    from .payments import is_ready
    from .payment_gateways import available_gateways, gateway_ready
    from .multi_gateway_views import _safe_started
    if not validate_link_token(reference, token):
        raise Http404
    order = get_object_or_404(Order, reference=reference)
    current = order.payment_attempts.filter(
        Q(status="initiated") | Q(status="pending", provider_checkout_id=INITIATION_CLAIM)
    ).order_by("-created_at").first()
    resume_attempt = (
        current if current and current.status == "initiated"
        and _safe_started(current) and gateway_ready(current.provider)
        else None
    )
    from .order_amounts import has_verified_checkout_payment
    payment_verified = has_verified_checkout_payment(order) if order.status in ("paid", "fulfilled") else False
    response = render(request, "gallery/order_complete.html", {
        "payment_verified":payment_verified,
        "stock_incident":getattr(order, "stock_incident", None),
        "order":order,"hubtel_ready":is_ready(),"available_gateways":available_gateways(),"payment_started":current is not None and order.status != "paid",
        "payment_review":bool(current and is_claimed_pending(current)),
        "resume_attempt":resume_attempt,
        "payable_total": approved_checkout_total(order),
        "secure_token":token,
        "fulfilment_record": getattr(order, "fulfilment_record", None),
        "certificates": [getattr(line,"authenticity_certificate",None) for line in order.lines.all()],
    })
    response["Cache-Control"]="private, no-store, max-age=0"
    response["X-Robots-Tag"]="noindex, nofollow"
    response["Referrer-Policy"]="no-referrer"
    response["Pragma"]="no-cache"
    return response

@require_POST
def customer_refund_enquiry(request, reference, token):
    from .order_access import validate_link_token
    if not validate_link_token(reference, token):
        raise Http404
    order = get_object_or_404(Order, reference=reference)
    from .order_amounts import has_verified_checkout_payment
    if order.status not in ("paid", "fulfilled") or not has_verified_checkout_payment(order):
        messages.error(request, "Refund enquiries can only be submitted for independently verified paid orders.")
        return redirect("secure_order", reference=reference, token=token)
    reason = (request.POST.get("reason") or "").strip()
    if len(reason) < 10 or len(reason) > 1500:
        messages.error(request, "Please provide a refund reason between 10 and 1,500 characters.")
        return redirect("secure_order", reference=reference, token=token)
    subject = "Refund enquiry for " + order.reference
    already = Enquiry.objects.filter(subject=subject,email=order.email).exists()
    if not already:
        Enquiry.objects.create(name=order.customer_name,email=order.email,phone=order.phone,
                               subject=subject,message=reason,source="refund",related_order=order)
    messages.success(request, "Your request has been sent to the gallery for review. This is not confirmation of a refund.")
    return redirect("secure_order", reference=reference, token=token)

def contact(request):
    if request.method == "POST":
        form = ContactForm(request.POST)
        if form.is_valid():
            # Cloudflare origin-locked proxy supplies real connecting client address.
            # Do not rate-limit all customers against Gunicorn's loopback address.
            supplied_ip = request.META.get("HTTP_CF_CONNECTING_IP") or request.META.get("HTTP_X_REAL_IP") or request.META.get("REMOTE_ADDR", "unknown")
            try:
                visitor_ip = str(ipaddress.ip_address(supplied_ip))
            except ValueError:
                visitor_ip = "unknown"
            if not cache.add("padiki-contact:" + visitor_ip, "1", timeout=20):
                messages.error(request, "Please try again in a moment.")
            elif not allow_request(request, "contact-lead", limit=8, seconds=86400):
                messages.error(request,"Too many messages today. Please call the gallery if your enquiry is urgent.")
            else:
                slug=form.cleaned_data.get("artwork_slug") or ""
                selected=Artwork.objects.filter(slug=slug).first() if slug else None
                enquiry = Enquiry.objects.create(
                    **{k: form.cleaned_data[k] for k in ("name", "email", "phone", "subject", "message")},
                    artwork=selected,source="artwork" if selected else "contact",
                )
                if settings.EMAIL_HOST:
                    try:
                        send_mail("Padiki enquiry: " + (enquiry.subject or "General"),
                            f"From {enquiry.name} <{enquiry.email}>\nPhone: {enquiry.phone}\n\n{enquiry.message}",
                            settings.DEFAULT_FROM_EMAIL, [settings.SHOP_NOTIFICATION_EMAIL], fail_silently=False)
                    except Exception:
                        logger.exception("Contact notification failed, enquiry %s preserved", enquiry.pk)
                messages.success(request, "Thank you. Your message has been received.")
                return redirect("contact")
    else:
        artwork_slug = request.GET.get("artwork", "")[:260]
        artwork = Artwork.objects.filter(slug=artwork_slug).first() if artwork_slug else None
        form = ContactForm(initial={"subject": "Artwork enquiry: " + artwork.title,
                                    "artwork_slug": artwork.slug} if artwork else None)
    return render(request, "gallery/contact.html", {"form": form})

def robots(request):
    response = HttpResponse("User-agent: *\nAllow: /\nDisallow: /admin/\nDisallow: /django-admin/\nDisallow: /checkout/\nDisallow: /cart/\nDisallow: /ops/\nDisallow: /collector/\nDisallow: /commission/received/\nDisallow: /commission/case/\nDisallow: /viewing/request/\nDisallow: /viewing/received/\nDisallow: /payments/\nSitemap: https://padikiartgallery.com/sitemap.xml\n", content_type="text/plain")
    response["Cache-Control"] = "no-store, max-age=0, must-revalidate"
    return response
