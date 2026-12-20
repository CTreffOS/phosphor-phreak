import * as plan from "./plan";
import { color, RING } from "./plan";
import * as engine from "./engine";
import { cueMs, loopMs, type Cue, type Place } from "./model";
const STRIP_SAMPLES = 64;
// Ask the Manager for PP01 of the draft as the page holds it, saved or not.
export async function fetchShow(places: Place[], cues: Cue[]) {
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

// The plan with each place lit as its stand would be; places not in the show stay dark.
export function drawPreview(
  canvas: HTMLCanvasElement,
  reference: string,
  places: Place[],
  show: engine.Show | null,
  ms: number,
  live: boolean,
) {
  const drawn = plan.drawPlan(canvas, reference);
  if (!drawn) return;
  const { ctx, width, height } = drawn;
  for (const place of places) {
    const [x, y] = plan.point(place, { width, height });
    const light =
      show && place.active ? show.light(live ? place.mac! : engine.previewMac(place.number), ms) : null;
    plan.drawPlace(ctx, x, y, place.number, {
      fill: light ?? color("--rule"),
      ring: light ? RING : color("--rule"),
    });
  }
}

// The cues side by side, each as long as it lasts, with the colours a stand at the
// centre of the room shows during it, and the playhead.
export function drawStrip(
  canvas: HTMLCanvasElement,
  all: Cue[],
  show: engine.Show | null,
  selected: number,
  ms: number,
) {
  const drawn = plan.fit(canvas);
  if (!drawn) return;
  const { ctx, width, height } = drawn;
  ctx.fillStyle = color("--workspace");
  ctx.fillRect(0, 0, width, height);

  const total = loopMs(all);
  if (!total) return;
  let x = 0;
  let startMs = 0;
  all.forEach((cue, i) => {
    const cueLength = cueMs(cue);
    const span = (width * cueLength) / total;
    ctx.fillStyle = i === selected ? color("--lilac") : color("--leaf");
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
    const at = Math.round((width * ms) / show.length) + 0.5;
    ctx.strokeStyle = color("--ink");
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(at, 0);
    ctx.lineTo(at, height);
    ctx.stroke();
  }
}
