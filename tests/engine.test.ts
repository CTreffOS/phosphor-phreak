import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { load, Show, timing, type Engine } from "../manager/frontend/src/engine.ts";
import type { Cue } from "../manager/frontend/src/model.ts";

test("Preview rejects a missing cue and a pulse with zero width", async (t) => {
  const wasm = await readFile(new URL("../manager/static/engine.wasm", import.meta.url));
  const { instance } = await WebAssembly.instantiate(wasm);
  const { memory, pp_length, pp_color, pp_cue_ms, pp_place } = instance.exports as Engine;
  const start = memory.grow(1) * 65536;
  const bytes = new Uint8Array(memory.buffer, start);
  const header = "50503031010000000000000001";
  const place = "0123456789abff00";
  for (const [name, data] of [
    ["missing cue", header + "02" + place + "000c0000ffff00000000000000"],
    ["zero width", header + "01" + place + "020c000000ff00000000000000"],
  ]) {
    await t.test(name, () => {
      const image = Buffer.from(data, "hex");
      bytes.set(image);
      bytes.fill(255, 128, 132);
      assert.equal(pp_length(start, image.length), 0);
      assert.equal(pp_cue_ms(start, image.length, 0), 0);
      assert.equal(pp_place(start, image.length, start + 14), 0);
      pp_color(start, image.length, 0, 0, 0, start + 128);
      assert.deepEqual(bytes.slice(128, 132), new Uint8Array(4));
    });
  }
});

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
