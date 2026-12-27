import { css, type EnginePosition, type Show } from "./engine";
import { color, fit, type Point } from "./plan";

export type LivePosition = [...EnginePosition, confirmed: boolean];

const stand = new Image();
export async function loadStand() {
  if (stand.naturalWidth) return;
  stand.src = new URL("./chaos-west.png", import.meta.url).href;
  await stand.decode();
}
const panel = document.createElement("canvas");
const tint = panel.getContext("2d")!;

function glow(ctx: CanvasRenderingContext2D, light: string, radius: number, aspect: number) {
  ctx.save();
  ctx.scale(1, aspect);
  const halo = ctx.createRadialGradient(0, 0, 0, 0, 0, radius);
  halo.addColorStop(0, light);
  halo.addColorStop(1, "transparent");
  ctx.globalAlpha = 0.48;
  ctx.fillStyle = halo;
  ctx.fillRect(-radius, -radius, radius * 2, radius * 2);
  ctx.restore();
}

function drawStand(ctx: CanvasRenderingContext2D, light: string, width: number) {
  const spriteWidth = stand.naturalWidth / 2;
  const spriteHeight = stand.naturalHeight;
  const height = width * spriteHeight / spriteWidth;
  const slot = -height * 0.91;
  const pixels = Math.min(spriteWidth, Math.ceil(width * devicePixelRatio));
  if (panel.width !== pixels) {
    panel.width = pixels;
    panel.height = Math.round(pixels * spriteHeight / spriteWidth);
  }
  tint.globalCompositeOperation = "copy";
  tint.drawImage(stand, 0, 0, spriteWidth, spriteHeight, 0, 0, panel.width, panel.height);
  tint.globalCompositeOperation = "source-in";
  tint.fillStyle = light;
  tint.fillRect(0, 0, panel.width, panel.height);
  ctx.shadowColor = light;
  ctx.shadowBlur = width * 0.10 * devicePixelRatio;
  ctx.drawImage(panel, -width / 2, slot, width, height);
  ctx.shadowBlur = 0;
  ctx.drawImage(stand, spriteWidth, 0, spriteWidth, spriteHeight, -width / 2, slot, width, height);
}

function drawMapPoint(ctx: CanvasRenderingContext2D, light: string, radius: number) {
  glow(ctx, light, radius * 5, 1);
  ctx.fillStyle = light;
  ctx.beginPath();
  ctx.arc(0, 0, radius, 0, Math.PI * 2);
  ctx.fill();
}

export function drawRoom(canvas: HTMLCanvasElement, show: Show, positions: LivePosition[] | undefined, ms: number, overhead: boolean) {
  const bounds = fit(canvas);
  if (!bounds) return;
  const { ctx, width, height } = bounds;
  ctx.clearRect(0, 0, width, height);
  if (!positions) {
    const light = css(show.rgbw(128, 128, ms));
    const size = Math.min(width * 0.62, height * 0.59, 380);
    ctx.save();
    ctx.translate(width / 2, height / 2 + size * 0.46);
    glow(ctx, light, size, 0.2);
    drawStand(ctx, light, size);
    ctx.restore();
    return;
  }
  const size = Math.min(width / 18, height / 15, 56);
  const top = overhead ? size : size * 2.2;
  function project(x: number, y: number): Point {
    const scale = overhead ? 1 : 0.66 + y * 0.34;
    return [width / 2 + (x - 0.5) * (width - size * 3) * scale,
      top + y * (height - top - size)];
  }
  ctx.save();
  ctx.globalAlpha = 0.55;
  ctx.strokeStyle = color("--grid");
  ctx.beginPath();
  for (let i = 0; i <= 16; i++) {
    ctx.moveTo(...project(i / 16, 0));
    ctx.lineTo(...project(i / 16, 1));
    ctx.moveTo(...project(0, i / 16));
    ctx.lineTo(...project(1, i / 16));
  }
  ctx.stroke();
  ctx.restore();
  for (const [x, y, confirmed] of positions) {
    if (overhead && !confirmed) continue;
    const [px, py] = project(x / 255, y / 255);
    const light = css(show.rgbw(x, y, ms));
    ctx.save();
    ctx.translate(px, py);
    if (overhead) {
      drawMapPoint(ctx, light, size * 0.65);
    } else {
      const standWidth = size * (1.2 + 0.8 * y / 255);
      if (confirmed) glow(ctx, light, standWidth * 1.35, 0.24);
      else ctx.globalAlpha = 0.55;
      drawStand(ctx, light, standWidth);
    }
    ctx.restore();
  }
  ctx.save();
  ctx.fillStyle = color("--leaf");
  ctx.strokeStyle = color("--lilac");
  ctx.lineWidth = 2;
  const radius = Math.max(4, size * 0.16);
  for (const [x, y, confirmed] of positions) {
    const [px, py] = project(x / 255, y / 255);
    ctx.beginPath();
    const ringRadius = overhead ? size * 0.46 : radius;
    ctx.arc(px, overhead ? py : py + size * 0.43, confirmed ? radius * 0.85 : ringRadius, 0, Math.PI * 2);
    if (confirmed) ctx.fill();
    else ctx.stroke();
  }
  ctx.restore();
}
