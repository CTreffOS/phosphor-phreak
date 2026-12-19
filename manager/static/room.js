// The Room tab: places on the room plan, their names, stands and inclusion.
import { get, notify, post } from "./api.js";
import * as draft from "./draft.js";

const MAX_PLACES = 255; // editor/plan.py
const PICK_RADIUS = 24;
const NUDGE = 0.01;

const canvas = document.getElementById("room-plan");
const panel = {
  add: document.getElementById("place-add"),
  select: document.getElementById("place-select"),
  fields: document.getElementById("place-fields"),
  name: document.getElementById("place-name"),
  active: document.getElementById("place-active"),
  stand: document.getElementById("place-stand"),
  identify: document.getElementById("place-identify"),
  count: document.getElementById("place-count"),
  reset: document.getElementById("draft-reset"),
};

let selected = 0; // index into the draft's places
let stands = []; // from /api/stands
let drag = null;

export async function start() {
  try {
    await Promise.all([draft.load(), loadStands()]);
  } catch (error) {
    notify(`Can't load the draft: ${error.message}`);
  }
}

export function stop() {}

draft.onLoad(() => {
  const places = draft.current().places;
  if (selected >= places.length) selected = Math.max(0, places.length - 1);
  fillPanel();
});

async function loadStands() {
  stands = (await get("/api/stands")).stands.filter((stand) => stand.number != null);
  stands.sort((a, b) => a.number - b.number);
  fillStands();
}

function places() {
  return draft.current()?.places ?? [];
}

// ---- The plan: the same geometry as editor/room_map.py. ----

function size() {
  return { width: canvas.clientWidth, height: canvas.clientHeight };
}

function point(place, { width, height } = size()) {
  return [52 + place.x * Math.max(1, width - 100), 58 + place.y * Math.max(1, height - 103)];
}

function pick(x, y) {
  let best = null;
  let bestDistance = PICK_RADIUS;
  places().forEach((place, i) => {
    const [px, py] = point(place);
    const distance = Math.hypot(px - x, py - y);
    if (distance <= bestDistance) {
      best = i;
      bestDistance = distance;
    }
  });
  return best;
}

function moved(origin, dx, dy, { width, height } = size()) {
  const clamp = (v) => Math.min(1, Math.max(0, v));
  return [clamp(origin[0] + dx / Math.max(1, width - 100)), clamp(origin[1] + dy / Math.max(1, height - 103))];
}

const css = getComputedStyle(document.documentElement);
const color = (name) => css.getPropertyValue(name).trim();

function draw() {
  const { width, height } = size();
  if (!width || !height) return;
  const scale = devicePixelRatio || 1;
  if (canvas.width !== Math.round(width * scale) || canvas.height !== Math.round(height * scale)) {
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
  }
  const cr = canvas.getContext("2d");
  cr.setTransform(scale, 0, 0, scale, 0, 0);
  cr.fillStyle = color("--ink");
  cr.fillRect(0, 0, width, height);

  cr.font = "10px Hack, monospace";
  cr.lineWidth = 1;
  for (let i = 0; i <= 10; i++) {
    const [x, y] = point({ x: i / 10, y: i / 10 });
    cr.strokeStyle = "#243B21";
    cr.beginPath();
    cr.moveTo(x + 0.5, 49);
    cr.lineTo(x + 0.5, height - 36);
    cr.moveTo(42, y + 0.5);
    cr.lineTo(width - 36, y + 0.5);
    cr.stroke();
    if (i % 2 === 0) {
      const label = String(i * 10).padStart(2, "0");
      cr.fillStyle = "#87AB82";
      cr.fillText(label, x - 9, height - 14);
      cr.fillText(label, 10, y + 4);
    }
  }

  places().forEach((place, i) => {
    const [x, y] = point(place);
    const unassigned = place.active && place.stand == null;
    cr.fillStyle = place.active ? color("--leaf") : color("--rule");
    cr.beginPath();
    cr.arc(x, y, 10, 0, Math.PI * 2);
    cr.fill();
    cr.strokeStyle = unassigned ? color("--lilac") : place.active ? "#7DAD82" : color("--rule");
    cr.lineWidth = unassigned ? 2 : 1;
    cr.beginPath();
    cr.arc(x, y, 11, 0, Math.PI * 2);
    cr.stroke();

    cr.fillStyle = color("--paper");
    cr.font = "12px Hack, monospace";
    cr.fillText(String(place.number).padStart(2, "0"), x + 18, y + 5);
    cr.font = "10px Hack, monospace";
    cr.fillStyle = unassigned ? color("--lilac") : "#87AB82";
    const label = place.stand != null ? `Stand ${place.stand}` : place.active ? "no stand" : "";
    cr.fillText(label, x + 18, y + 17);

    if (i === selected) {
      cr.strokeStyle = color("--leaf");
      cr.lineWidth = 2;
      cr.beginPath();
      for (const [a, b] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) {
        cr.moveTo(x + a * 7, y + b * 16);
        cr.lineTo(x + a * 16, y + b * 16);
        cr.lineTo(x + a * 16, y + b * 7);
      }
      cr.stroke();
    }
  });
}

new ResizeObserver(draw).observe(canvas);
document.fonts?.ready.then(draw);

function pointer(event) {
  const box = canvas.getBoundingClientRect();
  return [event.clientX - box.left, event.clientY - box.top];
}

canvas.addEventListener("pointerdown", (event) => {
  const [x, y] = pointer(event);
  const i = pick(x, y);
  if (i === null) return;
  select(i);
  const place = places()[i];
  drag = { at: [x, y], origin: [place.x, place.y], moved: false };
  canvas.setPointerCapture(event.pointerId);
  event.preventDefault();
});

canvas.addEventListener("pointermove", (event) => {
  if (!drag) return;
  const [x, y] = pointer(event);
  const place = places()[selected];
  [place.x, place.y] = moved(drag.origin, x - drag.at[0], y - drag.at[1]);
  drag.moved = true;
  draw();
});

function endDrag() {
  if (drag?.moved) draft.change(() => {});
  drag = null;
}
canvas.addEventListener("pointerup", endDrag);
canvas.addEventListener("pointercancel", endDrag);

// Arrow keys move the selected place; with Shift, five times as far.
canvas.addEventListener("keydown", (event) => {
  const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];
  const place = places()[selected];
  if (!step || !place) return;
  event.preventDefault();
  const by = event.shiftKey ? NUDGE * 5 : NUDGE;
  draft.change(() => {
    place.x = Math.min(1, Math.max(0, place.x + step[0] * by));
    place.y = Math.min(1, Math.max(0, place.y + step[1] * by));
  });
  draw();
});

// ---- The side panel. ----

function select(i) {
  selected = i;
  fillPanel();
}

function fillPanel() {
  const all = places();
  panel.count.textContent = `${all.filter((p) => p.active).length} included / ${all.length} places`;
  panel.add.disabled = all.length >= MAX_PLACES;
  panel.select.replaceChildren(
    ...all.map((place, i) => new Option(placeLabel(place), String(i), false, i === selected)),
  );
  const place = all[selected];
  panel.fields.hidden = !place;
  if (place) {
    panel.name.value = place.name;
    panel.active.checked = place.active;
  }
  fillStands();
  draw();
}

function fillStands() {
  const place = places()[selected];
  if (!place) return;
  const options = [new Option("No stand", "")];
  const known = new Set();
  for (const stand of stands) {
    known.add(stand.number);
    const elsewhere = places().find((p) => p !== place && p.stand === stand.number);
    const at = elsewhere ? ` (at place ${elsewhere.number})` : "";
    options.push(new Option(`Stand ${stand.number} · ${stand.name}${at}`, String(stand.number)));
  }
  // A number no stand holds any more stays visible until it's changed.
  if (place.stand != null && !known.has(place.stand)) {
    options.push(new Option(`Stand ${place.stand} (not known)`, String(place.stand)));
  }
  panel.stand.replaceChildren(...options);
  panel.stand.value = place.stand == null ? "" : String(place.stand);
  panel.identify.disabled = !standFor(place.stand);
}

function standFor(number) {
  return number == null ? null : stands.find((stand) => stand.number === number);
}

function placeLabel(place) {
  return place.name ? `Place ${place.number} · ${place.name}` : `Place ${place.number}`;
}

// A free spot for a new place, as editor/plan.py's extend() picks it.
function slot(i) {
  const layer = Math.floor(i / 35);
  const cell = i % 35;
  const row = Math.floor(cell / 7);
  const col = cell % 7;
  const offsets = [0, -1 / 3, 1 / 3];
  const dx = offsets[layer % 3];
  const dy = offsets[Math.floor(layer / 3)];
  return { x: (col + 0.5 + dx) / 7, y: (((row + col * 2) % 5) + 0.5 + dy) / 5 };
}

panel.add.addEventListener("click", () => {
  const all = places();
  if (all.length >= MAX_PLACES) return;
  draft.change((d) => {
    d.places.push({ number: all.length + 1, ...slot(all.length), active: true, name: "", stand: null });
  });
  select(all.length - 1);
});

panel.select.addEventListener("change", () => select(Number(panel.select.value)));

panel.name.addEventListener("input", () => {
  const place = places()[selected];
  draft.change(() => {
    place.name = panel.name.value;
  });
  panel.select.selectedOptions[0].textContent = placeLabel(place);
});

panel.active.addEventListener("change", () => {
  const place = places()[selected];
  draft.change(() => {
    place.active = panel.active.checked;
  });
  fillPanel();
});

// Picking a stand that sits at another place moves it here; the place keeps its name.
panel.stand.addEventListener("change", () => {
  const place = places()[selected];
  const number = panel.stand.value === "" ? null : Number(panel.stand.value);
  const elsewhere = number == null ? null : places().find((p) => p !== place && p.stand === number);
  draft.change(() => {
    place.stand = number;
    if (elsewhere) elsewhere.stand = null;
  });
  if (elsewhere) {
    notify(
      `Stand ${number} moved from place ${elsewhere.number} to place ${place.number}. ` +
        `Place ${elsewhere.number} has no stand now.`,
    );
  }
  fillPanel();
});

panel.identify.addEventListener("click", async () => {
  const stand = standFor(places()[selected]?.stand);
  if (!stand) return;
  panel.identify.disabled = true;
  try {
    await post(`/api/stands/${stand.mac}/identify`);
    notify(`Stand ${stand.number} will identify itself within a few seconds.`);
  } catch (error) {
    notify(`Identify failed: ${error.message}`);
  } finally {
    panel.identify.disabled = false;
  }
});

panel.reset.addEventListener("click", async () => {
  if (!confirm("Throw away the draft and start again from the current release?")) return;
  try {
    draft.reloaded(await post("/api/draft/reset"));
    notify("The draft is back to the current release.");
  } catch (error) {
    notify(`Not reset: ${error.message}`);
  }
});
