// Keeps the numbers in the menu true, and shows a danger on whichever page is open.
(() => {
  const live = document.getElementById("live");
  const alarm = document.getElementById("alarm");
  const title = document.title;

  live.addEventListener("htmx:afterSwap", () => {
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
        alarm.replaceChildren();
        document.title = title;
        document.dispatchEvent(new Event("danger-seen"));
      }),
    );
  });

  // A part of the page that refreshes itself keeps what is open, chosen and focused in it.
  const last = new WeakMap();
  const parts = (panel) => [...panel.querySelectorAll("a, button, summary, select")];
  const sameAs = (old) => (part) => part.tagName === old.tagName && part.textContent === old.textContent && part.href === old.href;

  document.addEventListener("htmx:beforeSwap", (event) => {
    const panel = event.detail.target;
    if (!("refreshes" in panel.dataset)) return;
    const answer = event.detail.xhr.responseText;
    const choosing = [...panel.querySelectorAll("select, input:not([type=hidden])")].some((field) => field.value || field === document.activeElement);
    if (choosing || last.get(panel) === answer) return (event.detail.shouldSwap = false);
    last.set(panel, answer);
    const focused = panel.contains(document.activeElement) ? document.activeElement : null;
    const twins = focused ? parts(panel).filter(sameAs(focused)).indexOf(focused) : 0;
    const open = [...panel.querySelectorAll("details")].map((details) => details.open);
    panel.addEventListener(
      "htmx:afterSwap",
      () => {
        panel.querySelectorAll("details").forEach((details, number) => (details.open = open[number] ?? false));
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
