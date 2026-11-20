"""Original painting commission intake, with private inspiration photography."""
import logging
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.contrib.admin.views.decorators import staff_member_required
from django.core.mail import send_mail
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET
from PIL import Image, ImageOps, UnidentifiedImageError
from .collector_forms import CommissionForm
from .models import CommissionRequest
from .rate_controls import allow_request

log = logging.getLogger(__name__)
PRIVATE_DIR = Path("/home/lightworld/webapps/padiki-wagtail/var/private_commissions")
MAX_UPLOAD = 5 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 28_000_000


def _store_photo(upload):
    if not upload:
        return ""
    if upload.size > MAX_UPLOAD:
        raise ValueError("The reference image exceeds 5 MB.")
    try:
        upload.seek(0)
        with Image.open(upload) as img:
            if img.format not in ("JPEG", "PNG", "WEBP"):
                raise ValueError("Only JPEG, PNG and WebP images are accepted.")
            if img.width < 64 or img.height < 64 or img.width * img.height > 24_000_000:
                raise ValueError("Choose a photo between 64 pixels and 24 megapixels.")
            img = ImageOps.exif_transpose(img)
            img.thumbnail((2000, 2000), Image.Resampling.LANCZOS)
            # Re-encoding strips GPS, EXIF, embedded scripts and original metadata.
            if img.mode in ("RGBA", "P", "LA"):
                foreground = img.convert("RGBA")
                back = Image.new("RGBA", img.size, (250, 249, 245, 255))
                img = Image.alpha_composite(back, foreground).convert("RGB")
            else:
                img = img.convert("RGB")
            PRIVATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
            filename = secrets.token_hex(20) + ".jpg"
            filepath = PRIVATE_DIR / filename
            descriptor = os.open(filepath, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(descriptor, "wb") as fd:
                    img.save(fd, "JPEG", quality=80, optimize=True)
            except BaseException:
                filepath.unlink(missing_ok=True)
                raise
            return filename
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("The image could not be processed safely.") from exc


def commission_request(request):
    if request.method == "POST":
        if not allow_request(request, "commission-submit", limit=5, seconds=86400):
            messages.error(request, "You have reached the daily enquiry limit. Please contact the gallery directly.")
            return redirect("commission_request")
        form = CommissionForm(request.POST, request.FILES)
        if form.is_valid():
            stored_filename = ""
            try:
                stored_filename = _store_photo(form.cleaned_data.get("reference_photo"))
                values = {key: form.cleaned_data.get(key) for key in (
                    "full_name","email","phone","project_type","subject","brief",
                    "preferred_dimensions","preferred_palette","budget_min","budget_max",
                    "desired_date","destination_country","reference_url"
                )}
                if request.user.is_authenticated:
                    values["customer"] = request.user
                commission = CommissionRequest.objects.create(
                    **values, private_photo_filename=stored_filename)
            except ValueError as exc:
                if stored_filename:
                    (PRIVATE_DIR/stored_filename).unlink(missing_ok=True)
                form.add_error("reference_photo", str(exc))
            except Exception:
                if stored_filename:
                    (PRIVATE_DIR/stored_filename).unlink(missing_ok=True)
                log.exception("Commission enquiry could not be saved")
                messages.error(request, "We could not save your request. Please try again.")
                return redirect("commission_request")
            else:
                request.session["padiki_last_commission"] = commission.reference
                if not request.user.is_authenticated:
                    refs=request.session.get("padiki_commission_refs",[])
                    if not isinstance(refs,list):
                        refs=[]
                    request.session["padiki_commission_refs"] = ([commission.reference]+[
                        ref for ref in refs if isinstance(ref,str) and ref != commission.reference])[:8]
                request.session.modified=True
                if settings.EMAIL_HOST:
                    try:
                        send_mail(
                            "New Padiki Art Gallery commission enquiry " + commission.reference,
                            "A custom artwork commission request was submitted. Sign in to the gallery CMS to review the private details.",
                            settings.DEFAULT_FROM_EMAIL,
                            [settings.SHOP_NOTIFICATION_EMAIL], fail_silently=False
                        )
                    except Exception:
                        log.warning("Commission notification email unavailable")
                return redirect("commission_received")
    else:
        initial = {}
        if request.user.is_authenticated:
            initial["full_name"] = request.user.first_name or request.user.username
            initial["email"] = request.user.email
        form = CommissionForm(initial=initial)
    response = render(request, "gallery/commission_request.html", {"form":form})
    response["Cache-Control"] = "private, no-store"
    return response


def commission_received(request):
    reference = request.session.pop("padiki_last_commission", "")
    if not reference:
        return redirect("commission_request")
    response = render(request, "gallery/commission_received.html", {"reference":reference})
    response["Cache-Control"] = "private, no-store"
    return response


@staff_member_required(login_url="/admin/login/")
@permission_required("gallery.change_commissionrequest", raise_exception=True)
@require_GET
def commission_reference_photo(request, reference):
    if not request.user.is_active or not request.user.is_staff:
        raise Http404
    record = get_object_or_404(CommissionRequest, reference=reference)
    filename = record.private_photo_filename
    if len(filename) != 44 or not filename.endswith(".jpg") or not all(
            c in "0123456789abcdef" for c in filename[:-4]):
        raise Http404
    path = PRIVATE_DIR / filename
    if not path.is_file():
        raise Http404
    response = FileResponse(path.open("rb"), content_type="image/jpeg")
    response["Cache-Control"] = "private, no-store, max-age=0"
    response["Content-Disposition"] = 'inline; filename="commission-reference.jpg"'
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
