import { get } from "./api";
import { load, Show } from "./engine";
import { managerOffset } from "./model";

export type Playback = { revision: number; start_time: number; pp01: string };

export async function playback<T extends { now: number }>(path: string) {
  const sent = performance.now();
  const answer = await get<T>(path);
  const offset = managerOffset(answer.now, sent);
  await load();
  return { answer, offset };
}

export function decodeShow(image: string) {
  return new Show(Uint8Array.from(atob(image), (c) => c.charCodeAt(0)));
}
