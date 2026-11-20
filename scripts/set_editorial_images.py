from pathlib import Path
from django.core.files import File
from wagtail.images import get_image_model
from wagtail.models import Site
from home.models import StandardPage
from gallery.models import GallerySettings

Image=get_image_model()
root=Path("/home/lightworld/websites/padikiartgallery/wp-content/uploads/2023/06")
def ensure(filename,title):
    item=Image.objects.filter(file__endswith="/"+filename).first()
    if not item:
        with (root/filename).open("rb") as src:
            item=Image.objects.create(title=title,file=File(src,name=filename))
    return item

portrait=ensure("Padiki.jpg","Sharon Dede Padi, Padiki Art Gallery founder")
interior=ensure("20230419_131521-1024x768.jpg","Padiki Art Gallery interior")
for page_slug,photo in (("meet-padiki",portrait),("about",interior)):
    page=StandardPage.objects.filter(slug=page_slug).first()
    if page:
        page.feature_image=photo
        page.save_revision().publish()
        print("Page updated:",page_slug,photo.pk)
site=Site.objects.get(is_default_site=True)
settings=GallerySettings.for_site(site)
settings.about_image=portrait
settings.save()
print("Homepage founder portrait assigned")
