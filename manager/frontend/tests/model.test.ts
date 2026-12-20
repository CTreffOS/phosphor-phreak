import assert from "node:assert/strict";
import test from "node:test";
import { assign, newPlace, MAX_PLACES, withRGB, withWhite, cueMs, type Cue } from "../src/model.ts";
import { moved, pick, point } from "../src/plan.ts";

test("the full room grid fits without duplicate positions", () => {
  const grid = Array.from({ length: MAX_PLACES }, (_, i) => newPlace(i));
  assert.equal(new Set(grid.map(({ x, y }) => `${x},${y}`)).size, 255);
  assert.ok(grid.every(({ x, y }) => x >= 0 && x <= 1 && y >= 0 && y <= 1));
});
test("dragging after resize uses the displayed scale and clamps at the edge", () => {
  const a = { x: 0.12, y: 0.8 },
    b = { x: 0.9, y: 0.2 };
  for (const size of [
    { width: 850, height: 270 },
    { width: 1900, height: 730 },
  ]) {
    const [x, y] = point(a, size),
      [u, v] = point(b, size);
    assert.equal(pick([a, b, a], x, y, size), 0);
    assert.equal(pick([a], x + 25, y, size), null);
    const [nx, ny] = moved([a.x, a.y], u - x, v - y, size);
    assert.ok(Math.abs(nx - b.x) < 1e-10 && Math.abs(ny - b.y) < 1e-10);
    assert.deepEqual(moved([nx, ny], 100000, -100000, size), [1, 0]);
  }
});
test("moving a stand clears its previous assignment and keeps both place names", () => {
  const places = [
    { ...newPlace(0), name: "Door", stand: 2 },
    { ...newPlace(1), name: "Bar" },
  ];
  const next = assign(places, 1, 2);
  assert.deepEqual(
    next.map((p) => [p.name, p.stand]),
    [
      ["Door", null],
      ["Bar", 2],
    ],
  );
  assert.equal(places[0].stand, 2);
});
test("color controls preserve the other channels", () => {
  assert.equal(withRGB("ffaabb83", "#018003"), "01800383");
  assert.equal(withWhite("ffaabb83", 50), "ffaabb80");
});
test("cue times match the engine's tenths at ties", () => {
  assert.equal(cueMs({ seconds: 1.25 } as Cue), 1200);
  assert.equal(cueMs({ seconds: 1.35 } as Cue), 1400);
});
