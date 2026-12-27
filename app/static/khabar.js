// Reads the lines of the news aloud, one after the other, and marks the one that is heard. Nothing is spoken before a tap.
(() => {
  const button = document.querySelector("[data-read-news]");
  if (!button) return;
  const problem = document.getElementById("no-sound");
  const audio = new Audio();
  const [start, stop] = button.children;
  // Counts the taps, so that an old round never goes on beside a new one.
  let round = 0;
  let marked = null;

  const mark = (line) => {
    marked?.classList.remove("news-heard");
    marked = line;
    line?.classList.add("news-heard");
    line?.scrollIntoView({ block: "nearest" });
  };
  const show = (isOn) => {
    start.className = isOn ? "hidden" : "contents";
    stop.className = isOn ? "contents" : "hidden";
  };
  const end = () => {
    round += 1;
    audio.pause();
    mark(null);
    show(false);
  };
  const play = (address) =>
    new Promise((done, failed) => {
      audio.onended = done;
      audio.onerror = failed;
      audio.src = address;
      audio.play().catch(failed);
    });

  button.addEventListener("click", async () => {
    if (marked) return end();
    const mine = (round += 1);
    problem.hidden = true;
    show(true);
    const lines = [...document.querySelectorAll("[data-sound]")];
    let next = null;
    let missed = 0;
    try {
      for (const [at, line] of lines.entries()) {
        mark(line);
        // The line after this one is made ready while this one is heard, and never asked for twice at once.
        await next;
        if (mine !== round) return;
        const heard = play(line.dataset.sound);
        const after = lines[at + 1];
        const failing = heard.then(() => false, () => true);
        const playing = new Promise((done) => audio.addEventListener("playing", done, { once: true }));
        next = after && Promise.race([playing, failing]).then(() => fetch(after.dataset.sound)).catch(() => null);
        // One line can be gone when the news has changed. Two in a row mean that there is no voice.
        let failed = await failing;
        if (mine !== round) return;
        const unheard = failed && line.closest("li")?.querySelector("[data-unheard]");
        if (unheard) {
          // A danger is never left out without a word: it is written beside it, and said if there is still a voice.
          unheard.hidden = false;
          failed = await play(unheard.dataset.unheard).then(() => false, () => true);
          if (mine !== round) return;
        }
        missed = failed ? missed + 1 : 0;
        if (missed === 2 || missed === lines.length) throw new Error("No voice");
      }
      end();
    } catch {
      if (mine !== round) return;
      end();
      problem.hidden = false;
    }
  });
  addEventListener("pagehide", end);
})();
