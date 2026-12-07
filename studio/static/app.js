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
// Ready-made silly ideas, so a first-time visitor has something fun to press.
const FUNNY = [
  { label: "☕ The coffee goat",
    image_prompt: "a goat wearing tiny sunglasses, sipping coffee from a small cup next to a clay jebena coffee pot, very pleased with himself",
    narration_text: "This goat has had eleven cups of coffee today. He regrets nothing.",
    subtitle: "", look: "cartoon", tone: "excited", motion: "push-in", mood: "happy_1" },
  { label: "⚽ The penalty chicken",
    image_prompt: "a chicken in a tiny football kit about to take a penalty kick, the whole village watching in suspense",
    narration_text: "The whole village held its breath. This chicken had trained for this moment its entire life.",
    subtitle: "", look: "comic", tone: "dramatic", motion: "pan left to right", mood: "hopeful_2" },
  { label: "🎓 Our donkey graduated",
    image_prompt: "a proud donkey wearing a graduation cap and gown, holding a rolled diploma, a happy family cheering behind him",
    narration_text: "አህያችን ዛሬ ተመረቀ! ቤተሰቡ በሙሉ ኮርቶበታል።",
    subtitle: "Our donkey graduated today! The whole family is so proud of him.",
    look: "clay", tone: "cheerful", motion: "push-in", mood: "festive_1" },
];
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

// When each picture of a shot starts and ends, in seconds. Mirrors pipeline/beats.py
// unit_bounds: a picture lands LEAD_S before its word, never sooner than MIN_BEAT_S after
// the one before, and leaves room for the pictures still to come.
const LEAD_S = 0.15, MIN_BEAT_S = 0.8;
function pictureSpans(pictures, voiceSeconds, seconds) {
  const starts = [0];
  pictures.slice(1).forEach((p, k) => {
    const remaining = pictures.length - (k + 1);
    let t = p.at * voiceSeconds - LEAD_S;
    t = Math.max(t, starts[starts.length - 1] + MIN_BEAT_S);
    t = Math.min(t, seconds - MIN_BEAT_S * remaining);
    starts.push(t);
  });
  return starts.map((t, i) => [t, i + 1 < starts.length ? starts[i + 1] : seconds]);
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
    // A film shot may show several pictures, each from a chosen word (s.pictures, from
    // /api/film); a studio shot is one picture.
    shot = { ...s, pictures: s.pictures || [{ url: s.image, move: s.move, at: 0 }] };
    shot.pictures.slice(1).forEach(p => { new Image().src = p.url; });   // ready before their word
    img.src = shot.pictures[0].url;
    img.alt = s.subtitle || "AI keyframe";
    $(".am", subs).textContent = s.text || "";
    $(".en", subs).textContent = s.subtitle || "";
    img.style.transform = frameTransform(shot.pictures[0].move.zoom[0], shot.pictures[0].move.drift[0]);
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
    const spans = pictureSpans(shot.pictures, audio.duration, seconds);
    subs.classList.add("on");
    let spanStart = 0;
    const tick = () => {
      if (!anim) return;
      const ms = spanStart * 1000 + (anim.currentTime || 0);
      bar.style.width = `${Math.min(100, (ms / (seconds * 1000)) * 100)}%`;
      if (shot.music) bed.volume = BED_VOLUME * Math.max(0, Math.min(1, (seconds * 1000 - ms) / 1500));
      raf = requestAnimationFrame(tick);
    };
    // each picture moves its own way over its own span, as each is its own segment in the film
    for (const [i, p] of shot.pictures.entries()) {
      const [t0, t1] = spans[i];
      spanStart = t0;
      if (!img.src.endsWith(p.url)) img.src = p.url;
      const { zoom, drift } = p.move;
      const frames = reduceMotion
        ? [{ transform: frameTransform(zoom[0], drift[0]) }, { transform: frameTransform(zoom[0], drift[0]) }]
        : [{ transform: frameTransform(zoom[0], drift[0]) }, { transform: frameTransform(zoom[1], drift[1]) }];
      anim = img.animate(frames, { duration: (t1 - t0) * 1000, easing: "linear", fill: "forwards" });
      if (i === 0) tick();
      try { await anim.finished; } catch { return false; }   // cancelled
      if (mine !== run) return false;
    }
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
let lastShot = null;           // the studio shot on the player, for "Save as video"

function asShot(s) {
  return { image: s.still_url, pictures: s.pictures, audio: s.audio_url, move: s.move, text: s.text,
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
  $("#listen").disabled = !moodSel.value;
  showMeasured(data.measured);
  showExample(data.example);
  const filmIdea = s => ({
    label: `${s.id.slice(1)} · ${s.subtitle.split(/[,;.]/)[0].slice(0, 34)}`, title: s.subtitle,
    image_prompt: s.image_prompt, narration_text: s.text, subtitle: s.subtitle,
    look: "film", tone: "nostalgic", motion: motionFor(s.motion_prompt), mood: "nostalgic_1",
  });
  $("#funny").replaceChildren(...FUNNY.map(ideaChip));
  $("#examples").replaceChildren(...data.shots.map(s => ideaChip(filmIdea(s))));
}

// Fills the whole form from one example (picture, line, look, voice, camera, music).
function ideaChip(idea) {
  const chip = document.createElement("button");
  chip.type = "button";
  chip.className = "chip";
  chip.textContent = idea.label;
  chip.title = idea.title || idea.subtitle || idea.narration_text;
  chip.addEventListener("click", () => {
    $("#image_prompt").value = idea.image_prompt.slice(0, 400);
    $("#narration_text").value = idea.narration_text.slice(0, 300);
    $("#subtitle").value = (idea.subtitle || "").slice(0, 200);
    for (const k of ["look", "tone", "motion"]) $("#" + k).value = idea[k];
    const mood = film.moods.find(m => m.url.endsWith(`/${idea.mood}.mp3`));
    $("#mood").value = mood ? mood.url : "";
    document.querySelectorAll(".chip").forEach(c => c.setAttribute("aria-pressed", c === chip));
    $("#image_prompt").scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "center" });
  });
  return chip;
}

// ---------------------------------------------------------------- studio form
const form = $("#shot-form"), makeBtn = $("#make"), statusEl = $("#status");
function setStatus(text, isError = false) {
  statusEl.textContent = text;
  statusEl.classList.toggle("err", isError);
}

function errorText(res, data) {
  if (res.status === 422 && Array.isArray(data.detail)) {
    const names = { image_prompt: "Picture", narration_text: "What the voice says" };
    return data.detail.map(d => {
      const field = d.loc[d.loc.length - 1];
      const msg = d.msg.replace(/^Value error, /, "");
      return `${names[field] || field.replaceAll("_", " ")}: ${msg}`;
    }).join(" ");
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
  for (const k of ["image_prompt", "narration_text", "look", "tone",
                   "gemini_api_key", "cloudflare_account_id", "cloudflare_api_token"]) {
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
    lastShot = {
      image: data.image_url, audio: data.audio_url,
      move: film.motions[f.get("motion")] || film.motions["push-in"],
      text: body.narration_text, subtitle: String(f.get("subtitle") || "").trim(),
      music: f.get("mood") || null,
      label: `Your shot · ${MOTION_LABELS[f.get("motion")] || ""}${f.get("mood") ? " · " + $("#mood").selectedOptions[0].text + " music" : ""}`,
    };
    studio.load(lastShot);
    $("#save").hidden = false;
    $("#save-links").replaceChildren();
    $("#save-status").textContent = "";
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

// ---------------------------------------------------------------- save as video
// Records the shot in the visitor's own browser: the picture is drawn on a canvas with the
// same camera move as the player, the voice and music are mixed with Web Audio, and
// MediaRecorder writes the file. Nothing runs on the server (its free plan has 0.1 CPU).
const SIZES = { "16:9": [1280, 720], "9:16": [720, 1280] };

function pickMime() {
  if (!window.MediaRecorder) return null;
  return ["video/mp4;codecs=avc1.42E01F,mp4a.40.2", "video/mp4;codecs=avc1,mp4a.40.2", "video/mp4",
          "video/webm;codecs=vp9,opus", "video/webm;codecs=vp8,opus", "video/webm"]
    .find(t => MediaRecorder.isTypeSupported(t)) || null;
}

function wrapLines(ctx, text, maxWidth) {
  // a word wider than the frame (e.g. a pasted link) is cut into pieces that fit
  const words = text.split(/\s+/).filter(Boolean).flatMap(w => {
    if (ctx.measureText(w).width <= maxWidth) return [w];
    const parts = [];
    let part = "";
    for (const ch of w) {
      if (part && ctx.measureText(part + ch).width > maxWidth) { parts.push(part); part = ch; } else part += ch;
    }
    return part ? [...parts, part] : parts;
  });
  const lines = [];
  let line = "";
  for (const w of words) {
    const test = line ? `${line} ${w}` : w;
    if (ctx.measureText(test).width > maxWidth && line) { lines.push(line); line = w; } else line = test;
  }
  if (line) lines.push(line);
  return lines;
}

function drawFrame(ctx, img, shot, W, H, p, showSubs) {
  // the square keyframe, cropped to the frame like CSS object-fit: cover
  const S = Math.min(img.naturalWidth, img.naturalHeight);
  const winW = W >= H ? S : S * W / H, winH = W >= H ? S * H / W : S;
  const winX = (img.naturalWidth - winW) / 2, winY = (img.naturalHeight - winH) / 2;
  const z = shot.move.zoom[0] + (shot.move.zoom[1] - shot.move.zoom[0]) * p;
  const half = 0.5 / z;
  const d = Math.min(Math.max(shot.move.drift[0] + (shot.move.drift[1] - shot.move.drift[0]) * p, half), 1 - half);
  const vw = winW / z, vh = winH / z;
  ctx.drawImage(img, winX + d * winW - vw / 2, winY + (winH - vh) / 2, vw, vh, 0, 0, W, H);

  const unit = Math.min(W, H);
  if (showSubs) {
    const big = Math.round(unit * 0.05), small = Math.round(unit * 0.036), maxW = W * 0.86;
    ctx.textAlign = "center"; ctx.textBaseline = "alphabetic";
    ctx.font = `600 ${big}px "Noto Sans Ethiopic", "Atkinson Hyperlegible", sans-serif`;
    const main = wrapLines(ctx, shot.text || "", maxW);
    ctx.font = `400 ${small}px "Atkinson Hyperlegible", sans-serif`;
    const sub = wrapLines(ctx, shot.subtitle || "", maxW);
    let y = H * (W >= H ? 0.94 : 0.84) - sub.length * small * 1.3 - (main.length - 1) * big * 1.3;
    ctx.shadowColor = "rgba(0,0,0,.85)"; ctx.shadowBlur = unit * 0.02; ctx.fillStyle = "#fff";
    ctx.font = `600 ${big}px "Noto Sans Ethiopic", "Atkinson Hyperlegible", sans-serif`;
    for (const l of main) { ctx.fillText(l, W / 2, y); y += big * 1.3; }
    ctx.font = `400 ${small}px "Atkinson Hyperlegible", sans-serif`;
    for (const l of sub) { ctx.fillText(l, W / 2, y); y += small * 1.3; }
    ctx.shadowBlur = 0;
  }
  // an honest label, always on (ETHICS.md: AI content is labelled)
  ctx.font = `700 ${Math.round(unit * 0.026)}px "Atkinson Hyperlegible", sans-serif`;
  ctx.textAlign = "right"; ctx.fillStyle = "rgba(255,255,255,.8)";
  ctx.shadowColor = "rgba(0,0,0,.7)"; ctx.shadowBlur = unit * 0.01;
  ctx.fillText("Made with AI · Geter Studio", W - unit * 0.03, unit * 0.05);
  ctx.shadowBlur = 0;
}

async function recordShot(shot, ratio, onProgress) {
  const mime = pickMime();
  if (!mime) throw new Error("This browser can't record video. Try Chrome, Edge or Safari.");
  const actx = new AudioContext();            // created first, inside the click, for Safari
  if (actx.state !== "running") await actx.resume().catch(() => {});
  if (actx.state !== "running") { actx.close(); throw new Error("The browser blocked sound. Tap “Save as video” again."); }
  const [W, H] = SIZES[ratio];
  const canvas = Object.assign(document.createElement("canvas"), { width: W, height: H });
  const ctx = canvas.getContext("2d");
  const img = new Image();
  img.src = shot.image;
  const fetchAudio = url => fetch(url).then(r => r.arrayBuffer()).then(b => actx.decodeAudioData(b));
  const [voice, music] = await Promise.all([
    fetchAudio(shot.audio), shot.music ? fetchAudio(shot.music) : null, img.decode(),
    document.fonts.load('600 40px "Noto Sans Ethiopic"').catch(() => {}),
  ]);
  const seconds = Math.max(voice.duration + 0.8, 3.5);      // same length as the player
  const dest = actx.createMediaStreamDestination();
  const t0 = actx.currentTime + 0.15;
  const vsrc = actx.createBufferSource();
  vsrc.buffer = voice; vsrc.connect(dest); vsrc.start(t0);
  if (music) {
    const msrc = actx.createBufferSource(), gain = actx.createGain();
    msrc.buffer = music; msrc.loop = true;
    gain.gain.setValueAtTime(0.22, t0);
    gain.gain.setValueAtTime(0.22, t0 + Math.max(0, seconds - 1.5));
    gain.gain.linearRampToValueAtTime(0, t0 + seconds);
    msrc.connect(gain).connect(dest); msrc.start(t0); msrc.stop(t0 + seconds + 0.1);
  }
  drawFrame(ctx, img, shot, W, H, 0, false);
  const stream = new MediaStream([...canvas.captureStream(30).getVideoTracks(), ...dest.stream.getAudioTracks()]);
  const rec = new MediaRecorder(stream, { mimeType: mime, videoBitsPerSecond: 6_000_000 });
  const chunks = [];
  rec.ondataavailable = e => e.data.size && chunks.push(e.data);
  const stopped = new Promise(r => { rec.onstop = r; });
  rec.start(250);
  await new Promise(resolve => {
    const tick = () => {
      const t = actx.currentTime - t0;                // the audio clock keeps picture and sound together
      const p = Math.min(Math.max(t / seconds, 0), 1);
      drawFrame(ctx, img, shot, W, H, p, t > 0.3 && t < seconds - 0.3);
      onProgress(Math.min(Math.max(t, 0), seconds), seconds);
      if (t >= seconds) resolve(); else requestAnimationFrame(tick);
    };
    tick();
  });
  rec.stop();
  await stopped;
  stream.getTracks().forEach(tr => tr.stop());
  actx.close();
  const type = mime.split(";")[0];
  return new File(chunks, `geter-shot-${ratio.replace(":", "x")}.${type === "video/mp4" ? "mp4" : "webm"}`, { type });
}

$("#save-video").addEventListener("click", async () => {
  if (!lastShot) return;
  const btn = $("#save-video"), st = $("#save-status"), links = $("#save-links");
  const ratio = $("#studio-player").dataset.ratio || "16:9";
  btn.disabled = true; st.classList.remove("err"); links.replaceChildren();
  studio.stop();
  try {
    const file = await recordShot(lastShot, ratio, (t, total) => {
      st.textContent = `Recording your ${ratio} video… ${t.toFixed(0)} / ${total.toFixed(0)} s. Keep this tab open.`;
    });
    const url = URL.createObjectURL(file);
    const a = Object.assign(document.createElement("a"), { href: url, download: file.name, className: "btn btn-line", textContent: "⬇ Download " + file.name.split(".").pop().toUpperCase() });
    links.append(a);
    if (navigator.canShare && navigator.canShare({ files: [file] })) {
      const share = Object.assign(document.createElement("button"), { type: "button", className: "btn btn-line", textContent: "↗ Share" });
      share.addEventListener("click", () => navigator.share({ files: [file], title: "My Geter Studio shot" }).catch(() => {}));
      links.append(share);
    }
    st.textContent = `Your video is ready (${(file.size / 1e6).toFixed(1)} MB).` +
      (file.type === "video/webm" ? " This browser saves WebM; for WhatsApp, Chrome or Safari save MP4." : "");
    a.click();
  } catch (e) {
    st.textContent = e.message || "Couldn't record the video.";
    st.classList.add("err");
  } finally {
    btn.disabled = false;
  }
});

// ---------------------------------------------------------------- measured numbers
// Filled from /api/film, which computes them from runs.jsonl: nothing here is typed by hand.
function showMeasured(m) {
  if (!m || !m.pictures || !m.pictures.calls) { $("#m-source").hidden = true; return; }
  $("#m-picture").textContent = `${m.pictures.median_s} s`;
  $("#m-picture-note").textContent = `typical time for one AI picture (median of ${m.pictures.calls} calls)`;
  $("#m-hits").textContent = String(m.pictures.cache_hits);
  $("#m-source").append(` ${m.log_lines} lines so far.`);
}

// ---------------------------------------------------------------- keyless example
// A real studio result made earlier (scripts/make_example.py), so a visitor without keys
// can see what they would get. Always labelled as not live.
function showExample(ex) {
  if (!ex) return;
  const mood = film.moods.find(m => m.url.endsWith(`/${ex.mood}.mp3`));
  studio.load({ image: ex.image_url, audio: ex.audio_url, text: ex.narration_text, subtitle: ex.subtitle,
                move: film.motions[ex.motion] || film.motions["push-in"], music: mood ? mood.url : null,
                label: `Example made earlier (${ex.made_on}) · not live` });
  showLog(ex.log);
  $("#explain").textContent = "This is a real studio result, made earlier with the “coffee goat” example; " +
    "the table shows the log recorded then. Your own shot will replace it.";
}

// ---------------------------------------------------------------- music preview
// Hear a track before choosing it: the first 15 seconds, stopped by any new choice.
const preview = new Audio();
let previewTimer = 0;
function stopPreview() {
  preview.pause();
  clearTimeout(previewTimer);
  $("#listen").textContent = "▶ Listen";
  $("#listen").setAttribute("aria-pressed", "false");
}
$("#listen").addEventListener("click", () => {
  const url = $("#mood").value;
  if (!preview.paused || !url) { stopPreview(); return; }
  hero.stop(); studio.stop();
  preview.src = url;
  preview.currentTime = 0;
  preview.play().then(() => {
    $("#listen").textContent = "■ Stop";
    $("#listen").setAttribute("aria-pressed", "true");
    previewTimer = setTimeout(stopPreview, 15000);
  }).catch(stopPreview);
});
$("#mood").addEventListener("change", () => { stopPreview(); $("#listen").disabled = !$("#mood").value; });
preview.addEventListener("ended", stopPreview);

// ---------------------------------------------------------------- start
if (FILM_URL) { const w = $("#watch"); w.href = FILM_URL; w.hidden = false; }
// The free server may be waking up or restarting after a deploy: try a few times (F-31).
async function loadFilm(tries = 4) {
  for (let i = 0; i < tries; i++) {
    try {
      const r = await fetch("/api/film");
      if (r.ok) return buildFilm(await r.json());
    } catch { /* not reachable yet */ }
    if (i < tries - 1) await new Promise(res => setTimeout(res, 2000 * 2 ** i));   // 2, 4, 8 s
  }
  setStatus("Couldn't load the film data. Please refresh the page in a minute.", true);
}
loadFilm();
