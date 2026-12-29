// The start page: two scenes that play by themselves, sound only when it is pressed, and nothing that moves for people who asked for calm.
const calm = matchMedia("(prefers-reduced-motion: reduce)");
document.documentElement.classList.add("scripted");

let sound = null;

// One scene: its parts come one after the other, at the moments that stand in the page.
function scene(play) {
  const steps = JSON.parse(play.dataset.play), again = Number(play.dataset.again);
  const words = play.querySelector("[data-words]"), read = document.createElement("span");
  read.className = "only-read";
  read.textContent = words.textContent;
  words.replaceChildren(...words.textContent.split(" ").flatMap((word) => {
    const one = document.createElement("span");
    one.className = "word";
    one.textContent = word;
    return [one, " "];
  }));
  words.setAttribute("aria-hidden", "true");
  words.after(read);

  let timers = [], inSight = false;
  const later = (what, wait) => timers.push(setTimeout(what, wait));

  function clear() {
    timers.forEach(clearTimeout);
    timers = [];
    play.classList.remove("playing");
    play.querySelectorAll(".on").forEach((one) => one.classList.remove("on"));
  }

  function begin(at = steps, aWord = 210) {
    clear();
    play.classList.add("playing");
    at.forEach((wait, n) => later(() => play.querySelectorAll(`[data-at="${n + 1}"]`).forEach((one) => one.classList.add("on")), wait));
    words.querySelectorAll(".word").forEach((word, n) => later(() => word.classList.add("on"), 550 + n * aWord));
    if (at === steps) later(begin, again);
  }

  const rest = () => (inSight && !calm.matches ? begin() : clear());
  // Nothing moves where nobody looks.
  new IntersectionObserver(([entry]) => {
    inSight = entry.isIntersecting;
    if (!sound) rest();
  }).observe(play);
  calm.addEventListener("change", rest);
  return { begin, rest, later };
}

document.querySelectorAll(".round[data-play]").forEach(scene);
const call = document.querySelector(".call[data-play]"), called = scene(call);

function quiet() {
  const was = sound;
  sound = null;
  was?.pause();
  document.querySelectorAll("[data-hear].on").forEach((one) => one.classList.remove("on"));
}

// One sound at a time. The second press on the same thing stops it.
async function hear(address, ended) {
  quiet();
  const mine = (sound = new Audio(address));
  mine.onended = () => { if (sound === mine) { sound = null; ended(); } };
  try { await mine.play(); } catch { if (sound === mine) { sound = null; ended(); } }
}

const button = call.querySelector("[data-sound]");
button.hidden = false;
button.addEventListener("click", () => {
  if (sound?.src.includes("/call.mp3")) { quiet(); return called.rest(); }
  hear(button.dataset.sound, () => called.later(called.rest, 3000));
  // The same steps at the moments of the recording.
  if (!calm.matches) called.begin(JSON.parse(call.dataset.heard), 400);
});

const spoken = document.getElementById("spoken");
document.querySelectorAll("[data-hear]").forEach((chip) => chip.addEventListener("click", (event) => {
  event.preventDefault();
  if (chip.classList.contains("on")) return quiet();
  hear(chip.href, () => chip.classList.remove("on"));
  chip.classList.add("on");
  spoken.textContent = chip.nextElementSibling.textContent;
  spoken.lang = chip.lang;
  spoken.hidden = false;
}));

document.querySelector("[data-clip]").addEventListener("click", (event) => {
  event.preventDefault();
  quiet();
  const clip = Object.assign(document.createElement("video"), { src: event.currentTarget.href, controls: true, playsInline: true, autoplay: true });
  const frame = document.createElement("div");
  frame.className = "clip";
  frame.append(clip);
  event.currentTarget.replaceWith(frame);
  clip.focus();
});

const once = (part, name, options) => new IntersectionObserver(([entry], watch) => {
  if (!entry.isIntersecting) return;
  part.classList.add(name);
  watch.disconnect();
}, options).observe(part);
once(document.querySelector("[data-wall]"), "seen", { threshold: .35 });
// The letters of the languages can make their part higher. They load while it is still below, or what is read would move.
const tongues = document.querySelector(".tongues");
addEventListener("scroll", () => tongues.classList.add("near"), { once: true });

// With Back the page opens where it was left. That place is only right once the letters of the languages have loaded again.
addEventListener("pagehide", () => history.replaceState({ ...history.state, y: scrollY }, ""));
if (performance.getEntriesByType("navigation")[0]?.type === "back_forward" && history.state?.y > 0) {
  let isTheirs = false;
  for (const type of ["touchstart", "pointerdown", "wheel", "keydown"]) addEventListener(type, () => (isTheirs = true), { once: true, passive: true });
  const goBack = () => isTheirs || scrollTo({ top: history.state.y, behavior: "instant" });
  tongues.classList.add("near");
  goBack();
  addEventListener("load", () => document.fonts.ready.then(goBack));
}

// A link that takes longer than half a second says that it is opening.
document.addEventListener("click", (event) => {
  const link = event.target.closest("a[data-opening]");
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const label = link.querySelector("[data-label]"), before = label.textContent;
  const timer = setTimeout(() => {
    label.textContent = link.dataset.opening;
    link.setAttribute("aria-busy", "true");
  }, 500);
  addEventListener("pagehide", () => {
    clearTimeout(timer);
    quiet();
    label.textContent = before;
    link.removeAttribute("aria-busy");
  }, { once: true });
});
