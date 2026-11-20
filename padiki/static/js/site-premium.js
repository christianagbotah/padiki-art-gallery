(() => {
  "use strict";
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const targets = document.querySelectorAll(
    ".section-head, .art-card, .collection-tile, .journal-card, .story-copy, .event-card, .editorial-value"
  );
  if (!reducedMotion && "IntersectionObserver" in window) {
    targets.forEach(node => node.classList.add("motion-observe"));
    document.body.classList.add("motion-enabled");
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add("motion-visible");
        observer.unobserve(entry.target);
      }
    }, { threshold: 0.035, rootMargin: "0px 0px 40px 0px" });
    targets.forEach(node => observer.observe(node));
  }

  const article = document.querySelector(".story-page-layout article .content-rich");
  if (article) {
    const progress = document.createElement("div");
    progress.className = "article-read-progress";
    progress.setAttribute("aria-hidden", "true");
    document.body.appendChild(progress);
    let frameRequested = false;
    const update = () => {
      frameRequested = false;
      const rect = article.getBoundingClientRect();
      const length = Math.max(1, article.offsetHeight - window.innerHeight / 3);
      const traversed = Math.min(1, Math.max(0, -rect.top / length));
      progress.style.transform = "scaleX(" + traversed + ")";
    };
    window.addEventListener("scroll", () => {
      if (frameRequested) return;
      frameRequested = true;
      requestAnimationFrame(update);
    }, { passive: true });
    update();
  }

  if ("serviceWorker" in navigator && window.isSecureContext) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js", {scope: "/"})
        .catch(() => { /* Offline support is optional and never blocks checkout. */ });
    }, { once: true });
  }
})();
