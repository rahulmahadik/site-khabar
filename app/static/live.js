// Keeps the numbers in the menu true, and shows a danger on whichever page is open.
(() => {
  const live = document.getElementById("live");
  const alarm = document.getElementById("alarm");
  const title = document.title;

  // What refreshes by itself never moves what somebody reads. Safari does not see to that.
  let movesUntil = 0;
  // Where this script itself has put the page.
  let putAt = null;
  for (const [type, wait] of Object.entries({ touchstart: 2000, touchmove: 2000, touchend: 300, scroll: 300 })) {
    addEventListener(
      type,
      () => {
        if (type === "scroll" && putAt !== null && Math.abs(scrollY - putAt) < 2) return;
        putAt = null;
        movesUntil = Date.now() + wait;
      },
      { passive: true },
    );
  }
  const isMoving = () => Date.now() < movesUntil;
  const topOf = (one) => one.getBoundingClientRect().top;
  const lines = () => [...document.querySelectorAll("main :is(h1, h2, h3, p, a, li, tr, label, dt)")];
  const same = (one) => lines().filter((other) => other.tagName === one.tagName && other.textContent === one.textContent);

  // Remembers the lines in sight, and gives back what puts them where they were. Most of them decide, because a single one can have
  // a new place in its list, and the page must not run after it.
  function keepPlace(isScrolling = isMoving()) {
    if (scrollY < 1 || isScrolling) return () => {};
    const root = document.documentElement;
    root.style.overflowAnchor = "none";
    const seen = lines().filter((one) => topOf(one) >= 0 && topOf(one) < innerHeight && one.getClientRects().length);
    // "Advance" can stand in the row of every worker. Then only what stands once on the page tells whose row it is.
    const alike = seen.map((one) => [one, topOf(one), same(one)]);
    const single = alike.filter(([, , all]) => all.length === 1);
    const known = (single.length ? single : alike).map(([one, top, all]) => [one, top, all.indexOf(one)]);
    return () => {
      const ways = known.map(([one, top, number]) => [one.isConnected ? one : same(one)[number], top]).filter(([still]) => still?.getClientRects().length);
      const moves = ways.map(([still, top]) => topOf(still) - top).sort((one, other) => one - other);
      const move = moves[(moves.length - 1) >> 1] ?? 0;
      if (Math.abs(move) >= 1) {
        scrollBy({ top: move, behavior: "instant" });
        putAt = scrollY;
      }
      requestAnimationFrame(() => requestAnimationFrame(() => (root.style.overflowAnchor = "")));
    };
  }

  let lastNews = "";
  live.addEventListener("htmx:afterSwap", () => {
    const news = live.innerHTML;
    const putBack = news === lastNews ? () => {} : keepPlace();
    lastNews = news;
    showNews();
    putBack();
  });

  function showNews() {
    for (const now of live.querySelectorAll("[data-now]")) {
      for (const badge of document.querySelectorAll(`[data-count="${now.dataset.now}"]`)) {
        badge.firstElementChild.textContent = now.textContent;
        badge.hidden = now.textContent === "0";
      }
    }
    const trouble = document.getElementById("trouble");
    const words = live.querySelector("[data-trouble]");
    if (trouble.textContent.trim() !== words.textContent.trim()) trouble.replaceChildren(...words.children);
    const { site, place } = live.querySelector("[data-dangers]").dataset;
    const open = [...live.querySelectorAll("[data-danger]")];
    const key = `dangers-seen-${site}`;
    // On the first visit from this browser the older ones are on Today already.
    if (localStorage.getItem(key) === null) localStorage.setItem(key, JSON.stringify(open.map((danger) => danger.dataset.key)));
    // Only what is still open is remembered. A danger that changes, such as from being checked to confirmed, shows again.
    const seen = JSON.parse(localStorage.getItem(key)).filter((known) => open.some((danger) => danger.dataset.key === known));
    localStorage.setItem(key, JSON.stringify(seen));
    // Whoever plays a worker in the demo is not the manager. The danger waits for them on the next page.
    if (document.querySelector("[data-as-worker]")) {
      document.title = title;
      return alarm.replaceChildren();
    }
    // Today and a call in the browser say themselves that a danger is being checked.
    const told = document.querySelector("#talk, #alerts") !== null;
    const fresh = open.filter((danger) => !seen.includes(danger.dataset.key) && !(told && "calm" in danger.dataset));
    const danger = fresh.find((one) => "loud" in one.dataset) ?? fresh[0];
    document.title = danger && "loud" in danger.dataset ? `(!) ${title}` : title;
    if (!danger) return alarm.replaceChildren();
    if ("loud" in danger.dataset) {
      const at = Number(danger.dataset.danger);
      document.dispatchEvent(new CustomEvent("danger", { detail: { at, site, place, title: danger.querySelector("p").textContent } }));
    }
    // The same alert is not put in twice, or it would be read aloud every few seconds.
    const report = danger.dataset.key + danger.textContent;
    if (alarm.dataset.words === report && alarm.childElementCount) return;
    alarm.dataset.words = report;
    // On Today it stands on the page itself, so no button leads there.
    if (document.getElementById("alerts")) danger.querySelector("a[data-seen]").remove();
    alarm.replaceChildren(danger);
    alarm.querySelectorAll("[data-seen]").forEach((button) =>
      button.addEventListener("click", () => {
        localStorage.setItem(key, JSON.stringify([...seen, danger.dataset.key]));
        // This finger only tapped.
        const putBack = keepPlace(false);
        alarm.replaceChildren();
        putBack();
        document.title = title;
        document.dispatchEvent(new Event("danger-seen"));
      }),
    );
  }

  // A part of the page that refreshes itself keeps what is open, chosen and focused in it.
  const last = new WeakMap();
  // Since when an answer has waited for the finger. Nobody waits for the news longer than this, whatever the finger does.
  const waits = new WeakMap();
  const LONGEST_WAIT = 8000;
  const parts = (panel) => [...panel.querySelectorAll("a, button, summary, select")];
  const sameAs = (old) => (part) => part.tagName === old.tagName && part.textContent === old.textContent && part.href === old.href;

  document.addEventListener("htmx:beforeSwap", (event) => {
    const panel = event.detail.target;
    if (!("refreshes" in panel.dataset)) return;
    const answer = event.detail.xhr.responseText;
    const choosing = [...panel.querySelectorAll("select, input:not([type=hidden])")].some((field) => field.value || field === document.activeElement);
    if (choosing || last.get(panel) === answer) return (event.detail.shouldSwap = false);
    // In an alert whoever needs help comes first in the list. It is shown at once, and the page follows nobody who is safe now.
    const isAlert = panel.id === "emergency";
    // Elsewhere a finger on the page, or a page that still rolls, comes first. The next answer is a few seconds away.
    if (!isAlert && isMoving()) {
      if (!waits.has(panel)) waits.set(panel, Date.now());
      if (Date.now() - waits.get(panel) < LONGEST_WAIT) return (event.detail.shouldSwap = false);
    }
    waits.delete(panel);
    last.set(panel, answer);
    const focused = panel.contains(document.activeElement) ? document.activeElement : null;
    const twins = focused ? parts(panel).filter(sameAs(focused)).indexOf(focused) : 0;
    const putBack = isAlert ? () => {} : keepPlace();
    const open = [...panel.querySelectorAll("details")].map((details) => details.open);
    panel.addEventListener(
      "htmx:afterSwap",
      () => {
        panel.querySelectorAll("details").forEach((details, number) => (details.open = open[number] ?? false));
        putBack();
        if (focused) parts(panel).filter(sameAs(focused))[twins]?.focus({ preventScroll: true });
      },
      { once: true },
    );
  });

  // Undo stays for a while, and as long as someone is on it.
  const offer = document.querySelector("[data-offer]");
  if (!offer) return;
  let timer;
  const leaveIn = (seconds) => {
    clearTimeout(timer);
    timer = setTimeout(() => offer.remove(), seconds * 1000);
  };
  leaveIn(Number(offer.dataset.offer));
  for (const type of ["pointerenter", "focusin"]) offer.addEventListener(type, () => clearTimeout(timer));
  for (const type of ["pointerleave", "focusout"]) offer.addEventListener(type, () => leaveIn(5));
  offer.querySelector("[data-dismiss]").addEventListener("click", () => offer.remove());
})();
