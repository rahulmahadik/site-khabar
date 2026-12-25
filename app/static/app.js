// Shows the message with id "<element id>-problem" while that element's requests fail.
(() => {
  const toggle = (event, failed) => {
    const problem = document.getElementById(`${event.detail.elt.id}-problem`);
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
  button.textContent = busy;
  button.disabled = true;
});

// The theme is kept in this browser. Light is the default.
document.addEventListener("click", (event) => {
  if (event.target.closest("[data-theme-toggle]")) {
    const root = document.documentElement;
    root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
    localStorage.setItem("theme", root.dataset.theme);
  }
  if (event.target.closest("[data-print]")) window.print();
  const opener = event.target.closest("[data-open]");
  if (opener) document.getElementById(opener.dataset.open).showModal();
  const dialog = event.target.closest("dialog");
  if (dialog && (event.target === dialog || event.target.closest("[data-close]"))) dialog.close();
});

// A form with a mistake opens again with its message.
document.querySelectorAll("dialog[data-start-open]").forEach((dialog) => dialog.showModal());

// The summary can be heard in any language, and says so if the sound fails.
document.addEventListener("change", (event) => {
  if ("sendOnChange" in event.target.dataset) return event.target.form.submit();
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
  if (problem) problem.hidden = works;
}
