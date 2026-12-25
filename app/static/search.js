// Moves through the search results with the keyboard, and opens the search box from any page.
(() => {
  const box = document.querySelector("[data-search]");
  if (!box) return;
  const dialog = box.closest("dialog");
  const field = box.querySelector("input");
  const results = document.getElementById("search-results");
  const status = box.querySelector("[role=status]");
  let chosen = 0;
  let openWhenReady = false;

  const options = () => [...results.querySelectorAll("[role=option]")];

  function choose(place) {
    const all = options();
    chosen = all.length ? (place + all.length) % all.length : 0;
    all.forEach((option, number) => option.setAttribute("aria-selected", number === chosen));
    field.setAttribute("aria-expanded", all.length > 0);
    if (!all.length) return field.removeAttribute("aria-activedescendant");
    field.setAttribute("aria-activedescendant", all[chosen].id);
    all[chosen].scrollIntoView({ block: "nearest" });
  }

  function highlight() {
    const { words = "", digits } = results.querySelector("[role=listbox]")?.dataset ?? {};
    const wanted = [words, digits].filter(Boolean).map((text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    if (!wanted.length) return;
    const pattern = new RegExp(`(${wanted.join("|")})`, "giu");
    for (const text of options().flatMap(textsIn)) {
      const parts = text.data.split(pattern);
      if (parts.length === 1) continue;
      text.replaceWith(...parts.map((part, number) => (number % 2 ? marked(part) : part)));
    }
  }

  function textsIn(option) {
    const walker = document.createTreeWalker(option, NodeFilter.SHOW_TEXT);
    const found = [];
    while (walker.nextNode()) found.push(walker.currentNode);
    return found;
  }

  function marked(text) {
    const mark = document.createElement("mark");
    mark.textContent = text;
    return mark;
  }

  function show() {
    highlight();
    choose(0);
    status.textContent = results.querySelector("[data-count] span, p")?.textContent ?? "";
    if (openWhenReady) openChosen();
  }

  // Enter can come before the results do. Then the first one opens as soon as it is there.
  function openChosen() {
    const words = results.querySelector("[role=listbox]")?.dataset.words;
    openWhenReady = words !== field.value.trim();
    if (!openWhenReady) options()[chosen].click();
  }

  function open() {
    if (!dialog) return field.select();
    document.querySelector("dialog[open]")?.close();
    dialog.showModal();
    field.select();
  }

  results.addEventListener("htmx:afterSwap", show);
  if (field.value) show();

  field.addEventListener("keydown", (event) => {
    if (event.isComposing) return;
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step) {
      event.preventDefault();
      return choose(chosen + step);
    }
    if (event.key !== "Enter") return;
    event.preventDefault();
    if (field.value.trim()) openChosen();
  });
  field.addEventListener("input", () => (openWhenReady = false));

  document.addEventListener("keydown", (event) => {
    const slash = event.key === "/" && !event.ctrlKey && !event.metaKey && !event.altKey;
    const command = event.key.toLowerCase() === "k" && (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey;
    const busy = event.target.closest("input, textarea, select, [contenteditable]") || document.querySelector("dialog[open]");
    if (busy || !(slash || command)) return;
    event.preventDefault();
    open();
  });

  document.addEventListener("click", (event) => {
    const link = event.target.closest('a[href="/search"]');
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    open();
  });

  addEventListener("pagehide", () => dialog?.close());
})();
