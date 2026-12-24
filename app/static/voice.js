(() => {
  const MAX_SECONDS = 28;
  let recorder = null;
  let timer = null;
  let player = null;

  const form = () => document.getElementById("talk");
  const part = (name) => form().querySelector(`[data-${name}]`);
  const status = (text) => (part("status").textContent = text);

  function stopPlaying() {
    if (player) player.pause();
    player = null;
  }

  async function play(clips) {
    stopPlaying();
    for (const clip of clips) {
      const audio = new Audio(`data:audio/wav;base64,${clip}`);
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
      status("Allow the microphone to speak");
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
      talk.elements.turn_id.value = crypto.randomUUID();
      send();
    };
    recorder.start();
    timer = setTimeout(() => recorder?.stop(), MAX_SECONDS * 1000);
    part("mic").classList.add("animate-ring");
    status("Listening. Tap to stop");
  }

  // The turn id stays the same when sending again, so nothing is saved twice.
  function send() {
    part("mic").disabled = true;
    part("retry").hidden = true;
    status("Working on it");
    htmx.trigger(form(), "submit");
  }

  document.addEventListener("click", (event) => {
    if (event.target.closest("[data-retry]")) send();
    if (event.target.closest("[data-mic]")) recorder ? recorder.stop() : record();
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
    const reply = [...log.querySelectorAll("[data-clips]")].at(-1);
    const ended = "ended" in reply.dataset;
    const clips = JSON.parse(reply.dataset.clips);
    part("mic").disabled = ended;
    const clock = document.querySelector("[data-timer]");
    if (ended && clock) clock.dataset.stopped = "yes";
    status(ended ? "Call ended" : clips.length ? "Tap to speak" : "No sound this time. Read the reply, then tap to speak");
    play(clips);
  });

  function failed(message) {
    if (!form()) return;
    status(message);
    part("retry").hidden = false;
    part("mic").disabled = false;
  }

  document.addEventListener("htmx:responseError", (event) => {
    if (event.target.id === "talk" || event.detail.elt.id === "talk")
      failed("That did not go through. Send it again");
  });
  document.addEventListener("htmx:sendError", (event) => {
    if (event.detail.elt.id === "talk") failed("No connection");
  });
})();
