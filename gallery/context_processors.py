from wagtail.models import Site
from .models import GallerySettings, CollectorWishlist

def cart_context(request):
    cart = request.session.get('padiki_cart', {})
    if not isinstance(cart, dict):
        cart = {}
    try:
        site = Site.find_for_request(request)
        gallery_settings = GallerySettings.for_site(site) if site else None
    except Exception:
        gallery_settings = None
    return {'cart_count': sum(int(x) for x in cart.values() if isinstance(x, int) and 0 < x < 100), 'gallery_settings': gallery_settings}


def saved_context(request):
    if request.user.is_authenticated:
        ids = list(CollectorWishlist.objects.filter(user=request.user).values_list("artwork_id", flat=True)[:50])
    else:
        raw = request.session.get("padiki_saved", [])
        ids = list({i for i in raw[:50] if isinstance(i, int) and i > 0}) if isinstance(raw, list) else []
    return {"saved_artwork_ids":ids,"saved_count":len(ids)}
