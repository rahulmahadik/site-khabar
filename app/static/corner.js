// The round buttons at the lower right. They give way to a button to speak, send or take something back.
(() => {
  const up = document.querySelector("[data-to-top]");
  if (!up) return;
  const isInSight = (one) => {
    const box = one.getBoundingClientRect();
    return box.height > 0 && box.bottom > 0 && box.top < innerHeight;
  };
  const anyInSight = (which) => [...document.querySelectorAll(which)].some(isInSight);
  const people = document.querySelector("[data-people]");
  const show = () => {
    const isTalking = anyInSight("[data-mic], [data-record], [data-send], [data-in-a-call]");
    // Hidden while the same choices, or a button that needs this place, are in sight.
    if (people) people.hidden = isTalking || anyInSight(".roles ul, .first .go, .last .go, .save-bar");
    up.hidden = scrollY <= innerHeight || isTalking;
    up.parentElement.toggleAttribute("data-lifted", anyInSight(".save-bar"));
  };
  up.addEventListener("click", () => {
    const main = document.querySelector("main");
    main.tabIndex = -1;
    main.focus({ preventScroll: true });
    scrollTo({ top: 0, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
  });
  const close = () => people?.removeAttribute("open");
  document.addEventListener("click", (event) => people?.contains(event.target) || close());
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !people?.open) return;
    close();
    people.querySelector("summary").focus();
  });
  // Whoever comes back finds it closed.
  addEventListener("pagehide", close);
  addEventListener("scroll", show, { passive: true });
  addEventListener("resize", show);
  document.addEventListener("htmx:afterSettle", show);
  show();
})();
