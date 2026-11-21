from django.conf import settings
from django.urls import include, path
from django.contrib.auth.views import PasswordResetConfirmView
from django.shortcuts import redirect
from django.views.generic import TemplateView
from wagtail.admin import urls as wagtailadmin_urls
from wagtail import urls as wagtail_urls
from wagtail.documents import urls as wagtaildocs_urls
from gallery.sitemaps import gallery_sitemap
from gallery import views, payment_views, protected_media, refund_views, pwa_views, collector_views, collector_accounts, commissions, ops_insights, commission_staff, collector_services, viewing, enquiry_ops, exhibitions, art_finder

urlpatterns = [
    path("account/set-password/<uidb64>/<token>/", PasswordResetConfirmView.as_view(template_name="registration/padiki_password_set.html", success_url="/admin/login/?password_set=1"), name="padiki_set_password"),
    path("admin/", include(wagtailadmin_urls)),
    path("documents/", include(wagtaildocs_urls)),
    path("sw.js", pwa_views.service_worker, name="service_worker"),
    path("offline/", pwa_views.offline, name="offline"),
    path("art-preview-v2/<str:kind>/<path:rel>", protected_media.wagtail_media, name="protected_media_v2"),
    path("art-preview/<str:kind>/<path:rel>", protected_media.wagtail_media, name="protected_media"),
    path("wp-content/uploads/<path:rel>", protected_media.legacy_image, name="protected_legacy_media"),
    path("collector/", collector_accounts.account_home, name="collector_home"),
    path("collector/join/", collector_accounts.account_join, name="collector_join"),
    path("collector/check-email/", TemplateView.as_view(template_name="gallery/collector_check_email.html"), name="collector_check_email"),
    path("collector/activate/<uidb64>/<token>/", collector_accounts.account_activate, name="collector_activate"),
    path("collector/resend-verification/", collector_accounts.resend_verification, name="collector_resend"),
    path("collector/sign-in/", collector_accounts.account_login, name="collector_login"),
    path("collector/sign-out/", collector_accounts.account_logout, name="collector_logout"),
    path("collector/reset-password/", collector_accounts.SecureCollectorPasswordReset.view, name="collector_reset"),
    path("collector/reset-password/<uidb64>/<token>/", PasswordResetConfirmView.as_view(template_name="gallery/collector_reset_confirm.html", success_url="/collector/sign-in/?reset=1"), name="collector_password_reset_confirm"),
    path("collector/settings/", collector_services.collector_settings, name="collector_settings"),
    path("collector/change-password/", collector_services.collector_change_password, name="collector_change_password"),
    path("collector/export.json", collector_services.collector_data_export, name="collector_data_export"),
    path("collector/saved/", collector_accounts.saved_artworks, name="collector_saved"),
    path("collector/save/<slug:slug>/", collector_accounts.toggle_saved, name="toggle_saved"),
    path("commission/", commissions.commission_request, name="commission_request"),
    path("commission/received/", commissions.commission_received, name="commission_received"),
    path("commission/case/<str:reference>/", collector_services.commission_case, name="commission_case"),
    path("commission/case/<str:reference>/message/", collector_services.commission_reply, name="commission_reply"),
    path("ops/commissions/", commission_staff.commission_ops, name="commission_ops"),
    path("ops/commissions/<str:reference>/status/", commission_staff.commission_status, name="commission_status"),
    path("ops/commission-photo/<str:reference>/", commissions.commission_reference_photo, name="commission_reference_photo"),
    path("ops/enquiries/", enquiry_ops.enquiry_ops, name="enquiry_ops"),
    path("ops/enquiries/<str:reference>/update/", enquiry_ops.enquiry_update, name="enquiry_update"),
    path("ops/insights/", ops_insights.sales_insights, name="sales_insights"),
    path("ops/insights/export/", ops_insights.export_sales_csv, name="sales_csv"),
    path("viewing/", viewing.request_viewing, name="viewing_request"),
    path("viewing/received/", viewing.viewing_received, name="viewing_received"),
    path("viewing/request/<str:reference>/", viewing.viewing_status, name="viewing_status"),
    path("viewing/request/<str:reference>/cancel/", viewing.viewing_cancel, name="viewing_cancel"),
    path("viewing/request/<str:reference>/calendar.ics", viewing.confirmed_calendar, name="viewing_ics"),
    path("ops/viewings/", viewing.viewing_ops, name="viewing_ops"),
    path("ops/viewings/<str:reference>/decision/", viewing.viewing_decision, name="viewing_decision"),
    path("exhibitions/", exhibitions.exhibition_index, name="exhibitions"),
    path("exhibitions/<slug:slug>/", exhibitions.exhibition_detail, name="exhibition_detail"),
    path("art-finder/", art_finder.art_finder, name="art_finder"),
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
