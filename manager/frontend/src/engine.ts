// The stands' engine (firmware/engine.rs) compiled to WebAssembly. It renders the
// PP01 images the Manager builds; the page never encodes a show itself.

import { cueMs, type Cue } from "./model.ts";

export type EnginePosition = [x: number, y: number];
type RGBW = [number, number, number, number];

const PAGE = 65536;
const OUT = 0;
const MAC = 4;
const IMAGE = 16;

export type Engine = WebAssembly.Exports & {
  memory: WebAssembly.Memory;
  pp_max_image: () => number;
  pp_place: (address: number, size: number, mac: number) => number;
  pp_cue_ms: (address: number, size: number, index: number) => number;
  pp_duration_ds: (seconds: number) => number;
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
    const pages = Math.ceil((IMAGE + exports.pp_max_image()) / PAGE);
    engine = { exports, base: exports.memory.grow(pages) * PAGE, holding: null };
  })().catch((error) => {
    loading = null;
    throw error;
  });
  return loading;
}

export type Timing = { length: number; durations: number[] };

export function timing(cues: Cue[], show: Show | null): Timing {
  if (show?.source === cues) return show;
  const durations = cues.map((cue) =>
    engine ? engine.exports.pp_duration_ds(cue.seconds) * 100 : cueMs(cue),
  );
  return { durations, length: durations.reduce((sum, ms) => sum + ms, 0) };
}

export class Show {
  pp01: Uint8Array;
  length: number;
  durations: number[] = [];
  source?: Cue[];
  spots = new Map<string, EnginePosition | null>();
  constructor(pp01: Uint8Array, source?: Cue[]) {
    const { exports } = engine;
    if (pp01.length > exports.pp_max_image()) throw new Error("The show image is too large.");
    this.pp01 = pp01;
    this.source = source;
    const address = this.hold();
    this.length = exports.pp_length(address, pp01.length);
    if (!this.length) throw new Error("The engine can't play this show.");
    for (let i = 0; ; i++) {
      const duration = exports.pp_cue_ms(address, pp01.length, i);
      if (!duration) break;
      this.durations.push(duration);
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
    let spot = this.spots.get(mac);
    if (spot === undefined) {
      if (!/^[0-9a-f]{12}$/.test(mac)) return null;
      const { exports, base } = engine;
      const bytes = new Uint8Array(exports.memory.buffer, base + MAC, 6);
      for (let i = 0; i < bytes.length; i++) bytes[i] = parseInt(mac.slice(2 * i, 2 * i + 2), 16);
      const xy = exports.pp_place(this.hold(), this.pp01.length, base + MAC);
      if (xy) {
        const [x, y] = new Uint8Array(exports.memory.buffer, xy, 2);
        spot = [x, y];
      } else {
        spot = null;
      }
      this.spots.set(mac, spot);
    }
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
