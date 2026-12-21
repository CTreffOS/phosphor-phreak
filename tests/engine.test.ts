import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { load, Show, timing } from "../manager/frontend/src/engine.ts";
import type { Cue } from "../manager/frontend/src/model.ts";

test("Timeline uses the compiled cue lengths and looks up places in the current show", async (t) => {
  const wasm = await readFile(new URL("../manager/static/engine.wasm", import.meta.url));
  t.mock.method(globalThis, "fetch", async () => new Response(wasm));
  await load();
  const image = Uint8Array.from(Buffer.from([
    "50503031 0100000000000000 0102 0123456789ab ff00",
    "00 0c00 00 ff ff000000 00000000",
    "00 0e00 00 ff 000000ff 00000000",
  ].join("").replaceAll(" ", ""), "hex"));
  const cues = [{ seconds: 1.25 }, { seconds: 1.35 }] as Cue[];
  const show = new Show(image, cues);
  assert.equal(show.length, 2600);
  assert.deepEqual(timing(cues, show).durations, [1200, 1400]);
  assert.deepEqual(timing([{ seconds: 1.45 } as Cue], show).durations, [1400]);
  const other = new Show(image.with(14, 0xff));
  assert.equal(other.light("0123456789ab", 0), null);
  assert.equal(show.light("0123456789ab", 1199), "rgb(255, 0, 0)");
  assert.equal(other.light("ff23456789ab", 1200), "rgb(255, 224, 166)");
  assert.equal(show.light("0123456789ab", 2600), "rgb(255, 0, 0)");
});
