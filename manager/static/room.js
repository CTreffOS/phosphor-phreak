// The Room tab: places on the room plan, their names, stands and inclusion.
import { get, notify, post } from "./api.js";
import * as draft from "./draft.js";
import { placeLabel } from "./labels.js";
import * as plan from "./plan.js";
import { clamp, color, RING, SCALE } from "./plan.js";

const MAX_PLACES = 255; // editor/plan.py
const PICK_RADIUS = 24;
const NUDGE = 0.01;

const canvas = document.getElementById("room-plan");
const panel = {
  add: document.getElementById("place-add"),
  size: document.getElementById("plan-size"),
  grow: document.getElementById("plan-grow"),
  growSubmit: document.getElementById("plan-grow-submit"),
  select: document.getElementById("place-select"),
  fields: document.getElementById("place-fields"),
  name: document.getElementById("place-name"),
  active: document.getElementById("place-active"),
  stand: document.getElementById("place-stand"),
  identify: document.getElementById("place-identify"),
  count: document.getElementById("place-count"),
  reset: document.getElementById("draft-reset"),
  reference: document.getElementById("room-reference"),
};

let selected = 0; // index into the draft's places
let stands = []; // from /api/stands
let drag = null;

export async function start(loadInventory = true) {
  await Promise.all([
    draft.load().catch((error) => notify(`Can't load the draft: ${error.message}`)),
    loadInventory && loadStands().catch((error) => notify(`Can't load the stands: ${error.message}`)),
  ]);
}

export function stop() {}

draft.onLoad(() => {
  drag = null; // a drag on the replaced draft ends here
  const places = draft.current().places;
  if (selected >= places.length) selected = Math.max(0, places.length - 1);
  fillPanel();
});

async function loadStands() {
  setStands((await get("/api/stands")).stands);
}

export function setStands(inventory) {
  const numbered = inventory.filter((stand) => stand.number != null).sort((a, b) => a.number - b.number);
  if (numbered.length === stands.length && numbered.every((stand, i) =>
    stand.number === stands[i].number && stand.mac === stands[i].mac && stand.name === stands[i].name
  )) return;
  stands = numbered;
  fillStands();
}

function places() {
  return draft.current()?.places ?? [];
}

// ---- The plan: the same geometry as editor/room_map.py. ----

const size = () => plan.size(canvas);
const point = (place) => plan.point(place, size());

// The nearest place within reach; a tie goes to the lower place, as in room_map.py.
function pick(x, y) {
  let best = null;
  let bestDistance = Infinity;
  places().forEach((place, i) => {
    const [px, py] = point(place);
    const distance = Math.hypot(px - x, py - y);
    if (distance < bestDistance) {
      best = i;
      bestDistance = distance;
    }
  });
  return bestDistance <= PICK_RADIUS ? best : null;
}

const moved = (origin, dx, dy) => plan.moved(origin, dx, dy, size());

function draw() {
  const drawn = plan.drawPlan(canvas, draft.current()?.top_edge);
  if (!drawn) return;
  const { ctx } = drawn;

  places().forEach((place, i) => {
    const [x, y] = point(place);
    const unassigned = place.active && place.stand == null;
    plan.drawPlace(ctx, x, y, place.number, {
      fill: place.active ? color("--leaf") : color("--rule"),
      ring: unassigned ? color("--lilac") : place.active ? RING : color("--rule"),
      ringWidth: unassigned ? 2 : 1,
    });
    ctx.font = "10px Hack, monospace";
    ctx.fillStyle = unassigned ? color("--lilac") : SCALE;
    const label = place.stand != null ? `Stand ${place.stand}` : place.active ? "no stand" : "";
    ctx.fillText(label, x + 18, y + 17);

    if (i === selected) {
      ctx.strokeStyle = color("--leaf");
      ctx.lineWidth = 2;
      ctx.beginPath();
      for (const [a, b] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) {
        ctx.moveTo(x + a * 7, y + b * 16);
        ctx.lineTo(x + a * 16, y + b * 16);
        ctx.lineTo(x + a * 16, y + b * 7);
      }
      ctx.stroke();
    }
  });
}

new ResizeObserver(draw).observe(canvas);
document.getElementById("stands-map").addEventListener("toggle", draw);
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
  // No text selection or scrolling while dragging; keep the arrow keys working.
  event.preventDefault();
  canvas.focus();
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
    place.x = clamp(place.x + step[0] * by);
    place.y = clamp(place.y + step[1] * by);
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
  if (document.activeElement !== panel.reference) panel.reference.value = draft.current()?.top_edge ?? "";
  panel.reference.disabled = !draft.current();
  panel.count.textContent = `${all.filter((p) => p.active).length} included / ${all.length} places`;
  panel.add.disabled = all.length >= MAX_PLACES;
  panel.size.disabled = panel.growSubmit.disabled = panel.add.disabled;
  panel.size.max = String(MAX_PLACES);
  const total = String(all.length);
  if (panel.size.min !== total) {
    panel.size.min = total;
    panel.size.value = total;
  }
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
    const elsewhere = placeHolding(stand.number, place);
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

// The place other than `except` that holds stand `number`, if any.
function placeHolding(number, except) {
  return number == null ? null : places().find((p) => p !== except && p.stand === number);
}

// Where place i+1 goes when it's added, as editor/plan.py's extend() puts it.
function defaultSpot(i) {
  const layer = Math.floor(i / 35);
  const cell = i % 35;
  const row = Math.floor(cell / 7);
  const col = cell % 7;
  const offsets = [0, -1 / 3, 1 / 3];
  const dx = offsets[layer % 3];
  const dy = offsets[Math.floor(layer / 3)];
  return { x: (col + 0.5 + dx) / 7, y: (((row + col * 2) % 5) + 0.5 + dy) / 5 };
}

function grow(total) {
  const index = places().length;
  if (!draft.current() || !Number.isInteger(total) || total <= index || total > MAX_PLACES) return;
  draft.change((d) => {
    for (let i = index; i < total; i++) {
      d.places.push({ number: i + 1, ...defaultSpot(i), active: true, name: "", stand: null });
    }
  });
  select(index);
}

panel.add.addEventListener("click", () => grow(places().length + 1));
panel.grow.addEventListener("submit", (event) => {
  event.preventDefault();
  grow(panel.size.valueAsNumber);
});

panel.reference.addEventListener("input", () => {
  draft.change((d) => {
    d.top_edge = panel.reference.value.trim();
  });
  draw();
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
  const elsewhere = placeHolding(number, place);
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
    draft.adopt(await post("/api/draft/reset"));
    notify("The draft is back to the current release.");
  } catch (error) {
    notify(`Not reset: ${error.message}`);
  }
});
