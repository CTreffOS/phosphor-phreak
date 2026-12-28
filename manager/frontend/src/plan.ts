type Size = { width: number; height: number; image?: ImageBitmap };
export type Point = [number, number];

let css: CSSStyleDeclaration | undefined;
export const color = (name: string) =>
  (css ??= getComputedStyle(document.documentElement)).getPropertyValue(name).trim();

export const clamp = (v: number) => Math.min(1, Math.max(0, v));

export function size(canvas: HTMLCanvasElement, image?: ImageBitmap) {
  return { width: canvas.clientWidth, height: canvas.clientHeight, image };
}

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

export function contain(image: ImageBitmap, width: number, height: number) {
  const ratio = Math.min(width / image.width, height / image.height);
  return { width: image.width * ratio, height: image.height * ratio };
}

function area({ width, height, image }: Size) {
  const w = Math.max(1, width - 100), h = Math.max(1, height - 103);
  const fit = image ? contain(image, w, h) : { width: w, height: h };
  return { ...fit, left: 52 + (w - fit.width) / 2, top: 58 + (h - fit.height) / 2 };
}

export function point(place: { x: number; y: number }, size: Size): Point {
  const { left, top, width, height } = area(size);
  return [left + place.x * width, top + place.y * height];
}

// Where a place at `origin` goes when dragged by (dx, dy) pixels.
export function moved(origin: Point, dx: number, dy: number, size: Size): Point {
  const { width, height } = area(size);
  return [clamp(origin[0] + dx / width), clamp(origin[1] + dy / height)];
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

export function drawPlan(canvas: HTMLCanvasElement, reference = "", image?: ImageBitmap) {
  const fitted = fit(canvas);
  if (!fitted) return null;
  const { ctx, width, height } = fitted;
  ctx.shadowBlur = 0;
  ctx.fillStyle = color("--ink");
  ctx.fillRect(0, 0, width, height);

  const bounds = { ...fitted, image };
  const box = area(bounds);
  if (image) {
    ctx.globalAlpha = 0.62;
    ctx.drawImage(image, box.left, box.top, box.width, box.height);
    ctx.globalAlpha = 1;
  }
  ctx.font = "10px Hack, monospace";
  ctx.lineWidth = 1;
  for (let i = 0; i <= 10; i++) {
    const [x, y] = point({ x: i / 10, y: i / 10 }, bounds);
    ctx.globalAlpha = image ? 0.2 : 1;
    ctx.strokeStyle = color("--grid");
    ctx.beginPath();
    ctx.moveTo(x + 0.5, box.top - 9);
    ctx.lineTo(x + 0.5, box.top + box.height + 9);
    ctx.moveTo(box.left - 10, y + 0.5);
    ctx.lineTo(box.left + box.width + 12, y + 0.5);
    ctx.stroke();
    ctx.globalAlpha = 1;
    if (i % 2 === 0) {
      const label = String(i * 10).padStart(2, "0");
      ctx.fillStyle = color("--scale");
      ctx.fillText(label, x - 9, box.top + box.height + 31);
      ctx.fillText(label, box.left - 42, y + 4);
    }
  }
  if (reference) {
    ctx.font = "12px Hack, monospace";
    ctx.fillStyle = color("--leaf");
    ctx.textAlign = "center";
    ctx.fillText(`↑ ${reference}`, width / 2, box.top - 28);
    ctx.textAlign = "start";
  }
  if (image) {
    ctx.shadowColor = color("--ink");
    ctx.shadowBlur = 4;
  }
  return bounds;
}
