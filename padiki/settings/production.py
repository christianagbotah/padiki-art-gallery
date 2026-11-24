from .base import *
import os

SECRET_KEY = os.environ.get("PADIKI_SECRET_KEY", "")
if not SECRET_KEY:
    raise RuntimeError("PADIKI_SECRET_KEY is required")
DEBUG = os.environ.get("PADIKI_DEBUG", "0") == "1"
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("PADIKI_ALLOWED_HOSTS", "127.0.0.1,localhost,padikiartgallery.com,www.padikiartgallery.com").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = ["https://padikiartgallery.com", "https://www.padikiartgallery.com"]
INSTALLED_APPS = ["wagtail.contrib.settings", "gallery"] + INSTALLED_APPS
MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")
MIDDLEWARE.insert(2, "gallery.middleware.CanonicalHostRedirectMiddleware")
MIDDLEWARE.insert(3, "gallery.middleware.ArtworkProtectionHeadersMiddleware")
TEMPLATES[0]["OPTIONS"]["context_processors"].append("wagtail.contrib.settings.context_processors.settings")
WAGTAIL_SITE_NAME = "Padiki Art Gallery"
WAGTAILADMIN_BASE_URL = os.environ.get("PADIKI_PUBLIC_URL", "https://padikiartgallery.com")
TIME_ZONE = "Africa/Accra"
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
SECURE_SSL_REDIRECT = not DEBUG
SECURE_HSTS_SECONDS = 86400 if not DEBUG else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
X_FRAME_OPTIONS = "DENY"
DATA_UPLOAD_MAX_MEMORY_SIZE = 15 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
WAGTAILDOCS_MAX_UPLOAD_SIZE = 15 * 1024 * 1024
STATIC_ROOT = BASE_DIR / "static_collected"
MEDIA_ROOT = BASE_DIR / "media"
MEDIA_URL = "/art-preview-v2/"
STORAGES["staticfiles"] = {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"}
DB_NAME = os.environ.get("PADIKI_DB_NAME", "")
if DB_NAME:
    DATABASES["default"] = {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": DB_NAME,
        "USER": os.environ["PADIKI_DB_USER"],
        "PASSWORD": os.environ["PADIKI_DB_PASSWORD"],
        "HOST": os.environ.get("PADIKI_DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("PADIKI_DB_PORT", "55452"),
        "CONN_MAX_AGE": 60,
        "OPTIONS": {"connect_timeout": 5},
    }
else:
    DATABASES["default"]["NAME"] = BASE_DIR / "db.staging.sqlite3"
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend" if os.environ.get("PADIKI_SMTP_HOST") else "django.core.mail.backends.console.EmailBackend"
EMAIL_HOST = os.environ.get("PADIKI_SMTP_HOST", "")
EMAIL_PORT = int(os.environ.get("PADIKI_SMTP_PORT", "587"))
EMAIL_USE_TLS = os.environ.get("PADIKI_SMTP_TLS", "1") == "1"
EMAIL_HOST_USER = os.environ.get("PADIKI_SMTP_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("PADIKI_SMTP_PASSWORD", "")
DEFAULT_FROM_EMAIL = os.environ.get("PADIKI_FROM_EMAIL", "Padiki Art Gallery <no-reply@padikiartgallery.com>")
SHOP_NOTIFICATION_EMAIL = os.environ.get("PADIKI_SHOP_EMAIL", "padikiartgallery@gmail.com")

TEMPLATES[0]["OPTIONS"]["context_processors"].append("gallery.context_processors.cart_context")
TEMPLATES[0]["OPTIONS"]["context_processors"].append("gallery.context_processors.saved_context")
TEMPLATES[0]["OPTIONS"]["context_processors"].append("gallery.navigation.navigation_context")
INSTALLED_APPS.insert(0, "wagtail.contrib.sitemaps")
HUBTEL_API_ID = os.environ.get('PADIKI_HUBTEL_API_ID', '')
HUBTEL_API_KEY = os.environ.get('PADIKI_HUBTEL_API_KEY', '')
HUBTEL_COLLECTION_ACCOUNT = os.environ.get('PADIKI_HUBTEL_COLLECTION_ACCOUNT', '')
# Required by Wagtail's XML sitemap template loader.
INSTALLED_APPS.insert(0, "django.contrib.sitemaps")

PASSWORD_RESET_TIMEOUT = 86400

INSTALLED_APPS.insert(0, "django.contrib.humanize")

# Strict opt-in; never use another client's Hubtel merchant account.
HUBTEL_LIVE_ENABLED = os.environ.get("PADIKI_HUBTEL_LIVE_ENABLED", "0") == "1"
HUBTEL_REFUND_ENABLED = os.environ.get("PADIKI_HUBTEL_REFUND_ENABLED", "0") == "1"
PAYSTACK_REFUND_ENABLED = os.environ.get("PADIKI_PAYSTACK_REFUND_ENABLED", "0") == "1"
FLUTTERWAVE_REFUND_ENABLED = os.environ.get("PADIKI_FLUTTERWAVE_REFUND_ENABLED", "0") == "1"

# Padiki merchant accounts only. All outbound operations are strictly opt-in.
PAYSTACK_SECRET_KEY = os.environ.get("PADIKI_PAYSTACK_SECRET_KEY", "")
PAYSTACK_LIVE_ENABLED = os.environ.get("PADIKI_PAYSTACK_LIVE_ENABLED", "0") == "1"
FLUTTERWAVE_SECRET_KEY = os.environ.get("PADIKI_FLUTTERWAVE_SECRET_KEY", "")
FLUTTERWAVE_WEBHOOK_HASH = os.environ.get("PADIKI_FLUTTERWAVE_WEBHOOK_HASH", "")
FLUTTERWAVE_LIVE_ENABLED = os.environ.get("PADIKI_FLUTTERWAVE_LIVE_ENABLED", "0") == "1"
HUBTEL_SMS_CLIENT_ID = os.environ.get("PADIKI_HUBTEL_SMS_CLIENT_ID", "")
HUBTEL_SMS_CLIENT_SECRET = os.environ.get("PADIKI_HUBTEL_SMS_CLIENT_SECRET", "")
HUBTEL_SMS_SENDER = os.environ.get("PADIKI_HUBTEL_SMS_SENDER", "")
HUBTEL_SMS_ENABLED = os.environ.get("PADIKI_HUBTEL_SMS_ENABLED", "0") == "1"

PAYSTACK_WEBHOOK_SECRET = os.environ.get("PADIKI_PAYSTACK_WEBHOOK_SECRET", "")
