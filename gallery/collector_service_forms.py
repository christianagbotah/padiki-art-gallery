"""Collector preferences and private commission dialogue forms."""
from decimal import Decimal
import re
from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from datetime import timedelta
from .models import CollectorProfile


class CollectorSettingsForm(forms.Form):
    full_name = forms.CharField(max_length=140, label="Full name")
    phone = forms.CharField(max_length=40, required=False, label="Phone / WhatsApp (optional)")
    country = forms.CharField(max_length=80, required=False, label="Country")
    preferred_contact = forms.ChoiceField(
        choices=CollectorProfile._meta.get_field("preferred_contact").choices,
        label="Preferred contact method"
    )
    marketing_opt_in = forms.BooleanField(
        required=False, label="I would like occasional artwork and exhibition updates."
    )

    def clean_full_name(self):
        name = " ".join(self.cleaned_data["full_name"].split())
        if len(name) < 2:
            raise ValidationError("Please enter your name.")
        return name

    def clean_phone(self):
        phone = " ".join(self.cleaned_data.get("phone", "").split())
        if phone and not re.fullmatch(r"[+0-9() .-]{7,40}", phone):
            raise ValidationError("Enter a valid international or Ghanaian telephone number.")
        if phone and len(re.sub(r"\D", "", phone)) < 7:
            raise ValidationError("Enter a valid phone number.")
        return phone

    def clean(self):
        result = super().clean()
        if result.get("preferred_contact") in ("phone", "whatsapp") and not result.get("phone"):
            self.add_error("phone", "A telephone number is required for phone or WhatsApp contact.")
        return result


class CommissionReplyForm(forms.Form):
    message = forms.CharField(
        min_length=10, max_length=2000,
        label="Your message to the gallery",
        widget=forms.Textarea(attrs={
            "rows": 5, "placeholder":"Share a question or update about the artwork..."
        })
    )
    website = forms.CharField(required=False, widget=forms.HiddenInput)
    def clean_website(self):
        if self.cleaned_data.get("website"):
            raise ValidationError("Please check your message.")
        return ""


class CommissionQuoteForm(forms.Form):
    quote_amount = forms.DecimalField(
        min_value=Decimal("1.00"), max_value=Decimal("9999999999.00"),
        max_digits=12, decimal_places=2, label="Proposed gallery price (₵)"
    )
    quote_scope = forms.CharField(
        min_length=30, max_length=2500,
        label="Estimated scope and conditions", widget=forms.Textarea(attrs={"rows": 4})
    )
    quote_valid_until = forms.DateField(
        widget=forms.DateInput(attrs={"type":"date"}),
        label="Quotation valid until"
    )
    def clean_quote_valid_until(self):
        expiry=self.cleaned_data["quote_valid_until"]
        if not (timezone.localdate() < expiry <= timezone.localdate()+timedelta(days=90)):
            raise ValidationError("Choose a date 1 to 90 days from now.")
        return expiry
