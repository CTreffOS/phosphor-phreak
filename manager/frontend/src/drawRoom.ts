import * as plan from "./plan";
import { color } from "./plan";
import type { Draft } from "./model";
export function drawRoom(canvas: HTMLCanvasElement, draft: Draft | null, selected: number, image?: ImageBitmap) {
  const drawn = plan.drawPlan(canvas, draft?.top_edge, image);
  if (!drawn) return;
  const { ctx } = drawn;

  draft?.places.forEach((place, i) => {
    const [x, y] = plan.point(place, drawn);
    const unassigned = place.active && place.stand == null;
    if (unassigned) ctx.setLineDash([5, 2]);
    plan.drawPlace(ctx, x, y, place.number, {
      fill: place.active ? color("--leaf") : color("--rule"),
      ring: unassigned ? color("--lilac") : place.active ? color("--ring") : color("--rule"),
      ringWidth: unassigned ? 2 : 1,
    });
    ctx.setLineDash([]);
    if (place.stand != null) {
      ctx.font = "14px Hack, monospace";
      ctx.fillStyle = color("--scale");
      ctx.textAlign = "center";
      ctx.fillText(`Stand ${place.stand}`, x, y + 29);
      ctx.textAlign = "start";
    }

    if (i === selected) {
      ctx.strokeStyle = color("--leaf");
      ctx.lineWidth = 2;
      ctx.beginPath();
      for (const [a, b] of [
        [-1, -1],
        [1, -1],
        [-1, 1],
        [1, 1],
      ]) {
        ctx.moveTo(x + a * 7, y + b * 16);
        ctx.lineTo(x + a * 16, y + b * 16);
        ctx.lineTo(x + a * 16, y + b * 7);
      }
      ctx.stroke();
    }
  });
}
