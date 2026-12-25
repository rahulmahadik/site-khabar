(() => {
  const LONGEST_SECONDS = 15;
  const RATE = 24000;
  const form = document.getElementById("own-voice");
  const button = form.querySelector("[data-record]");
  const say = (key) =>
    (form.querySelector("[data-status]").textContent = form.querySelector(`[data-say-${key}]`).textContent);
  let recorder = null;

  // The voice service takes a plain WAV file, which browsers do not record by themselves.
  async function toWav(recording) {
    const context = new AudioContext();
    const heard = await context.decodeAudioData(await recording.arrayBuffer());
    context.close();
    const seconds = Math.min(heard.duration, LONGEST_SECONDS - 0.2);
    const offline = new OfflineAudioContext(1, Math.ceil(seconds * RATE), RATE);
    const source = offline.createBufferSource();
    source.buffer = heard;
    source.connect(offline.destination);
    source.start();
    const samples = (await offline.startRendering()).getChannelData(0);
    const file = new DataView(new ArrayBuffer(44 + samples.length * 2));
    const text = (at, words) => [...words].forEach((letter, index) => file.setUint8(at + index, letter.charCodeAt(0)));
    text(0, "RIFF");
    file.setUint32(4, 36 + samples.length * 2, true);
    text(8, "WAVEfmt ");
    file.setUint32(16, 16, true);
    file.setUint16(20, 1, true);
    file.setUint16(22, 1, true);
    file.setUint32(24, RATE, true);
    file.setUint32(28, RATE * 2, true);
    file.setUint16(32, 2, true);
    file.setUint16(34, 16, true);
    text(36, "data");
    file.setUint32(40, samples.length * 2, true);
    samples.forEach((sample, index) => file.setInt16(44 + index * 2, Math.max(-1, Math.min(1, sample)) * 32767, true));
    return new File([file], "sample.wav", { type: "audio/wav" });
  }

  async function record() {
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      say("allow");
      form.querySelector("[data-blocked]").hidden = false;
      return;
    }
    form.querySelector("[data-blocked]").hidden = true;
    const pieces = [];
    recorder = new MediaRecorder(stream);
    const timer = setTimeout(() => recorder?.stop(), LONGEST_SECONDS * 1000);
    recorder.ondataavailable = (event) => pieces.push(event.data);
    recorder.onstop = async () => {
      clearTimeout(timer);
      stream.getTracks().forEach((track) => track.stop());
      const type = recorder.mimeType;
      recorder = null;
      button.classList.remove("animate-ring");
      button.disabled = true;
      say("working");
      try {
        const files = new DataTransfer();
        files.items.add(await toWav(new Blob(pieces, { type })));
        form.elements.audio.files = files.files;
        form.submit();
      } catch {
        button.disabled = false;
        say("ready");
      }
    };
    recorder.start();
    button.classList.add("animate-ring");
    say("listening");
  }

  button.addEventListener("click", () => (recorder ? recorder.stop() : record()));
})();
