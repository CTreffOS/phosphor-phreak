import { useState } from "react";
import { get, message } from "./api";
import { clearNotice, notify } from "./state";
import { usePoll } from "./usePoll";
import { load, Show } from "./engine";
import { managerOffset, type Place } from "./model";

type Release = { start_time: number; revision: number; places: Place[]; pp01: string };
type Live = { now: number; playing: Release | null; next: Release | null };
async function fetchLive() {
  const sent = performance.now();
  const answer = await get<Live>("/api/live");
  const offset = managerOffset(answer.now, sent);
  await load();
  function decode(r: Release | null) {
    return r && { ...r, show: new Show(Uint8Array.from(atob(r.pp01), (c) => c.charCodeAt(0))) };
  }
  return { offset, playing: decode(answer.playing), next: decode(answer.next) };
}

export function useLive(active: boolean) {
  const [feed, setFeed] = useState<Awaited<ReturnType<typeof fetchLive>>>();
  usePoll(
    active ? "live" : null,
    5000,
    fetchLive,
    (data) => {
      setFeed(data);
      clearNotice("live");
    },
    (e) => notify(`Can't load what plays now: ${message(e)}`, "live"),
  );
  return feed;
}
