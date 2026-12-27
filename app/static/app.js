// Shows the message with id "<element id>-problem" while that element's requests fail. Without an id, the place of the answer counts.
(() => {
  const toggle = (event, failed) => {
    const problem = document.getElementById(`${event.detail.elt.id || event.detail.target?.id}-problem`);
    if (problem) problem.hidden = !failed;
  };
  document.addEventListener("htmx:sendError", (event) => toggle(event, true));
  document.addEventListener("htmx:responseError", (event) => toggle(event, true));
  document.addEventListener("htmx:afterOnLoad", (event) => {
    if (event.detail.successful ?? event.detail.xhr.status < 400) toggle(event, false);
  });
})();

// Forms can ask before sending, and show that they are working.
document.addEventListener("submit", (event) => {
  const { confirm: question, busy } = event.target.dataset;
  if (question && !window.confirm(question)) return event.preventDefault();
  const button = event.submitter ?? event.target.querySelector("button");
  if (!busy || !button) return;
  const before = [...button.childNodes];
  button.textContent = busy;
  // Only after the browser has read the form, because the value of a disabled button is not sent.
  setTimeout(() => (button.disabled = true));
  // Whoever comes back with the back button can press it again.
  addEventListener("pagehide", () => {
    button.replaceChildren(...before);
    button.disabled = false;
  }, { once: true });
});

// The list of parts on a long page marks the one that was chosen.
const markPart = () => document.querySelectorAll("[data-parts] a").forEach((link) => link.toggleAttribute("aria-current", link.hash === location.hash));
document.addEventListener("DOMContentLoaded", markPart);
window.addEventListener("hashchange", markPart);

// With the menu closed, each icon says its name on hover and on keyboard focus.
const tip = document.createElement("div");
tip.className = "tip";
tip.hidden = true;
tip.setAttribute("aria-hidden", "true");
document.body.append(tip);

function showTip(event) {
  const named = document.documentElement.dataset.side === "closed" && event.target.closest("aside [data-tip]");
  if (!named) return hideTip();
  const { top, right, height } = named.getBoundingClientRect();
  tip.textContent = named.dataset.tip;
  tip.style.left = `${right + 10}px`;
  tip.style.top = `${top + height / 2}px`;
  tip.hidden = false;
}
function hideTip() {
  tip.hidden = true;
}
document.addEventListener("pointerover", showTip);
document.addEventListener("focusin", (event) => event.target.matches(":focus-visible") && showTip(event));
document.addEventListener("focusout", hideTip);
document.addEventListener("scroll", hideTip, true);
document.addEventListener("keydown", (event) => event.key === "Escape" && hideTip());

const opening = document.getElementById("edit-body")?.innerHTML;

// The theme and the menu are kept in this browser.
document.addEventListener("click", (event) => {
  if (event.target.closest("[data-theme-toggle]")) {
    const root = document.documentElement;
    root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
    localStorage.setItem("theme", root.dataset.theme);
  }
  if (event.target.closest("[data-side-toggle]")) {
    const root = document.documentElement;
    root.dataset.side = root.dataset.side === "closed" ? "open" : "closed";
    localStorage.setItem("side", root.dataset.side);
    hideTip();
  }
  const tour = event.target.closest("[data-tour]:not(html)");
  if (tour) {
    localStorage.setItem("tour", tour.dataset.tour);
    document.documentElement.dataset.tour = tour.dataset.tour;
    // A page that is not part of the walkthrough lets the link lead to its first step, and the last step leads home.
    if (document.getElementById("tour") && !tour.closest("#tour a")) event.preventDefault();
  }
  if (event.target.closest("[data-print]")) window.print();
  const opener = event.target.closest("[data-open]");
  // The form of another worker must not stay while the next one is on its way.
  if (opener?.dataset.open === "edit") {
    document.getElementById("edit-body").innerHTML = opening;
    document.getElementById("edit-body-problem").hidden = true;
  }
  if (opener) document.getElementById(opener.dataset.open).showModal();
  const dialog = event.target.closest("dialog");
  if (dialog && (event.target === dialog || event.target.closest("[data-close]"))) dialog.close();
});

// A link that takes longer than half a second says that it is opening.
document.addEventListener("click", (event) => {
  const link = event.target.closest("a[data-opening]");
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const label = link.querySelector("[data-label]") ?? link;
  const words = label.textContent;
  const timer = setTimeout(() => {
    label.textContent = link.dataset.opening;
    link.setAttribute("aria-busy", "true");
  }, 500);
  addEventListener("pagehide", () => {
    clearTimeout(timer);
    label.textContent = words;
    link.removeAttribute("aria-busy");
  }, { once: true });
});

// The menu is longer than most screens, so it opens at the page being read.
document.querySelector("aside nav [aria-current]")?.scrollIntoView({ block: "nearest" });

// Words that are still being translated are looked for again a few times. Nothing else on the page moves.
(async () => {
  for (let tries = 0; tries < 4 && document.querySelector("main [data-awaited]"); tries++) {
    await new Promise((resolve) => setTimeout(resolve, 3000));
    const answer = await fetch(location.href).catch(() => null);
    if (!answer?.ok) continue;
    const page = new DOMParser().parseFromString(await answer.text(), "text/html");
    for (const words of document.querySelectorAll("main [data-awaited]")) {
      const newer = page.querySelector(`main [data-words="${words.dataset.words}"]:not([data-awaited])`);
      if (newer) words.replaceWith(document.importNode(newer, true));
    }
  }
})();

// A choice that stays the same in this browser.
for (const field of document.querySelectorAll("[data-keep]")) {
  const kept = localStorage.getItem(field.dataset.keep);
  if ([...field.options].some((option) => option.value === kept)) field.value = kept;
  field.addEventListener("change", () => localStorage.setItem(field.dataset.keep, field.value));
}

// A form with a mistake opens again with its message.
document.querySelectorAll("dialog[data-start-open]").forEach((dialog) => dialog.showModal());

// An empty date is left out of the address.
let sending = false;
function sendChoice(field) {
  // A field that is switched off also loses the focus, and that would send the form once more.
  if (sending) return;
  sending = true;
  field.disabled = !field.value;
  field.form.submit();
  field.disabled = sending = false;
}

// A typed date counts as whole after every digit, so it is sent with Enter or when the field is left.
let typed = null;
document.addEventListener("keydown", (event) => {
  if (event.target.type !== "date" || !("sendOnChange" in event.target.dataset)) return;
  if (!event.altKey && /^(\d|ArrowUp|ArrowDown|Backspace|Delete)/.test(event.key)) typed = event.target;
  if (event.key === "Enter" && typed) {
    event.preventDefault();
    sendChoice(typed);
  }
});
document.addEventListener("focusout", (event) => {
  if (event.target === typed && typed.value !== typed.defaultValue) sendChoice(typed);
  typed = null;
});

// The summary can be heard in any language, and says so if the sound fails.
document.addEventListener("change", (event) => {
  if ("sendOnChange" in event.target.dataset) return event.target === typed || sendChoice(event.target);
  const { listen } = event.target.dataset;
  if (!listen) return;
  const audio = document.querySelector("audio");
  audio.src = listen + event.target.value;
  audio.play().catch(() => {});
});
document.addEventListener("error", (event) => showSound(event, false), true);
document.addEventListener("playing", (event) => showSound(event, true), true);

function showSound(event, works) {
  if (event.target.tagName !== "AUDIO") return;
  const problem = event.target.closest("div").nextElementSibling;
  if (problem?.matches("[role=alert]")) problem.hidden = works;
}
