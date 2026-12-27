// After something is saved, or the language is changed, the whole page comes again. It opens where the person was.
(() => {
  const line = () => innerHeight * 0.4;
  const marks = () => [...document.querySelectorAll("main :is(section, article, li, tr, h2)")];
  const topOf = (one) => one.getBoundingClientRect().top;
  const isShown = (one) => one.getClientRects().length > 0;

  // A form that asked first and got a no is not sent.
  addEventListener("submit", (event) => {
    if (event.defaultPrevented || event.target.method !== "post") return;
    const mark = marks().findLastIndex((one) => isShown(one) && topOf(one) <= line());
    const { pathname, search } = location;
    const place = { pathname, search, to: new URL(event.submitter?.getAttribute("formaction") || event.target.getAttribute("action") || "", location).pathname, y: scrollY, mark, top: mark < 0 ? 0 : topOf(marks()[mark]) };
    sessionStorage.setItem("place", JSON.stringify(place));
  });

  const place = JSON.parse(sessionStorage.getItem("place"));
  sessionStorage.removeItem("place");
  if (!place || location.hash) return;
  const isInSight = (one) => topOf(one) >= 0 && one.getBoundingClientRect().bottom <= innerHeight;
  const show = (one) => one && !isInSight(one) && one.scrollIntoView({ block: "center", behavior: "instant" });

  // A form that was not accepted says why, and that has to be seen.
  const problem = [...document.querySelectorAll("main [role=alert]")].find((one) => isShown(one) && one.textContent.trim() && !one.closest("#talk"));
  if (problem && location.pathname === place.to) return show(problem);
  // A page that came without a new address has something new to say at the top.
  if (!performance.getEntriesByType("navigation")[0]?.redirectCount) return;
  // In a played call the newest sentence is what changed.
  if (location.pathname === place.pathname && location.pathname.endsWith("/play")) return show([...document.querySelectorAll("[data-as-worker] .bubble")].at(-1));
  const now = new URLSearchParams(location.search);
  if (location.pathname !== place.pathname || [...new URLSearchParams(place.search)].some(([key, value]) => now.get(key) !== value)) return;
  const mark = marks()[place.mark];
  scrollTo({ top: mark && isShown(mark) ? scrollY + topOf(mark) - place.top : place.y, behavior: "instant" });
})();
