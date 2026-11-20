"""Pre-render all existing Wagtail image renditions through the protected image gateway."""
from django.test import RequestFactory
from wagtail.images import get_image_model
from gallery.protected_media import protected_image, APP_MEDIA_ROOT

model = get_image_model()
rendition_model = model.get_rendition_model()
request = RequestFactory().get("/art-preview/images/")
total = ready = skipped = 0
for rendition in rendition_model.objects.all().iterator(chunk_size=100):
    if total >= 350:
        break
    total += 1
    filename = rendition.file.name
    if not filename.startswith("images/"):
        skipped += 1
        continue
    try:
        response = protected_image(request, "images", filename[len("images/"):])
        if response.status_code == 200:
            ready += 1
        else:
            skipped += 1
    except Exception:
        skipped += 1
print(f"Pre-rendered protected gallery previews: {ready}/{total}; skipped: {skipped}")
