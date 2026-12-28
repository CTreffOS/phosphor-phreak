import assert from "node:assert/strict";
import test from "node:test";
import { moved, pick, point } from "../src/plan.ts";

test("places and dragging use the fitted map, excluding letterboxing", () => {
  const bounds = { width: 900, height: 503 };
  const wide = { ...bounds, image: { width: 1600, height: 400 } as ImageBitmap };
  const tall = { ...bounds, image: { width: 300, height: 600 } as ImageBitmap };
  const place = { x: 0.25, y: 0.25 };
  assert.deepEqual(point(place, bounds), [252, 158]);
  assert.deepEqual(point(place, wide), [252, 208]);
  assert.deepEqual(point(place, tall), [402, 158]);
  assert.equal(pick([place], 252, 208, wide), 0);
  assert.equal(pick([place], 252, 158, wide), null);
  assert.deepEqual(moved([0.25, 0.25], 200, 50, wide), [0.5, 0.5]);
  assert.deepEqual(moved([0.25, 0.25], 50, 100, tall), [0.5, 0.5]);
});
