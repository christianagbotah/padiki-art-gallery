"""Private inventory content-audit dashboard for factual artwork cataloguing.

This is NOT a quality appraisal, authenticity certification, sale readiness claim
or automated content generation. It identifies missing data for human verification.
"""
import csv
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import permission_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET
from .models import Artwork

AUDITED_FIELDS = (
    ("image", "Main artwork image"),
    ("description", "Artwork story / description"),
    ("medium", "Materials and technique"),
    ("dimensions", "Physical dimensions"),
    ("year", "Creation year or period"),
    ("sku", "Artwork inventory code"),
    ("artist_name", "Artist attribution"),
)
POTENTIAL_ISSUES = (
    ("missing_photo", "Missing primary image"),
    ("missing_price", "Missing asking price"),
    ("no_stock", "No available units"),
    ("sale_price", "Discount not below regular price"),
)


def _filled(value):
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return True


def assess_artwork(item):
    """A field-presence checklist only; values have not been independently verified."""
    missing=[]
    for field,label in AUDITED_FIELDS:
        value=getattr(item,field)
        if not _filled(value):
            missing.append(label)
    flags=[]
    if item.for_sale:
        if item.image_id is None:
            flags.append(POTENTIAL_ISSUES[0][1])
        if item.price is None or item.price <= 0:
            flags.append(POTENTIAL_ISSUES[1][1])
        if item.inventory <= 0:
            flags.append(POTENTIAL_ISSUES[2][1])
        if item.sale_price is not None and item.price is not None and item.sale_price >= item.price:
            flags.append(POTENTIAL_ISSUES[3][1])
    return {
        "artwork":item,
        "completed":len(AUDITED_FIELDS)-len(missing),
        "expected":len(AUDITED_FIELDS),
        "missing":missing,
        "missing_label":", ".join(missing) if missing else "None — fields present, facts still need review",
        "flags":flags,
        "editor_url":reverse("wagtailsnippets_gallery_artwork:edit",args=[item.pk]),
    }


def _selection(request):
    status=(request.GET.get("status") or "for_sale")[:25]
    if status not in ("for_sale", "all", "gallery_only", "needs_details", "commerce_issues", "complete"):
        status="for_sale"
    q=(request.GET.get("q") or "").strip()[:100]
    query=Artwork.objects.select_related("image").order_by("-for_sale", "title", "pk")
    if status=="for_sale":
        query=query.filter(for_sale=True)
    elif status=="gallery_only":
        query=query.filter(for_sale=False)
    if q:
        query=query.filter(Q(title__icontains=q)|Q(sku__icontains=q)|
                           Q(artist_name__icontains=q)|Q(category__icontains=q))
    # Content completeness is deliberately calculated from real model values,
    # not overwritten by "ready" flags or inferred from category.
    return status,q,query


def _records(request):
    status,q,query=_selection(request)
    records=[assess_artwork(item) for item in query]
    if status=="needs_details":
        records=[row for row in records if row["missing"]]
    elif status=="commerce_issues":
        records=[row for row in records if row["flags"]]
    elif status=="complete":
        records=[row for row in records if not row["missing"]]
    return status,q,records


@require_GET
@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_artwork",raise_exception=True)
def catalogue_quality(request):
    status,q,rows=_records(request)
    # Counters are across only sellable originals, not non-selling placeholder categories.
    sellable=[assess_artwork(item) for item in Artwork.objects.filter(
        for_sale=True).select_related("image")]
    sellable_items=[row["artwork"] for row in sellable]
    per_field={
        field:sum(not _filled(getattr(item,field)) for item in sellable_items)
        for field,_ in AUDITED_FIELDS
    }
    current=Paginator(rows,20).get_page(request.GET.get("page"))
    response=render(request,"gallery/catalogue_quality.html",{
        "items":current,
        "total_matching":len(rows),
        "status":status, "search":q,
        "sellable_count":len(sellable),
        "complete_count":sum(not row["missing"] for row in sellable),
        "attention_count":sum(bool(row["missing"]) for row in sellable),
        "commerce_issues_count":sum(bool(row["flags"]) for row in sellable),
        "missing_fields":[{"key":key,"label":label,"count":per_field[key]}
                          for key,label in AUDITED_FIELDS],
        "filter_options":(
            ("for_sale","Priced catalogue"),
            ("needs_details","Missing information"),
            ("commerce_issues","Sale setup concerns"),
            ("complete","All checklist fields present"),
            ("gallery_only","Gallery-only records"),
            ("all","All records"),
        ),
    })
    response["Cache-Control"]="private, no-store"
    response["X-Robots-Tag"]="noindex, nofollow"
    return response


def _safe_csv(value):
    """Do not allow imported artwork content to execute spreadsheet formulas."""
    text=str(value if value is not None else "").replace("\r"," ").replace("\n"," ")
    if text and text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


@require_GET
@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_artwork",raise_exception=True)
def catalogue_quality_export(request):
    _,_,rows=_records(request)
    response=HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"]='attachment; filename="padiki-artwork-content-checklist.csv"'
    response["Cache-Control"]="private, no-store"
    response["X-Robots-Tag"]="noindex, nofollow"
    response.write("\ufeff")  # UTF-8 BOM for Excel; values do not include credentials.
    writer=csv.writer(response)
    writer.writerow([
        "Artwork code","Artwork title","Collection","For sale",
        "Field presence","Expected fields","Missing information","Sale setup concerns",
        "Artist on record","Published medium","Published dimensions",
        "Published creation year","Regular price (cedis)","Selling price (cedis)",
        "Inventory","Wagtail artwork editor URL",
    ])
    for row in rows[:5000]:
        item=row["artwork"]
        writer.writerow([
            _safe_csv(item.sku),_safe_csv(item.title),item.get_category_display(),
            "Yes" if item.for_sale else "No",
            row["completed"],row["expected"],_safe_csv(row["missing_label"]),
            _safe_csv(", ".join(row["flags"])),
            _safe_csv(item.artist_name),_safe_csv(item.medium),_safe_csv(item.dimensions),
            _safe_csv(item.year),str(item.price) if item.price is not None else "",
            str(item.selling_price) if item.selling_price is not None else "",
            item.inventory,"https://padikiartgallery.com"+row["editor_url"],
        ])
    return response
