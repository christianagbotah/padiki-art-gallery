from wagtail.models import Site
from .models import GallerySettings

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
