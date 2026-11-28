/* Progressive-enhancement for native <details> dropdown navigation.
 * The controls work with keyboard/touch without JavaScript. Desktop gets hover.
 */
(() => {
  "use strict";
  const nav = document.getElementById("site-nav");
  if (!nav) return;
  const groups = Array.from(nav.querySelectorAll("details[data-nav-group]"));
  if (!groups.length) return;
  const mobileButton = document.getElementById("menu-toggle");
  const narrow = window.matchMedia("(max-width: 1024px)");
  const closeAll = (except = null) => {
    groups.forEach(group => {
      if (group !== except) group.open = false;
    });
  };
  groups.forEach(group => {
    const summary = group.querySelector("summary");
    summary?.addEventListener("keydown", event => {
      // Some headless/assistive keyboard paths dispatch Enter without the
      // browser's native <summary> activation click. Handle Enter directly,
      // cancel its default action to avoid double toggles, and leave Space's
      // native disclosure behaviour untouched.
      if (event.key !== "Enter" || event.repeat ||
          event.altKey || event.ctrlKey || event.metaKey) return;
      event.preventDefault();
      group.open = !group.open;
    });
    group.addEventListener("toggle", () => {
      if (group.open) closeAll(group);
    });
    group.addEventListener("pointerenter", event => {
      if (!narrow.matches && event.pointerType === "mouse") {
        closeAll(group);
        group.open = true;
      }
    });
    group.addEventListener("pointerleave", event => {
      if (!narrow.matches && event.pointerType === "mouse") {
        // Do not strand a keyboard user who is tabbing among child links.
        const focus = document.activeElement;
        if (focus !== summary && group.contains(focus)) return;
        group.open = false;
      }
    });
    group.addEventListener("focusout", event => {
      // On touch/narrow layouts, closing the old accordion during pointerdown
      // shifts the newly tapped summary before touchend and cancels its click.
      // Let the next native <details> toggle close its siblings instead.
      if (!narrow.matches && !group.contains(event.relatedTarget)) {
        group.open = false;
      }
    });
  });
  document.addEventListener("pointerdown", event => {
    if (!nav.contains(event.target)) closeAll();
  });
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape") return;
    const focusedGroup = groups.find(group => group.open && group.contains(document.activeElement));
    if (focusedGroup) {
      event.preventDefault();
      event.stopImmediatePropagation();
      focusedGroup.open = false;
      focusedGroup.querySelector("summary")?.focus();
    } else {
      closeAll();
    }
  }, true);
  nav.addEventListener("click", event => {
    if (event.target.closest("a")) closeAll();
  });
  mobileButton?.addEventListener("click", () => {
    closeAll();
    if (narrow.matches && mobileButton.getAttribute("aria-expanded") === "true") {
      const active = groups.find(group => group.classList.contains("has-active-child"));
      if (active) active.open = true;
    }
  });
  narrow.addEventListener("change", () => closeAll());
})();
