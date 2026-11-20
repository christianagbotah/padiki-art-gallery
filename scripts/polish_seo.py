"""One-time SEO hygiene for imported public Wagtail pages (content preserved)."""
from home.models import HomePage, JournalIndexPage, EventsIndexPage, StandardPage, ArticlePage
from django.utils.html import strip_tags

copy={
    HomePage: ("Original African Paintings in Accra",
        "Explore original African paintings, artworks, exhibitions and creative stories at Padiki Art Gallery in Accra, Ghana."),
    JournalIndexPage: ("African Art Journal & Gallery News",
        "News, events, exhibitions, artists and creative stories from Padiki Art Gallery in Accra, Ghana."),
    EventsIndexPage: ("Art Exhibitions, Events & Workshops",
        "Discover Padiki Art Gallery exhibitions, workshops and creative events in Accra, Ghana."),
}
modified=0
for model,(seo_title,desc) in copy.items():
    for page in model.objects.all():
        if page.seo_title!=seo_title or page.search_description!=desc:
            page.seo_title=seo_title
            page.search_description=desc
            page.save_revision().publish()
            modified+=1
for page in StandardPage.objects.all():
    description=(page.introduction or strip_tags(page.body) or page.title).strip()[:155]
    if description and page.search_description!=description:
        page.search_description=description
        page.save_revision().publish()
        modified+=1
for page in ArticlePage.objects.all():
    desc=page.display_summary.strip()[:155]
    if (not page.search_description or page.search_description.startswith(('https://','http://'))
            or len(page.search_description)<20):
        if page.search_description!=desc:
            page.search_description=desc
            page.save_revision().publish()
            modified+=1
print("SEO descriptions improved:",modified)
