"""Visitor-selected appointment preferences, not an automatic slot booking."""
import re
from datetime import timedelta, datetime
from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from .models import GalleryViewingRequest, Artwork
from .viewing_schedule import evaluate_viewing_window


class GalleryViewingForm(forms.Form):
    name = forms.CharField(label="Your full name", max_length=160)
    email = forms.EmailField(label="Email address", max_length=254)
    phone = forms.CharField(label="Telephone or WhatsApp", max_length=40)
    mode = forms.ChoiceField(label="How would you like to view the art?",
                             choices=GalleryViewingRequest.MODES)
    artwork = forms.ModelChoiceField(
        label="Painting of interest (optional)",
        queryset=Artwork.objects.all().order_by("title"),
        required=False, empty_label="General gallery viewing / multiple works"
    )
    preferred_date = forms.DateField(label="Preferred date in Ghana",
                                      widget=forms.DateInput(attrs={"type": "date"}))
    preferred_time = forms.TimeField(
        label="Preferred Ghana time (GMT)",
        widget=forms.TimeInput(attrs={"type": "time", "step": "1800"}),
        input_formats=["%H:%M", "%H:%M:%S"]
    )
    number_of_guests = forms.IntegerField(label="Number of visitors", min_value=1, max_value=6,
                                           initial=1)
    message = forms.CharField(
        label="What would you like to see or discuss?",
        required=False, max_length=1200,
        widget=forms.Textarea(attrs={"rows": 4,
            "placeholder":"Tell us about the artwork, your preferred setting or accessibility needs."})
    )
    consent = forms.BooleanField(
        label="I agree that Padiki may contact me about this appointment request.",
        required=True
    )
    website = forms.CharField(widget=forms.HiddenInput(), required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        today=timezone.localdate()
        self.fields["preferred_date"].widget.attrs.update({
            "min":(today+timedelta(days=1)).isoformat(),
            "max":(today+timedelta(days=120)).isoformat(),
        })

    def clean_name(self):
        return " ".join(self.cleaned_data["name"].split())

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()

    def clean_phone(self):
        value = " ".join(self.cleaned_data["phone"].split())
        if not re.fullmatch(r"[+0-9(). -]{7,40}", value):
            raise ValidationError("Enter a valid phone number, including a country code when overseas.")
        if len(re.sub(r"\D", "", value)) < 7:
            raise ValidationError("A valid phone number must contain at least seven digits.")
        return value

    def clean_preferred_date(self):
        value = self.cleaned_data["preferred_date"]
        today = timezone.localdate()
        if value <= today or value > today + timedelta(days=120):
            raise ValidationError("Please choose a future date, from tomorrow to 120 days ahead.")
        return value

    def clean(self):
        values = super().clean()
        if values.get("website"):
            raise ValidationError("Please check the form and try again.")
        mode, date, clock = (values.get(name) for name in (
            "mode", "preferred_date", "preferred_time"
        ))
        if mode and date and clock and "preferred_date" not in self.errors:
            allowed, reason = evaluate_viewing_window(mode, date, clock)
            if not allowed:
                self.add_error("preferred_time", reason)
        return values
