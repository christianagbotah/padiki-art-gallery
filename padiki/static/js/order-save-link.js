/* Private order URL: no analytics, no network request, no browser alerts. */
(() => {
  "use strict";
  const input = document.querySelector("[data-padiki-order-link]");
  const button = document.querySelector("[data-padiki-copy-order-link]");
  const status = document.querySelector("[data-padiki-copy-status]");
  if (!input || !button || !status) return;

  button.addEventListener("click", async () => {
    const value = input.value;
    if (!value || !value.startsWith("https://")) {
      status.textContent = "The private link is unavailable. Please contact the gallery.";
      return;
    }

    let copied = false;
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      try {
        await navigator.clipboard.writeText(value);
        copied = true;
      } catch (_error) {
        // A non-secure browser context or denied clipboard permission can
        // still use the selection fallback below.
      }
    }
    if (!copied) {
      input.focus();
      input.select();
      input.setSelectionRange(0, input.value.length);
      try {
        copied = document.execCommand("copy");
      } catch (_error) {
        copied = false;
      }
    }
    if (copied) {
      status.textContent = "Private order link copied. Store it safely and do not share it.";
      button.textContent = "Copied";
    } else {
      input.focus();
      input.select();
      status.textContent = "Link selected. Copy it using your device's copy command and keep it private.";
      button.textContent = "Copy link";
    }
  });
})();
