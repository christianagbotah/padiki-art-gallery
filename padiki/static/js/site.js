(() => {
  "use strict";
  const menu = document.getElementById("menu-toggle");
  const nav = document.getElementById("site-nav");
  if (menu && nav) {
    menu.addEventListener("click", () => {
      const opened = !nav.classList.contains("open");
      nav.classList.toggle("open", opened);
      menu.setAttribute("aria-expanded", String(opened));
      menu.setAttribute("aria-label", opened ? "Close navigation" : "Open navigation");
    });
    nav.addEventListener("click", event => {
      if (event.target.closest("a")) {
        nav.classList.remove("open");
        menu.setAttribute("aria-expanded", "false");
      }
    });
    document.addEventListener("keydown", event => {
      if (event.key === "Escape" && nav.classList.contains("open")) {
        nav.classList.remove("open");
        menu.setAttribute("aria-expanded", "false");
        menu.focus();
      }
    });
  }

  const protectedMedia = ".hero-image img, .art-card-image img, .collection-tile img, .story-image img, " +
    ".journal-image img, .article-cover, .detail-main-image img, .detail-thumbnails img, " +
    ".event-card img, .bag-image, .lightbox-image, .protected-preview img";
  document.addEventListener("contextmenu", event => {
    if (event.target.closest(protectedMedia)) event.preventDefault();
  });
  document.addEventListener("dragstart", event => {
    if (event.target.closest(protectedMedia)) event.preventDefault();
  });
  document.addEventListener("keydown", event => {
    if ((event.ctrlKey || event.metaKey) && ["s", "p"].includes(event.key.toLowerCase())) {
      event.preventDefault();
    }
  });

  const viewer = document.getElementById("artwork-lightbox");
  if (viewer && typeof viewer.showModal === "function") {
    const photo = viewer.querySelector(".lightbox-image");
    const caption = viewer.querySelector(".lightbox-caption");
    const previous = viewer.querySelector("[data-lightbox-prev]");
    const next = viewer.querySelector("[data-lightbox-next]");
    const buttons = Array.from(document.querySelectorAll("[data-art-preview]"));
    let index = 0;
    const render = () => {
      const button = buttons[index];
      photo.src = button.dataset.artPreview || "";
      photo.alt = button.dataset.artTitle || "Watermarked Padiki Art Gallery artwork";
      caption.textContent = button.dataset.artTitle || "Padiki Art Gallery · Protected Preview";
      previous.hidden = next.hidden = buttons.length < 2;
    };
    buttons.forEach((button, i) => button.addEventListener("click", () => {
      index = i;
      render();
      viewer.showModal();
    }));
    const advance = direction => {
      index = (index + direction + buttons.length) % buttons.length;
      render();
    };
    previous?.addEventListener("click", () => advance(-1));
    next?.addEventListener("click", () => advance(1));
    viewer.querySelector("[data-lightbox-close]")?.addEventListener("click", () => viewer.close());
    viewer.addEventListener("click", event => {
      if (event.target === viewer) viewer.close();
    });
    viewer.addEventListener("keydown", event => {
      if (event.key === "ArrowLeft") { event.preventDefault(); advance(-1); }
      if (event.key === "ArrowRight") { event.preventDefault(); advance(1); }
    });
    viewer.addEventListener("close", () => { photo.removeAttribute("src"); });
  }
})();
