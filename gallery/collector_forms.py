from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils import timezone
from decimal import Decimal
from datetime import timedelta
from urllib.parse import urlsplit


class CollectorJoinForm(forms.Form):
    full_name = forms.CharField(label="Full name", max_length=140)
    email = forms.EmailField(label="Email address", max_length=254)
    password1 = forms.CharField(label="Password", widget=forms.PasswordInput, strip=False)
    password2 = forms.CharField(label="Confirm password", widget=forms.PasswordInput, strip=False)
    country = forms.CharField(max_length=80, required=False, label="Country (optional)")
    consent = forms.BooleanField(label="I agree to the gallery privacy policy and essential account emails.", required=True)
    website = forms.CharField(required=False, widget=forms.HiddenInput)
    def clean(self):
        cleaned = super().clean()
        if cleaned.get("website"):
            raise forms.ValidationError("Please check the form and try again.")
        pw = cleaned.get("password1")
        if pw and cleaned.get("password2") != pw:
            self.add_error("password2", "Passwords do not match.")
        if pw:
            try:
                validate_password(pw)
            except ValidationError as exc:
                self.add_error("password1", exc)
        if cleaned.get("email"):
            cleaned["email"] = cleaned["email"].strip().lower()
        return cleaned


class CollectorSignInForm(forms.Form):
    email = forms.EmailField(label="Email address", max_length=254)
    password = forms.CharField(widget=forms.PasswordInput, strip=False)
    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


class CommissionForm(forms.Form):
    full_name = forms.CharField(max_length=180, label="Your full name")
    email = forms.EmailField(label="Email address")
    phone = forms.CharField(max_length=40, label="Contact / WhatsApp number")
    project_type = forms.ChoiceField(choices=[
        ("painting", "Original painting"),
        ("portrait", "Personal portrait"),
        ("mural", "Wall or mural"),
        ("corporate", "Corporate / hospitality artwork"),
        ("other", "Other custom artwork"),
    ], label="Type of artwork")
    subject = forms.CharField(max_length=180, label="What would you like to create?")
    brief = forms.CharField(min_length=30, max_length=3500,
                             label="Tell us your vision", widget=forms.Textarea(attrs={"rows": 6}))
    preferred_dimensions = forms.CharField(max_length=120, required=False,
                                            label="Preferred dimensions")
    preferred_palette = forms.CharField(max_length=160, required=False,
                                        label="Colours or style")
    budget_min = forms.DecimalField(required=False, min_value=Decimal("0"), max_value=Decimal("9999999999"),
                                     decimal_places=2, label="Budget from (₵)")
    budget_max = forms.DecimalField(required=False, min_value=Decimal("0"), max_value=Decimal("9999999999"),
                                     decimal_places=2, label="Budget to (₵)")
    desired_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}),
                                    label="Preferred completion date")
    destination_country = forms.CharField(max_length=100, required=False, label="Destination country")
    reference_url = forms.URLField(required=False, max_length=200,
                                    label="Inspiration link (optional)")
    reference_photo = forms.ImageField(required=False, label="Inspiration photo (optional)",
                      widget=forms.ClearableFileInput(attrs={"accept":"image/jpeg,image/png,image/webp"}))
    consent = forms.BooleanField(label="I agree to be contacted about this commission request.")
    website = forms.CharField(required=False, widget=forms.HiddenInput)

    def clean_reference_url(self):
        value=self.cleaned_data.get("reference_url", "")
        if value and urlsplit(value).scheme != "https":
            raise forms.ValidationError("Use a secure HTTPS inspiration link.")
        return value

    def clean(self):
        values = super().clean()
        if values.get("website"):
            raise forms.ValidationError("Please check the form and try again.")
        lo, hi = values.get("budget_min"), values.get("budget_max")
        if lo is not None and hi is not None and lo > hi:
            self.add_error("budget_max", "Maximum budget must be greater than minimum.")
        date = values.get("desired_date")
        if date and (date < timezone.localdate() or date > timezone.localdate()+timedelta(days=730)):
            self.add_error("desired_date", "Choose a future date within the next two years.")
        photo = values.get("reference_photo")
        if photo:
            if photo.size > 5*1024*1024:
                self.add_error("reference_photo", "The image must be 5 MB or smaller.")
            if photo.content_type not in ("image/jpeg","image/png","image/webp"):
                self.add_error("reference_photo", "Only JPEG, PNG and WebP are accepted.")
        return values
