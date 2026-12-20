import assert from "node:assert/strict";

globalThis.document = { documentElement: {} };
globalThis.getComputedStyle = () => ({});
const { defaultSpot, moved, pick, point } = await import("../manager/static/plan.js");

const grid = Array.from({ length: 255 }, (_, i) => defaultSpot(i));
assert.equal(new Set(grid.map(({ x, y }) => `${x},${y}`)).size, 255);
assert.ok(grid.every(({ x, y }) => x >= 0 && x <= 1 && y >= 0 && y <= 1));

const a = { x: 0.12, y: 0.8 };
const b = { x: 0.9, y: 0.2 };
for (const size of [{ width: 850, height: 270 }, { width: 1900, height: 730 }]) {
  const [x, y] = point(a, size);
  const [u, v] = point(b, size);
  assert.equal(pick([a, b], x, y, size), 0);
  const [nx, ny] = moved([a.x, a.y], u - x, v - y, size);
  assert.ok(Math.abs(nx - b.x) < 1e-10 && Math.abs(ny - b.y) < 1e-10);
  assert.deepEqual(moved([nx, ny], 100000, -100000, size), [1, 0]);
}
