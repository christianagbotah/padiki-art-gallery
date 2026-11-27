(() => {
  "use strict";
  const stage = document.getElementById("wall-stage");
  const art = document.getElementById("wall-art");
  if (!stage || !art) return;
  const roomInput = document.getElementById("room-upload");
  const roomPhoto = document.getElementById("room-photo");
  const status = document.getElementById("room-status");
  const size = document.getElementById("wall-size");
  const sizeOut = document.getElementById("wall-size-output");
  const tilt = document.getElementById("wall-tilt");
  const tiltOut = document.getElementById("wall-tilt-output");
  let objectUrl = null;
  let photoRequestId = 0;
  let x = 50, y = 42;
  let dragging = false;
  let startPoint = null;

  const clamp = (value, minimum, maximum) => Math.max(minimum, Math.min(maximum, value));
  const draw = () => {
    const sizeValue = Number(size.value);
    const tiltValue = Number(tilt.value);
    sizeOut.textContent = sizeValue + "%";
    tiltOut.textContent = tiltValue + "°";
    art.style.width = sizeValue + "%";
    art.style.left = x + "%";
    art.style.top = y + "%";
    art.style.transform = "translate(-50%, -50%) rotate(" + tiltValue + "deg)";
  };
  const position = (left, top) => {
    // Constrain the artwork centre so most of the painting remains on the wall.
    const halfWidth = Number(size.value) / 2;
    x = clamp(left, halfWidth, 100-halfWidth);
    y = clamp(top, 16, 78);
    draw();
  };
  size.addEventListener("input", () => position(x, y));
  tilt.addEventListener("input", draw);
  // The colour controls are in the adjacent sidebar, not inside #wall-stage.
  const wallSwatches = Array.from(document.querySelectorAll("[data-wall-theme]"));
  const wallThemes = ["cream", "sand", "grey", "dark"];
  wallSwatches.forEach(button => {
    button.addEventListener("click", () => {
      const selection = button.dataset.wallTheme;
      if (!wallThemes.includes(selection)) return;
      stage.classList.remove(...wallThemes.map(theme => "theme-" + theme));
      stage.classList.add("theme-" + selection);
      wallSwatches.forEach(el =>
        el.setAttribute("aria-pressed", String(el === button)));
      // Cancel even an image still decoding: hidden is true until onload.
      clearRoomPhoto();
      status.textContent = button.getAttribute("aria-label") || "Example gallery wall";
    });
  });
  document.querySelectorAll("[data-frame]").forEach(button => {
    button.addEventListener("click", () => {
      art.classList.remove("wall-frame-natural", "wall-frame-black", "wall-frame-none");
      art.classList.add("wall-frame-" + button.dataset.frame);
      document.querySelectorAll("[data-frame]").forEach(el =>
        el.setAttribute("aria-pressed", String(el === button)));
    });
  });

  const revoke = () => {
    if (objectUrl) {
      URL.revokeObjectURL(objectUrl);
      objectUrl = null;
    }
  };
  const clearRoomPhoto = () => {
    ++photoRequestId;
    roomPhoto.onload = null;
    roomPhoto.onerror = null;
    roomPhoto.hidden = true;
    roomPhoto.removeAttribute("src");
    roomInput.value = "";
    stage.classList.remove("has-photo");
    revoke();
  };
  roomInput.addEventListener("change", () => {
    const file = roomInput.files?.[0];
    if (!file) return;
    if (file.size > 12 * 1024 * 1024 ||
        !["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
      status.textContent = "Choose a JPEG, PNG or WebP photo under 12 MB.";
      roomInput.value = "";
      return;
    }
    const requestId = ++photoRequestId;
    // Never allow a previous load or error to revive a replaced room photo.
    roomPhoto.hidden = true;
    stage.classList.remove("has-photo");
    revoke();
    objectUrl = URL.createObjectURL(file);
    roomPhoto.onload = () => {
      if (requestId !== photoRequestId) return;
      roomPhoto.hidden = false;
      stage.classList.add("has-photo");
      status.textContent = "Your photo stays on your device";
    };
    roomPhoto.onerror = () => {
      if (requestId !== photoRequestId) return;
      clearRoomPhoto();
      status.textContent = "This photo could not be displayed.";
    };
    status.textContent = "Preparing your room photograph";
    roomPhoto.src = objectUrl;
  });

  art.addEventListener("pointerdown", event => {
    if (event.button !== 0 && event.pointerType !== "touch") return;
    dragging = true;
    art.setPointerCapture(event.pointerId);
    startPoint = { pageX:event.clientX, pageY:event.clientY, x, y };
    art.classList.add("wall-dragging");
    event.preventDefault();
  });
  art.addEventListener("pointermove", event => {
    if (!dragging || !startPoint) return;
    const bounds = stage.getBoundingClientRect();
    position(startPoint.x + (event.clientX-startPoint.pageX) / bounds.width * 100,
             startPoint.y + (event.clientY-startPoint.pageY) / bounds.height * 100);
  });
  const endDrag = () => {
    dragging = false;
    startPoint = null;
    art.classList.remove("wall-dragging");
  };
  art.addEventListener("pointerup", endDrag);
  art.addEventListener("pointercancel", endDrag);
  art.addEventListener("lostpointercapture", endDrag);
  art.addEventListener("keydown", event => {
    const delta = event.shiftKey ? 3 : 1;
    if (event.key === "ArrowLeft") position(x-delta,y);
    else if (event.key === "ArrowRight") position(x+delta,y);
    else if (event.key === "ArrowUp") position(x,y-delta);
    else if (event.key === "ArrowDown") position(x,y+delta);
    else return;
    event.preventDefault();
  });
  const reset = () => {
    x = 50; y = 42;
    size.value = 35; tilt.value = 0;
    art.classList.remove("wall-frame-black","wall-frame-none");
    art.classList.add("wall-frame-natural");
    document.querySelectorAll("[data-frame]").forEach(el => el.setAttribute("aria-pressed", String(el.dataset.frame === "natural")));
    stage.className = "wall-stage theme-cream";
    document.querySelectorAll("[data-wall-theme]").forEach(el => el.setAttribute("aria-pressed", String(el.dataset.wallTheme === "cream")));
    clearRoomPhoto();
    status.textContent = "Example gallery wall";
    draw();
  };
  document.getElementById("wall-reset").addEventListener("click", reset);
  window.addEventListener("pagehide", revoke, {once:true});
  draw();
})();
