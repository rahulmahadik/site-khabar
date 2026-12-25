(() => {
  const MAX_SECONDS = 28;
  let recorder = null;
  let timer = null;
  let player = null;
  let sentAt = 0;
  let sentAgain = false;
  let heard = null;
  // Fetched while the line works, so they can still be played when it does not.
  const ready = new Map();

  const form = () => document.getElementById("talk");
  const part = (name) => form().querySelector(`[data-${name}]`);
  const status = (key) => (part("status").textContent = part(`say-${key}`).textContent);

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

  const playReady = (address) => play(ready.has(address) ? [ready.get(address)] : []);

  async function play(clips) {
    stopPlaying();
    for (const clip of clips) {
      const audio = new Audio(clip);
      player = audio;
      try {
        await audio.play();
      } catch {
        return;
      }
      await new Promise((done) => (audio.onended = audio.onpause = audio.onerror = done));
      if (player !== audio) return;
    }
  }

  async function record() {
    stopPlaying();
    const talk = form();
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      status("allow");
      return;
    }
    const pieces = [];
    recorder = new MediaRecorder(stream);
    recorder.ondataavailable = (event) => pieces.push(event.data);
    recorder.onstop = () => {
      clearTimeout(timer);
      stream.getTracks().forEach((track) => track.stop());
      const type = recorder.mimeType;
      recorder = null;
      if (talk !== form()) return;
      part("mic").classList.remove("animate-ring");
      const files = new DataTransfer();
      files.items.add(new File(pieces, "speech", { type }));
      talk.elements.audio.files = files.files;
      if (talk.elements.words) talk.elements.words.value = "";
      start();
    };
    recorder.start();
    timer = setTimeout(() => recorder?.stop(), MAX_SECONDS * 1000);
    part("mic").classList.add("animate-ring");
    status("listening");
  }

  function start() {
    form().elements.turn_id.value = crypto.randomUUID();
    sentAgain = false;
    send();
  }

  function sendWords(words) {
    if (recorder || part("mic").disabled || !words.trim()) return;
    stopPlaying();
    form().elements.audio.value = "";
    form().elements.words.value = words;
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
      send();
    }
    if (event.target.closest("[data-mic]")) recorder ? recorder.stop() : record();
    const ready = event.target.closest("[data-say]");
    if (ready) sendWords(ready.dataset.say);
    if (event.target.closest("[data-send]")) sendWords(form().elements.words.value);
  });

  document.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.target.name !== "words") return;
    event.preventDefault();
    sendWords(event.target.value);
  });

  document.addEventListener("htmx:beforeRequest", (event) => {
    if (event.target.id === "caller") {
      stopPlaying();
      if (recorder) recorder.stop();
    }
  });

  setInterval(() => {
    const clock = document.querySelector("[data-timer]");
    if (!clock || clock.dataset.stopped) return;
    const seconds = Number(clock.dataset.seconds || 0) + 1;
    clock.dataset.seconds = seconds;
    clock.textContent = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  }, 1000);

  document.addEventListener("htmx:afterSwap", () => {
    const log = document.getElementById("log");
    if (!log) return;
    log.scrollTop = log.scrollHeight;
    const reply = lastReply();
    if (!reply) {
      part("mic").disabled = false;
      return status("ready");
    }
    // The page can report one reply twice, because the record beside it is swapped too.
    if (reply === heard) return;
    heard = reply;
    const ended = "ended" in reply.dataset;
    const clips = JSON.parse(reply.dataset.clips);
    part("mic").disabled = ended;
    const clock = document.querySelector("[data-timer]");
    if (ended && clock) clock.dataset.stopped = "yes";
    status(ended ? "ended" : "limit" in reply.dataset ? "limit" : clips.length ? "ready" : "silent");
    if (form().elements.words) form().elements.words.value = "";
    if (clips.length) play(clips.map((clip) => `data:audio/${clip.startsWith("UklG") ? "wav" : "mpeg"};base64,${clip}`));
    else playReady(reply.dataset.noVoice);
    keepReady(reply);
  });

  function failed(reason) {
    const talk = form();
    if (!talk) return;
    // A short break in the network heals by itself, so the first quick failure is sent again quietly.
    if (!sentAgain && Date.now() - sentAt < 5000) {
      sentAgain = true;
      setTimeout(() => talk === form() && send(), 1500);
      return;
    }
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
