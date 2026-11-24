(() => {
  "use strict";
  const form = document.querySelector("[data-checkout-request]");
  if (!form) return;

  const addressField = form.querySelector("[data-delivery-field]");
  const address = addressField?.querySelector("textarea, input");
  const hint = form.querySelector("[data-fulfilment-hint]");
  const submit = form.querySelector("[data-checkout-submit]");
  const submitLabel = form.querySelector("[data-checkout-submit-label]");
  if (!addressField || !address) return;

  const updateFulfilment = () => {
    const choice = form.querySelector('input[name="fulfilment"]:checked');
    const needsDelivery = choice?.value === "delivery";
    // Keep the non-JavaScript form fully usable. Hide only after an option
    // is chosen and only once the interactive enhancement has loaded.
    addressField.hidden = !needsDelivery;
    address.disabled = !needsDelivery;
    address.required = needsDelivery;
    address.setAttribute("aria-required", String(needsDelivery));
    if (hint) {
      hint.textContent = !choice
        ? "Choose how you would like to receive your artwork."
        : needsDelivery
          ? "The gallery will quote packing and delivery before any payment."
          : "Collect from the gallery after your artwork is confirmed. No payment is taken yet.";
    }
  };

  form.addEventListener("change", event => {
    if (event.target.matches('input[name="fulfilment"]')) updateFulfilment();
  });
  updateFulfilment();

  const resetSubmit = () => {
    if (submit) submit.disabled = false;
    if (submitLabel) submitLabel.textContent = "Place purchase request";
  };
  form.addEventListener("submit", () => {
    // The backend validates all fields. Avoid duplicating a valid request,
    // while leaving incomplete requests available for correction.
    if (!form.checkValidity()) return;
    if (submit) submit.disabled = true;
    if (submitLabel) submitLabel.textContent = "Sending your request…";
  });
  window.addEventListener("pageshow", resetSubmit);
})();
