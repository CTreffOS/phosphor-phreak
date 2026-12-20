// The stands' engine (firmware/engine.rs) compiled to WebAssembly. It renders the
// PP01 images the Manager builds; the page never encodes a show itself.

import { MAX_CUES, MAX_PLACES } from "./model";
import type { Point } from "./plan";

type RGBW = [number, number, number, number];

const PAGE = 65536;
const HEADER_BYTES = 14;
const PLACE_BYTES = 8;
const CUE_BYTES = 13;
const MAX_IMAGE = HEADER_BYTES + MAX_PLACES * PLACE_BYTES + MAX_CUES * CUE_BYTES;
const OUT = 0; // the 4 RGBW bytes pp_color writes, then the image
const IMAGE = 16;

type Engine = WebAssembly.Exports & {
  memory: WebAssembly.Memory;
  pp_length: (address: number, size: number) => number;
  pp_color: (address: number, size: number, x: number, y: number, ms: number, out: number) => void;
};
let loading: Promise<void> | null = null;
let engine: { exports: Engine; base: number; holding: Show | null };

// Load the engine once; a failed load is tried again on the next call.
export function load() {
  loading ??= (async () => {
    const response = await fetch("/static/engine.wasm");
    if (!response.ok) throw new Error(`the engine is missing (${response.status})`);
    const { instance } = await WebAssembly.instantiate(await response.arrayBuffer());
    const exports = instance.exports as Engine;
    // The engine allocates nothing, so pages grown here are the page's own.
    const pages = Math.ceil((IMAGE + MAX_IMAGE) / PAGE);
    engine = { exports, base: exports.memory.grow(pages) * PAGE, holding: null };
  })().catch((error) => {
    loading = null;
    throw error;
  });
  return loading;
}

// A show the engine plays, from PP01 bytes (a Uint8Array). Call after load().
export class Show {
  pp01: Uint8Array;
  length: number;
  spots = new Map<string, Point>();
  constructor(pp01: Uint8Array) {
    if (pp01.length > MAX_IMAGE) throw new Error("The show image is too large.");
    this.pp01 = pp01;
    this.length = engine.exports.pp_length(this.hold(), pp01.length);
    if (!this.length) throw new Error("The engine can't play this show.");
    // Each place's spot in the image, by its stand's MAC (12 hex digits), read the
    // way a stand finds itself: firmware/engine.rs's layout, written by show.image().
    for (let i = 0; i < pp01[12]; i++) {
      const at = HEADER_BYTES + i * PLACE_BYTES;
      const mac = [...pp01.subarray(at, at + 6)].map((b) => b.toString(16).padStart(2, "0")).join("");
      this.spots.set(mac, [pp01[at + 6], pp01[at + 7]]);
    }
  }

  // Copy the image into the engine's memory unless it's there already; returns its address.
  hold() {
    const address = engine.base + IMAGE;
    if (engine.holding !== this) {
      new Uint8Array(engine.exports.memory.buffer, address, this.pp01.length).set(this.pp01);
      engine.holding = this;
    }
    return address;
  }

  // The RGBW bytes at plan position (x, y), each 0–255, `ms` into the loop.
  rgbw(x: number, y: number, ms: number): RGBW {
    const { exports, base } = engine;
    exports.pp_color(this.hold(), this.pp01.length, x, y, Math.floor(ms) % this.length, base + OUT);
    const bytes = new Uint8Array(exports.memory.buffer, base + OUT, 4);
    return [bytes[0], bytes[1], bytes[2], bytes[3]];
  }

  // What the stand at `mac` shows `ms` into the loop, as a CSS colour; null if the
  // show gives that stand no place.
  light(mac: string, ms: number) {
    const spot = this.spots.get(mac);
    return spot ? css(this.rgbw(spot[0], spot[1], ms)) : null;
  }
}

// RGBW as a screen colour, mixing the white LED into the RGB channels.
export function css([r, g, b, w]: RGBW) {
  const mix = (c: number, tint: number) => Math.round(Math.min(255, c + w * tint));
  return `rgb(${mix(r, 1)}, ${mix(g, 0.88)}, ${mix(b, 0.65)})`;
}

// The MAC a draft preview gives the place with this number (show.image with preview=True).
export function previewMac(number: number) {
  return number.toString(16).padStart(12, "0");
}
