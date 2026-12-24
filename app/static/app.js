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
  const button = event.target.querySelector("button");
  if (!busy || !button) return;
  button.textContent = busy;
  button.disabled = true;
});

// On a phone the menu scrolls sideways, so bring the current page into view.
document.querySelector("nav [aria-current=page]")?.scrollIntoView({ inline: "center", block: "nearest" });

// The summary can be heard in any language, and says so if the sound fails.
document.addEventListener("change", (event) => {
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
