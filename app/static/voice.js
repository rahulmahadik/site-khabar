(() => {
  // Sarvam hears up to 30 seconds at a time, so a longer recording is cut into parts, in a pause where it can be.
  const PART_SECONDS = 28;
  const PAUSE_AFTER = 20;
  const MAX_SECONDS = 120;
  const QUIET_CHECKS = 3;
  const BITS_A_SECOND = 48000;
  // The loudest moment has to reach this, 45 decibels below full. From silence the model could make up a yes.
  const SOFTEST = 10 ** (-45 / 20);
  let recording = null;
  let player = null;
  let sentAt = 0;
  let sentAgain = false;
  let sentWords = "";
  let heard = null;
  // Sounds that say that something went wrong. They are fetched early, so they can be played when the agent does not answer.
  const ready = new Map();

  const form = () => document.getElementById("talk");
  const part = (name) => form().querySelector(`[data-${name}]`);
  const status = (key) => {
    const log = document.getElementById("log");
    const isAtTheEnd = log && log.scrollHeight - log.scrollTop - log.clientHeight < 4;
    form().dataset.state = key;
    part("status").textContent = part(`say-${key}`).textContent;
    // Longer words make the talk above smaller, and its last line stays in sight.
    if (isAtTheEnd) log.scrollTop = log.scrollHeight;
  };

  function stopPlaying() {
    if (player) player.pause();
    player = null;
  }

  const lastReply = () => [...document.querySelectorAll("#log [data-clips]")].at(-1);

  async function keepReady(reply) {
    for (const address of [reply.dataset.tryAgain, reply.dataset.noVoice]) {
      if (!address || ready.has(address)) continue;
      try {
        const response = await fetch(address);
        if (!response.ok) continue;
        const reader = new FileReader();
        reader.onload = () => ready.set(address, reader.result);
        reader.readAsDataURL(new Blob([await response.arrayBuffer()], { type: "audio/mpeg" }));
      } catch {
        // The words are on the screen as well.
      }
    }
  }

  const clipsOf = (reply) =>
    JSON.parse(reply.dataset.clips).map((clip) => `data:audio/${clip.startsWith("UklG") ? "wav" : "mpeg"};base64,${clip}`);

  async function speak(reply, then) {
    status("ended" in reply.dataset ? "ended" : "speaking");
    await play(clipsOf(reply));
    if (form()?.dataset.state === "speaking" && reply === lastReply() && (!player || player.paused)) status(then);
  }

  const playReady = (address) => play(ready.has(address) ? [ready.get(address)] : []);

  async function play(clips) {
    stopPlaying();
    for (const clip of clips) {
      const audio = new Audio(clip);
      player = audio;
      try {
        await audio.play();
      } catch {
        if (player === audio) player = null;
        return;
      }
      await new Promise((done) => (audio.onended = audio.onpause = audio.onerror = done));
      if (player !== audio) return;
    }
  }

  function recordPart(stream) {
    const recorder = new MediaRecorder(stream, { audioBitsPerSecond: BITS_A_SECOND });
    const pieces = [];
    recorder.ondataavailable = (event) => pieces.push(event.data);
    const file = new Promise((done) => {
      recorder.onstop = () => done(new File(pieces, "speech", { type: recorder.mimeType }));
    });
    recorder.start();
    return { file, stop: () => recorder.stop() };
  }

  async function record() {
    stopPlaying();
    const talk = form();
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (problem) {
      const missing = problem.name === "NotFoundError";
      part("blocked").hidden = missing || !window.isSecureContext;
      status(!window.isSecureContext ? "insecure" : missing ? "none" : "allow");
      return;
    }
    part("blocked").hidden = true;
    const context = new AudioContext();
    const meter = context.createAnalyser();
    meter.fftSize = 8192;
    context.createMediaStreamSource(stream).connect(meter);
    const sound = new Float32Array(meter.fftSize);
    const parts = [recordPart(stream)];
    const began = Date.now();
    let partBegan = began;
    let usual = 0;
    let quiet = 0;
    let loudest = 0;
    const listen = () => {
      meter.getFloatTimeDomainData(sound);
      loudest = sound.reduce((most, value) => Math.max(most, Math.abs(value)), loudest);
    };
    const timer = setInterval(() => {
      const now = Date.now();
      if (now - began >= MAX_SECONDS * 1000) return finish();
      listen();
      const level = Math.sqrt(sound.reduce((sum, value) => sum + value * value, 0) / sound.length);
      usual = usual ? usual * 0.98 + level * 0.02 : level;
      quiet = level < usual / 3 ? quiet + 1 : 0;
      const seconds = (now - partBegan) / 1000;
      if (seconds < PART_SECONDS && (seconds < PAUSE_AFTER || quiet < QUIET_CHECKS)) return;
      // The next part starts before this one ends, so no word is lost between them.
      parts.push(recordPart(stream));
      parts.at(-2).stop();
      partBegan = now;
    }, 100);

    function close() {
      clearInterval(timer);
      stream.getTracks().forEach((track) => track.stop());
      context.close();
      recording = null;
    }

    async function finish() {
      part("mic").disabled = true;
      clearInterval(timer);
      listen();
      // A meter that never ran says nothing about the voice.
      const heardNobody = context.state === "running" && loudest < SOFTEST;
      parts.at(-1).stop();
      const files = new DataTransfer();
      for (const file of await Promise.all(parts.map((one) => one.file))) files.items.add(file);
      close();
      if (talk !== form()) return;
      if (heardNobody) {
        part("mic").disabled = false;
        status("unheard");
        part("status").textContent = lastReply()?.dataset.unheard || part("status").textContent;
        return;
      }
      talk.elements.audio.files = files.files;
      if (talk.elements.words) talk.elements.words.value = "";
      start();
    }

    recording = { finish, close };
    status("listening");
  }

  function start() {
    form().elements.turn_id.value = crypto.randomUUID();
    sentAgain = false;
    sentWords = form().elements.words?.value ?? "";
    send();
  }

  // Someone may write the next sentence while the agent thinks.
  function emptyBox() {
    const box = form().elements.words;
    if (box && box.value === sentWords) box.value = "";
  }

  // What was said is on the screen at once, with three dots until the agent answers.
  function showWaiting(words) {
    const waiting = document.querySelector("template[data-waiting]");
    const log = document.getElementById("log");
    if (!waiting || !log) return;
    const both = waiting.content.cloneNode(true);
    both.firstElementChild.textContent = words;
    log.append(both);
    log.scrollTop = log.scrollHeight;
  }

  const stopWaiting = () => document.querySelectorAll("[data-pending]").forEach((one) => one.remove());

  function sendWords(words) {
    if (part("mic").disabled || !words.trim()) return;
    // A ready sentence takes the place of what was being recorded.
    if (recording) recording.close();
    stopPlaying();
    form().elements.audio.value = "";
    form().elements.words.value = words;
    showWaiting(words);
    start();
  }

  // The turn id stays the same when sending again, so nothing is saved twice.
  function send() {
    part("mic").disabled = true;
    part("retry").hidden = true;
    status("working");
    sentAt = Date.now();
    htmx.trigger(form(), "submit");
  }

  document.addEventListener("click", (event) => {
    if (event.target.closest("[data-retry]")) {
      stopPlaying();
      const words = form().elements.words?.value ?? "";
      // A recording goes again as it was, and the words stay in the box for the next turn.
      if (words.trim() && words !== sentWords && !form().elements.audio.files.length) sendWords(words);
      else send();
    }
    if (event.target.closest("[data-replay]") && !recording) speak(lastReply(), part("mic").disabled ? "ended" : "ready");
    if (event.target.closest("[data-mic]")) recording ? recording.finish() : record();
    const ready = event.target.closest("[data-say]");
    if (ready) {
      event.preventDefault();
      sendWords(ready.dataset.say);
    }
    if (event.target.closest("[data-send]")) sendWords(form().elements.words.value);
  });

  document.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.target.name !== "words") return;
    event.preventDefault();
    sendWords(event.target.value);
  });

  // The box can have newer words by now, but the turn id belongs to the ones that were sent.
  document.addEventListener("htmx:configRequest", (event) => {
    if (event.target.id === "talk" && form().elements.words) event.detail.parameters.words = sentWords;
  });

  document.addEventListener("htmx:beforeRequest", (event) => {
    if (event.target.id === "caller") {
      stopPlaying();
      if (recording) recording.finish();
    }
  });

  setInterval(() => {
    const clock = document.querySelector("[data-timer]");
    if (!clock || clock.dataset.stopped) return;
    const seconds = Number(clock.dataset.seconds || 0) + 1;
    clock.dataset.seconds = seconds;
    clock.textContent = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  }, 1000);

  // A call can already be on the page when it opens. Nothing is spoken before the first tap.
  if (form()) {
    heard = lastReply();
    status("ready");
    if (heard) keepReady(heard);
  }

  // A keyboard covers the lower part of a page and does not make it smaller. The talk takes only what can be seen.
  const inSight = window.visualViewport;
  function fit() {
    if (!inSight) return;
    const log = document.getElementById("log");
    const isAtTheEnd = log && log.scrollHeight - log.scrollTop - log.clientHeight < 4;
    const root = document.documentElement;
    // Zooming in shows less of the page as well, and must not squeeze the talk.
    const height = Math.round(inSight.height * inSight.scale);
    if (inSight.scale < 1.01) root.style.setProperty("--seen-top", `${inSight.offsetTop}px`);
    root.style.setProperty("--seen-height", `${height}px`);
    root.toggleAttribute("data-low", height < 480);
    if (isAtTheEnd) log.scrollTop = log.scrollHeight;
  }
  for (const change of ["resize", "scroll"]) inSight?.addEventListener(change, fit);
  fit();

  // Whoever leaves in the middle of a talk is asked once, so nothing they said is lost by mistake.
  const isUnfinished = () => {
    const talk = form();
    if (!talk || talk.dataset.state === "ended") return false;
    return Boolean(recording || talk.dataset.state === "working" || talk.elements.words?.value.trim() || document.querySelector("#noted:not([hidden]) :is(a, dl)"));
  };
  document.addEventListener("click", (event) => {
    const link = event.target.closest("[data-leave]");
    if (link && isUnfinished() && !confirm(link.dataset.leave)) event.preventDefault();
  });

  // A card on the start page was pressed. Opened again, the page does not say it a second time.
  document.addEventListener("DOMContentLoaded", () => {
    const first = document.querySelector("[data-say-first]")?.dataset.sayFirst;
    if (!first) return;
    history.replaceState(null, "", "/try");
    sendWords(first);
  });

  document.addEventListener("htmx:afterSwap", (event) => {
    const log = document.getElementById("log");
    if (!log) return;
    log.scrollTop = log.scrollHeight;
    const reply = lastReply();
    if (reply !== heard) stopWaiting();
    if (!reply) {
      // Another part of the page was swapped, and the answer is still on its way.
      if (event.detail.target !== log) return;
      part("mic").disabled = false;
      return status("ready");
    }
    // The page can report one reply twice, because the record beside it is swapped too.
    if (reply === heard) return;
    heard = reply;
    // Once the work is given, the page moves to the workers who got it.
    if ("saved" in reply.dataset) requestAnimationFrame(() => document.getElementById("saved")?.scrollIntoView({ behavior: "instant" }));
    const ended = "ended" in reply.dataset;
    const clips = JSON.parse(reply.dataset.clips);
    part("mic").disabled = ended;
    const clock = document.querySelector("[data-timer]");
    if (ended && clock) clock.dataset.stopped = "yes";
    if (reply.dataset.voiceAt) {
      status(ended ? "ended" : "ready");
      emptyBox();
      part("replay").hidden = true;
      keepReady(reply);
      return fetchVoice(reply, ended);
    }
    const rest = ended ? "ended" : "limit" in reply.dataset ? "limit" : clips.length || "read" in reply.dataset ? "ready" : "silent";
    status(rest);
    if (rest !== "limit") emptyBox();
    if (part("replay")) part("replay").hidden = !clips.length;
    if (clips.length) speak(reply, rest);
    else playReady(reply.dataset.noVoice);
    keepReady(reply);
  });

  // The words are there already. Whoever answers before the voice comes is not interrupted by it.
  async function fetchVoice(reply, ended) {
    const given = new FormData();
    if ("stored" in reply.dataset) given.set("stored", "true");
    let spoken = null;
    try {
      const response = await fetch(reply.dataset.voiceAt, { method: "POST", body: given });
      if (response.ok) spoken = new DOMParser().parseFromString(await response.text(), "text/html").querySelector("[data-clips]");
    } catch {
      // Then it stays with the words on the screen.
    }
    if (!reply.isConnected) return;
    reply.dataset.clips = spoken?.dataset.clips ?? "[]";
    const line = reply.nextElementSibling;
    if (spoken?.childElementCount && line?.matches("[data-did]")) line.append(line.childElementCount ? ". " : "", ...spoken.children);
    const log = document.getElementById("log");
    if (reply === lastReply()) log.scrollTop = log.scrollHeight;
    const isQuiet = ["ready", "ended"].includes(form()?.dataset.state);
    if (reply !== lastReply() || !isQuiet) return;
    const has = reply.dataset.clips !== "[]";
    part("replay").hidden = !has;
    if (has) return speak(reply, ended ? "ended" : "ready");
    if (!ended) status("silent");
    playReady(reply.dataset.noVoice);
  }

  function failed(reason) {
    const talk = form();
    if (!talk) return;
    // A short break in the network heals by itself, so the first quick failure is sent again quietly.
    if (!sentAgain && Date.now() - sentAt < 5000) {
      sentAgain = true;
      setTimeout(() => talk === form() && send(), 1500);
      return;
    }
    stopWaiting();
    const reply = lastReply();
    if (reply) playReady(reply.dataset.tryAgain);
    status(reason);
    part("retry").hidden = false;
    part("mic").disabled = false;
  }

  document.addEventListener("htmx:responseError", (event) => {
    if (event.target.id === "talk" || event.detail.elt.id === "talk")
      failed("failed");
  });
  document.addEventListener("htmx:sendError", (event) => {
    if (event.detail.elt.id === "talk") failed("offline");
  });
  document.addEventListener("htmx:timeout", (event) => {
    if (event.detail.elt.id === "talk") failed("failed");
  });
})();
