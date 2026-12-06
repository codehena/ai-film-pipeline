// Geter Studio page: a small "shot player" that plays a still like the film does
// (the film's own Ken Burns numbers + narration + subtitles), the film strip,
// and the live BYOK studio form.
"use strict";

// The YouTube link of the full film. Leave empty to hide the "Watch" button.
const FILM_URL = "https://youtube.com/shorts/QUpR2UOz3KM";

const MOTION_LABELS = {
  "push-in": "Slow push-in",
  "pull-back": "Slow pull-back",
  "pan left to right": "Pan left → right",
  "pan right to left": "Pan right → left",
  "static": "Still (a breath of movement)",
};
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
const $ = (sel, root = document) => root.querySelector(sel);

// ---------------------------------------------------------------- shot player
// Mirrors pipeline/render.py: `zoom` 1.0 = the whole crop window, `drift` = the
// horizontal centre of the view (0-1 of the window), clamped so no edge shows.
function frameTransform(zoom, drift) {
  const half = 0.5 / zoom;
  const d = Math.min(Math.max(drift, half), 1 - half);
  return `scale(${zoom}) translateX(${((0.5 - d) * 100).toFixed(3)}%)`;
}

function makePlayer(root, { label = "" } = {}) {
  root.innerHTML = `
    <div class="screen">
      <img alt="">
      <div class="subs"><span class="am"></span><span class="en"></span></div>
      <button class="play" type="button" aria-label="Play shot">
        <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M7 4.5v15l13-7.5z"/></svg>
      </button>
    </div>
    <div class="bar"><i></i></div>
    <div class="controls">
      <span class="label"></span>
      <div class="seg" role="group" aria-label="Aspect ratio">
        <button type="button" data-r="16:9" aria-pressed="true">16:9</button>
        <button type="button" data-r="9:16" aria-pressed="false">9:16</button>
      </div>
    </div>`;
  root.dataset.ratio = "16:9";
  const img = $("img", root), subs = $(".subs", root), playBtn = $(".play", root);
  const bar = $(".bar i", root), labelEl = $(".label", root);
  const audio = new Audio();
  audio.preload = "metadata";
  const bed = new Audio();                    // the mood music, quietly under the voice
  const BED_VOLUME = 0.22;
  let shot = null, anim = null, raf = 0, run = 0;

  root.querySelectorAll(".seg button").forEach(b => b.addEventListener("click", () => {
    root.dataset.ratio = b.dataset.r;
    root.querySelectorAll(".seg button").forEach(x => x.setAttribute("aria-pressed", x === b));
  }));

  function setLabel(text) { labelEl.textContent = text; }
  setLabel(label);

  function stop() {
    run++;
    if (anim) anim.cancel();
    anim = null;
    audio.pause();
    bed.pause();
    cancelAnimationFrame(raf);
    subs.classList.remove("on");
    playBtn.hidden = false;
  }

  function load(s) {
    stop();
    shot = s;
    img.src = s.image;
    img.alt = s.subtitle || "AI keyframe";
    $(".am", subs).textContent = s.text || "";
    $(".en", subs).textContent = s.subtitle || "";
    img.style.transform = frameTransform(s.move.zoom[0], s.move.drift[0]);
    bar.style.width = "0";
    if (s.label) setLabel(s.label);
  }

  // Plays the loaded shot; resolves true when it finished, false if stopped or blocked.
  async function play() {
    if (!shot) return false;
    stop();
    const mine = run;
    playBtn.hidden = true;
    audio.src = shot.audio;
    audio.currentTime = 0;
    try {
      await audio.play();                       // browsers may block sound without a click
    } catch {
      if (mine === run) playBtn.hidden = false;
      return false;
    }
    if (mine !== run) return false;
    if (shot.music) {
      bed.src = shot.music; bed.currentTime = 0; bed.volume = BED_VOLUME;
      bed.play().catch(() => {});
    }
    if (!isFinite(audio.duration)) await new Promise(r => audio.addEventListener("loadedmetadata", r, { once: true }));
    const seconds = Math.max(audio.duration + 0.8, 3.5);   // a beat after the voice, like the film
    const { zoom, drift } = shot.move;
    const frames = reduceMotion
      ? [{ transform: frameTransform(zoom[0], drift[0]) }, { transform: frameTransform(zoom[0], drift[0]) }]
      : [{ transform: frameTransform(zoom[0], drift[0]) }, { transform: frameTransform(zoom[1], drift[1]) }];
    anim = img.animate(frames, { duration: seconds * 1000, easing: "linear", fill: "forwards" });
    subs.classList.add("on");
    const tick = () => {
      if (!anim) return;
      bar.style.width = `${Math.min(100, (anim.currentTime / (seconds * 1000)) * 100)}%`;
      if (shot.music) bed.volume = BED_VOLUME * Math.max(0, Math.min(1, (seconds * 1000 - anim.currentTime) / 1500));
      raf = requestAnimationFrame(tick);
    };
    tick();
    try { await anim.finished; } catch { return false; }   // cancelled
    if (mine !== run) return false;
    cancelAnimationFrame(raf);
    bed.pause();
    bar.style.width = "100%";
    subs.classList.remove("on");
    playBtn.hidden = false;
    return true;
  }

  playBtn.addEventListener("click", () => { root.dispatchEvent(new CustomEvent("userplay")); play(); });
  return { load, play, stop, setLabel, el: root };
}

// ---------------------------------------------------------------- film + strip
const hero = makePlayer($("#hero-player"));
const studio = makePlayer($("#studio-player"), { label: "Your shot appears here" });
let film = null;

function asShot(s) {
  return { image: s.still_url, audio: s.audio_url, move: s.move, text: s.text,
           subtitle: s.subtitle, label: `Shot ${s.id.slice(1)} of 10 · ${s.motion_prompt}` };
}

function markCard(id) {
  document.querySelectorAll(".card").forEach(c => c.setAttribute("aria-current", c.dataset.id === id));
}

let playingAll = false;
const playAllBtn = $("#play-all");
async function playAll() {
  if (playingAll) { playingAll = false; hero.stop(); playAllBtn.textContent = "▶ Play all 10 shots"; return; }
  playingAll = true;
  playAllBtn.textContent = "■ Stop";
  $("#hero-player").scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "center" });
  for (const s of film.shots) {
    if (!playingAll) break;
    markCard(s.id);
    hero.load(asShot(s));
    const done = await hero.play();
    if (!done) break;
  }
  playingAll = false;
  playAllBtn.textContent = "▶ Play all 10 shots";
}
$("#hero-player").addEventListener("userplay", () => { playingAll = false; playAllBtn.textContent = "▶ Play all 10 shots"; });

function motionFor(prompt) {          // the same words pipeline/render.py looks for
  const m = prompt.toLowerCase();
  if (m.includes("pull-back") || m.includes("pull back") || m.includes("zoom out")) return "pull-back";
  if (m.includes("left to right") || (m.includes("pan right") && !m.includes("right to left"))) return "pan left to right";
  if (m.includes("right to left") || m.includes("pan left")) return "pan right to left";
  if (m.includes("static")) return "static";
  return "push-in";
}

function buildFilm(data) {
  film = data;
  const strip = $("#strip");
  strip.replaceChildren(...data.shots.map(s => {
    const card = document.createElement("button");
    card.type = "button";
    card.className = "card";
    card.dataset.id = s.id;
    card.innerHTML = `<img loading="lazy" alt=""><div><b></b><p></p></div>`;
    $("img", card).src = s.still_url;
    $("img", card).alt = s.subtitle;
    $("b", card).textContent = `SHOT ${s.id.slice(1)}`;
    $("p", card).textContent = s.subtitle;
    card.addEventListener("click", () => {
      playingAll = false; playAllBtn.textContent = "▶ Play all 10 shots";
      markCard(s.id);
      hero.load(asShot(s));
      $("#hero-player").scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "center" });
      hero.play();
    });
    return card;
  }));
  hero.load(asShot(data.shots[0]));
  markCard(data.shots[0].id);
  playAllBtn.addEventListener("click", playAll);

  // studio: camera choices and "start from a line of the film"
  const sel = $("#motion");
  sel.replaceChildren(...Object.keys(data.motions).map(k => new Option(MOTION_LABELS[k] || k, k)));
  sel.value = "push-in";
  const moodSel = $("#mood");
  moodSel.append(...data.moods.map(m => new Option(`${m.id[0].toUpperCase() + m.id.slice(1)} ${m.version}`, m.url)));
  if (data.moods.length) moodSel.value = data.moods[0].url;   // nostalgic 1, the film's own mood
  $("#examples").replaceChildren(...data.shots.map(s => {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "chip";
    chip.textContent = `${s.id.slice(1)} · ${s.subtitle.split(/[,;.]/)[0].slice(0, 34)}`;
    chip.title = s.subtitle;
    chip.addEventListener("click", () => {
      $("#image_prompt").value = s.image_prompt.slice(0, 400);
      $("#narration_text").value = s.text.slice(0, 300);
      $("#subtitle").value = s.subtitle.slice(0, 200);
      sel.value = motionFor(s.motion_prompt);
      document.querySelectorAll(".chip").forEach(c => c.setAttribute("aria-pressed", c === chip));
    });
    return chip;
  }));
}

// ---------------------------------------------------------------- studio form
const form = $("#shot-form"), makeBtn = $("#make"), statusEl = $("#status");
function setStatus(text, isError = false) {
  statusEl.textContent = text;
  statusEl.classList.toggle("err", isError);
}

function errorText(res, data) {
  if (res.status === 422 && Array.isArray(data.detail)) {
    return "Please check: " + data.detail.map(d => `${d.loc[d.loc.length - 1].replaceAll("_", " ")}: ${d.msg}`).join("; ");
  }
  if (typeof data.detail === "string") return data.detail;
  return `Something went wrong (HTTP ${res.status}).`;
}

function showLog(rows) {
  const table = $("#log"), body = $("tbody", table);
  body.replaceChildren(...rows.map(r => {
    const tr = document.createElement("tr");
    const tag = document.createElement("span");
    tag.className = `tag ${r.status}`;
    tag.textContent = r.status;
    tr.append(Object.assign(document.createElement("td"), { textContent: r.stage }));
    const td = document.createElement("td"); td.append(tag); tr.append(td);
    tr.append(Object.assign(document.createElement("td"), { textContent: r.latency_s.toFixed(1) }));
    return tr;
  }));
  table.hidden = false;
  const allCached = rows.length && rows.every(r => r.status === "cache_hit");
  const explain = $("#explain");
  explain.textContent = allCached
    ? "Cache hit: the same picture and line were made before, so no model was called and it cost nothing. Change one word and only that piece is remade."
    : "Made fresh by the models. Press “Make this shot” again without changing anything: the cache will answer instantly.";
  explain.hidden = false;
}

form.addEventListener("submit", async e => {
  e.preventDefault();
  const f = new FormData(form);
  const body = {};
  for (const k of ["image_prompt", "narration_text", "gemini_api_key", "cloudflare_account_id", "cloudflare_api_token"]) {
    body[k] = String(f.get(k) || "").trim();
  }
  makeBtn.disabled = true;
  const started = Date.now();
  const timer = setInterval(() => {
    const s = Math.round((Date.now() - started) / 1000);
    setStatus(`Working… ${s} s. A new shot takes 20–40 s; the first visit can add up to a minute while the free server wakes up.`);
  }, 500);
  try {
    const res = await fetch("/api/shot", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) { setStatus(errorText(res, data), true); return; }
    studio.load({
      image: data.image_url, audio: data.audio_url,
      move: film.motions[f.get("motion")] || film.motions["push-in"],
      text: body.narration_text, subtitle: String(f.get("subtitle") || "").trim(),
      music: f.get("mood") || null,
      label: `Your shot · ${MOTION_LABELS[f.get("motion")] || ""}${f.get("mood") ? " · " + $("#mood").selectedOptions[0].text + " music" : ""}`,
    });
    showLog(data.log);
    setStatus(`Done in ${data.seconds.toFixed(1)} s. Press play if it doesn't start by itself.`);
    $("#studio-player").scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "nearest" });
    studio.play();
  } catch {
    setStatus("Couldn't reach the server. Check your connection and try again.", true);
  } finally {
    clearInterval(timer);
    makeBtn.disabled = false;
  }
});

// ---------------------------------------------------------------- start
if (FILM_URL) { const w = $("#watch"); w.href = FILM_URL; w.hidden = false; }
fetch("/api/film").then(r => r.json()).then(buildFilm).catch(() => setStatus("Couldn't load the film data.", true));
