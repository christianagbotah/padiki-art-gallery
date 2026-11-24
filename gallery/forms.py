from django import forms

class CheckoutForm(forms.Form):
    customer_name = forms.CharField(label="Full name", max_length=200)
    email = forms.EmailField(label="Email address")
    phone = forms.CharField(label="Phone / WhatsApp number", max_length=40)
    fulfilment = forms.ChoiceField(
        label="How would you like to receive your artwork?",
        choices=[("pickup", "Collect from the gallery"), ("delivery", "Request delivery quotation")],
        widget=forms.RadioSelect,
    )
    delivery_address = forms.CharField(label="Delivery address", required=False, widget=forms.Textarea(attrs={"rows": 2}))
    customer_note = forms.CharField(label="Order notes (optional)", required=False, widget=forms.Textarea(attrs={"rows": 2}))
    website = forms.CharField(required=False, widget=forms.HiddenInput)
    def clean(self):
        cleaned = super().clean()
        if cleaned.get("website"):
            raise forms.ValidationError("Invalid form submission.")
        if cleaned.get("fulfilment") == "delivery" and not cleaned.get("delivery_address"):
            self.add_error("delivery_address", "Enter an address for the delivery quotation.")
        elif cleaned.get("fulfilment") == "pickup":
            # A pickup request must not retain an accidentally entered address.
            cleaned["delivery_address"] = ""
        return cleaned

class ContactForm(forms.Form):
    artwork_slug = forms.SlugField(max_length=260, required=False, widget=forms.HiddenInput)
    name = forms.CharField(max_length=150)
    email = forms.EmailField()
    phone = forms.CharField(max_length=40, required=False)
    subject = forms.CharField(max_length=180, required=False)
    message = forms.CharField(min_length=10, max_length=3000,widget=forms.Textarea(attrs={"rows": 5}))
    website = forms.CharField(required=False, widget=forms.HiddenInput)
    def clean_website(self):
        v = self.cleaned_data.get("website")
        if v:
            raise forms.ValidationError("Invalid submission.")
        return v
