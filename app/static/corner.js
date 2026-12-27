// The button back to the top. It shows after one screen, and never beside a button to speak, to send or to take something back.
(() => {
  const up = document.querySelector("[data-to-top]");
  if (!up) return;
  const isInSight = (one) => {
    const box = one.getBoundingClientRect();
    return box.height > 0 && box.bottom > 0 && box.top < innerHeight;
  };
  const anyInSight = (which) => [...document.querySelectorAll(which)].some(isInSight);
  const show = () => {
    up.hidden = scrollY <= innerHeight || anyInSight("[data-mic], [data-record], [data-send]");
    up.parentElement.toggleAttribute("data-lifted", anyInSight(".save-bar"));
  };
  up.addEventListener("click", () => {
    const main = document.querySelector("main");
    main.tabIndex = -1;
    main.focus({ preventScroll: true });
    scrollTo({ top: 0, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
  });
  addEventListener("scroll", show, { passive: true });
  addEventListener("resize", show);
  show();
})();
