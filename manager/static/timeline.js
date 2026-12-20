// The Timeline tab: the cue sequence and its editor, with a preview on the room plan.
// The Manager builds PP01 from the draft; the stands' engine, as WebAssembly, renders it.
import { clearNotice, get, notify } from "./api.js";
import * as draft from "./draft.js";
import { testPlaces } from "./device-test.js";
import * as engine from "./engine.js";
import * as plan from "./plan.js";
import { color, RING } from "./plan.js";

const MAX_CUES = 32; // editor/show.py
const PREVIEW_DELAY_MS = 150;
const LIVE_REFRESH_MS = 5000;
const STRIP_SAMPLES = 64;
// The colour roles per effect, as the editor names them.
const ROLES = {
  Solid: ["Color", "Unused color"],
  Fade: ["Start color", "End color"],
  Pulse: ["Base color", "Pulse color"],
};

const $ = (id) => document.getElementById(id);
const ui = {
  draft: $("view-draft"),
  live: $("view-live"),
  play: $("play"),
  status: $("preview-status"),
  plan: $("preview-plan"),
  presets: $("presets"),
  presetSelect: $("preset-select"),
  presetAppend: $("preset-append"),
  presetReplace: $("preset-replace"),
  presetEnd: $("preset-end"),
  presetLimit: $("preset-limit"),
  scrub: $("scrub"),
  strip: $("cue-strip"),
  editor: $("cue-editor"),
  add: $("cue-add"),
  remove: $("cue-remove"),
  earlier: $("cue-earlier"),
  later: $("cue-later"),
  count: $("cue-count"),
  select: $("cue-select"),
  effect: $("cue-effect"),
  seconds: $("cue-seconds"),
  motion: $("cue-motion"),
  direction: $("cue-direction"),
  width: $("cue-width"),
};

let running = false; // the tab is open
let view = "draft"; // or "live"
let selected = 0; // index into the draft's cues

// Draft playback: the position in ms while paused, or when it started while playing.
let playing = false;
let position = 0;
let startedAt = 0;
let draftShow = null; // engine.Show of the draft the page holds
let previewAsked = 0; // raised per request, so an older answer is dropped
let previewTimer = null;
let presets = null;
let preset = null; // temporary preview, separate from the draft and its playback position

// Live: { offset (Manager µs minus page µs), playing, next }, each release with its show.
let live = null;
let liveAsked = 0;
let liveTimer = null;
let frame = null;

export async function start() {
  running = true;
  if (!presets) loadPresets();
  // Room edits may still be waiting for autosave, in which case load keeps them.
  if (draft.current()) testPlaces(draft.current());
  await Promise.all([
    engine.load().catch((error) => notify(`Can't load the preview engine: ${error.message}`)),
    draft.load().catch((error) => notify(`Can't load the draft: ${error.message}`)),
  ]);
  if (!running) return;
  fillFields();
  refreshPreview();
  if (view === "live") refreshLive();
  animate();
}

export function stop() {
  running = false;
  endPreset();
  cancelAnimationFrame(frame);
  clearTimeout(previewTimer);
  previewAsked += 1;
  clearTimeout(liveTimer);
  liveAsked += 1;
}

draft.onLoad(() => {
  if (!running) return;
  endPreset();
  fillFields();
  refreshPreview();
});

function cues() {
  return draft.current()?.cues ?? [];
}

// Python's round(): halves go to the even neighbour.
function roundHalfEven(v) {
  const down = Math.floor(v);
  const rest = v - down;
  if (rest !== 0.5) return Math.round(v);
  return down % 2 === 0 ? down : down + 1;
}
// How long a cue plays: editor/show.py stores round(seconds × 10) tenths.
const cueMs = (cue) => roundHalfEven(cue.seconds * 10) * 100;
const loopMs = (all) => all.reduce((sum, cue) => sum + cueMs(cue), 0);
const tenths = (ms) => String(ms / 1000);
const cueLabel = (cue, i) => `${i + 1}. ${cue.effect} (${tenths(cueMs(cue))} s)`;

// ---- The cue editor. ----

function colorControl(fieldset, key) {
  const picker = fieldset.querySelector(".rgb");
  const white = fieldset.querySelector(".white");
  const legend = fieldset.querySelector("legend");
  const whiteValue = fieldset.querySelector(".white-value");
  const hex = fieldset.querySelector(".hex");

  function show(rgbw) {
    picker.value = `#${rgbw.slice(0, 6).toLowerCase()}`;
    const percent = Math.round((parseInt(rgbw.slice(6), 16) * 100) / 255);
    white.value = String(percent);
    whiteValue.textContent = `${percent} %`;
    hex.value = rgbw;
    hex.removeAttribute("aria-invalid");
  }

  // The picker sets red, green and blue; the white LED's byte stays as it is.
  picker.addEventListener("input", () =>
    edit((cue) => {
      cue[key] = picker.value.slice(1) + cue[key].slice(6);
      show(cue[key]);
    }),
  );
  white.addEventListener("input", () =>
    edit((cue) => {
      const byte = Math.round((Number(white.value) * 255) / 100);
      cue[key] = cue[key].slice(0, 6) + byte.toString(16).padStart(2, "0");
      show(cue[key]);
    }),
  );
  hex.addEventListener("input", () => {
    const value = hex.value.toLowerCase();
    const valid = /^[0-9a-f]{8}$/.test(value);
    hex.setAttribute("aria-invalid", String(!valid));
    if (valid) edit((cue) => {
      cue[key] = value;
      show(value);
    });
  });
  hex.addEventListener("blur", () => {
    const cue = cues()[selected];
    if (cue && hex.getAttribute("aria-invalid") === "true") show(cue[key]);
  });

  return {
    show,
    role(name) {
      legend.textContent = name;
      picker.setAttribute("aria-label", `${name}: RGB`);
      white.setAttribute("aria-label", `${name}: white LED`);
      hex.setAttribute("aria-label", `${name}: RGBW hex`);
    },
    fieldset,
  };
}

const base = colorControl($("cue-base"), "base");
const accent = colorControl($("cue-accent"), "accent");

function effectControls(effect) {
  ui.motion.hidden = effect !== "Pulse";
  accent.fieldset.hidden = effect === "Solid";
  base.role(ROLES[effect][0]);
  accent.role(ROLES[effect][1]);
}

// Fill every field from the selected cue.
function fillFields() {
  const all = cues();
  if (selected >= all.length) selected = Math.max(0, all.length - 1);
  const cue = all[selected];
  fillList();
  if (!cue) return;
  ui.effect.value = cue.effect;
  ui.direction.value = cue.direction;
  ui.seconds.value = tenths(cueMs(cue));
  ui.width.value = String(cue.width);
  for (const input of [ui.seconds, ui.width]) input.removeAttribute("aria-invalid");
  effectControls(cue.effect);
  base.show(cue.base);
  accent.show(cue.accent);
}

// The cue list, the count and the buttons, without touching a field being typed in.
function fillList() {
  const all = cues();
  ui.count.textContent = all.length ? `${all.length} cues · ${tenths(loopMs(all))} s loop` : "";
  ui.select.replaceChildren(
    ...all.map((cue, i) => new Option(cueLabel(cue, i), String(i), false, i === selected)),
  );
  ui.add.disabled = !all.length || all.length >= MAX_CUES;
  ui.remove.disabled = all.length <= 1;
  ui.earlier.disabled = selected === 0;
  ui.later.disabled = selected >= all.length - 1;
  updatePreviewControls();
  drawStrip();
}

// Change the selected cue, save the draft soon and preview it.
function edit(apply) {
  const cue = cues()[selected];
  if (!cue) return;
  draft.change(() => apply(cue));
  fillList();
  schedulePreview();
}

function select(i) {
  selected = i;
  fillFields();
}

// A number field changes the cue only while it holds a value the engine can play.
function numberField(input, key, min, max, scale) {
  input.addEventListener("input", () => {
    const value = Math.round(Number(input.value) * scale) / scale;
    const valid = input.value.trim() !== "" && value >= min && value <= max;
    input.setAttribute("aria-invalid", String(!valid));
    if (valid) edit((cue) => (cue[key] = value));
  });
  // Leaving an invalid value shows the cue's value again.
  input.addEventListener("change", () => {
    if (input.getAttribute("aria-invalid") !== "true") return;
    const cue = cues()[selected];
    if (cue) input.value = String(cue[key]);
    input.removeAttribute("aria-invalid");
  });
}

numberField(ui.seconds, "seconds", 0.1, 3600, 10);
numberField(ui.width, "width", 1, 100, 1);

ui.effect.addEventListener("change", () => {
  edit((cue) => (cue.effect = ui.effect.value));
  effectControls(ui.effect.value);
});
ui.direction.addEventListener("change", () => edit((cue) => (cue.direction = ui.direction.value)));
ui.select.addEventListener("change", () => select(Number(ui.select.value)));

// Change the cue list, then select cue `next`.
function rearrange(change, next) {
  if (!draft.current()) return;
  draft.change((d) => change(d.cues));
  select(next);
  schedulePreview();
}

// A new cue starts as a copy of the selected one, right after it.
ui.add.addEventListener("click", () => {
  if (cues().length >= MAX_CUES) return;
  rearrange((list) => list.splice(selected + 1, 0, { ...list[selected] }), selected + 1);
});
ui.remove.addEventListener("click", () => {
  if (cues().length <= 1) return;
  rearrange((list) => list.splice(selected, 1), Math.min(selected, cues().length - 2));
});
for (const [button, step] of [[ui.earlier, -1], [ui.later, 1]]) {
  button.addEventListener("click", () => {
    const other = selected + step;
    if (other < 0 || other >= cues().length) return;
    rearrange((list) => ([list[selected], list[other]] = [list[other], list[selected]]), other);
  });
}

// ---- Presets are previewed without changing the draft. ----

async function loadPresets() {
  try {
    presets = await get("/api/presets");
    ui.presetSelect.replaceChildren(
      new Option("Choose a preset", ""),
      ...Object.keys(presets).map((name) => new Option(name, name)),
    );
    clearNotice("presets");
    if (running) updatePreviewControls();
  } catch (error) {
    if (running) notify(`Can't load timeline presets: ${error.message}`, "presets");
  }
}

function endPreset() {
  if (!preset) return;
  preset = null;
  ui.presetSelect.value = "";
  clearNotice("preset");
  updatePreviewControls();
  animate();
}

ui.presetSelect.addEventListener("change", async () => {
  const name = ui.presetSelect.value;
  if (!name) return endPreset();
  const audition = { name, cues: presets[name], show: null, startedAt: 0 };
  preset = audition;
  ui.plan.closest("details").open = true;
  clearNotice("preset");
  updatePreviewControls();
  animate();
  try {
    const show = await fetchShow(draft.current().places, audition.cues);
    if (preset !== audition) return;
    audition.show = show;
    audition.startedAt = performance.now();
    animate();
  } catch (error) {
    if (preset !== audition) return;
    endPreset();
    notify(`Can't preview ${name}: ${error.message}`, "preset");
  }
});

function applyPreset(replace) {
  if (!preset || !draft.current()) return;
  const count = cues().length;
  if (!replace && count + preset.cues.length > MAX_CUES) return;
  if (replace && !confirm(`Replace the draft timeline with ${preset.name}?`)) return;
  const additions = preset.cues.map((cue) => ({ ...cue }));
  endPreset();
  rearrange((list) => {
    if (replace) list.length = 0;
    list.push(...additions);
  }, replace ? 0 : count);
  if (replace) seek(0);
  ui.select.focus();
}

ui.presetAppend.addEventListener("click", () => applyPreset(false));
ui.presetReplace.addEventListener("click", () => applyPreset(true));
ui.presetEnd.addEventListener("click", () => {
  endPreset();
  ui.presetSelect.focus();
});

// ---- The draft preview. ----

function schedulePreview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(refreshPreview, PREVIEW_DELAY_MS);
}

// Ask the Manager for PP01 of the draft as the page holds it, saved or not.
async function fetchShow(places, cues) {
  const response = await fetch("/api/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Manager": "1" },
    body: JSON.stringify({ places, cues }),
  });
  if (!response.ok) {
    const answer = await response.json().catch(() => ({}));
    throw new Error(answer.error || `error ${response.status}`);
  }
  const pp01 = new Uint8Array(await response.arrayBuffer());
  await engine.load();
  return new engine.Show(pp01);
}

async function refreshPreview() {
  clearTimeout(previewTimer);
  const current = draft.current();
  if (!running || !current) return;
  const asked = ++previewAsked;
  try {
    const show = await fetchShow(current.places, current.cues);
    if (asked !== previewAsked) return;
    draftShow = show;
    clearNotice("preview");
  } catch (error) {
    if (asked !== previewAsked) return;
    notify(`No preview: ${error.message}`, "preview");
  }
  draw();
}

function draftMs() {
  const ms = playing ? performance.now() - startedAt : position;
  return draftShow ? ms % draftShow.length : 0;
}

// Move the draft preview to `ms` into the loop, playing on from there if it plays.
function seek(ms) {
  position = ms;
  startedAt = performance.now() - ms;
  draw();
}

ui.play.addEventListener("click", () => {
  if (view !== "draft" || preset) return;
  if (playing) {
    position = draftMs();
    playing = false;
  } else {
    startedAt = performance.now() - position;
    playing = true;
  }
  animate();
});

ui.scrub.addEventListener("input", () => seek(Number(ui.scrub.value)));

// ---- Live: what the room plays now, at Manager time. ----

const decode = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));

async function refreshLive() {
  clearTimeout(liveTimer);
  if (!running || view !== "live") return;
  const asked = ++liveAsked;
  try {
    const sent = performance.now();
    const answer = await get("/api/live");
    const received = performance.now();
    await engine.load();
    if (asked !== liveAsked) return;
    const release = (r) => r && { ...r, show: new engine.Show(decode(r.pp01)) };
    live = {
      // The answer's time is taken as halfway through the request.
      offset: answer.now - ((sent + received) / 2) * 1000,
      playing: release(answer.playing),
      next: release(answer.next),
    };
    clearNotice("live");
  } catch (error) {
    if (asked !== liveAsked) return;
    notify(`Can't load what plays now: ${error.message}`, "live");
  }
  liveTimer = setTimeout(refreshLive, LIVE_REFRESH_MS);
  draw();
}

const managerNow = () => performance.now() * 1000 + live.offset;

// The release playing now; a pending one takes over at its start time.
function liveRelease(now) {
  if (live.next && live.next.start_time <= now) return live.next;
  return live.playing;
}

function setView(next) {
  view = next;
  if (view === "live") endPreset();
  ui.draft.setAttribute("aria-pressed", String(view === "draft"));
  ui.live.setAttribute("aria-pressed", String(view === "live"));
  if (view === "live") {
    refreshLive();
  } else {
    clearTimeout(liveTimer);
    liveAsked += 1;
  }
  updatePreviewControls();
  animate();
}

ui.draft.addEventListener("click", () => setView("draft"));
ui.live.addEventListener("click", () => setView("live"));

// ---- Drawing. ----

function animate() {
  cancelAnimationFrame(frame);
  if (!running) return;
  draw();
  if (view === "live" || playing || preset?.show) frame = requestAnimationFrame(animate);
}

const clock = (ms) => (ms / 1000).toFixed(1);
const presetMs = () => preset?.show ? (performance.now() - preset.startedAt) % preset.show.length : 0;

function updatePreviewControls() {
  ui.editor.hidden = view === "live" || Boolean(preset);
  ui.strip.hidden = ui.presets.hidden = view === "live";
  ui.strip.tabIndex = preset ? -1 : 0;
  ui.presetSelect.disabled = !presets || !draft.current();
  ui.presetAppend.hidden = ui.presetReplace.hidden = ui.presetEnd.hidden = !preset;
  const fits = !preset || cues().length + preset.cues.length <= MAX_CUES;
  ui.presetAppend.disabled = !fits;
  ui.presetLimit.hidden = fits;
  if (fits) ui.presetAppend.removeAttribute("aria-describedby");
  else ui.presetAppend.setAttribute("aria-describedby", "preset-limit");
}

function countdown(us) {
  const seconds = Math.ceil(us / 1_000_000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

function draw() {
  let scene; // { show, ms, places, mac(place) }
  let status;
  if (preset) {
    scene = { show: preset.show, ms: presetMs(), places: draft.current().places, mac: (p) => engine.previewMac(p.number) };
    status = preset.show ? `Preset · ${preset.name}` : `Preset · loading ${preset.name}…`;
  } else if (view === "draft") {
    const ms = draftMs();
    scene = { show: draftShow, ms, places: draft.current()?.places ?? [], mac: (p) => engine.previewMac(p.number) };
    status = draftShow ? `Draft · ${clock(ms)} of ${clock(draftShow.length)} s` : "Draft · no preview yet";
    ui.scrub.max = String(draftShow?.length ?? 0);
    ui.scrub.value = String(Math.floor(ms));
  } else if (!live) {
    status = "Live · loading…";
  } else {
    const now = managerNow();
    const release = liveRelease(now);
    if (release) {
      const ms = Math.max(0, now - release.start_time) / 1000;
      scene = { show: release.show, ms, places: release.places, mac: (p) => p.mac };
      status = `Live · release ${release.revision} · ${clock(ms % release.show.length)} of ${clock(release.show.length)} s`;
      ui.scrub.max = String(release.show.length);
      ui.scrub.value = String(Math.floor(ms % release.show.length));
    } else {
      status = "Live · no release plays yet";
    }
    if (live.next && live.next.start_time > now) {
      status += ` · release ${live.next.revision} starts in ${countdown(live.next.start_time - now)}`;
    }
  }
  const editable = view === "draft" && !preset && Boolean(draftShow);
  ui.play.disabled = !editable;
  ui.scrub.disabled = !editable;
  ui.play.textContent = playing && editable ? "Pause" : "Play";
  if (ui.status.textContent !== status) ui.status.textContent = status;
  drawPreview(scene);
  drawStrip();
}

// The plan with each place lit as its stand would be; places not in the show stay dark.
function drawPreview(scene) {
  const drawn = plan.drawPlan(ui.plan, draft.current()?.top_edge);
  if (!drawn || !scene) return;
  const { ctx, width, height } = drawn;
  for (const place of scene.places) {
    const [x, y] = plan.point(place, { width, height });
    const light = scene.show && place.active ? scene.show.light(scene.mac(place), scene.ms) : null;
    plan.drawPlace(ctx, x, y, place.number, { fill: light ?? color("--rule"), ring: light ? RING : color("--rule") });
  }
}

// The cues side by side, each as long as it lasts, with the colours a stand at the
// centre of the room shows during it, and the playhead.
function drawStrip() {
  if (view === "live") return;
  const drawn = plan.fit(ui.strip);
  if (!drawn) return;
  const { ctx, width, height } = drawn;
  ctx.fillStyle = color("--workspace");
  ctx.fillRect(0, 0, width, height);
  const all = preset?.cues ?? cues();
  const show = preset ? preset.show : draftShow;
  const total = loopMs(all);
  if (!total) return;
  let x = 0;
  let startMs = 0;
  all.forEach((cue, i) => {
    const cueLength = cueMs(cue);
    const span = (width * cueLength) / total;
    ctx.fillStyle = !preset && i === selected ? color("--lilac") : color("--leaf");
    ctx.fillRect(x, 3, Math.max(1, span - 2), height - 12);
    ctx.save();
    ctx.beginPath();
    ctx.rect(x, 0, Math.max(0, span - 2), height);
    ctx.clip();
    ctx.fillStyle = color("--ink");
    ctx.font = "12px Hack, monospace";
    ctx.fillText(`${String(i + 1).padStart(2, "0")}  ${cue.effect}`, x + 8, height / 2);
    if (show) {
      const samples = Math.max(1, Math.min(STRIP_SAMPLES, Math.floor(span)));
      for (let step = 0; step < samples; step++) {
        const ms = startMs + (cueLength * (step + 0.5)) / samples;
        ctx.fillStyle = engine.css(show.rgbw(128, 128, ms));
        ctx.fillRect(x + (span * step) / samples, height - 8, span / samples + 1, 5);
      }
    }
    ctx.restore();
    x += span;
    startMs += cueLength;
  });
  if (show) {
    const at = Math.round((width * (preset ? presetMs() : draftMs())) / show.length) + 0.5;
    ctx.strokeStyle = color("--ink");
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(at, 0);
    ctx.lineTo(at, height);
    ctx.stroke();
  }
}

// Clicking a cue selects it and moves the draft preview to that moment.
ui.strip.addEventListener("pointerdown", (event) => {
  if (view !== "draft" || preset) return;
  const all = cues();
  const total = loopMs(all);
  if (!total) return;
  const box = ui.strip.getBoundingClientRect();
  const clicked = (total * (event.clientX - box.left)) / Math.max(1, box.width); // ms
  let end = 0;
  for (const [i, cue] of all.entries()) {
    end += cueMs(cue);
    if (clicked < end || i === all.length - 1) {
      select(i);
      break;
    }
  }
  if (draftShow) seek(Math.min(draftShow.length - 1, Math.max(0, clicked)));
});

ui.strip.addEventListener("keydown", (event) => {
  if (view !== "draft" || preset) return;
  const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
  const next = selected + (step ?? 0);
  if (!step || next < 0 || next >= cues().length) return;
  event.preventDefault();
  select(next);
});

new ResizeObserver(() => running && draw()).observe(ui.plan);
ui.plan.closest("details").addEventListener("toggle", () => running && draw());
new ResizeObserver(() => running && drawStrip()).observe(ui.strip);
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => running && drawStrip());
document.fonts?.ready.then(() => running && draw());
