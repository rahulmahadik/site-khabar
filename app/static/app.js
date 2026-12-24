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
