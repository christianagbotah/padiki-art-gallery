from django.conf import settings
from django.urls import include, path
from django.contrib.auth.views import PasswordResetConfirmView
from django.shortcuts import redirect
from wagtail.admin import urls as wagtailadmin_urls
from wagtail import urls as wagtail_urls
from wagtail.documents import urls as wagtaildocs_urls
from gallery.sitemaps import gallery_sitemap
from gallery import views, payment_views, protected_media, refund_views, pwa_views, collector_views

urlpatterns = [
    path("account/set-password/<uidb64>/<token>/", PasswordResetConfirmView.as_view(template_name="registration/padiki_password_set.html", success_url="/admin/login/?password_set=1"), name="padiki_set_password"),
    path("admin/", include(wagtailadmin_urls)),
    path("documents/", include(wagtaildocs_urls)),
    path("sw.js", pwa_views.service_worker, name="service_worker"),
    path("offline/", pwa_views.offline, name="offline"),
    path("art-preview-v2/<str:kind>/<path:rel>", protected_media.wagtail_media, name="protected_media_v2"),
    path("art-preview/<str:kind>/<path:rel>", protected_media.wagtail_media, name="protected_media"),
    path("wp-content/uploads/<path:rel>", protected_media.legacy_image, name="protected_legacy_media"),
    path("shop/", views.shop, name="shop"),
    path("collections/", views.collections, name="collections"),
    path("artwork/<slug:slug>/", views.artwork_detail, name="artwork_detail"),
    path("preview-on-wall/<slug:slug>/", views.wall_preview, name="wall_preview"),
    path("verify-artwork/<uuid:verification_id>/", collector_views.verify_certificate, name="verify_certificate"),
    path("ops/certificate/issue/<str:order_reference>/<int:line_id>/", collector_views.issue_authenticity, name="issue_authenticity"),
    path("ops/certificate/revoke/<str:cert_reference>/", collector_views.revoke_authenticity, name="revoke_authenticity"),
    path("ops/fulfilment/<str:order_reference>/", collector_views.set_fulfilment, name="set_fulfilment"),
    path("ops/delivery-quote/<str:order_reference>/", collector_views.set_delivery_quote, name="set_delivery_quote"),
    path("order/<str:reference>/access/<str:token>/certificate/<str:cert_reference>.pdf", collector_views.certificate_pdf, name="certificate_pdf"),
    path("product/<slug:slug>/", lambda request, slug: redirect("artwork_detail", slug=slug, permanent=True)),
    path("cart/", views.cart_view, name="cart"),
    path("cart/add/<int:pk>/", views.add_to_cart, name="add_to_cart"),
    path("cart/remove/<int:pk>/", views.remove_from_cart, name="remove_from_cart"),
    path("checkout/", views.checkout, name="checkout"),
    path("payments/hubtel/callback/", payment_views.hubtel_callback, name="hubtel_callback"),
    path("payments/hubtel/refund-callback/", refund_views.hubtel_refund_callback, name="hubtel_refund_callback"),
    path("ops/finance/", refund_views.finance_ops, name="finance_ops"),
    path("ops/confirm/<str:reference>/", refund_views.confirm_gallery_order, name="ops_confirm_order"),
    path("ops/cancel/<str:reference>/", refund_views.cancel_unpaid_order, name="ops_cancel_order"),
    path("ops/refund/<str:reference>/", refund_views.request_refund, name="ops_request_refund"),
    path("payments/hubtel/start/<str:reference>/", payment_views.initiate_hubtel_payment, name="start_hubtel"),
    path("payments/hubtel/start/<str:reference>/<str:token>/", payment_views.initiate_hubtel_payment, name="start_hubtel_token"),
    path("order/<str:reference>/access/<str:token>/", views.secure_order, name="secure_order"),
    path("order/<str:reference>/access/<str:token>/refund-request/", views.customer_refund_enquiry, name="customer_refund_enquiry"),
    path("order/<str:reference>/confirmed/", views.order_complete, name="order_complete"),
    path("contact/", views.contact, name="contact"),
    path("robots.txt", views.robots),
    path("sitemap.xml", gallery_sitemap, name="sitemap"),
]
if settings.DEBUG:
    from django.conf.urls.static import static
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
urlpatterns += [path("", include(wagtail_urls))]
