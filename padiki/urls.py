from django.conf import settings
from django.urls import include, path
from django.contrib.auth.views import PasswordResetConfirmView
from django.shortcuts import redirect
from wagtail.admin import urls as wagtailadmin_urls
from wagtail import urls as wagtail_urls
from wagtail.documents import urls as wagtaildocs_urls
from gallery.sitemaps import gallery_sitemap
from gallery import views, payment_views, protected_media

urlpatterns = [
    path("account/set-password/<uidb64>/<token>/", PasswordResetConfirmView.as_view(template_name="registration/padiki_password_set.html", success_url="/admin/login/?password_set=1"), name="padiki_set_password"),
    path("admin/", include(wagtailadmin_urls)),
    path("documents/", include(wagtaildocs_urls)),
    path("art-preview/<str:kind>/<path:rel>", protected_media.wagtail_media, name="protected_media"),
    path("wp-content/uploads/<path:rel>", protected_media.legacy_image, name="protected_legacy_media"),
    path("shop/", views.shop, name="shop"),
    path("collections/", views.collections, name="collections"),
    path("artwork/<slug:slug>/", views.artwork_detail, name="artwork_detail"),
    path("product/<slug:slug>/", lambda request, slug: redirect("artwork_detail", slug=slug, permanent=True)),
    path("cart/", views.cart_view, name="cart"),
    path("cart/add/<int:pk>/", views.add_to_cart, name="add_to_cart"),
    path("cart/remove/<int:pk>/", views.remove_from_cart, name="remove_from_cart"),
    path("checkout/", views.checkout, name="checkout"),
    path("payments/hubtel/callback/", payment_views.hubtel_callback, name="hubtel_callback"),
    path("payments/hubtel/start/<str:reference>/", payment_views.initiate_hubtel_payment, name="start_hubtel"),
    path("order/<str:reference>/confirmed/", views.order_complete, name="order_complete"),
    path("contact/", views.contact, name="contact"),
    path("robots.txt", views.robots),
    path("sitemap.xml", gallery_sitemap, name="sitemap"),
]
if settings.DEBUG:
    from django.conf.urls.static import static
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
urlpatterns += [path("", include(wagtail_urls))]
