// The room plan's geometry and grid, shared by Room and Timeline.
type Size = { width: number; height: number };

let css: CSSStyleDeclaration | undefined;
export const color = (name: string) =>
  (css ??= getComputedStyle(document.documentElement)).getPropertyValue(name).trim();
export const GRID = "#243B21";
export const SCALE = "#87AB82";
export const RING = "#7DAD82";

export const clamp = (v: number) => Math.min(1, Math.max(0, v));

export function size(canvas: HTMLCanvasElement) {
  return { width: canvas.clientWidth, height: canvas.clientHeight };
}

// Keep the first place on ties.
export function pick(places: { x: number; y: number }[], x: number, y: number, bounds: Size) {
  let best = -1,
    distance = Infinity;
  places.forEach((place, i) => {
    const [px, py] = point(place, bounds);
    const d = Math.hypot(x - px, y - py);
    if (d < distance) {
      distance = d;
      best = i;
    }
  });
  return distance <= 24 ? best : null;
}

// Where a place (x and y from 0 to 1) sits on a plan of this size.
export function point(place: { x: number; y: number }, { width, height }: Size) {
  return [52 + place.x * Math.max(1, width - 100), 58 + place.y * Math.max(1, height - 103)];
}

// Where a place at `origin` goes when dragged by (dx, dy) pixels.
export function moved(origin: number[], dx: number, dy: number, { width, height }: Size) {
  return [
    clamp(origin[0] + dx / Math.max(1, width - 100)),
    clamp(origin[1] + dy / Math.max(1, height - 103)),
  ];
}

// A place at (x, y): a dot filled with `fill`, its ring, and its number beside it.
export function drawPlace(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  number: number,
  { fill, ring, ringWidth = 1 }: { fill: string; ring: string; ringWidth?: number },
) {
  ctx.fillStyle = fill;
  ctx.beginPath();
  ctx.arc(x, y, 10, 0, Math.PI * 2);
  ctx.fill();
  ctx.strokeStyle = ring;
  ctx.lineWidth = ringWidth;
  ctx.beginPath();
  ctx.arc(x, y, 11, 0, Math.PI * 2);
  ctx.stroke();
  ctx.fillStyle = color("--paper");
  ctx.font = "12px Hack, monospace";
  ctx.fillText(String(number).padStart(2, "0"), x + 18, y + 5);
}

// Size a canvas for the screen. Returns its 2D context, drawing in CSS pixels, and
// its size, or null while the canvas is hidden.
export function fit(canvas: HTMLCanvasElement) {
  const { width, height } = size(canvas);
  if (!width || !height) return null;
  const scale = devicePixelRatio || 1;
  if (canvas.width !== Math.round(width * scale) || canvas.height !== Math.round(height * scale)) {
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
  }
  const ctx = canvas.getContext("2d")!;
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  return { ctx, width, height };
}

// Draw the empty plan with its grid and, above it, the landmark its top edge
// faces; returns what fit() returns.
export function drawPlan(canvas: HTMLCanvasElement, reference = "") {
  const fitted = fit(canvas);
  if (!fitted) return null;
  const { ctx, width, height } = fitted;
  ctx.fillStyle = color("--ink");
  ctx.fillRect(0, 0, width, height);

  ctx.font = "10px Hack, monospace";
  ctx.lineWidth = 1;
  for (let i = 0; i <= 10; i++) {
    const [x, y] = point({ x: i / 10, y: i / 10 }, { width, height });
    ctx.strokeStyle = GRID;
    ctx.beginPath();
    ctx.moveTo(x + 0.5, 49);
    ctx.lineTo(x + 0.5, height - 36);
    ctx.moveTo(42, y + 0.5);
    ctx.lineTo(width - 36, y + 0.5);
    ctx.stroke();
    if (i % 2 === 0) {
      const label = String(i * 10).padStart(2, "0");
      ctx.fillStyle = SCALE;
      ctx.fillText(label, x - 9, height - 14);
      ctx.fillText(label, 10, y + 4);
    }
  }
  if (reference) {
    ctx.font = "12px Hack, monospace";
    ctx.fillStyle = color("--leaf");
    ctx.textAlign = "center";
    ctx.fillText(`↑ ${reference}`, width / 2, 30);
    ctx.textAlign = "start";
  }
  return fitted;
}
