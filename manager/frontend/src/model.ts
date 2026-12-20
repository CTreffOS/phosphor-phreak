export type Place = {
  number: number;
  name: string;
  x: number;
  y: number;
  active: boolean;
  stand: number | null;
  mac?: string;
};
export const directions = ["Left to right", "Right to left", "Top to bottom", "Bottom to top"] as const;
export type Cue = {
  effect: "Solid" | "Fade" | "Pulse";
  seconds: number;
  direction: (typeof directions)[number];
  width: number;
  base: string;
  accent: string;
};
export type Draft = { version: number; top_edge: string; places: Place[]; cues: Cue[] };
export type Device = { number: number | null; name: string; mac: string };
export type Stand = Device & {
  problem: boolean;
  place: Pick<Place, "name" | "number"> | null;
  state: string;
  renumbered: boolean;
  plays: null | string | { release: number };
  adjustment: number;
  effective_brightness: number;
  brightness_status: string;
  last_seen: number | null;
  network: string | null;
  ipv4: boolean;
  ipv6_global: boolean;
  rssi: number | null;
  free_heap: number | null;
  clock: { offset: number | null; ppm: number | null } | null;
  firmware: string | null;
  build: string | null;
  boot_id: string | null;
  ipv4_address: string | null;
  ipv6_address: string | null;
  hotspot: { ssid: string; password: string };
};
export type Inventory = { now: number; brightness: number; stands: Stand[] };
export function placeLabel(place: Pick<Place, "name" | "number">) {
  return place.name ? `Place ${place.number} · ${place.name}` : `Place ${place.number}`;
}
export function count(n: number, noun: string) {
  return `${n} ${noun}${n === 1 ? "" : "s"}`;
}
export function countdown(us: number) {
  const seconds = Math.ceil(us / 1e6);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}
export function managerOffset(managerUs: number, sentMs: number) {
  const midpointMs = (sentMs + performance.now()) / 2;
  return managerUs - midpointMs * 1000;
}
export const MAX_PLACES = 255;
export function newPlace(i: number): Place {
  const layer = Math.floor(i / 35),
    cell = i % 35,
    row = Math.floor(cell / 7),
    col = cell % 7;
  const offsets = [0, -1 / 3, 1 / 3];
  return {
    number: i + 1,
    name: "",
    active: true,
    stand: null,
    x: (col + 0.5 + offsets[layer % 3]) / 7,
    y: (((row + col * 2) % 5) + 0.5 + offsets[Math.floor(layer / 3)]) / 5,
  };
}
export function assign(places: Place[], index: number, stand: number | null) {
  return places.map((p, i) =>
    i === index ? { ...p, stand } : stand !== null && p.stand === stand ? { ...p, stand: null } : p,
  );
}
export const MAX_CUES = 32;
// Match Python round(seconds * 10), including ties to even.
export function cueMs(cue: Cue) {
  const value = cue.seconds * 10,
    down = Math.floor(value);
  return 100 * (value - down === 0.5 && down % 2 === 0 ? down : Math.round(value));
}
export const loopMs = (cues: Cue[]) => cues.reduce((ms, c) => ms + cueMs(c), 0);
export const validRGBW = (hex: string) => /^[a-f0-9]{8}$/.test(hex);
export const rgb = (rgbw: string) => "#" + rgbw.slice(0, 6);
export const whitePercent = (rgbw: string) => Math.round((parseInt(rgbw.slice(6), 16) * 100) / 255);
export const withRGB = (rgbw: string, rgb: string) => rgb.slice(1) + rgbw.slice(6);
export const withWhite = (rgbw: string, percent: number) =>
  rgbw.slice(0, 6) +
  Math.round((percent * 255) / 100)
    .toString(16)
    .padStart(2, "0");
