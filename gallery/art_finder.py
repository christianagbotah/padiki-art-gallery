"""A no-subscription, truthful guided art finder built from actual Padiki inventory.

The guide uses the same effective sale prices and reservation-aware availability
rules as the shop. Choices stay in the URL; no visitor profiles, AI claims,
external calls, or personal data are stored.
"""
from django import forms
from django.http import QueryDict
from django.shortcuts import render
from .catalogue import filtered_catalogue
from .models import Artwork

STORIES = (
    ("all", "Surprise me", "Explore every original"),
    ("heritage", "Roots & heritage", "Culture, memory and freedom"),
    ("identity", "Identity & expression", "Selfhood, feeling and perspectives"),
    ("nature", "Nature & living forms", "The natural world and animals"),
)

STORY_CATEGORIES = {
    "all": None,
    "heritage": ("culture", "slavery"),
    "identity": ("feminism", "abstract"),
    "nature": ("nature", "animal"),
}

BUDGETS = (
    ("all", "Any price", "Explore the full range"),
    ("under1500", "Up to ₵1,500", "Lower-priced originals"),
    ("1500to2500", "₵1,500–₵2,500", "Mid-range originals"),
    ("over2500", "Above ₵2,500", "Higher-priced originals"),
)

PRICE_BOUNDS = {
    "all": (None, None),
    "under1500": (None, "1500.00"),
    "1500to2500": ("1500.01", "2500.00"),
    "over2500": ("2500.01", None),
}


class ArtFinderForm(forms.Form):
    story = forms.ChoiceField(
        choices=[(key, label) for key, label, _ in STORIES],
        initial="all",
    )
    budget = forms.ChoiceField(
        choices=[(key, label) for key, label, _ in BUDGETS],
        initial="all",
    )
    available_only = forms.BooleanField(required=False, initial=True)


def _preview_groups():
    """Actual published catalogue imagery for theme choices, no fake photos."""
    result={}
    for story,categories in STORY_CATEGORIES.items():
        if not categories:
            continue
        artwork=(Artwork.objects.filter(category__in=categories,for_sale=True)
                 .exclude(image__isnull=True).select_related("image")
                 .order_by("-featured","pk").first())
        result[story]=artwork
    return result


def art_finder(request):
    submitted=any(key in request.GET for key in ("story","budget","available_only","applied"))
    source=request.GET if submitted else {
        "story":"all","budget":"all","available_only":"on",
    }
    form=ArtFinderForm(source)
    valid=form.is_valid()
    choices=form.cleaned_data if valid else {}
    story=choices.get("story","all")
    budget=choices.get("budget","all")
    availability=bool(choices.get("available_only",True))
    rows=[]
    total=0
    if valid:
        filters=QueryDict(mutable=True)
        low,high=PRICE_BOUNDS[budget]
        if low:
            filters["min_price"]=low
        if high:
            filters["max_price"]=high
        # Reuse stock-hold and initiated payment safety rules from shop.
        if availability:
            filters["availability"]="ready"
        queryset, _, _, _, _=filtered_catalogue(filters)
        categories=STORY_CATEGORIES[story]
        if categories:
            queryset=queryset.filter(category__in=categories)
        queryset=queryset.filter(price__isnull=False)
        total=queryset.count()
        rows=list(queryset[:12])

    previews=_preview_groups()
    story_cards=[
        {"key":key,"title":label,"description":hint,"artwork":previews.get(key)}
        for key,label,hint in STORIES if key!="all"
    ]
    budget_cards=[
        {"key":key,"title":label,"description":hint}
        for key,label,hint in BUDGETS
    ]
    description={
        "all":"A tour through Padiki's actual collection of original paintings.",
        "heritage":"Original works categorised around culture, heritage and freedom.",
        "identity":"Original works categorised around identity, feminism and abstract expression.",
        "nature":"Original works categorised around landscapes, plants, nature and animals.",
    }[story]
    response=render(request,"gallery/art_finder.html",{
        "form":form,
        "story":story,
        "budget":budget,
        "available_only":availability,
        "story_cards":story_cards,
        "budget_cards":budget_cards,
        "matched_artworks":rows,
        "match_count":total,
        "valid_filters":valid,
        "submitted":submitted,
        "summary":description,
    })
    return response
