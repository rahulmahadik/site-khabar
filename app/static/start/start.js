// The start page: a made-up call that plays by itself, sound only when it is pressed, and nothing that moves for people who asked for calm.
const play = document.getElementById("play");
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const STEPS = [400, 3300, 4000, 4700, 5900, 7300, 8100], AGAIN = 13500;
// The same steps at the moments of the recording.
const HEARD = [500, 2600, 4300, 6400, 7700, 9100, 9950];
document.documentElement.classList.add("scripted");

const words = play.querySelector("[data-words]");
const read = document.createElement("span");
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

let timers = [], sound = null, inSight = false;
const later = (what, wait) => timers.push(setTimeout(what, wait));

function begin(steps = STEPS, aWord = 210) {
  clear();
  play.classList.add("playing");
  steps.forEach((wait, at) => later(() => play.querySelectorAll(`[data-at="${at + 1}"]`).forEach((one) => one.classList.add("on")), wait));
  words.querySelectorAll(".word").forEach((word, at) => later(() => word.classList.add("on"), 550 + at * aWord));
  if (steps === STEPS) later(begin, AGAIN);
}

function clear() {
  timers.forEach(clearTimeout);
  timers = [];
  play.classList.remove("playing");
  play.querySelectorAll(".on").forEach((one) => one.classList.remove("on"));
}

const rest = () => (inSight && !calm.matches ? begin() : clear());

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

const button = play.querySelector("[data-sound]");
button.hidden = false;
button.addEventListener("click", () => {
  if (sound?.src.includes("call")) { quiet(); return rest(); }
  hear(button.dataset.sound, () => later(rest, 3000));
  if (!calm.matches) begin(HEARD, 400);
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

// Nothing moves where nobody looks.
new IntersectionObserver(([entry]) => {
  inSight = entry.isIntersecting;
  if (!sound) rest();
}).observe(play);
calm.addEventListener("change", rest);
const once = (part, name, options) => new IntersectionObserver(([entry], watch) => {
  if (!entry.isIntersecting) return;
  part.classList.add(name);
  watch.disconnect();
}, options).observe(part);
once(document.querySelector("[data-wall]"), "seen", { threshold: .35 });
once(document.querySelector(".tongues"), "near", { rootMargin: "400px" });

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
