// After something is saved, or the language is changed, the whole page comes again. It opens where the person was.
(() => {
  const SECONDS = 20;
  const line = () => innerHeight * 0.4;
  const marks = () => [...document.querySelectorAll("main :is(section, article, li, tr, h2)")];
  const topOf = (one) => one.getBoundingClientRect().top;
  const isShown = (one) => one.getClientRects().length > 0;

  // The line that is read lies between two marks. Where they stand, also when everything has become longer or shorter.
  const between = (all, mark, next) => [mark < 0 ? -scrollY : topOf(all[mark]), next < 0 ? document.documentElement.scrollHeight - scrollY : topOf(all[next])];

  // A form that asked first and got a no is not sent.
  addEventListener("submit", (event) => {
    if (event.defaultPrevented || event.target.method !== "post") return;
    const all = marks();
    const mark = all.findLastIndex((one) => isShown(one) && topOf(one) <= line());
    const next = all.findIndex((one, number) => number > mark && isShown(one) && topOf(one) > line());
    const first = all.findIndex((one) => isShown(one) && topOf(one) >= 0 && topOf(one) <= line());
    const [from, to] = between(all, mark, next);
    const { pathname, search } = location;
    const action = new URL(event.submitter?.getAttribute("formaction") || event.target.getAttribute("action") || "", location).pathname;
    const place = { pathname, search, action, at: Date.now(), y: scrollY, mark, next, first, top: first < 0 ? 0 : topOf(all[first]), share: (line() - from) / (to - from) };
    try { sessionStorage.setItem("place", JSON.stringify(place)); } catch { /* Without storage the page opens at its top. */ }
  });

  let place = null;
  try {
    place = JSON.parse(sessionStorage.getItem("place"));
    sessionStorage.removeItem("place");
  } catch { return; }
  // Only the page that this form led to, and not one that is opened later.
  if (!place || location.hash || Date.now() - place.at > SECONDS * 1000) return;
  if (document.referrer && new URL(document.referrer).pathname !== place.pathname) return;
  const isInSight = (one) => topOf(one) >= 0 && one.getBoundingClientRect().bottom <= innerHeight;
  const show = (one) => one && !isInSight(one) && one.scrollIntoView({ block: "center", behavior: "instant" });

  // A form that was not accepted says why, and that has to be seen.
  const problems = [...document.querySelectorAll("main [role=alert]")].filter((one) => isShown(one) && one.textContent.trim() && !one.closest("#talk"));
  const problem = problems.find((one) => one.autofocus) ?? problems[0];
  if (problem && location.pathname === place.action) return show(problem);
  // A page that is itself the answer, such as one with a new password, says it at the top.
  if (document.querySelector("main[data-answer]")) return;
  // That an alert is on, or over, stands at the top.
  if (place.action.startsWith("/emergency/")) return;
  // In a played call the newest sentence is what changed.
  if (location.pathname === place.pathname && location.pathname.endsWith("/play")) return show([...document.querySelectorAll("[data-as-worker] .bubble")].at(-1));
  const now = new URLSearchParams(location.search);
  if (location.pathname !== place.pathname || [...new URLSearchParams(place.search)].some(([key, value]) => now.get(key) !== value)) return;
  const goBack = () => {
    let top = place.y;
    const all = marks();
    // Another language makes every part longer or shorter, so there the part counts.
    if (place.action === "/language" && place.y > 0 && [place.mark, place.next].every((number) => number < 0 || (all[number] && isShown(all[number])))) {
      const [from, to] = between(all, place.mark, place.next);
      // The first part in sight keeps its height exactly.
      top = all[place.first] && isShown(all[place.first]) ? scrollY + topOf(all[place.first]) - place.top : scrollY + from + place.share * (to - from) - line();
    }
    scrollTo({ top, behavior: "instant" });
  };
  goBack();
  // Its length is only certain once everything is there. Whoever has touched the page by then is left alone.
  let isTheirs = false;
  for (const type of ["touchstart", "pointerdown", "wheel", "keydown"]) addEventListener(type, () => (isTheirs = true), { once: true, passive: true });
  addEventListener("load", () => document.fonts.ready.then(() => isTheirs || goBack()));
})();
