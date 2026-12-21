/* Wi-Fi Check & Fix — Local Edition
   Everything runs client-side. Speed tests use Cloudflare's public endpoints.
   Router fixes go through the local Auto-Fix Agent at 127.0.0.1:8765. */
"use strict";

/* ---------- helpers ---------- */
const $ = (s, el) => (el || document).querySelector(s);
const $$ = (s, el) => Array.from((el || document).querySelectorAll(s));
const store = {
  get(k, d) { try { const v = localStorage.getItem("wifiLocal." + k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem("wifiLocal." + k, JSON.stringify(v)); } catch (e) {} }
};
const fmt = (n, d) => (n === null || n === undefined || isNaN(n)) ? "—" : Number(n).toFixed(d === undefined ? 1 : d);
const median = a => { if (!a.length) return null; const s = [...a].sort((x, y) => x - y); return s[Math.floor(s.length / 2)]; };
const sleep = ms => new Promise(r => setTimeout(r, ms));
/* Distinguish a bug in this page's code from a genuine network failure,
   so error messages never blame the user's connection for our defects. */
function isCodeError(e) {
  if (!e) return false;
  if (e instanceof ReferenceError) return true;
  const m = String(e.message || e);
  return /before initialization|is not defined|is not a function|Cannot read propert|Cannot set propert|Cannot access/.test(m);
}

/* ---------- app state (declared FIRST) ----------
   Every piece of mutable state lives here, before any function that can
   run during page setup. A previous version declared `spots` mid-file
   while an init-time renderResult() → renderReport() chain referenced
   it — a temporal-dead-zone crash that killed every control below it
   for returning visitors with a saved result. Keep state up here. */
let lastResult = store.get("lastResult", null);
let testRunning = false;
const answers = {};
let spots = store.get("spots", []);
let beforeResult = store.get("beforeResult", null);
let monitorTimer = null, monitorSamples = [], monitorStart = 0;

function toast(msg, kind) {
  const t = document.createElement("div");
  t.className = "toast " + (kind || "info");
  t.textContent = msg;
  $("#toasts").appendChild(t);
  setTimeout(() => { t.style.opacity = "0"; setTimeout(() => t.remove(), 300); }, 4200);
}

/* ---------- theme: base picker + per-section aura palettes ---------- */
/* SECTION-THEME-BEGIN */
/* Base palettes per picker theme: [hue, saturation%, lightness%] for
   accent / accent2 / third-orb channels. Section palettes are defined
   absolutely for the Cinematic base; for other bases the same hue shifts
   are applied, so every section keeps its identity within the chosen
   family. Crossfade comes from @property-registered CSS variables. */
const BASE_PALETTES = {
  cinematic: { a: [187, 85, 53], b: [27, 96, 61], c: [239, 84, 67] },
  aurora:    { a: [174, 72, 50], b: [258, 90, 76], c: [160, 84, 45] },
  midnight:  { a: [235, 89, 74], b: [199, 89, 55], c: [226, 64, 33] },
  ocean:     { a: [199, 89, 55], b: [187, 85, 53], c: [193, 82, 31] },
  sunset:    { a: [27, 96, 61],  b: [330, 81, 65], c: [0, 72, 45] },
  graphite:  { a: [213, 27, 84], b: [215, 19, 65], c: [215, 25, 27] }
};
/* Absolute section hues (accent / accent2 / orb-c) on the Cinematic base. */
const SECTION_HUES = {
  hero:     { a: 187, b: 27,  c: 239 },  /* cinematic teal/orange */
  test:     { a: 205, b: 187, c: 230 },  /* electric blue / cyan */
  diagnose: { a: 350, b: 174, c: 300 },  /* coral-rose + mint-teal duotone, magenta orb (mixed, not violet) */
  walktest: { a: 160, b: 187, c: 140 },  /* emerald / teal */
  autofix:  { a: 38,  b: 27,  c: 16 },   /* amber / orange */
  monitor:  { a: 190, b: 205, c: 215 },  /* cyan / blue */
  report:   { a: 340, b: 215, c: 320 },  /* rose / graphite-blue */
  dashboard:{ a: 210, b: 160, c: 250 }   /* control-room steel blue / mint */
};
const SECTION_SAT_SCALE = { report: { b: 0.35 } }; /* graphite feel for report accent2 */
let currentSection = "hero";

function hslCss(h, s, l, alpha) {
  h = ((h % 360) + 360) % 360;
  return alpha === undefined
    ? "hsl(" + h.toFixed(0) + " " + s.toFixed(0) + "% " + l.toFixed(0) + "%)"
    : "hsl(" + h.toFixed(0) + " " + s.toFixed(0) + "% " + l.toFixed(0) + "% / " + alpha + ")";
}
function computeSectionPalette(baseName, sectionName, mode) {
  const base = BASE_PALETTES[baseName] || BASE_PALETTES.cinematic;
  const sec = SECTION_HUES[sectionName] || SECTION_HUES.hero;
  const hero = SECTION_HUES.hero;
  const satScale = (SECTION_SAT_SCALE[sectionName] || {});
  const chan = (key) => {
    const shift = sec[key] - hero[key];
    const s = base[key][1] * (satScale[key] || 1);
    return [base[key][0] + shift, s, base[key][2]];
  };
  const A = chan("a"), B = chan("b"), C = chan("c");
  const orbAlpha = mode === "light" ? 0.55 : 1;
  return {
    "--accent": hslCss(A[0], A[1], A[2]),
    "--accent2": hslCss(B[0], B[1], B[2]),
    "--orb-a": hslCss(A[0], A[1], A[2], (0.55 * orbAlpha).toFixed(2)),
    "--orb-b": hslCss(B[0], B[1], B[2], (0.45 * orbAlpha).toFixed(2)),
    "--orb-c": hslCss(C[0], C[1], C[2], (0.35 * orbAlpha).toFixed(2))
  };
}
function setSectionTheme(sectionName) {
  currentSection = SECTION_HUES[sectionName] ? sectionName : "hero";
  const vars = computeSectionPalette(store.get("bgTheme", "cinematic"), currentSection, store.get("mode", "dark"));
  const root = document.documentElement;
  Object.keys(vars).forEach(k => root.style.setProperty(k, vars[k]));
  root.dataset.sectionTheme = currentSection;
}
function onSectionIntersect(entries) {
  entries.forEach(en => {
    if (!en.isIntersecting) return;
    const id = en.target.id;
    const sectionName = en.target.dataset.sectionTheme || id;
    setSectionTheme(sectionName);
    $$(".nav-links a").forEach(a => a.classList.toggle("active", a.dataset.nav === id));
    const order = ["test", "diagnose", "walktest", "autofix"];
    /* Dashboard sits between Walk Test and Auto-Fix: the agent
       connection is the bridge into Step 4, so progress holds at
       Step 3 while there. */
    const idx = id === "dashboard" ? 2 : order.indexOf(id);
    if (idx >= 0) $$(".step-progress span").forEach((s, i) => s.classList.toggle("done", i <= idx));
  });
}
/* SECTION-THEME-END */

function applyTheme() {
  const theme = store.get("bgTheme", "cinematic");
  const mode = store.get("mode", "dark");
  document.documentElement.dataset.bgTheme = theme;
  document.documentElement.dataset.mode = mode;
  $$(".theme-dot").forEach(b => b.classList.toggle("selected", b.dataset.theme === theme));
  setSectionTheme(currentSection);
}
$$(".theme-dot").forEach(b => b.addEventListener("click", () => {
  store.set("bgTheme", b.dataset.theme); applyTheme();
  toast("Background theme: " + b.title, "info");
}));
$("#modeToggle").addEventListener("click", () => {
  const next = document.documentElement.dataset.mode === "dark" ? "light" : "dark";
  store.set("mode", next); applyTheme();
});
applyTheme();

/* ---------- top bar (section menu stays at top; no side drawer) ---------- */

const navObserver = new IntersectionObserver(onSectionIntersect, { rootMargin: "-40% 0px -55% 0px" });
["top", "test", "diagnose", "walktest", "dashboard", "autofix", "monitor", "report"].forEach(id => {
  const el = document.getElementById(id); if (el) navObserver.observe(el);
});

/* ---------- reveal + tilt ---------- */
const revealObserver = new IntersectionObserver(entries => {
  entries.forEach(en => { if (en.isIntersecting) { en.target.classList.add("in"); revealObserver.unobserve(en.target); } });
}, { threshold: 0.08 });
$$(".section .card, .section-head").forEach(el => { el.classList.add("reveal"); revealObserver.observe(el); });

const finePointer = window.matchMedia("(pointer:fine)").matches;
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
if (finePointer && !reducedMotion) {
  $$(".tilt").forEach(card => {
    card.addEventListener("pointermove", e => {
      const r = card.getBoundingClientRect();
      const x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
      card.style.setProperty("--mx", (x * 100) + "%");
      card.style.setProperty("--my", (y * 100) + "%");
      card.style.transform = "perspective(900px) rotateX(" + ((0.5 - y) * 5) + "deg) rotateY(" + ((x - 0.5) * 5) + "deg)";
    });
    card.addEventListener("pointerleave", () => { card.style.transform = ""; });
  });
}

/* ---------- hero: film ALWAYS plays at 1.3x; scroll adds animation, never pauses ---------- */
(function hero() {
  const track = $(".hero-track"), video = $("#heroVideo"), copy = $(".hero-copy"), fallback = $("#heroFallback");
  const scrim = $(".hero-scrim"), scrollHint = $(".hero-scroll");
  const overlayBtn = $("#heroPlayOverlay"), toggleBtn = $("#heroPlayToggle");
  const beats = $$(".beat");
  beats[0].classList.add("on");

  const BASE_RATE = 1.3, MAX_RATE = 1.8;
  let desiredRate = BASE_RATE, lift = 0;
  let mode = "playing"; /* playing | fallback */
  let userPaused = false, userChosePlay = false;
  let stalls = 0, lastTime = -1;
  let lastScrollY = window.scrollY, lastScrollT = performance.now();
  let raf = null;

  function heroState() {
    const r = track.getBoundingClientRect();
    const total = track.offsetHeight - window.innerHeight;
    const p = total > 0 ? Math.min(1, Math.max(0, -r.top / total)) : 0;
    const visible = r.bottom > 0 && r.top < window.innerHeight;
    return { p, visible };
  }
  function reducedStatic() { return reducedMotion && !userChosePlay; }

  function setRate(r) {
    desiredRate = r;
    if (Math.abs(video.playbackRate - r) > 0.005) { try { video.playbackRate = r; } catch (e) { /* older engines */ } }
  }
  /* 1.3x is the house speed: defaultPlaybackRate survives loads/seeks, and any
     drift (browser reset, loop restart) is re-asserted on ratechange. */
  try { video.defaultPlaybackRate = BASE_RATE; } catch (e) { /* ignore */ }
  setRate(BASE_RATE);
  video.addEventListener("ratechange", () => {
    if (Math.abs(video.playbackRate - desiredRate) > 0.005) setRate(desiredRate);
  });

  function updateToggle() {
    if (!toggleBtn) return;
    const playing = !video.paused && !video.ended;
    toggleBtn.textContent = playing ? "❚❚" : "▶";
    toggleBtn.setAttribute("aria-label", playing ? "Pause hero video" : "Play hero video");
  }
  function showOverlay(show) { if (overlayBtn) overlayBtn.hidden = !show; }

  function tryPlay() {
    if (mode === "fallback" || userPaused || reducedStatic()) return;
    setRate(desiredRate);
    let p = null;
    try { p = video.play(); } catch (e) { armRetry(); return; }
    if (p && p.then) p.then(() => { setRate(desiredRate); updateToggle(); }).catch(() => { armRetry(); });
  }
  function armRetry() {
    const retry = () => { tryPlay(); };
    ["pointerdown", "keydown", "touchstart", "scroll"].forEach(ev =>
      window.addEventListener(ev, retry, { once: true, passive: true }));
  }

  video.addEventListener("playing", () => {
    stalls = 0; showOverlay(false); setRate(desiredRate); updateToggle();
  });
  video.addEventListener("pause", updateToggle);
  video.addEventListener("canplay", () => { clearTimeout(noDataTimer); tryPlay(); });

  /* Hard failure only → Ken Burns poster. Mere stalls are handled by the
     watchdog + Play overlay below, never by hiding the film. */
  function showFallback() {
    if (mode === "fallback") return;
    mode = "fallback";
    video.hidden = true;
    showOverlay(false);
    if (toggleBtn) toggleBtn.hidden = true;
    if (fallback) fallback.hidden = false;
  }
  video.addEventListener("error", showFallback, true);
  const src = video.querySelector("source");
  if (src) src.addEventListener("error", showFallback);
  const noDataTimer = setTimeout(() => { if (video.readyState < 2) showFallback(); }, 12000);

  /* Watchdog: while the hero is on screen the film must be moving. If
     currentTime stops advancing, retry play(); after 3 failed cycles offer
     a one-tap Play button (a tap is a user gesture — playback is then
     guaranteed by every browser's autoplay policy). */
  function watchdog() {
    if (mode === "fallback" || userPaused || reducedStatic()) return;
    if (document.hidden || !heroState().visible) return;
    const t = video.currentTime;
    const advanced = lastTime < 0 || t > lastTime + 0.01 || t < lastTime - 0.5; /* last case: loop wrapped */
    if (advanced && !video.paused) {
      stalls = 0; showOverlay(false);
    } else {
      stalls++;
      tryPlay();
      if (stalls >= 3) showOverlay(true);
    }
    lastTime = t;
  }
  setInterval(watchdog, 1500);

  if (overlayBtn) overlayBtn.addEventListener("click", () => {
    userPaused = false; userChosePlay = true;
    tryPlay();
  });
  if (toggleBtn) toggleBtn.addEventListener("click", () => {
    if (video.paused) { userPaused = false; userChosePlay = true; tryPlay(); }
    else { userPaused = true; video.pause(); }
    updateToggle();
  });

  /* Scroll animation — visual only. The film NEVER pauses for scrolling:
     parallax scale/drift, scrim deepening, headline beats, and a playback
     speed lift while actively scrolling (1.3x → up to 1.8x, easing back). */
  function frame() {
    raf = null;
    const st = heroState();
    const p = st.p;
    lift *= 0.94;
    if (lift < 0.001) lift = 0;
    setRate(Math.min(MAX_RATE, BASE_RATE + lift));
    if (!reducedMotion) {
      video.style.transform = "scale(" + (1 + p * 0.12).toFixed(3) + ") translateY(" + (p * -3).toFixed(2) + "%)";
      if (copy) copy.style.transform = "translateY(" + (p * -46) + "px)";
      if (scrim) scrim.style.opacity = String(0.78 + p * 0.22);
    }
    const beat = p < 0.34 ? 0 : (p < 0.67 ? 1 : 2);
    beats.forEach((b, i) => b.classList.toggle("on", i === beat));
    if (scrollHint) scrollHint.style.opacity = String(Math.max(0, 0.85 - p * 3));
    if (!st.visible) {
      if (!video.paused) video.pause(); /* off-screen only — saves battery; resumes on return */
      return;
    }
    if (video.paused && !userPaused && mode !== "fallback" && !reducedStatic()) tryPlay();
    raf = requestAnimationFrame(frame);
  }
  function kick() { if (!raf) raf = requestAnimationFrame(frame); }

  function onScroll() {
    const now = performance.now();
    const y = window.scrollY;
    const dt = Math.max(1, now - lastScrollT);
    const vel = Math.abs(y - lastScrollY) / dt * 1000; /* px per second */
    lastScrollY = y; lastScrollT = now;
    if (!reducedMotion) lift = Math.min(MAX_RATE - BASE_RATE, Math.max(lift, vel / 3000));
    kick();
  }
  window.addEventListener("scroll", onScroll, { passive: true });
  window.addEventListener("resize", kick);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) { if (!video.paused) video.pause(); }
    else { tryPlay(); kick(); }
  });

  /* Start: play now, again on DOMContentLoaded/canplay, and on the first
     interaction if a browser deferred autoplay. Reduced-motion users get
     the static poster plus the Play button, so the choice stays theirs. */
  if (reducedMotion) {
    video.removeAttribute("autoplay");
    video.pause();
    showOverlay(true);
  } else {
    tryPlay();
    document.addEventListener("DOMContentLoaded", tryPlay);
    armRetry();
  }
  updateToggle();
  kick();
})();

/* ---------- speed test core ---------- */
const CF_DOWN = "https://speed.cloudflare.com/__down";
const CF_UP = "https://speed.cloudflare.com/__up";
const CF_TRACE = "https://www.cloudflare.com/cdn-cgi/trace";

/* Probe error classification — timeout / http / network / offline — so
   messages say what actually happened, with a next step, instead of one
   vague "could not be reached". */
function probeError(kind, message, status) {
  const e = new Error(message);
  e.kind = kind;
  if (status) e.status = status;
  return e;
}
function classifyFetchError(e) {
  if (e && e.kind) return e;
  if (typeof navigator !== "undefined" && navigator && navigator.onLine === false)
    return probeError("offline", "offline");
  if (e && (e.name === "AbortError" || e.name === "TimeoutError"))
    return probeError("timeout", "timed out");
  return probeError("network", (e && e.message) || "network error");
}
function probeFailureWording(kind, status) {
  if (kind === "offline") return "you appear to be offline — check Wi-Fi is connected, then tap Try again";
  if (kind === "timeout") return "the test server didn't answer in time — your line spiked during the test; tap Try again";
  if (kind === "http") return "the test server answered with an error (HTTP " + status + ") — wait a moment and tap Try again";
  return "the connection dropped during the test — tap Try again";
}
/* ONE ping implementation for the whole page — main test, walk test,
   stability check, monitor. The walk test previously probed a different
   host (www.cloudflare.com/cdn-cgi/trace) with no retries and aborted
   the whole spot when probes flaked, while this speed.cloudflare.com
   zero-byte probe kept working on the same line. Same endpoint, same
   method, 5 s per-probe timeout, one retry per probe. */
async function pingOnce(timeoutMs) {
  const limit = timeoutMs || 5000;
  const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
  const timer = ctrl ? setTimeout(() => ctrl.abort(), limit) : null;
  const t0 = performance.now();
  try {
    const res = await fetch(CF_DOWN + "?bytes=0&r=" + Math.random(), { cache: "no-store", signal: ctrl ? ctrl.signal : undefined });
    if (!res.ok) throw probeError("http", "HTTP " + res.status, res.status);
    await res.arrayBuffer();
    return performance.now() - t0;
  } catch (e) {
    throw classifyFetchError(e);
  } finally { if (timer) clearTimeout(timer); }
}
async function probeWithRetry() {
  try { return { ms: await pingOnce(5000) }; }
  catch (e1) {
    await sleep(150);
    try { return { ms: await pingOnce(5000) }; }
    catch (e2) { return { error: classifyFetchError(e2) }; }
  }
}
async function measurePing(n, onProgress) {
  const samples = []; const errors = [];
  for (let i = 0; i < n; i++) {
    if (onProgress) onProgress({ phase: "ping", probe: i + 1, of: n });
    const r = await probeWithRetry();
    if (r.ms !== undefined) samples.push(r.ms); else errors.push(r.error);
    if (i < n - 1) await sleep(150);
  }
  const fails = errors.length;
  if (!samples.length) {
    const first = errors[0] || probeError("network", "no reply");
    const e = probeError(first.kind, "Ping failed — " + probeFailureWording(first.kind, first.status), first.status);
    e.errors = errors;
    throw e;
  }
  const med = median(samples);
  const jitter = samples.length > 1 ? median(samples.slice(1).map((v, i) => Math.abs(v - samples[i]))) : 0;
  return { ping: med, jitter, loss: Math.round(100 * fails / n), samples, fails, errors };
}
async function measureDownload(onProgress, loadedPings) {
  const CHUNK = 10000000, MAX_MS = 9000;
  let bytes = 0; const t0 = performance.now(); const windows = [];
  let winBytes = 0, winT = performance.now();
  const pingTimer = setInterval(async () => { try { loadedPings.push(await pingOnce()); } catch (e) {} }, 700);
  try {
    while (performance.now() - t0 < MAX_MS) {
      const res = await fetch(CF_DOWN + "?bytes=" + CHUNK + "&r=" + Math.random(), { cache: "no-store" });
      if (!res.ok || !res.body) throw new Error("Download test failed (HTTP " + res.status + ").");
      const reader = res.body.getReader();
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        bytes += value.length; winBytes += value.length;
        const now = performance.now();
        if (now - winT >= 500) {
          windows.push(winBytes * 8 / ((now - winT) / 1000) / 1e6);
          winBytes = 0; winT = now;
        }
        const mbps = bytes * 8 / ((now - t0) / 1000) / 1e6;
        onProgress(mbps);
        if (now - t0 >= MAX_MS) { try { await reader.cancel(); } catch (e) {} break; }
      }
    }
  } finally { clearInterval(pingTimer); }
  const secs = (performance.now() - t0) / 1000;
  return { mbps: bytes * 8 / secs / 1e6, windows, bytes, secs };
}
async function measureUpload(onProgress) {
  const SIZE = 2000000, MAX_MS = 7000;
  const payload = new Uint8Array(SIZE);
  for (let i = 0; i < SIZE; i += 4096) payload[i] = (i / 4096) % 251;
  let bytes = 0; const t0 = performance.now();
  while (performance.now() - t0 < MAX_MS) {
    const res = await fetch(CF_UP + "?r=" + Math.random(), { method: "POST", body: payload, cache: "no-store" });
    if (!res.ok) throw new Error("Upload test failed (HTTP " + res.status + ").");
    await res.arrayBuffer();
    bytes += SIZE;
    onProgress(bytes * 8 / ((performance.now() - t0) / 1000) / 1e6);
  }
  const secs = (performance.now() - t0) / 1000;
  return { mbps: bytes * 8 / secs / 1e6, bytes, secs };
}
async function serverLine() {
  try {
    const res = await fetch(CF_TRACE, { cache: "no-store" });
    const text = await res.text();
    const colo = (text.match(/colo=(\S+)/) || [])[1];
    const loc = (text.match(/loc=(\S+)/) || [])[1];
    if (colo) return "Test server: Cloudflare " + colo + (loc ? " · " + loc : "");
  } catch (e) {}
  return "Test server: Cloudflare speed network";
}
function bloatGrade(added) {
  if (added < 5) return { g: "A+", cls: "g-good", text: "Excellent — ping barely moves under load." };
  if (added < 30) return { g: "B", cls: "g-good", text: "Good — small delay under load; calls and games stay smooth." };
  if (added < 60) return { g: "C", cls: "g-warn", text: "Noticeable — ping rises under load; calls may stutter while downloading." };
  if (added < 200) return { g: "D", cls: "g-warn", text: "Poor — ping jumps under load; expect lag whenever the connection is busy." };
  return { g: "F", cls: "g-bad", text: "Severe — ping explodes under load; calls and games will struggle whenever anything downloads." };
}
function readiness(r) {
  const rows = [];
  const gOk = r.ping < 80 && r.jitter < 30;
  rows.push(["Online gaming", gOk ? ["Great", "v-good"] : (r.ping < 120 ? ["OK", "v-ok"] : ["Struggles", "v-bad"]),
    "ping " + fmt(r.ping, 0) + " ms / jitter " + fmt(r.jitter, 0) + " ms — games want ping under 80 and jitter under 30"]);
  rows.push(["Video calls (HD)", r.up >= 5 ? ["Great", "v-good"] : (r.up >= 2.5 ? ["OK", "v-ok"] : ["Struggles", "v-bad"]),
    "upload " + fmt(r.up) + " Mbps (HD calls want 5+)"]);
  rows.push(["4K streaming", r.down >= 25 ? ["Great", "v-good"] : (r.down >= 15 ? ["OK", "v-ok"] : ["Struggles", "v-bad"]),
    "download " + fmt(r.down) + " Mbps (4K wants 25+)"]);
  const gbMin = 8000 / Math.max(r.down, 0.1) / 60;
  rows.push(["Large downloads", r.down >= 50 ? ["Great", "v-good"] : (r.down >= 20 ? ["OK", "v-ok"] : ["Struggles", "v-bad"]),
    "1 GB takes about " + (gbMin < 1 ? "under a minute" : fmt(gbMin, 0) + " min") + " at " + fmt(r.down) + " Mbps"]);
  return rows;
}

/* gauge */
const GAUGE_C = 527.8;
function setGauge(mbps, phase) {
  const frac = Math.min(1, Math.log10(1 + Math.max(mbps, 0)) / Math.log10(1001));
  $("#gaugeArc").style.strokeDashoffset = String(GAUGE_C * (1 - frac));
  $("#gaugeValue").textContent = mbps === null ? "—" : fmt(mbps, mbps < 10 ? 2 : 1);
  if (phase) $("#gaugePhase").textContent = phase;
}

async function runSpeedTest(source) {
  if (testRunning) return null;
  testRunning = true;
  const btn = $("#runTest"), err = $("#testError");
  btn.disabled = true; err.hidden = true;
  try {
    $("#serverLine").textContent = await serverLine();
    setGauge(null, "Ping");
    const p = await measurePing(8);
    $("#mPing").textContent = fmt(p.ping, 0) + " ms";
    $("#mJitter").textContent = fmt(p.jitter, 0) + " ms";
    $("#mLoss").textContent = p.loss + "%";

    setGauge(0, "Download");
    const loadedPings = [];
    const d = await measureDownload(m => setGauge(m, "Download"), loadedPings);
    $("#mDown").textContent = fmt(d.mbps) + " Mbps";

    setGauge(0, "Upload");
    const u = await measureUpload(m => setGauge(m, "Upload"));
    const up = u.mbps;
    $("#mUp").textContent = fmt(up) + " Mbps";

    const loaded = loadedPings.length ? median(loadedPings) : p.ping;
    const added = Math.max(0, loaded - p.ping);
    const bg = bloatGrade(added);
    const plan = parseFloat($("#planSpeed").value) || store.get("planSpeed", null);
    const result = {
      ts: Date.now(), down: d.mbps, up, ping: p.ping, jitter: p.jitter, loss: p.loss,
      loadedPing: loaded, bloatAdded: added, bloatGrade: bg.g, plan: plan || null,
      windows: d.windows, source: source || "manual",
      /* Raw evidence: actual bytes moved and time taken per phase, so
         every number on screen can be traced to a real transfer. */
      downBytes: d.bytes, downSecs: d.secs, upBytes: u.bytes, upSecs: u.secs,
      pingProbes: p.samples.length
    };
    lastResult = result;
    store.set("lastResult", result);
    if (plan) store.set("planSpeed", plan);
    renderResult(result);
    saveRun(result);
    setGauge(d.mbps, "Done");
    toast("Speed test complete: " + fmt(d.mbps) + " down / " + fmt(up) + " up Mbps", "good");
    return result;
  } catch (e) {
    err.hidden = false;
    if (isCodeError(e)) {
      /* A bug in this page must never be blamed on the user's connection. */
      err.textContent = "The test hit a bug in this page's code (" + e.message + "). Your connection was not judged. Reload the page and try again — if it repeats, the page code needs fixing, not your Wi-Fi.";
      toast("Speed test hit a page bug — see the message in Step 1", "bad");
    } else {
      err.textContent = "The test could not reach Cloudflare's endpoints (" + e.message + "). Check your connection and try again — if this page was opened as a file:// URL, use run-local.bat instead so it runs over http://localhost.";
      toast("Speed test failed — endpoints unreachable", "bad");
    }
    setGauge(null, "Failed");
    return null;
  } finally {
    testRunning = false; btn.disabled = false;
  }
}
function renderResult(r) {
  $("#mDown").textContent = fmt(r.down) + " Mbps";
  $("#mUp").textContent = fmt(r.up) + " Mbps";
  $("#mPing").textContent = fmt(r.ping, 0) + " ms";
  $("#mJitter").textContent = fmt(r.jitter, 0) + " ms";
  $("#mLoss").textContent = (r.loss === undefined ? "—" : r.loss + "%");
  $("#mPlan").textContent = r.plan ? Math.round(100 * r.down / r.plan) + "% of " + r.plan : "set plan speed";
  const bg = bloatGrade(r.bloatAdded || 0);
  const gradeEl = $("#bloatGrade");
  gradeEl.textContent = bg.g; gradeEl.className = "bloat-grade " + bg.cls;
  $("#bloatText").textContent = "Idle ping " + fmt(r.ping, 0) + " ms → loaded " + fmt(r.loadedPing, 0) + " ms (+" + fmt(r.bloatAdded, 0) + " ms). " + bg.text;
  const w = r.windows || [];
  if (w.length >= 3) {
    const med = median(w), mn = Math.min(...w), mx = Math.max(...w);
    const stability = Math.round(100 * Math.min(1, mn / Math.max(med, 0.1)));
    $("#consistencyText").textContent = "Consistency: min " + fmt(mn) + " / typical " + fmt(med) + " / max " + fmt(mx) + " Mbps · stability " + stability + "%" + (stability < 50 ? " — the line swings a lot during a single test." : ".");
    r.stability = stability;
  } else $("#consistencyText").textContent = "";
  /* Evidence line: the raw transfer behind the numbers. Older saved
     runs (before v12) have no byte counts — say so instead of faking. */
  const ev = $("#testEvidence");
  if (r.downBytes) {
    ev.textContent = "Evidence — measured " + new Date(r.ts).toLocaleTimeString() +
      ": download moved " + fmt(r.downBytes / 1e6) + " MB in " + fmt(r.downSecs) + " s" +
      " · upload moved " + fmt(r.upBytes / 1e6) + " MB in " + fmt(r.upSecs) + " s" +
      " · ping is the median of " + (r.pingProbes || 8) + " probes. Mbps = bytes × 8 ÷ seconds.";
  } else {
    ev.textContent = "Measured " + new Date(r.ts).toLocaleString() + " (older run — re-run the test to see the raw MB/seconds evidence).";
  }
  const tbody = $("#readyTable tbody");
  tbody.innerHTML = readiness(r).map(row =>
    "<tr><td>" + row[0] + "</td><td class=\"" + row[1][1] + "\">" + row[1][0] + "</td><td>" + row[2] + "</td></tr>").join("");
  renderReport();
}
$("#runTest").addEventListener("click", () => runSpeedTest("manual"));
/* Hero CTA: scroll to Step 1 AND start the test — the button must do
   what its label promises, not just jump to the section. */
const heroCta = document.querySelector('.hero-cta a[href="#test"]');
if (heroCta) heroCta.addEventListener("click", e => {
  e.preventDefault();
  document.getElementById("test").scrollIntoView({ behavior: "smooth" });
  runSpeedTest("hero");
});
$("#planSpeed").addEventListener("change", e => {
  const v = parseFloat(e.target.value);
  if (v > 0) { store.set("planSpeed", v); if (lastResult) { lastResult.plan = v; renderResult(lastResult); } }
});
/* (Saved-result rendering happens in the init block at the bottom,
   after every handler is registered.) */

/* ---------- diagnosis ---------- */
$$(".question").forEach(q => {
  $$(".chip", q).forEach(chip => chip.addEventListener("click", () => {
    $$(".chip", q).forEach(c => c.classList.remove("selected"));
    chip.classList.add("selected");
    answers[q.dataset.q] = chip.dataset.v;
  }));
});
function diagnose() {
  const r = lastResult;
  const box = $("#verdict");
  if (!r) {
    box.hidden = false;
    $("#verdictTitle").textContent = "Run the speed test first";
    $("#verdictText").textContent = "The verdict combines your answers with real numbers. Run Step 1, then come back.";
    $("#verdictNext").textContent = "Next: tap “Check my Wi-Fi” in Step 1.";
    return;
  }
  const plan = r.plan || 0;
  const planPct = plan ? 100 * r.down / plan : null;
  const slowLine = planPct !== null ? planPct < 40 : r.down < 25;
  let title, text, next;
  if (answers.where === "one-device" || answers.devices === "mine") {
    title = "Verdict: one device is the problem";
    text = "Other devices are fine, so the line and router are probably healthy. The slow device likely has a weak adapter, old drivers, or a bad band choice (stuck on crowded 2.4 GHz).";
    next = "Next: on that device, forget and rejoin the Wi-Fi, prefer the 5 GHz band if in range, and update its Wi-Fi driver. Re-test here.";
  } else if (answers.near === "fast-near" || answers.where === "one-room") {
    title = "Verdict: weak signal / placement";
    text = "Speed is fine near the router but drops where you actually sit — walls and distance are eating the signal, especially on 5 GHz which fades fast through floors.";
    next = "Next: run the Walk Test (Step 3) to map the weak spots, then move the router higher/central or add a mesh node. Channel changes in Auto-Fix can help too.";
  } else if (answers.when === "evening" && !slowLine) {
    title = "Verdict: peak-hour congestion";
    text = "Slow mainly in the evenings points to congestion — either your provider's local node is oversubscribed at peak time, or neighbours' Wi-Fi crowds your channel.";
    next = "Next: run the agent's scan (Auto-Fix) to check channel crowding; if the channel is clean, test at peak vs off-peak and use both numbers in the provider complaint.";
  } else if ((r.bloatAdded || 0) >= 200 && !slowLine) {
    title = "Verdict: bufferbloat — the queue is the problem";
    text = "Raw speed is acceptable, but ping explodes by +" + fmt(r.bloatAdded, 0) + " ms under load. Data queues up in the router instead of flowing, so calls freeze whenever anything downloads.";
    next = "Next: enable QoS/SQM on the router capped near 90% of your measured speed (the agent's bufferbloat fix computes exact caps), then re-test.";
  } else if (slowLine && (answers.near === "slow-near" || answers.where === "everywhere")) {
    title = "Verdict: ISP line / router fault";
    text = "You're getting " + fmt(r.down) + " Mbps" + (plan ? " of a " + plan + " Mbps plan (" + Math.round(planPct) + "%)" : "") + " with " + fmt(r.ping, 0) + " ms idle ping, and it's slow even beside the router. That rules out placement — the line or the router hardware is at fault." + ((r.stability !== undefined && r.stability < 50) ? " The connection is also unstable (stability " + r.stability + "%), which fits a struggling line or router." : "");
    next = "Next: restart the router (Auto-Fix), re-test beside it. Still slow → generate the provider complaint in the Report section; your logged numbers are the proof.";
  } else if (answers.when === "drops" || (r.stability !== undefined && r.stability < 50) || r.loss >= 10) {
    title = "Verdict: line instability";
    text = "Drops, freezes and swinging speeds (stability " + (r.stability !== undefined ? r.stability + "%" : "low") + (r.loss ? ", ~" + r.loss + "% probe loss" : "") + ") mean the connection itself is unstable — a struggling router, a noisy line, or interference bursts.";
    next = "Next: restart the router from Auto-Fix and re-test. If instability survives a restart and a beside-router test, it's the line — the complaint generator has your evidence.";
  } else if (!slowLine && r.ping < 60) {
    title = "Verdict: healthy connection";
    text = "Speed, ping and stability all look good (" + fmt(r.down) + " down / " + fmt(r.up) + " up, " + fmt(r.ping, 0) + " ms). If something still feels slow, it's likely one app, one device, or one website.";
    next = "Next: set this run as your baseline in the Report section, so future slowdowns can be proven against it.";
  } else {
    title = "Verdict: likely interference or a tired router";
    text = "Numbers are mediocre without one clear pattern (" + fmt(r.down) + " Mbps, " + fmt(r.ping, 0) + " ms ping). Crowded channels or a router that has been up too long are the usual suspects.";
    next = "Next: run the Walk Test to separate placement from line, then the agent scan for channel crowding, and a restart.";
  }
  box.hidden = false;
  $("#verdictTitle").textContent = title;
  $("#verdictText").textContent = text;
  $("#verdictNext").textContent = next;
  store.set("verdict", { title, text, next, ts: Date.now() });
  renderReport();
}
$("#runDiagnose").addEventListener("click", diagnose);

/* ---------- walk test ----------
   Every spot tap is a FRESH, real measurement — nothing cached: 5 ping
   probes through the SAME probe the main test uses (probeWithRetry:
   speed.cloudflare.com zero-byte, 5 s timeout, one retry each, 150 ms
   gaps), then a download that keeps pulling 10 MB chunks until at
   least 4 seconds have elapsed, counting actual bytes off the stream.
   Partial ping success is still a measurement: ≥2 replies give a real
   median with the loss noted. If ping probes flake entirely but the
   download succeeds, the spot keeps its download result with ping
   marked unavailable and the download's first-byte time as a labelled
   estimate — a valid download is never thrown away over flaky probes.
   Only a total failure (download also fails) records "Failed". */
async function spotPing(onProgress) {
  const samples = []; const errors = [];
  for (let i = 0; i < 5; i++) {
    if (onProgress) onProgress({ phase: "ping", probe: i + 1, of: 5 });
    const r = await probeWithRetry();
    if (r.ms !== undefined) samples.push(r.ms); else errors.push(r.error);
    if (i < 4) await sleep(150);
  }
  const measured = samples.length >= 2;
  return {
    measured,
    ping: measured ? median(samples) : null,
    pingMin: samples.length ? Math.min(...samples) : null,
    pingMax: samples.length ? Math.max(...samples) : null,
    pingProbes: samples.length,
    pingFails: errors.length,
    pingErrorKind: errors.length ? errors[0].kind : null,
    pingErrorStatus: errors.length ? (errors[0].status || null) : null
  };
}
async function spotDownload(onProgress) {
  const CHUNK = 10000000, MIN_MS = 4000, MAX_MS = 12000;
  let bytes = 0; const t0 = performance.now();
  let lastReport = 0, ttfbMs = null;
  while (performance.now() - t0 < MIN_MS) {
    let res;
    const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
    const headerTimer = ctrl ? setTimeout(() => ctrl.abort(), 10000) : null;
    try {
      res = await fetch(CF_DOWN + "?bytes=" + CHUNK + "&r=" + Math.random(), { cache: "no-store", signal: ctrl ? ctrl.signal : undefined });
    } catch (e) { throw classifyFetchError(e); }
    finally { if (headerTimer) clearTimeout(headerTimer); }
    if (!res.ok || !res.body) throw probeError("http", "HTTP " + res.status, res.status);
    const reader = res.body.getReader();
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      if (ttfbMs === null) ttfbMs = performance.now() - t0;
      bytes += value.length;
      const now = performance.now();
      if (onProgress && now - lastReport >= 150) {
        lastReport = now;
        const secs = (now - t0) / 1000;
        onProgress({ phase: "download", mb: bytes / 1e6, mbps: bytes * 8 / secs / 1e6, secs });
      }
      if (now - t0 >= MAX_MS) { try { await reader.cancel(); } catch (e) {} break; }
    }
    if (performance.now() - t0 >= MAX_MS) break;
  }
  const secs = (performance.now() - t0) / 1000;
  if (!bytes || secs <= 0) throw probeError("network", "download moved no data");
  return { down: bytes * 8 / secs / 1e6, bytes, secs, ttfbMs };
}
async function spotTest(onProgress) {
  const p = await spotPing(onProgress);
  let d;
  try { d = await spotDownload(onProgress); }
  catch (e) {
    const ce = classifyFetchError(e);
    const err = probeError(ce.kind, probeFailureWording(ce.kind, ce.status), ce.status);
    err.pingFails = p.pingFails;
    throw err;
  }
  const rec = {
    down: d.down, bytes: d.bytes, secs: d.secs, ttfbMs: d.ttfbMs,
    pingProbes: p.pingProbes, pingFails: p.pingFails,
    ts: Date.now()
  };
  if (p.measured) {
    rec.ping = p.ping; rec.pingMin = p.pingMin; rec.pingMax = p.pingMax;
  } else {
    rec.ping = null; rec.pingUnavailable = true;
    rec.pingEstimate = d.ttfbMs;
    rec.pingErrorKind = p.pingErrorKind; rec.pingErrorStatus = p.pingErrorStatus;
  }
  return rec;
}
function spotPingText(s) {
  if (s.pingUnavailable || s.ping === null || s.ping === undefined)
    return "ping unavailable · first-byte ~" + fmt(s.pingEstimate !== undefined ? s.pingEstimate : s.ttfbMs, 0) + " ms (est.)";
  return fmt(s.ping, 0) + " ms";
}
function spotEvidence(s) {
  if (s.failed) return "Test failed at " + new Date(s.ts).toLocaleTimeString() + " — " + s.error + ". No number recorded for this spot.";
  if (s.bytes) {
    let ev = "Measured " + new Date(s.ts).toLocaleTimeString() + " · " + fmt(s.bytes / 1e6) + " MB in " + fmt(s.secs) + " s";
    if (s.pingUnavailable || s.ping === null || s.ping === undefined) {
      const why = s.pingErrorKind === "timeout" ? "probes timed out"
        : s.pingErrorKind === "http" ? "server error HTTP " + s.pingErrorStatus
        : s.pingErrorKind === "offline" ? "device offline during probes"
        : "probes got no reply";
      ev += " · ping unavailable (" + why + ") — download first-byte ~" + fmt(s.pingEstimate !== undefined ? s.pingEstimate : s.ttfbMs, 0) + " ms (estimate)";
      if (s.pingFails) ev += " · " + s.pingFails + " of 5 probes lost";
    } else {
      ev += " · ping median " + fmt(s.ping, 0) + " ms (" + s.pingProbes + " probes: " + fmt(s.pingMin, 0) + "–" + fmt(s.pingMax, 0) + " ms" +
        (s.pingFails ? ", " + s.pingFails + " of 5 probes lost" : "") + ")";
    }
    return ev;
  }
  return "Measured " + new Date(s.ts).toLocaleString() + " (older test — re-test this spot for full MB/seconds evidence).";
}
function barsFor(down) {
  const n = down >= 50 ? 5 : down >= 25 ? 4 : down >= 12 ? 3 : down >= 5 ? 2 : 1;
  let h = "";
  for (let i = 1; i <= 5; i++) h += "<i class=\"" + (i <= n ? "on" : "") + "\"></i>";
  return h;
}
function renderSpots() {
  const list = $("#spotList");
  if (!spots.length) { list.innerHTML = "<p class=\"muted\">No spots tested yet. Start with “Beside router” — that one decides line vs placement.</p>"; $("#walkVerdict").textContent = ""; return; }
  /* Only spots with a real measured number take part in weakest/best;
     failed spots are shown honestly but never ranked. */
  const measured = spots.filter(s => !s.failed && typeof s.down === "number");
  const weakest = measured.length ? measured.reduce((a, b) => (b.down < a.down ? b : a), measured[0]) : null;
  list.innerHTML = spots.map(s => {
    if (s.failed) {
      return "<div class=\"spot failed\">" +
        "<span class=\"spot-name\">" + escapeHtml(s.name) + "</span>" +
        "<span class=\"spot-tag fail\">Failed</span>" +
        "<span class=\"spot-nums\">no number recorded</span>" +
        "<button type=\"button\" class=\"spot-retry\" data-spot-retry=\"" + escapeHtml(s.name) + "\">Try again</button>" +
        "<span class=\"spot-evidence\">" + escapeHtml(spotEvidence(s)) + "</span></div>";
    }
    return "<div class=\"spot" + (s === weakest && measured.length > 1 ? " weakest" : "") + "\">" +
      "<span class=\"spot-name\">" + escapeHtml(s.name) + "</span>" +
      "<span class=\"bars\">" + barsFor(s.down) + "</span>" +
      (s === weakest && measured.length > 1 ? "<span class=\"spot-tag\">Weakest</span>" : "") +
      "<span class=\"spot-nums\">" + fmt(s.down) + " Mbps · " + spotPingText(s) + "</span>" +
      "<span class=\"spot-evidence\">" + escapeHtml(spotEvidence(s)) + "</span></div>";
  }).join("");
  if (measured.length > 1) {
    const best = measured.reduce((a, b) => (b.down > a.down ? b : a), measured[0]);
    const ratio = weakest.down / Math.max(best.down, 0.1);
    $("#walkVerdict").textContent = ratio < 0.4
      ? "“" + weakest.name + "” gets under 40% of “" + best.name + "” speed — that's a placement/coverage problem. Move the router or add a mesh node near the weak spot."
      : "Spots are fairly even — coverage is not the main issue; look at the line or router (see your verdict).";
  } else if (measured.length === 1) $("#walkVerdict").textContent = "Add one more spot to compare.";
  else $("#walkVerdict").textContent = "No successful spot measurement yet — check the connection and test again.";
  renderReport();
}
function escapeHtml(s) { return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
let spotRunning = false;
async function runSpot(name) {
  if (spotRunning) return;
  const btn = $("#addSpot"); const prog = $("#spotProgress");
  spotRunning = true;
  btn.disabled = true; btn.textContent = "Testing…";
  prog.hidden = false;
  prog.textContent = "Testing “" + name + "” — starting ping probes…";
  const onProgress = p => {
    if (p.phase === "ping") prog.textContent = "Testing “" + name + "” — ping probe " + p.probe + " of " + p.of + "…";
    else prog.textContent = "Testing “" + name + "” — downloading now: " + fmt(p.mb) + " MB received · " + fmt(p.mbps) + " Mbps live · " + fmt(p.secs) + " s elapsed";
  };
  try {
    const r = await spotTest(onProgress);
    spots = spots.filter(s => s.name.toLowerCase() !== name.toLowerCase());
    spots.push(Object.assign({ name }, r));
    store.set("spots", spots); renderSpots();
    prog.textContent = "“" + name + "” done — " + spotEvidence(spots[spots.length - 1]);
    toast(name + ": " + fmt(r.down) + " Mbps (" + fmt(r.bytes / 1e6) + " MB in " + fmt(r.secs) + " s)" + (r.pingUnavailable ? " · ping unavailable, first-byte estimate shown" : ""), "good");
    $("#spotName").value = "";
  } catch (e) {
    /* A failed spot is recorded as failed — never given an invented number.
       spotTest throws plain-worded, classified reasons (timeout / HTTP /
       offline / dropped) with a next step; a page bug is labelled as one. */
    const reason = isCodeError(e)
      ? "the page hit a code bug (" + e.message + ") — reload the page and tap Try again"
      : (e && e.kind ? e.message : "the measurement endpoints could not be reached (" + e.message + ") — tap Try again");
    spots = spots.filter(s => s.name.toLowerCase() !== name.toLowerCase());
    spots.push({ name, failed: true, error: reason, ts: Date.now() });
    store.set("spots", spots); renderSpots();
    prog.textContent = "“" + name + "” test failed — " + reason + ". No number was recorded for this spot.";
    toast("Spot test failed for " + name + " — tap Try again on its card", "bad");
  }
  spotRunning = false;
  btn.disabled = false; btn.textContent = "Test this spot";
}
$("#addSpot").addEventListener("click", () => {
  const name = $("#spotName").value.trim() || ("Spot " + (spots.length + 1));
  runSpot(name);
});
/* Failed spot cards carry their own Try again — one tap re-runs that
   exact spot without re-typing its name. */
$("#spotList").addEventListener("click", e => {
  const b = e.target && e.target.closest ? e.target.closest("[data-spot-retry]") : null;
  if (!b) return;
  runSpot(b.getAttribute("data-spot-retry"));
});

/* ---------- browser fixes ---------- */
const DNS_PROVIDERS = [
  { name: "Cloudflare", ip: "1.1.1.1", alt: "1.0.0.1", url: "https://cloudflare-dns.com/dns-query?name=example.com&type=A", headers: { accept: "application/dns-json" } },
  { name: "Google", ip: "8.8.8.8", alt: "8.8.4.4", url: "https://dns.google/resolve?name=example.com&type=A", headers: {} },
  { name: "AdGuard", ip: "94.140.14.14", alt: "94.140.15.15", url: "https://dns.adguard-dns.com/resolve?name=example.com&type=A", headers: {} }
];
/* Busy-state helper: every action button disables + relabels while
   its work runs and always restores afterwards (even on failure),
   so no control can look stuck or be double-fired. */
async function withBusy(btn, label, fn) {
  if (!btn || btn.disabled) return;
  const original = btn.textContent;
  btn.disabled = true; btn.textContent = label;
  try { return await fn(); }
  finally { btn.disabled = false; btn.textContent = original; }
}
$("#dnsRaceBtn").addEventListener("click", () => withBusy($("#dnsRaceBtn"), "Racing…", async () => {
  const out = $("#dnsRaceResult"); out.textContent = "Racing resolvers…";
  const results = [];
  for (const p of DNS_PROVIDERS) {
    const times = [];
    for (let i = 0; i < 3; i++) {
      try {
        const t0 = performance.now();
        const res = await fetch(p.url + "&r=" + Math.random(), { headers: p.headers, cache: "no-store" });
        await res.text();
        times.push(performance.now() - t0);
      } catch (e) {}
    }
    results.push({ ...p, ms: times.length ? median(times) : null });
  }
  const ok = results.filter(r => r.ms !== null).sort((a, b) => a.ms - b.ms);
  if (!ok.length) { out.textContent = "Could not reach any resolver — check the connection and retry."; return; }
  const win = ok[0];
  out.innerHTML = results.map(r => "<div>" + r.name + " (" + r.ip + "): " + (r.ms === null ? "unreachable" : fmt(r.ms, 0) + " ms") + "</div>").join("") +
    "<p><strong>Fastest here: " + win.name + " — set DNS to " + win.ip + " (backup " + win.alt + ").</strong> " +
    "A browser can't change your system DNS for you. On Windows: Settings → Network → Wi-Fi → your network → DNS server assignment → Manual → enter " + win.ip + " and " + win.alt + ". " +
    "Or let the Auto-Fix Agent set it on this PC automatically (Router fixes panel).</p>";
  /* v24: hand the measured winner to the agent so the plan and the
     applied fix use THIS pair — never a different re-measurement. */
  window.__dnsRace = { name: win.name, primary: win.ip, secondary: win.alt,
    ms: Math.round(win.ms), results: results.map(r => ({ name: r.name, ip: r.ip, ms: r.ms === null ? null : Math.round(r.ms) })) };
  try { localStorage.setItem("wifiLocal.dnsRace", JSON.stringify(window.__dnsRace)); } catch (e) {}
  recordFix("dns-race", "Fastest DNS measured: " + win.name + " " + win.ip);
  toast("Fastest DNS: " + win.name + " " + win.ip + " — plan updated to use it", "good");
  if (typeof loadPlan === "function" && agentReady()) loadPlan();
}));
$("#stabilityBtn").addEventListener("click", () => withBusy($("#stabilityBtn"), "Probing…", async () => {
  const out = $("#stabilityResult"); out.textContent = "Probing…";
  try {
    const p = await measurePing(20);
    const spread = Math.max(...p.samples) - Math.min(...p.samples);
    out.innerHTML = "Median " + fmt(p.ping, 0) + " ms · jitter " + fmt(p.jitter, 0) + " ms · spread " + fmt(spread, 0) + " ms · failed probes " + p.loss + "%. " +
      (p.jitter > 30 || spread > 150 ? "<strong>Unstable</strong> — spikes like these cause freezes. A restart + beside-router test separates router from line." : "<strong>Stable</strong> — latency is steady right now.");
    recordFix("stability", "Stability check: median " + fmt(p.ping, 0) + " ms, jitter " + fmt(p.jitter, 0) + " ms");
  } catch (e) { out.textContent = isCodeError(e) ? "Stability check hit a page bug: " + e.message : "Probes failed — " + (e && e.kind ? e.message : "endpoints unreachable — tap Check stability to try again"); }
}));
$("#retestBtn").addEventListener("click", () => withBusy($("#retestBtn"), "Testing…", async () => {
  const out = $("#retestResult");
  if (testRunning) { out.textContent = "A speed test is already running — wait for it to finish, then tap Record & re-test again."; return; }
  if (!beforeResult) {
    out.textContent = "Recording the “before” speed…";
    const r = await runSpeedTest("before");
    if (r) { beforeResult = r; store.set("beforeResult", r); out.textContent = "Before recorded: " + fmt(r.down) + " Mbps. Apply a fix, then tap again to prove the change."; }
    else out.textContent = "The before-test could not complete — check the connection and tap Record & re-test again.";
    return;
  }
  out.textContent = "Re-testing…";
  const r = await runSpeedTest("after");
  if (!r) { out.textContent = "The re-test could not complete — your “before” (" + fmt(beforeResult.down) + " Mbps) is kept; tap again to retry."; return; }
  const pct = 100 * (r.down - beforeResult.down) / Math.max(beforeResult.down, 0.1);
  out.innerHTML = "Before: " + fmt(beforeResult.down) + " Mbps → After: " + fmt(r.down) + " Mbps (" + (pct >= 0 ? "+" : "") + fmt(pct, 0) + "%).";
  if (pct >= 10) { toast("Improvement verified: +" + fmt(pct, 0) + "%", "good"); $(".gauge-wrap").classList.add("celebrate"); setTimeout(() => $(".gauge-wrap").classList.remove("celebrate"), 1200); }
  beforeResult = null; store.set("beforeResult", null);
}));
function recordFix(id, note) {
  const fixes = store.get("fixesDone", []);
  fixes.push({ id, note, ts: Date.now() });
  store.set("fixesDone", fixes);
  renderReport();
}

/* ---------- agent connection (direct mode, Interface v22 — all-in-one dashboard) ----------
   No setup handshake: this page asks the agent at 127.0.0.1:8765
   directly. The agent answers /status for any local caller and says
   whether this website address is on its allowed list
   (origin_allowed). Data endpoints refuse other addresses with
   403 origin_forbidden; the page then shows the one-step fix (add
   this address in the agent dashboard). When allowed, Auto-Fix
   unlocks and the plan loads by itself. Every failure is classified
   (unreachable / not allowed / busy-timeout / agent message / page
   bug) and turned into the next concrete step — never a raw fetch
   error. */
const AGENT = "http://127.0.0.1:8765";
const AGENT_BASES = [AGENT, "http://localhost:8765"];
/* One-time cleanup: older versions stored a token in this browser.
   Direct mode needs none, so drop any leftover value. */
try { localStorage.removeItem("wifiLocal.agentToken"); } catch (e) {}
let agentReachable = false;   /* /status answered at all */
let agentAllowed = false;     /* this website address is on the allowed list */
let agentStatusData = null;   /* last /status payload */
let originsData = null;       /* last /origins payload */
let credentialsSaved = false; /* router login saved in the agent */
let planLoaded = false;       /* a plan has been rendered at least once */
let planLoading = false;      /* a /plan request is in flight */
let agentCheckInFlight = false;
let dashboardVisible = false;
const runningFixes = new Set(); /* fix ids currently running (no duplicates) */
function agentError(kind, message, code) {
  const e = new Error(message);
  e.agentKind = kind;
  if (code) e.agentCode = code;
  return e;
}
function agentReady() { return agentReachable && agentAllowed; }
async function agentFetch(path, opts) {
  opts = opts || {};
  const headers = Object.assign({}, opts.headers || {});
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), opts.timeout || 20000);
  let res, lastErr = null;
  for (const base of AGENT_BASES) {
    try {
      const fo = { method: opts.method || "GET", headers, body: opts.body, signal: ctrl.signal, cache: "no-store" };
      try { fo.targetAddressSpace = "loopback"; } catch (e) {}
      res = await fetch(base + path, fo);
      lastErr = null; break;
    } catch (e) { lastErr = e; if (e && e.name === "AbortError") break; }
  }
  clearTimeout(timer);
  if (!res) {
    const e = lastErr;
    if (e && e.name === "AbortError") throw agentError("timeout", "the agent did not answer in time");
    if (isCodeError(e)) throw agentError("code", e.message);
    throw agentError("unreachable", "the agent could not be reached at 127.0.0.1:8765");
  }
  const text = await res.text();
  let data = null; try { data = JSON.parse(text); } catch (e) {}
  if (res.status === 403 && data && data.error === "origin_forbidden") {
    /* The agent answered, so it is running — this address is simply
       not on its allowed list yet. Record that and let the UI show
       the add-this-address steps. */
    agentReachable = true;
    if (agentAllowed) { agentAllowed = false; renderAgentState(); }
    throw agentError("forbidden", "this website address is not on the agent's allowed list yet", "origin_forbidden");
  }
  if (!res.ok) throw agentError("http", (data && (data.message || data.error)) || ("agent answered HTTP " + res.status), data && data.error);
  return data !== null ? data : text;
}
/* Plain-words next step for every failure kind. Never surfaces raw
   "Failed to fetch" text to the user. */
function agentErrorText(e) {
  const kind = e && e.agentKind;
  const code = e && e.agentCode;
  if (code === "origin_forbidden" || kind === "forbidden") return "This website address is not allowed yet. One-time: open this same site at http://localhost:8080 → Dashboard → Allowed websites → add " + location.origin + " — then this page unlocks by itself.";
  if (kind === "unreachable") return "Browser mode is working. For router Auto-Fix, start start-everything.bat on this PC — this page connects automatically, no setup needed.";
  if (kind === "timeout") return "Agent is busy or slow — it did not answer in time. Wait a few seconds and try again; a scan or restart already running can take a minute.";
  if (kind === "code") return "This page hit a code bug (" + e.message + ") — your agent and connection were not judged. Reload the page and try again.";
  if (kind === "http") return "The agent answered with a problem: " + e.message;
  return "Something went wrong talking to the agent (" + (e && e.message ? e.message : "unknown error") + "). Tap “Check connection” to see where it stands.";
}
function pcDnsText(s) {
  if (!s || !s.pc_dns) return "—";
  const servers = s.pc_dns.servers || [];
  return servers.length ? servers.join(", ") : (s.pc_dns.mode || "—");
}
/* Paint every connection surface from current state: Dashboard
   status card + allowed-websites controls, Auto-Fix status line and
   its start / add-address cards, and the router-login guidance. */
function renderAgentState() {
  const s = agentStatusData;
  const conn = $("#dashConnState"), status = $("#agentStatus"), originState = $("#agentOriginState");
  const startDash = $("#dashStartCard"), originDash = $("#dashOriginCard");
  const startAf = $("#agentStartCard"), originAf = $("#agentOriginCard");
  const manage = $("#dashManageOrigins");
  const origin = location.origin;
  [$("#dashOriginText"), $("#afOriginText")].forEach(el => { if (el) el.textContent = origin; });
  const thisOrigin = $("#dashThisOrigin");
  if (thisOrigin) thisOrigin.textContent = origin;
  if (startDash) startDash.hidden = agentReachable;
  if (startAf) startAf.hidden = agentReachable;
  if (originDash) originDash.hidden = !(agentReachable && !agentAllowed);
  if (originAf) originAf.hidden = !(agentReachable && !agentAllowed);
  if (manage) manage.hidden = !agentReady();
  if (s) {
    const family = s.router_family || "unknown";
    if ($("#dashAgentVersion")) $("#dashAgentVersion").textContent = "v" + (s.version || "?");
    if ($("#dashGateway")) $("#dashGateway").textContent = (s.gateway || "—") + (s.gateway_reachable ? " · reachable" : " · unreachable");
    if ($("#dashRouterLogin")) $("#dashRouterLogin").textContent = credentialsSaved ? "Saved" : "Not saved yet";
    if ($("#dashRouterFamily")) $("#dashRouterFamily").textContent = family + (family === "unknown" && credentialsSaved ? " (Scan detects it)" : "");
    if ($("#dashPcDns")) $("#dashPcDns").textContent = pcDnsText(s);
  }
  const base = s ? "Agent v" + (s.version || "?") + " is running · gateway " + (s.gateway || "—") +
    (s.gateway_reachable ? " reachable" : " unreachable") +
    " · router login " + (credentialsSaved ? "saved" : "not saved yet") +
    " · router family " + (s.router_family || "unknown") +
    " · PC DNS " + pcDnsText(s) : "";
  if (!agentReachable) {
    if (conn) { conn.textContent = "● Browser mode working — no PC start needed. Optional router Auto-Fix agent is off; start start-everything.bat and this page connects automatically."; conn.style.color = "var(--muted, inherit)"; }
    if (status) { status.textContent = "● Browser mode working — no PC start needed. Optional router Auto-Fix agent is off; start start-everything.bat and this page connects automatically."; status.style.color = "var(--muted, inherit)"; }
    if (originState) originState.innerHTML = "Allowed websites: unknown until the agent answers. <a href=\"#dashboard\">See the Dashboard →</a>";
  } else if (!agentAllowed) {
    if (conn) { conn.textContent = "⚠ " + base + " · This website address is not allowed yet — add it once from the local copy of this site (steps below)."; conn.style.color = "var(--warn, var(--accent))"; }
    if (status) { status.textContent = "⚠ " + base + " · This website address is not allowed yet."; status.style.color = "var(--warn, var(--accent))"; }
    if (originState) originState.innerHTML = "Allowed websites: <strong>" + escapeHtml(origin) + "</strong> is not on the list yet. <a href=\"#dashboard\">Add it → Dashboard</a>";
  } else {
    if (conn) { conn.textContent = "✓ Connected directly. " + base + "."; conn.style.color = "var(--good)"; }
    if (status) { status.textContent = "✓ Connected directly. " + base + "."; status.style.color = "var(--good)"; }
    if (originState) originState.innerHTML = "Allowed websites: <strong>" + escapeHtml(origin) + "</strong> is allowed — Auto-Fix runs directly, no setup needed. <a href=\"#dashboard\">Manage → Dashboard</a>";
  }
  renderLoginGuidance();
}
/* Gate for every agent-needing button: locked clicks get the right
   card (start the agent / add this address), not a doomed request.
   Returns true when the action may proceed. */
function requireAgentReady() {
  if (agentReady()) return true;
  renderAgentState();
  const card = agentReachable ? $("#agentOriginCard") : $("#agentStartCard");
  if (card) card.scrollIntoView({ behavior: "smooth", block: "center" });
  toast(agentReachable
    ? "This website address is not allowed yet — add it once from the local copy of this site (steps on screen)"
    : "Start the agent first — follow the steps in the card", "info");
  return false;
}
/* Ask the agent directly and report in plain words. Fires /status
   immediately; when the answer says this address is allowed, the
   fix plan loads right away — no extra clicks, no waiting steps. */
async function checkAgentConnection() {
  if (agentCheckInFlight) return agentStatusData;
  agentCheckInFlight = true;
  const wasReady = agentReady();
  const credsBefore = credentialsSaved;
  let s;
  try {
    s = await agentFetch("/status", { timeout: 5000 });
  } catch (e) {
    if (e.agentCode === "origin_forbidden") { agentReachable = true; agentAllowed = false; }
    else { agentReachable = false; agentAllowed = false; }
    agentCheckInFlight = false;
    renderAgentState();
    return null;
  }
  agentReachable = true;
  agentStatusData = s;
  /* Older agents may omit the field; treat a missing answer as
     allowed and let a real 403 correct the state if it comes. */
  agentAllowed = typeof s.origin_allowed === "boolean" ? s.origin_allowed : true;
  credentialsSaved = !!s.credentials_saved;
  agentCheckInFlight = false;
  renderAgentState();
  if (agentReady()) {
    if (!planLoaded && !planLoading) loadPlan();
    else if (credentialsSaved && !credsBefore && planLoaded) {
      toast("Router login saved — router fixes are unlocked", "good");
      loadPlan();
    } else if (!wasReady && planLoaded) loadPlan();
    if (dashboardVisible) refreshOrigins();
  }
  return s;
}
async function checkAgent() { return checkAgentConnection(); }
async function manualCheck(btn) {
  const label = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = "Checking…"; }
  try {
    const s = await checkAgentConnection();
    if (agentReady()) toast("Agent connected — Auto-Fix is unlocked", "good");
    else if (agentReachable) toast("Agent is running — this website address still needs adding once from the local copy of this site", "info");
    else toast("Browser mode working — browser fixes need no PC start. Router Auto-Fix is optional (start start-everything.bat and it connects automatically)", "info");
  } finally { if (btn) { btn.disabled = false; btn.textContent = label; } }
}
$("#agentCheck").addEventListener("click", e => manualCheck(e.currentTarget));
$("#dashCheckConnection").addEventListener("click", e => manualCheck(e.currentTarget));
$("#afCheckConnection").addEventListener("click", e => manualCheck(e.currentTarget));
async function copyThisOrigin() {
  try { await navigator.clipboard.writeText(location.origin); toast("Website address copied: " + location.origin, "good"); }
  catch (e) { toast("Copy blocked by the browser — select the address text and press Ctrl+C", "info"); }
}
$("#copyDashOrigin").addEventListener("click", copyThisOrigin);
$("#copyAfOrigin").addEventListener("click", copyThisOrigin);

/* ---------- allowed websites (Dashboard) ----------
   GET /origins lists built-in + user-added addresses. Adding works
   only from a built-in address (this local page, the hosted site)
   or the agent dashboard — a hosted page cannot add itself, which
   is exactly what keeps random websites from driving the agent. */
function renderOrigins() {
  const list = $("#dashOrigins");
  if (!list) return;
  if (!agentReachable) { list.innerHTML = "<p class=\"muted\">Agent is off — browser mode is working. Start start-everything.bat and this fills in automatically.</p>"; return; }
  if (!originsData) { list.innerHTML = "<p class=\"muted\">Loading your added websites…</p>"; return; }
  /* Built-in addresses work internally and are not shown to the
     user (MAYUR, v22) — only websites he added, each removable. */
  const custom = originsData.custom || [];
  if (!custom.length) { list.innerHTML = "<p class=\"muted\">No added websites yet.</p>"; return; }
  list.innerHTML = "";
  custom.forEach(o => {
    const row = document.createElement("div");
    row.className = "origin-row";
    const main = document.createElement("div");
    main.className = "origin-main";
    main.innerHTML = "<span class=\"origin-name mono\">" + escapeHtml(o) + "</span> " +
      "<span class=\"origin-badge custom\">Added by you</span>" +
      (o === location.origin ? " <span class=\"origin-badge this\">This page</span>" : "");
    row.appendChild(main);
    if (agentReady()) {
      const btn = document.createElement("button");
      btn.className = "btn btn-small";
      btn.textContent = "Remove";
      btn.addEventListener("click", () => removeOrigin(o, btn));
      row.appendChild(btn);
    }
    list.appendChild(row);
  });
}
async function refreshOrigins() {
  try {
    originsData = await agentFetch("/origins", { timeout: 6000 });
    agentReachable = true;
    if (originsData && typeof originsData.origin_allowed === "boolean") agentAllowed = originsData.origin_allowed;
  } catch (e) {
    if (e.agentKind === "unreachable" || e.agentKind === "timeout") agentReachable = false;
    originsData = null;
  }
  renderOrigins();
  renderAgentState();
}
async function addOrigin() {
  const input = $("#addOriginInput"), out = $("#dashOriginStatus");
  const origin = input.value.trim().replace(/\/+$/, "");
  if (!origin) { out.textContent = "Type the website address first — e.g. https://your-site.netlify.app"; return; }
  if (!/^https?:\/\/[^\s/]+$/i.test(origin)) { out.textContent = "That does not look like a website address. Use the form https://your-site.netlify.app (no page path at the end)."; return; }
  const btn = $("#addOriginBtn");
  btn.disabled = true; btn.textContent = "Adding…";
  try {
    await agentFetch("/origins/add", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ origin }), timeout: 10000
    });
    input.value = "";
    out.textContent = "✓ " + origin + " is now allowed. Open that site and Auto-Fix works there directly.";
    toast("Website allowed: " + origin, "good");
    await refreshOrigins();
    await checkAgentConnection();
  } catch (e) {
    out.textContent = agentErrorText(e);
    if (e.agentCode === "origin_forbidden") out.textContent = "Adding works only from this site opened locally (http://localhost:8080 → Dashboard → Allowed websites). Open that and add the address there — one time only.";
  } finally { btn.disabled = false; btn.textContent = "Add website"; }
}
async function removeOrigin(origin, btn) {
  const out = $("#dashOriginStatus");
  if (origin === location.origin &&
      !confirm("Remove this website (" + origin + ")? This page will lock until the address is added again from the local site.")) return;
  if (btn) { btn.disabled = true; btn.textContent = "Removing…"; }
  if (out) out.textContent = "Removing " + origin + "…";
  try {
    const data = await agentFetch("/origins/remove", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ origin }), timeout: 10000
    });
    if (data && Array.isArray(data.custom)) {
      originsData = data;
      if (typeof data.origin_allowed === "boolean") agentAllowed = data.origin_allowed;
      else if (origin === location.origin) agentAllowed = false;
    }
    const msg = "✓ Removed: " + origin + " can no longer use this agent. Other allowed websites stay allowed.";
    if (out) out.textContent = msg;
    toast(msg, "good");
    renderOrigins();
    await refreshOrigins();
    await checkAgentConnection();
    if (out) out.textContent = msg;
  } catch (e) {
    let msg = "Remove could not finish. " + agentErrorText(e);
    if (e.agentCode === "origin_forbidden")
      msg = "Remove was refused by the agent. If the agent is older than v1.3.1, replace it with the v22 agent package and restart it (start-everything.bat), then tap Remove again. Only " + origin + " would be removed — other allowed websites stay.";
    if (out) out.textContent = msg;
    toast(msg, "bad");
    if (btn) { btn.disabled = false; btn.textContent = "Remove"; }
  }
}
$("#addOriginBtn").addEventListener("click", addOrigin);
$("#addOriginInput").addEventListener("keydown", e => { if (e.key === "Enter") addOrigin(); });
$("#refreshOrigins").addEventListener("click", async e => {
  const btn = e.currentTarget;
  btn.disabled = true; btn.textContent = "Refreshing…";
  try { await checkAgentConnection(); await refreshOrigins(); } finally { btn.disabled = false; btn.textContent = "Refresh"; }
});
/* Live status: /status fires immediately on load, then every 5 s
   while the page is visible. The allowed-websites list refreshes
   while the Dashboard is on screen. Unlocking is automatic: the
   moment the agent answers "allowed", the plan loads. */
const dashObserver = new IntersectionObserver(entries => {
  entries.forEach(en => {
    dashboardVisible = en.isIntersecting;
    if (dashboardVisible && agentReachable) refreshOrigins();
  });
}, { threshold: 0.05 });
const dashSection = document.getElementById("dashboard");
if (dashSection) dashObserver.observe(dashSection);
checkAgentConnection();
refreshOrigins();
setInterval(() => { if (!document.hidden) checkAgentConnection(); }, 5000);

/* Router-login guidance: connected but no router login saved means
   router-changing fixes cannot run. Show one clear amber card with
   the exact steps and lock those fix cards; the 5-second status
   poll clears the locks by itself the moment the login is saved. */
function renderLoginGuidance() {
  const g = $("#loginGuide");
  if (g) g.hidden = !(agentReady() && !credentialsSaved);
  const state = $("#routerLoginState"), saveBtn = $("#saveRouterLogin");
  const userIn = $("#routerUsername"), passIn = $("#routerPassword");
  if (state) {
    if (!agentReachable) state.textContent = "Agent is off — start start-everything.bat and saving unlocks here automatically.";
    else if (!agentAllowed) state.textContent = "This website address is not allowed yet — add it once from the local copy of this site (steps below), then saving unlocks here.";
    else if (credentialsSaved) state.textContent = "✓ Router login is saved on this PC. Enter a new one below only if it changed.";
    else state.textContent = "Router login not saved yet — enter it below to unlock router fixes.";
  }
  const canSave = agentReady();
  if (saveBtn) saveBtn.disabled = !canSave;
  if (userIn) userIn.disabled = !canSave;
  if (passIn) passIn.disabled = !canSave;
}
/* Save router login from THIS page straight to the agent on this PC.
   Password travels browser -> 127.0.0.1 only; never to the hosted
   site, never into localStorage; field cleared right after save. */
async function saveRouterLogin(ev) {
  if (ev) ev.preventDefault();
  const userIn = $("#routerUsername"), passIn = $("#routerPassword");
  const out = $("#routerLoginStatus"), btn = $("#saveRouterLogin");
  const username = (userIn.value || "").trim();
  const password = passIn.value || "";
  if (!agentReady()) { out.textContent = "Agent not ready yet — check the connection status above first."; return; }
  if (!password) { out.textContent = "Type the router admin password first."; passIn.focus(); return; }
  btn.disabled = true; btn.textContent = "Saving…";
  try {
    const res = await agentFetch("/credentials", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }), timeout: 10000
    });
    passIn.value = "";
    credentialsSaved = true;
    out.textContent = "✓ " + ((res && res.message) || "Saved on this PC only.");
    toast("Router login saved — fixes unlocked", "good");
    renderAgentState();
    await checkAgentConnection();
    if (planLoaded || agentReady()) loadPlan();
  } catch (e) {
    out.textContent = "Could not save. " + agentErrorText(e);
  } finally {
    btn.disabled = !agentReady(); btn.textContent = "Save on this PC";
  }
}
const _rlForm = $("#routerLoginForm");
if (_rlForm) _rlForm.addEventListener("submit", saveRouterLogin);
const _rlToggle = $("#toggleRouterPassword");
if (_rlToggle) _rlToggle.addEventListener("click", () => {
  const p = $("#routerPassword");
  const show = p.type === "password";
  p.type = show ? "text" : "password";
  _rlToggle.textContent = show ? "Hide" : "Show";
});
const _rlScan = $("#routerLoginScan");
if (_rlScan) _rlScan.addEventListener("click", () => {
  if (!requireAgentReady()) return;
  document.getElementById("autofix").scrollIntoView({ behavior: "smooth" });
  loadPlan();
});
$("#loginRecheck").addEventListener("click", async () => {
  const btn = $("#loginRecheck");
  btn.disabled = true; btn.textContent = "Checking…";
  try {
    await checkAgentConnection();
    if (credentialsSaved) { toast("Router login found — fixes unlocked", "good"); if (planLoaded) await loadPlan(); }
    else toast("Router login still not saved — save it in Dashboard → Router login above, then tap Recheck", "info");
  } finally { btn.disabled = false; btn.textContent = "I've saved it — recheck"; }
});
/* Which fixes are locked while no router login is saved? Prefer the
   agent's own flags (v1.2.6+: locked / requires_login /
   partial_without_login). Older agents: infer — router-changing
   fixes lock, except restart (its guided physical fallback needs no
   login) and the read-only security check (runs partial). */
function fixLocked(f) {
  if (typeof f.locked === "boolean") return f.locked;
  if (typeof f.requires_login === "boolean") return f.requires_login && !f.partial_without_login && !credentialsSaved;
  const id = f.fix_id || f.id || f.fix;
  if (id === "restart_router" || id === "security_report" || id === "stability_check" || id === "dns_pc") return false;
  return !!f.changes_router && !credentialsSaved;
}
function fixLoginNote(f) {
  const id = f.fix_id || f.id || f.fix;
  if (credentialsSaved) return "";
  if (id === "security_report" || f.partial_without_login) return "Partial without router login — save it for the full check (WPS, firmware).";
  if (id === "restart_router" && typeof f.locked !== "boolean") return "Without router login the agent uses the guided physical restart (unplug countdown).";
  return "";
}
/* The agent wraps fix outcomes: POST /fix returns
   {fix_id, title, result:{ok, message, ...}, speed_before, ...}.
   Unwrap once so every reader sees the real outcome. */
function unwrapFix(r) {
  if (r && typeof r === "object" && r.result && typeof r.result === "object") return r.result;
  return r || {};
}
function speedMbps(s) {
  if (s === null || s === undefined) return null;
  if (typeof s === "number") return s;
  if (s.download && typeof s.download.mbps === "number") return s.download.mbps;
  if (typeof s.mbps === "number") return s.mbps;
  return null;
}
function isCredentialsMissing(res) {
  if (!res || res.ok !== false) return false;
  if (res.reason === "credentials_missing" || res.error === "credentials_missing") return true;
  return /credentials|router login|save (your|the) (router )?login|no (router )?password|login (is )?not (saved|available)|password.*not (saved|entered)/i.test(res.message || "");
}
function guidanceHtml(message) {
  return "<div class=\"guidance-card\"><strong>Router login needed.</strong> " + escapeHtml(message || "This fix needs your router login saved in the agent.") +
    "<p>Save it in this site: <strong>Dashboard → Router login</strong> above → <strong>Save on this PC</strong>. The locks clear automatically, then tap Approve &amp; run again.</p>" +
    "<a class=\"btn btn-primary btn-small\" href=\"#dashboard\">Go to Router login ↑</a></div>";
}
function fixResultText(r) {
  const res = unwrapFix(r);
  if (!res || typeof res !== "object") return String(res || "");
  let t = (res.ok === false ? "✗ Not done. " : "✓ ") + (res.message || res.detail || res.summary || (res.ok ? "Done." : ""));
  if (res.report && Array.isArray(res.report.checks)) {
    const icon = st => st === "ok" ? "✓" : st === "warn" ? "⚠" : st === "bad" ? "✗" : "?";
    res.report.checks.forEach(c => { t += "\n" + icon(c.status) + " " + c.name + ": " + c.detail; });
  }
  if (res.before || res.after) t += "\nBefore: " + JSON.stringify(res.before) + " → After: " + JSON.stringify(res.after);
  const sb = speedMbps(r && r.speed_before), sa = speedMbps(r && r.speed_after);
  if (r && r.delta && r.delta.download_before_mbps !== undefined) t += "\nSpeed: " + fmt(r.delta.download_before_mbps) + " → " + fmt(r.delta.download_after_mbps) + " Mbps (" + (r.delta.download_change_pct >= 0 ? "+" : "") + fmt(r.delta.download_change_pct) + "%)";
  else if (sb !== null && sa !== null) t += "\nSpeed: " + fmt(sb) + " → " + fmt(sa) + " Mbps";
  if (res.down_after_s !== undefined) t += "\nRouter offline after " + res.down_after_s + "s, back after " + res.back_after_s + "s" + (res.login_ok ? ", fresh login verified" : "");
  if (res.fallback_fix === "dns_pc") t += "\n→ Use the “Set fastest DNS on this PC” card instead — it needs no router login.";
  if (res.physical_restart) t += "\nGuided physical restart: unplug for " + (res.physical_restart.countdown_s || 30) + " s — the countdown below walks you through it.";
  return t;
}
function isPhysicalRestart(r) {
  const res = unwrapFix(r);
  return !!(res && (res.physical_restart || res.outcome === "physical_restart" || res.reason === "physical_restart"));
}
/* Fix results are remembered per fix id so reloading the plan (which
   re-renders every card) never wipes the outcome the user just earned.
   Each entry: {text, guidance} — guidance renders the login card. */
const fixResults = {};
function renderFixResult(out, entry) {
  if (!entry) { out.innerHTML = ""; return; }
  if (entry.guidance) {
    out.innerHTML = "<div class=\"fix-result-text\"></div>" + guidanceHtml(entry.guidanceMessage || entry.text);
    out.querySelector(".fix-result-text").textContent = entry.text;
  } else if (entry.speedDrop) {
    out.innerHTML = "<div class=\"fix-result-text\"></div>" +
      "<div class=\"guidance-card speed-drop-card\"><strong>⚠ Speed dropped more than 50% on re-test (median of 2).</strong>" +
      "<p>It may be a line spike. If pages feel slower, undo this fix now — your previous setting is restored.</p>" +
      "<button class=\"btn btn-primary\" data-undo-fix>Undo this fix</button></div>";
    out.querySelector(".fix-result-text").textContent = entry.text;
    const ub = out.querySelector("[data-undo-fix]");
    if (ub) ub.addEventListener("click", () => withBusy(ub, "Undoing…", async () => {
      try {
        const r = await agentFetch("/undo", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}", timeout: 60000 });
        toast(fixResultText(r).split("\n")[0], unwrapFix(r).ok === false ? "bad" : "good");
        loadPlan();
      } catch (e) { toast("Undo could not finish. " + agentErrorText(e), "bad"); }
    }));
  } else out.textContent = entry.text;
}
function currentDnsRace() {
  if (window.__dnsRace) return window.__dnsRace;
  try { const r = JSON.parse(localStorage.getItem("wifiLocal.dnsRace") || "null"); if (r && r.primary) { window.__dnsRace = r; return r; } } catch (e) {}
  return null;
}
async function loadPlan() {
  if (planLoading) return;
  planLoading = true;
  const plan = $("#agentPlan");
  plan.innerHTML = "<p class=\"muted\">Building your fix plan…</p>";
  try {
    const race = currentDnsRace();
    const data = await agentFetch("/plan", race
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ dns_race: race }), timeout: 90000 }
      : { timeout: 90000 });
    /* Agent shape: {gateway, gateway_reachable, scan, plan:[{fix_id,
       title, description, reason, changes_router, changes_pc}], flags}. */
    const fixes = (data && (data.plan || data.fixes || data.items)) || [];
    planLoaded = true;
    /* The plan carries the agent's own credential state — sync to it
       so locks always match the agent's truth. */
    if (data && typeof data.credentials_saved === "boolean") {
      credentialsSaved = data.credentials_saved;
      renderLoginGuidance();
    }
    if (!fixes.length) { plan.innerHTML = "<p class=\"muted\">The agent's plan is empty right now — its scan found nothing to fix. Tap “Scan &amp; build plan” to re-check.</p>"; return; }
    plan.innerHTML = "";
    fixes.forEach(f => {
      const id = f.fix_id || f.id || f.fix;
      const locked = fixLocked(f);
      const card = document.createElement("div");
      card.className = "plan-card" + (locked ? " locked" : "");
      card.dataset.fixId = id;
      card.innerHTML = "<h4>" + escapeHtml(f.title || f.name || id) + "</h4><p>" + escapeHtml(f.reason || f.why || f.description || "") + "</p>" +
        (locked ? "<p class=\"lock-note\">🔒 " + escapeHtml(f.lock_reason || "Needs router login") + " — save it in Dashboard → Router login above, then this unlocks automatically.</p>"
          : (fixLoginNote(f) ? "<p class=\"lock-note partial\">" + escapeHtml(fixLoginNote(f)) + "</p>" : "")) +
        "<button class=\"btn btn-primary btn-small\">" + (locked ? "🔒 Needs router login" : "Approve &amp; run") + "</button>" +
        "<div class=\"plan-progress\" hidden><span class=\"spinner\" aria-hidden=\"true\"></span><span class=\"plan-stage\">Working…</span></div>" +
        "<div class=\"plan-result\"></div>";
      const btn = $("button", card), out = $(".plan-result", card), prog = $(".plan-progress", card);
      if (fixResults[id]) renderFixResult(out, fixResults[id]);
      if (f.done) { if (!fixResults[id]) out.textContent = "✓ Already done."; btn.disabled = true; }
      if (locked) btn.disabled = true;
      if (runningFixes.has(id)) { btn.disabled = true; btn.textContent = "Working…"; prog.hidden = false; }
      btn.addEventListener("click", () => runAgentFix(id, btn, out, prog));
      plan.appendChild(card);
    });
  } catch (e) {
    plan.innerHTML = "<p class=\"muted\">Could not load the plan. " + escapeHtml(agentErrorText(e)) + "</p>";
  } finally { planLoading = false; }
}
/* Fix-card state machine: idle → working (spinner + stage + elapsed,
   button locked, result cleared) → done/failed (progress removed
   completely, result shown). "Working…" and a result never coexist. */
async function runAgentFix(id, btn, out, prog) {
  if (runningFixes.has(id)) return;
  runningFixes.add(id);
  const isRestart = /restart/i.test(id);
  const stage = prog ? $(".plan-stage", prog) : null;
  const t0 = Date.now();
  const slowAfter = isRestart ? 240 : 90;
  let stageText = isRestart ? "Asking the router to restart…" : "Working…";
  const paintStage = () => {
    if (!stage) return;
    const secs = Math.round((Date.now() - t0) / 1000);
    stage.textContent = stageText + " (" + secs + "s)" +
      (secs >= slowAfter ? " — still working: your router is slow. Keep waiting or check the agent console; this button stays locked so the fix can't run twice." : "");
  };
  out.innerHTML = "";
  if (prog) prog.hidden = false;
  btn.disabled = true; btn.textContent = "Working…";
  paintStage();
  const tickTimer = setInterval(paintStage, 1000);
  if (isRestart) showRestartPanel(stageText);
  const pollTimer = setInterval(async () => {
    try {
      const p = await agentFetch("/fix-progress", { timeout: 5000 });
      const pr = (p && p.progress) || p || {};
      if (pr.active && (pr.message || pr.stage)) {
        stageText = pr.message || pr.stage;
        if (isRestart) { showRestartPanel(stageText); setRestartBar(typeof pr.percent === "number" ? pr.percent : Math.min(95, (pr.elapsed_s || 0) / 1.8)); }
      }
    } catch (e) { /* progress is best-effort; the fix call itself decides */ }
  }, 1500);
  const finish = entry => {
    clearInterval(tickTimer); clearInterval(pollTimer);
    runningFixes.delete(id);
    if (prog) { prog.hidden = true; if (stage) stage.textContent = ""; }
    renderFixResult(out, entry);
    fixResults[id] = entry;
  };
  try {
    const r = await agentFetch("/fix", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ fix_id: id, verify_speed: true, params: currentDnsRace() ? { dns_race: currentDnsRace() } : {} }), timeout: isRestart ? 600000 : 300000
    });
    const res = unwrapFix(r);
    const text = fixResultText(r);
    const credsMissing = res.reason === "credentials_missing" || isCredentialsMissing(res);
    const speedDrop = !!(res.speed_drop_warning || (r && r.delta && r.delta.speed_drop_warning) ||
      (r && r.delta && typeof r.delta.download_change_pct === "number" && r.delta.download_change_pct < -50));
    finish(credsMissing ? { text, guidance: true, guidanceMessage: res.message || text } : { text, guidance: false, speedDrop });
    recordFix("agent:" + id, text.split("\n")[0]);
    if (credsMissing) {
      credentialsSaved = false; renderLoginGuidance();
      toast("Router login needed — follow the amber card", "info");
    } else if (isPhysicalRestart(r)) {
      await physicalRestartFlow(r);
    } else if (isRestart) {
      showRestartPanel(text);
      setRestartBar(100);
      toast("Restart finished — re-testing speed", "info");
      await sleep(1500);
      await runSpeedTest("after-restart");
    } else {
      toast(res.ok === false ? "Fix not applied — see details" : "Fix applied", res.ok === false ? "bad" : "good");
    }
    checkAgentConnection();
    loadPlan();
  } catch (e) {
    const text = "✗ " + agentErrorText(e);
    finish({ text, guidance: false });
    if (isRestart) showRestartPanel("The agent could not complete the restart. " + agentErrorText(e) + " You can still restart physically: unplug the router for 30 seconds, plug it back in, wait 2–3 minutes, then re-run the speed test.");
    toast("Fix failed — see the card for the next step", "bad");
  }
  btn.disabled = false; btn.textContent = "Approve & run";
}
function showRestartPanel(text) {
  $("#restartPanel").hidden = false;
  $("#restartStage").textContent = text;
}
function setRestartBar(pct) { $("#restartBar").style.width = pct + "%"; }
async function pollRestartProgress() {
  try {
    const p = await agentFetch("/fix-progress", { timeout: 5000 });
    /* Agent shape: {ok, progress:{active, stage, message, elapsed_s}}. */
    const pr = (p && p.progress) || p || {};
    if (pr.message || pr.stage) showRestartPanel(pr.message || pr.stage);
    if (typeof pr.percent === "number") setRestartBar(pr.percent);
    else if (pr.elapsed_s !== undefined) setRestartBar(Math.min(95, pr.elapsed_s / 1.8));
  } catch (e) {}
}
async function physicalRestartFlow(r) {
  const res = unwrapFix(r);
  const countdownS = (res && res.physical_restart && res.physical_restart.countdown_s) || 30;
  const windowS = (res && res.physical_restart && res.physical_restart.return_window_s) || 240;
  showRestartPanel("Guided physical restart: unplug the router's power now and keep it unplugged during the countdown.");
  const cd = $("#restartCountdown"); cd.hidden = false;
  for (let s = countdownS; s >= 0; s--) { cd.textContent = s + "s"; setRestartBar(100 * (countdownS - s) / countdownS * 0.4); await sleep(1000); }
  cd.textContent = "Plug it back in";
  showRestartPanel("Plug the router back in. Waiting for it to return…");
  const t0 = Date.now();
  let back = false;
  while (Date.now() - t0 < windowS * 1000) {
    try {
      const g = await agentFetch("/gateway-check", { timeout: 5000 });
      if (g && (g.reachable || g.gateway_reachable)) { back = true; break; }
    } catch (e) {}
    setRestartBar(40 + Math.min(55, (Date.now() - t0) / (windowS * 10)));
    await sleep(3000);
  }
  cd.hidden = true;
  if (!back) { showRestartPanel("Router has not answered within " + Math.round(windowS / 60) + " minutes. Check its power and cables, then run the speed test manually."); return; }
  showRestartPanel("Router is back. Confirming with the agent and re-testing speed…");
  setRestartBar(100);
  recordFix("physical-restart", "Physical restart completed (guided)");
  /* Agent API: POST /physical-restart/result proves the router is back,
     re-tests speed agent-side and logs before/after. */
  try {
    const res = await agentFetch("/physical-restart/result", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ download_before_mbps: lastResult ? lastResult.down : null }),
      timeout: 180000
    });
    showRestartPanel(fixResultText(res));
    toast(res && res.ok === false ? "Agent could not confirm the restart" : "Restart confirmed — running the browser speed test too", res && res.ok === false ? "bad" : "good");
  } catch (e) {
    showRestartPanel("Router is back (gateway answering). Agent confirmation failed: " + agentErrorText(e) + " Running the browser speed test instead.");
  }
  await sleep(1500);
  await runSpeedTest("after-physical-restart");
}
/* Every agent-needing button goes through requireAgentReady() first:
   a locked click shows the right card instead of a raw fetch error. */
$("#agentScan").addEventListener("click", () => withBusy($("#agentScan"), "Scanning…", async () => {
  if (!requireAgentReady()) return;
  toast("Scanning your network…", "info");
  try {
    const scan = await agentFetch("/scan", { timeout: 120000 });
    const out = $("#agentResult");
    if (scan && scan.verdict) out.textContent = "Scan: " + scan.verdict;
    await loadPlan();
    await checkAgentConnection(); /* refresh family/login in the status line */
    toast("Scan complete — plan updated", "good");
  } catch (e) { toast("Scan could not finish. " + agentErrorText(e), "bad"); }
}));
$("#agentSpeed").addEventListener("click", () => withBusy($("#agentSpeed"), "Testing…", async () => {
  if (!requireAgentReady()) return;
  toast("Agent speed test running…", "info");
  try {
    const s = await agentFetch("/speed", { timeout: 180000 });
    /* Agent shape: {ok, latency:{ping_ms,jitter_ms}, download:{mbps},
       upload:{mbps}, bufferbloat:{grade,delta_ms}}. */
    const down = s.download ? s.download.mbps : (s.download_mbps || s.down);
    const up = s.upload ? s.upload.mbps : (s.upload_mbps || s.up);
    const ping = s.latency ? s.latency.ping_ms : s.ping_ms;
    const grade = s.bufferbloat ? s.bufferbloat.grade : null;
    $("#agentResult").textContent = "Agent speed test: " + fmt(down) + " down / " + fmt(up) + " up Mbps · ping " + fmt(ping, 0) + " ms" +
      (grade ? " · bufferbloat " + grade : "") + " (measured by the agent on this PC).";
    toast("Agent: " + fmt(down) + " down / " + fmt(up) + " up Mbps", "good");
    checkAgentConnection();
  } catch (e) { toast("Agent speed test could not finish. " + agentErrorText(e), "bad"); }
}));
$("#agentDns").addEventListener("click", () => withBusy($("#agentDns"), "Comparing…", async () => {
  if (!requireAgentReady()) return;
  try {
    const d = await agentFetch("/dns", { timeout: 60000 });
    /* Agent shape: {ok, resolvers:[{ip,name,udp_ms,doh_ms}], fastest}. */
    const rows = (d.resolvers || []).map(r => {
      const ms = r.udp_ms !== null && r.udp_ms !== undefined ? r.udp_ms : r.doh_ms;
      return r.name + " (" + r.ip + "): " + (ms === null || ms === undefined ? "no answer" : fmt(ms, 0) + " ms");
    });
    const f = d.fastest;
    $("#agentResult").textContent = "DNS compared by the agent — " + rows.join(" · ") +
      (f ? ". Fastest: " + f.name + " (" + f.ip + ")." : ". " + (d.message || "No resolver answered."));
    toast(f ? "Fastest DNS: " + f.name + " (" + f.ip + ")" : "No resolver answered", f ? "good" : "bad");
  } catch (e) { toast("DNS compare could not finish. " + agentErrorText(e), "bad"); }
}));
$("#agentUndo").addEventListener("click", () => withBusy($("#agentUndo"), "Undoing…", async () => {
  if (!requireAgentReady()) return;
  try {
    const r = await agentFetch("/undo", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}", timeout: 60000 });
    toast(fixResultText(r).split("\n")[0], unwrapFix(r).ok === false ? "bad" : "good");
    loadPlan();
  } catch (e) { toast("Undo could not finish. " + agentErrorText(e), "bad"); }
}));
$("#agentLogBtn").addEventListener("click", () => withBusy($("#agentLogBtn"), "Loading…", async () => {
  if (!requireAgentReady()) return;
  const log = $("#agentLog");
  try {
    const data = await agentFetch("/log", { timeout: 15000 });
    log.hidden = false;
    /* Agent shape: {ok, entries:[{ts, action, ok, message}]}. */
    const entries = (data && data.entries) || [];
    log.textContent = entries.length
      ? entries.slice(-30).map(en => new Date(en.ts).toLocaleString() + "  " + (en.ok ? "OK  " : "FAIL") + "  " + en.action + (en.message ? " — " + en.message : "")).join("\n")
      : "The agent's log is empty so far — run a scan or a fix and entries will appear here.";
  } catch (e) { log.hidden = false; log.textContent = "Could not load the activity log. " + agentErrorText(e); }
}));

/* ---------- live monitor ---------- */
function drawMonitor() {
  const cv = $("#monitorCanvas"), ctx = cv.getContext("2d");
  const W = cv.width, H = cv.height;
  ctx.clearRect(0, 0, W, H);
  const styles = getComputedStyle(document.documentElement);
  const accent = styles.getPropertyValue("--accent").trim() || "#22d3ee";
  const muted = styles.getPropertyValue("--muted").trim() || "#9db2c8";
  ctx.strokeStyle = muted; ctx.globalAlpha = 0.35; ctx.lineWidth = 1;
  for (let i = 1; i < 4; i++) { ctx.beginPath(); ctx.moveTo(0, H * i / 4); ctx.lineTo(W, H * i / 4); ctx.stroke(); }
  ctx.globalAlpha = 1;
  if (monitorSamples.length < 2) return;
  const maxV = Math.max(120, ...monitorSamples.map(s => s.ms)) * 1.15;
  const med = median(monitorSamples.map(s => s.ms)) || 0;
  ctx.strokeStyle = accent; ctx.lineWidth = 2.5; ctx.beginPath();
  monitorSamples.forEach((s, i) => {
    const x = W * i / Math.max(149, monitorSamples.length - 1);
    const y = H - 8 - (H - 24) * (s.ms / maxV);
    i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
  });
  ctx.stroke();
  ctx.fillStyle = "#f87171";
  monitorSamples.forEach((s, i) => {
    if (s.ms > Math.max(150, med * 2.2)) {
      const x = W * i / Math.max(149, monitorSamples.length - 1);
      const y = H - 8 - (H - 24) * (s.ms / maxV);
      ctx.beginPath(); ctx.arc(x, y, 4, 0, Math.PI * 2); ctx.fill();
    }
  });
  ctx.fillStyle = muted; ctx.font = "12px sans-serif";
  ctx.fillText(fmt(maxV, 0) + " ms", 8, 16);
}
function monitorSummary() {
  if (!monitorSamples.length) return;
  const vals = monitorSamples.map(s => s.ms);
  const med = median(vals), mx = Math.max(...vals), mn = Math.min(...vals);
  const spikes = vals.filter(v => v > Math.max(150, med * 2.2)).length;
  const mins = (Date.now() - monitorStart) / 60000;
  $("#monitorSummary").textContent = monitorSamples.length + " samples over " + fmt(mins, 1) + " min · typical " + fmt(med, 0) +
    " ms · best " + fmt(mn, 0) + " · worst " + fmt(mx, 0) + " · " + spikes + " spike" + (spikes === 1 ? "" : "s") +
    (spikes > 3 ? " — frequent spikes point to instability (see your verdict)." : spikes ? " — occasional spikes are normal." : " — steady line.");
}
async function monitorTick() {
  try {
    const ms = await pingOnce();
    monitorSamples.push({ ms, ts: Date.now() });
    if (monitorSamples.length > 150) monitorSamples.shift();
    $("#monitorNow").textContent = fmt(ms, 0) + " ms";
  } catch (e) {
    $("#monitorNow").textContent = "no reply";
  }
  drawMonitor(); monitorSummary();
  if (Date.now() - monitorStart > 5 * 60000) stopMonitor("5-minute session complete.");
}
function stopMonitor(note) {
  if (monitorTimer) clearInterval(monitorTimer);
  monitorTimer = null;
  $("#monitorStart").disabled = false; $("#monitorStop").disabled = true;
  if (note) toast(note, "info");
  monitorSummary();
}
$("#monitorStart").addEventListener("click", () => {
  monitorSamples = []; monitorStart = Date.now();
  $("#monitorStart").disabled = true; $("#monitorStop").disabled = false;
  monitorTick();
  monitorTimer = setInterval(monitorTick, 2000);
  toast("Monitor running — probing every 2 seconds", "info");
});
$("#monitorStop").addEventListener("click", () => stopMonitor("Monitor stopped."));

/* ---------- history / report ---------- */
function saveRun(r) {
  const runs = store.get("runs", []);
  runs.push({ ts: r.ts, down: r.down, up: r.up, ping: r.ping, jitter: r.jitter, bloat: r.bloatGrade, plan: r.plan });
  store.set("runs", runs.slice(-40));
  renderHistory();
}
function drawTrend() {
  const cv = $("#trendCanvas"), ctx = cv.getContext("2d");
  const W = cv.width, H = cv.height;
  ctx.clearRect(0, 0, W, H);
  const runs = store.get("runs", []);
  const styles = getComputedStyle(document.documentElement);
  const accent = styles.getPropertyValue("--accent").trim() || "#22d3ee";
  const muted = styles.getPropertyValue("--muted").trim() || "#9db2c8";
  if (runs.length < 2) { ctx.fillStyle = muted; ctx.font = "13px sans-serif"; ctx.fillText("Run at least two tests to see your trend.", 12, H / 2); return; }
  const maxV = Math.max(...runs.map(r => r.down)) * 1.15;
  ctx.strokeStyle = accent; ctx.lineWidth = 2.5; ctx.beginPath();
  runs.forEach((r, i) => {
    const x = 14 + (W - 28) * i / (runs.length - 1);
    const y = H - 16 - (H - 36) * (r.down / maxV);
    i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
  });
  ctx.stroke();
  ctx.fillStyle = accent;
  runs.forEach((r, i) => {
    const x = 14 + (W - 28) * i / (runs.length - 1);
    const y = H - 16 - (H - 36) * (r.down / maxV);
    ctx.beginPath(); ctx.arc(x, y, 3.5, 0, Math.PI * 2); ctx.fill();
  });
  ctx.fillStyle = muted; ctx.font = "12px sans-serif";
  ctx.fillText("Download Mbps over your last " + runs.length + " runs · peak " + fmt(maxV / 1.15) + " Mbps", 12, 16);
}
function renderHistory() {
  const runs = store.get("runs", []);
  const list = $("#historyList");
  drawTrend();
  if (!runs.length) { list.innerHTML = "<p class=\"muted\">No runs recorded yet.</p>"; return; }
  list.innerHTML = [...runs].reverse().slice(0, 10).map(r =>
    "<div class=\"history-row\"><span>" + new Date(r.ts).toLocaleString() + "</span><span><strong>" + fmt(r.down) + "</strong> ↓ · " + fmt(r.up) + " ↑ · " + fmt(r.ping, 0) + " ms · bloat " + (r.bloat || "–") + "</span></div>").join("");
  const base = store.get("baseline", null);
  const line = $("#baselineLine");
  if (base && runs.length) {
    const latest = runs[runs.length - 1];
    const pct = 100 * (latest.down - base.down) / Math.max(base.down, 0.1);
    line.textContent = "Baseline (" + new Date(base.ts).toLocaleDateString() + "): " + fmt(base.down) + " Mbps · latest is " + (pct >= 0 ? "+" : "") + fmt(pct, 0) + "% vs baseline.";
  } else line.textContent = "";
  renderReport();
}
function reportText() {
  const r = lastResult;
  const v = store.get("verdict", null);
  const fixes = store.get("fixesDone", []);
  const lines = ["Wi-Fi Check & Fix — report", "Generated " + new Date().toLocaleString(), ""];
  if (r) {
    lines.push("Latest speed test (" + new Date(r.ts).toLocaleString() + "):");
    lines.push("  Download " + fmt(r.down) + " Mbps · Upload " + fmt(r.up) + " Mbps");
    lines.push("  Ping " + fmt(r.ping, 0) + " ms idle → " + fmt(r.loadedPing, 0) + " ms loaded (bufferbloat " + r.bloatGrade + ", +" + fmt(r.bloatAdded, 0) + " ms)");
    lines.push("  Jitter " + fmt(r.jitter, 0) + " ms · probe loss ~" + (r.loss || 0) + "%" + (r.plan ? " · " + Math.round(100 * r.down / r.plan) + "% of " + r.plan + " Mbps plan" : ""));
  } else lines.push("No speed test recorded yet.");
  if (spots.length) {
    lines.push("", "Walk test:");
    spots.forEach(s => lines.push(s.failed
      ? "  " + s.name + ": test failed (" + s.error + ") — no number recorded"
      : "  " + s.name + ": " + fmt(s.down) + " Mbps · " + spotPingText(s) + " — " + spotEvidence(s)));
  }
  if (v) lines.push("", v.title, v.text, v.next);
  if (fixes.length) {
    lines.push("", "Fixes recorded:");
    fixes.slice(-12).forEach(f => lines.push("  " + new Date(f.ts).toLocaleString() + " — " + f.note));
  }
  return lines.join("\n");
}
function renderReport() {
  const body = $("#reportBody");
  if (!lastResult && !spots.length) { body.innerHTML = "<p class=\"muted\">Run a speed test and the report fills itself in.</p>"; return; }
  body.innerHTML = "<pre style=\"white-space:pre-wrap;font-family:inherit;margin:0\">" + escapeHtml(reportText()) + "</pre>";
}
$("#setBaseline").addEventListener("click", () => {
  const runs = store.get("runs", []);
  if (!runs.length) { toast("Run a test first", "bad"); return; }
  store.set("baseline", runs[runs.length - 1]);
  renderHistory(); toast("Baseline set from the latest run", "good");
});
$("#copyReport").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText(reportText()); toast("Report copied", "good"); }
  catch (e) { toast("Copy blocked by the browser — use Print instead", "bad"); }
});
$("#printReport").addEventListener("click", () => window.print());
/* Scheduled re-check reminders were removed at the user's request
   (v12): no banner, no controls. Clear any stored reminder state from
   older versions so nothing can reappear. Manual testing stays. */
try {
  localStorage.removeItem("wifiLocal.recheckDue");
  localStorage.removeItem("wifiLocal.recheck");
} catch (e) {}

/* ---------- complaint generator (recorded facts only) ---------- */
$("#genComplaint").addEventListener("click", () => {
  const r = lastResult;
  const out = $("#complaintText");
  if (!r) { out.value = "Run a speed test first — the complaint is built only from recorded numbers."; return; }
  const fixes = store.get("fixesDone", []);
  const didRestart = fixes.some(f => /restart/i.test(f.id) || /restart/i.test(f.note));
  const didDns = fixes.some(f => /dns/i.test(f.id) || /dns/i.test(f.note));
  const steps = [];
  if (didDns) steps.push("set the fastest measured DNS resolver");
  if (didRestart) steps.push("restarted the router and re-tested");
  const measuredCount = spots.filter(s => !s.failed && typeof s.down === "number").length;
  if (measuredCount) steps.push("tested beside the router and at " + measuredCount + " spot(s) in the home");
  const lines = [
    "Subject: Broadband speed far below plan — request for line check",
    "",
    "Hello,",
    "",
    "My connection is performing far below the subscribed plan" + (r.plan ? " of " + r.plan + " Mbps" : "") + ". Measured on " + new Date(r.ts).toLocaleString() + ":",
    "  Download: " + fmt(r.down) + " Mbps" + (r.plan ? " (" + Math.round(100 * r.down / r.plan) + "% of plan)" : ""),
    "  Upload: " + fmt(r.up) + " Mbps",
    "  Ping: " + fmt(r.ping, 0) + " ms idle, rising to " + fmt(r.loadedPing, 0) + " ms under load (bufferbloat grade " + r.bloatGrade + ")",
    "  Jitter: " + fmt(r.jitter, 0) + " ms",
  ];
  const measuredSpots = spots.filter(s => !s.failed && typeof s.down === "number");
  if (measuredSpots.length) {
    lines.push("", "Spot tests:");
    measuredSpots.forEach(s => lines.push("  " + s.name + ": " + fmt(s.down) + " Mbps, " + spotPingText(s) + " (" + spotEvidence(s) + ")"));
  }
  if (steps.length) lines.push("", "Steps already taken at my end: " + steps.join("; ") + ". The problem persists after these steps.");
  else lines.push("", "The problem persists across devices and times of day.");
  lines.push("", "Please check the line and the router/ONT at your end, and let me know the findings. I can share the full measurement log if needed.", "", "Thank you.");
  out.value = lines.join("\n");
  toast("Complaint generated from recorded facts", "good");
});
$("#copyComplaint").addEventListener("click", async () => {
  const t = $("#complaintText").value;
  if (!t) { toast("Generate the complaint first", "bad"); return; }
  try { await navigator.clipboard.writeText(t); toast("Complaint copied", "good"); }
  catch (e) { $("#complaintText").select(); toast("Copy blocked — text selected, press Ctrl+C", "info"); }
});

/* ---------- init ----------
   Runs last, after every handler above is registered. Each render is
   isolated: one failing render can never take the controls down. */
(function init() {
  const steps = [
    () => { if (store.get("planSpeed", null)) $("#planSpeed").value = store.get("planSpeed", null); },
    () => { if (lastResult) renderResult(lastResult); },
    () => {
      const v = store.get("verdict", null);
      if (v) {
        $("#verdict").hidden = false;
        $("#verdictTitle").textContent = v.title;
        $("#verdictText").textContent = v.text;
        $("#verdictNext").textContent = v.next;
      }
    },
    () => renderSpots(),
    () => drawMonitor(),
    () => renderHistory(),
    () => renderReport()
  ];
  steps.forEach(fn => { try { fn(); } catch (e) { console.error("init step failed:", e); } });
})();

/* ---------- v23 public setup wizard + language ---------- */
(function(){
  const $id=id=>document.getElementById(id);
  const originEl=$id("wizOriginText"); if(originEl) originEl.textContent=location.origin;
  let downloaded=false;
  try{downloaded=localStorage.getItem("wifiLocal.agentDownloaded")==="1";}catch(e){}
  const dl=$id("downloadAgent");
  if(dl) dl.addEventListener("click",()=>{downloaded=true;try{localStorage.setItem("wifiLocal.agentDownloaded","1");}catch(e){} paint(); toast("Agent downloading — unzip it, then run start-everything.bat","good");});
  const cc=$id("copyChecksum");
  if(cc) cc.addEventListener("click",async()=>{try{await navigator.clipboard.writeText($id("agentChecksum").textContent.trim());toast("Checksum copied","good");}catch(e){toast("Copy blocked — select the checksum text and press Ctrl+C","info");}});
  const co=$id("copyWizOrigin"); if(co) co.addEventListener("click",copyThisOrigin);
  const wc=$id("wizCheck"); if(wc) wc.addEventListener("click",e=>manualCheck(e.currentTarget));
  const ws=$id("wizScan");
  if(ws) ws.addEventListener("click",()=>{
    if(!requireAgentReady()){const s=$id("wizScanState");if(s)s.textContent="Finish steps 2–3 first: agent running + this website allowed.";return;}
    document.getElementById("autofix").scrollIntoView({behavior:"smooth"});
    const b=$id("agentScan"); if(b) b.click();
  });
  function setStep(name,done,stateId,stateText){
    const li=document.querySelector('.wizard li[data-step="'+name+'"]');
    if(li){li.classList.toggle("done",!!done);const t=li.querySelector(".wiz-tick");if(t)t.textContent=done?"✓":t.textContent.replace("✓","")||"";}
    if(stateId&&stateText!==undefined){const el=$id(stateId);if(el)el.textContent=stateText;}
  }
  function paint(){
    setStep("download",downloaded||agentReachable);
    setStep("run",agentReachable,"wizRunState",agentReachable?"✓ Agent is running on this PC.":"Waiting for the agent — run start-everything.bat, keep its window open.");
    setStep("allow",agentReady(),"wizAllowState",agentReady()?"✓ This website is allowed.":(agentReachable?"Agent running, but this address is not allowed yet — do the one-time step above.":"Not allowed yet."));
    setStep("login",credentialsSaved,"wizLoginState",credentialsSaved?"✓ Router login saved on this PC.":"Not saved yet — Dashboard below.");
    setStep("scan",planLoaded,"wizScanState",planLoaded?"✓ Plan built — run fixes in Auto-Fix below.":"");
  }
  setInterval(paint,1500); paint();
  /* Hindi/English toggle for setup + privacy (rest of site stays English) */
  const HI={setupChip:"पहली बार? यहाँ से शुरू करें",setupTitle:"5 स्टेप में सेटअप — सबके लिए काम करता है",
    s1t:"Agent डाउनलोड करें (Windows, मुफ़्त)",s2t:"Unzip करके चलाएँ",s3t:"इस वेबसाइट को allow करें (एक बार)",
    s4t:"नीचे Dashboard में router login सेव करें",s5t:"Scan और fix करें",tsTitle:"दिक्कत? Agent जवाब नहीं दे रहा — ये जाँचें",
    privChip:"सुरक्षा और प्राइवेसी",privTitle:"आपका पासवर्ड और router सिर्फ़ आपका है",
    setupIntro:"कोई भी इस site का उपयोग कर सकता है। Speed test, diagnose और browser fixes तुरंत काम करते हैं। Router fixes के लिए आपके अपने PC पर मुफ़्त Auto-Fix Agent चलना चाहिए — हर visitor अपना agent और अपना router उपयोग करता है। यहाँ से कोई किसी और के PC या router तक नहीं पहुँच सकता।",
    s2b:"कहीं भी unzip करें, start-everything.bat (या run-agent.bat) double-click करें। Window खुली रखें। Python नहीं है? Window बताएगा: python.org से Python 3 install करें, “Add python.exe to PATH” tick करें, फिर चलाएँ। Port 8765 busy? पुरानी agent windows बंद करें या PC restart करें। Firewall पूछे? सिर्फ़ Private networks पर allow करें।",
    s3b:"सुरक्षा के लिए hosted page खुद को allow नहीं कर सकता — यही random websites को आपके agent से रोकता है। सिर्फ़ एक बार: यही site locally http://localhost:8080 पर खोलें (या agent page http://127.0.0.1:8765) → Dashboard → Allowed websites → यह address जोड़ें:",
    s4b:"यह इस page से सीधे सिर्फ़ आपके PC के agent को जाता है — इस website के server को कभी नहीं।",
    s5b:"Scan & build plan दबाएँ, फिर सुझाए गए fixes चलाएँ। हर fix before/after दिखाता है और undo हो सकता है।",
    ts1:"Agent window बंद हो गई? start-everything.bat फिर चलाएँ और खुली रखें।",
    ts2:"सीधे जाँचें: इस browser में http://127.0.0.1:8765 खोलें — load हो तो agent चल रहा है; फिर step 3 जाँचें (इस website को allow करें)।",
    ts3:"Port 8765 busy: पुरानी agent windows बंद करें, या PC restart करें।",
    ts4:"Python नहीं है: python.org से Python 3 install करें और “Add python.exe to PATH” tick करें।",
    ts5:"Firewall/antivirus रोक रहा है: Private networks पर Python allow करें।",
    ts6:"Phone/tablet उपयोग कर रहे हैं? Router fixes के लिए उसी Wi-Fi पर Windows PC पर agent चाहिए; browser tests यहाँ फिर भी काम करते हैं।",
    p1:"Router password: यहाँ type होता है, सिर्फ़ आपके अपने PC के agent (127.0.0.1) को जाता है, वहीं store होता है, सिर्फ़ आपके router को जाता है। Netlify या किसी server को कभी नहीं जाता।",
    p2:"192.168.0.1 जैसे gateway numbers private home addresses हैं जो लाखों घर उपयोग करते हैं — आपका public IP नहीं, और आपका सिर्फ़ आपको दिखता है।",
    p3:"हर visitor सिर्फ़ अपने PC के agent से बात करता है। यह site खोलने वाला दूसरा user अपना agent देखता है (या “जवाब नहीं दे रहा”) — आपका कभी नहीं।",
    p4:"Exact-address allowlist: सिर्फ़ आपके जोड़े website addresses ही agent से fixes चला सकते हैं। हर दूसरी website refused होती है (403)।",
    p5:"कोई account नहीं, fixes की कोई tracking नहीं; history/report data इसी device के browser में रहता है।"};
  const orig={};
  document.querySelectorAll("[data-i18n]").forEach(el=>{orig[el.dataset.i18n]=el.textContent;});
  let hindi=false; try{hindi=localStorage.getItem("wifiLocal.lang")==="hi";}catch(e){}
  function applyLang(){
    document.querySelectorAll("[data-i18n]").forEach(el=>{
      const k=el.dataset.i18n;
      el.textContent=(hindi&&HI[k])?HI[k]:orig[k];
    });
    const b=$id("langToggle"); if(b)b.textContent=hindi?"English":"हिंदी";
    document.documentElement.lang=hindi?"hi":"en";
  }
  const lt=$id("langToggle");
  if(lt) lt.addEventListener("click",()=>{hindi=!hindi;try{localStorage.setItem("wifiLocal.lang",hindi?"hi":"en");}catch(e){}applyLang();});
  applyLang();
})();
