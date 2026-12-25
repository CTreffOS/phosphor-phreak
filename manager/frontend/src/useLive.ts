import { useState } from "react";
import { message } from "./api";
import { clearNotice, notify } from "./state";
import { usePoll } from "./usePoll";
import { decodeShow, playback, type Playback } from "./playback";
import type { Place } from "./model";

type Release = Playback & { places: Place[] };
type Live = { now: number; playing: Release | null; next: Release | null };
async function fetchLive() {
  const { answer, offset } = await playback<Live>("/api/live");
  function decode(r: Release | null) {
    return r && { ...r, show: decodeShow(r.pp01) };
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
