"""Public editorial online exhibitions, curated and explicitly published by staff."""
import json
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from .models import Artwork, CATEGORY_CHOICES, CuratedExhibition, ExhibitionArtwork


def published_exhibitions():
    """A draft, empty, or future-scheduled exhibition never appears publicly."""
    return (CuratedExhibition.objects.filter(is_published=True)
        .filter(Q(published_on__isnull=True)|Q(published_on__lte=timezone.localdate()))
        .annotate(has_works=Exists(
            ExhibitionArtwork.objects.filter(exhibition_id=OuterRef("pk"))
        )).filter(has_works=True)
        .select_related("cover_artwork__image")
        .prefetch_related("selected_artworks__artwork__image")
        .order_by("-featured","-published_on","-created_at","pk"))


def _safe_json(value):
    return (json.dumps(value,ensure_ascii=False,separators=(",",":"))
            .replace("<","\\u003c").replace(">","\\u003e")
            .replace("&","\\u0026"))


def _overview_cards():
    """Use real existing artwork categories, not invented exhibitions."""
    results=[]
    for key,label in CATEGORY_CHOICES:
        qs=Artwork.objects.filter(category=key).select_related("image")
        number=qs.count()
        if number:
            results.append({
                "slug":key,"label":label,"total":number,
                "artwork":qs.exclude(image__isnull=True).first()
            })
    return results


def exhibition_index(request):
    exhibition_list=list(published_exhibitions()[:20])
    rows=[]
    for item in exhibition_list:
        entries=list(item.selected_artworks.all())
        cover=item.cover_artwork or (entries[0].artwork if entries else None)
        rows.append({
            "exhibition":item,
            "cover_artwork":cover,
            "count":len(entries),
        })
    origin="https://padikiartgallery.com"
    ld=_safe_json({
        "@context":"https://schema.org",
        "@type":"CollectionPage",
        "name":"Padiki Art Gallery online viewing rooms",
        "description":"Curated original African artworks and published gallery viewing rooms.",
        "url":origin+reverse("exhibitions"),
        "mainEntity":{
            "@type":"ItemList",
            "numberOfItems":len(rows),
            "itemListElement":[
                {"@type":"ListItem","position":index+1,
                 "name":item["exhibition"].title,
                 "url":origin+reverse("exhibition_detail",kwargs={
                     "slug":item["exhibition"].slug})}
                for index,item in enumerate(rows)
            ]
        }
    })
    return render(request,"gallery/exhibitions.html",{
        "exhibitions":rows,"collection_groups":_overview_cards(),
        "exhibitions_json_ld":ld,
    })


def exhibition_detail(request,slug):
    item=get_object_or_404(published_exhibitions(),slug=slug)
    entries=list(item.selected_artworks.all())
    selections=[entry for entry in entries if entry.artwork_id and entry.artwork]
    if not selections:
        # Guard against a race with unpublishing or removing the final work.
        from django.http import Http404
        raise Http404
    hero=item.cover_artwork or selections[0].artwork
    url="https://padikiartgallery.com"+reverse("exhibition_detail",kwargs={"slug":slug})
    ld=_safe_json({
        "@context":"https://schema.org",
        "@type":"CollectionPage",
        "name":item.title,
        "description":item.seo_description or item.introduction[:290],
        "url":url,
        "isPartOf":{"@type":"WebSite","url":"https://padikiartgallery.com/"},
        "mainEntity":{
            "@type":"ItemList",
            "numberOfItems":len(selections),
            "itemListElement":[
                {"@type":"ListItem","position":index+1,
                 "name":entry.artwork.title,
                 "url":"https://padikiartgallery.com"+reverse(
                     "artwork_detail",kwargs={"slug":entry.artwork.slug})}
                for index,entry in enumerate(selections)
            ]
        }
    })
    breadcrumb=_safe_json({
        "@context":"https://schema.org",
        "@type":"BreadcrumbList",
        "itemListElement":[
            {"@type":"ListItem","position":1,"name":"Home","item":"https://padikiartgallery.com/"},
            {"@type":"ListItem","position":2,"name":"Viewing rooms","item":"https://padikiartgallery.com/exhibitions/"},
            {"@type":"ListItem","position":3,"name":item.title,"item":url},
        ]
    })
    return render(request,"gallery/exhibition_detail.html",{
        "exhibition":item,"selections":selections,
        "hero_artwork":hero,
        "exhibition_json_ld":ld,
        "breadcrumb_json_ld":breadcrumb,
    })
