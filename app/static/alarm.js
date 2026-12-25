// A sound and, if someone allowed it, a notification for a new danger. Both need a page of the console open.
(() => {
  let context = null;
  let owed = null;

  const wanted = () => localStorage.getItem("danger-sound") !== "off";
  const allowed = () => "Notification" in window && Notification.permission === "granted" && localStorage.getItem("danger-note") === "on";

  function sound() {
    for (let beat = 0; beat < 6; beat++) {
      const at = context.currentTime + beat * 0.35;
      const tone = context.createOscillator();
      const volume = context.createGain();
      tone.type = "square";
      tone.frequency.value = beat % 2 ? 660 : 880;
      volume.gain.setValueAtTime(0.25, at);
      volume.gain.exponentialRampToValueAtTime(0.001, at + 0.3);
      tone.connect(volume).connect(context.destination);
      tone.start(at);
      tone.stop(at + 0.3);
    }
  }

  // A browser keeps a page silent until someone has touched it, so the sound can wait for the first touch.
  async function ring() {
    context ??= new AudioContext();
    context.resume();
    await new Promise((resolve) => setTimeout(resolve, 100));
    if (context.state !== "running") return false;
    sound();
    return true;
  }

  // Each danger is told once in a browser, however many pages are open.
  function first(kind, { site, at }) {
    const key = `danger-${kind}-${site}`;
    if (at <= Number(localStorage.getItem(key))) return false;
    localStorage.setItem(key, at);
    return true;
  }

  async function tell(danger) {
    owed = null;
    if (!wanted() || danger.at <= Number(localStorage.getItem(`danger-rung-${danger.site}`))) return;
    if (await ring()) first("rung", danger);
    else owed = danger;
  }

  document.addEventListener("danger", ({ detail }) => {
    if (allowed() && first("noted", detail)) {
      try {
        new Notification(detail.title, { body: detail.place, tag: `danger-${detail.site}-${detail.at}`, requireInteraction: true }).onclick = () => window.focus();
      } catch {
        // Some phones only show the message on the page.
      }
    }
    // Nobody can hear the worker line and an alarm together.
    if (!document.getElementById("talk")) tell(detail);
  });
  document.addEventListener("danger-seen", () => (owed = null));
  document.addEventListener("pointerdown", () => owed && tell(owed));
  document.addEventListener("keydown", () => owed && tell(owed));

  const choices = document.getElementById("danger-alarm");
  if (!choices) return;
  const [loud, note] = choices.querySelectorAll("input");
  const blocked = choices.querySelector("[data-blocked]");
  const show = () => {
    loud.checked = wanted();
    note.checked = allowed();
    note.disabled = !("Notification" in window);
    blocked.hidden = "Notification" in window && Notification.permission !== "denied";
  };
  loud.addEventListener("change", () => localStorage.setItem("danger-sound", loud.checked ? "on" : "off"));
  note.addEventListener("change", async () => {
    localStorage.setItem("danger-note", note.checked ? "on" : "off");
    if (note.checked && Notification.permission === "default") await Notification.requestPermission();
    show();
  });
  choices.querySelector("button").addEventListener("click", ring);
  show();
})();
