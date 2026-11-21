"""Create editable, unpublished room drafts from REAL Padiki catalogue categories.

No exhibition is published and no new artwork is created. Safe to rerun.
Editors must review paintings and write authentic curatorial text before publishing.
"""
from django.core.management.base import BaseCommand
from django.db import transaction
from gallery.models import Artwork, CuratedExhibition, ExhibitionArtwork


class Command(BaseCommand):
    help = "Seed unpublished Wagtail viewing-room drafts from real artworks; never publishes."

    DRAFTS = (
        ("culture", "culture-and-heritage-room", "Culture & Heritage",
         "A selection of actual paintings catalogued by Padiki Art Gallery under Culture & Heritage."),
        ("feminism", "women-and-identity-room", "Women & Identity",
         "Explore original artworks from Padiki Art Gallery's Feminism collection."),
        ("nature", "plants-and-nature-room", "Plants & Nature",
         "Explore original artworks from the gallery's Plants & Nature collection."),
    )

    def handle(self, *args, **options):
        for category,slug,title,introduction in self.DRAFTS:
            artworks=list(Artwork.objects.filter(category=category).select_related("image").order_by("pk")[:6])
            if not artworks:
                self.stdout.write(f"Skipping {slug}: no catalogue works")
                continue
            with transaction.atomic():
                if CuratedExhibition.objects.filter(slug=slug).exists():
                    self.stdout.write(f"Already exists: {slug}")
                    continue
                room=CuratedExhibition.objects.create(
                    slug=slug,
                    title=title,
                    eyebrow="Art through a shared theme",
                    introduction=introduction,
                    is_published=False,
                    cover_artwork=next((art for art in artworks if art.image_id),artworks[0]),
                    seo_description=introduction,
                    featured=False,
                )
                for pos,artwork in enumerate(artworks):
                    ExhibitionArtwork.objects.create(exhibition=room,artwork=artwork,sort_order=pos)
            self.stdout.write(self.style.SUCCESS(
                f"Created PRIVATE DRAFT '{room.title}' with {len(artworks)} real artworks; not publicly visible."
            ))
