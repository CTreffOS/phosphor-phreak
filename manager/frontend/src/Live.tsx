import { useEffect, useRef, useState, type CSSProperties } from "react";
import { createRoot } from "react-dom/client";
import { Button } from "@/components/ui/button";
import { css, type Show } from "./engine";
import { drawRoom, loadStand, type LivePosition } from "./liveRoom";
import { decodeShow, playback, type Playback } from "./playback";
import { usePoll } from "./usePoll";
import { useFloorplan } from "./useFloorplan";
import "./manager.css";

type Release = Playback & { positions: LivePosition[]; confirmed: number; top_edge: string };
type PublicFeed = { now: number; next_start: number | null } & (
  | { playing: Release }
  | { playing: null; preview: string }
);

function timeline(show: Show) {
  const stops: string[] = [];
  let start = 0;
  for (const duration of show.durations) {
    const steps = Math.ceil(128 * duration / show.length);
    for (let i = 0; i <= steps; i++) {
      const offset = duration * i / steps;
      const color = css(show.rgbw(128, 128, start + Math.min(offset, duration - 1)));
      stops.push(`${color} ${(start + offset) * 100 / show.length}%`);
    }
    start += duration;
  }
  return `linear-gradient(to right, ${stops.join(",")})`;
}

async function readLive() {
  const [{ answer, offset }] = await Promise.all([playback<PublicFeed>("/api/public/live"), loadStand()]);
  const show = decodeShow(answer.playing ? answer.playing.pp01 : answer.preview);
  const playing = answer.playing;
  playing?.positions.sort((a, b) => a[1] - b[1]);
  return {
    playing, show,
    start: playing ? (playing.start_time - offset) / 1000 : 0,
    next: answer.next_start === null ? null : (answer.next_start - offset) / 1000,
    strip: playing && timeline(show),
  };
}

type Feed = Awaited<ReturnType<typeof readLive>>;

function clock(ms: number, length = ms) {
  const seconds = Math.floor(ms / 1000);
  const time = [Math.floor(seconds / 60), seconds % 60].map(n => String(n).padStart(2, "0")).join(":");
  return length < 10000 || length % 1000 ? `${time}.${Math.floor(ms / 100) % 10}` : time;
}

function useFullScreen(paused: boolean) {
  const [full, setFull] = useState(false);
  const [idle, setIdle] = useState(false);
  useEffect(() => {
    const update = () => setFull(Boolean(document.fullscreenElement));
    document.addEventListener("fullscreenchange", update);
    return () => document.removeEventListener("fullscreenchange", update);
  }, []);
  useEffect(() => {
    if (!full || paused) return;
    let timer: number;
    function reveal() {
      setIdle(false);
      clearTimeout(timer);
      timer = window.setTimeout(() => setIdle(true), 3000);
    }
    reveal();
    const events = ["pointermove", "pointerdown", "keydown", "focusin"];
    for (const event of events) document.addEventListener(event, reveal);
    return () => {
      clearTimeout(timer);
      for (const event of events) document.removeEventListener(event, reveal);
    };
  }, [full, paused]);
  return { full, hidden: full && !paused && idle };
}

function Live() {
  const [feed, setFeed] = useState<Feed>();
  const [offline, setOffline] = useState(false);
  const [frozen, freeze] = useState(() =>
    matchMedia("(prefers-reduced-motion: reduce)").matches ? performance.now() : null);
  const [resuming, setResuming] = useState(false);
  const paused = frozen !== null && !resuming;
  const { image } = useFloorplan();
  const [view, setOverhead] = useState<boolean>();
  const overhead = view ?? !!image;
  const [fullError, setFullError] = useState(false);
  const { full, hidden } = useFullScreen(frozen !== null || offline);
  const canvas = useRef<HTMLCanvasElement>(null);
  const marker = useRef<HTMLDivElement>(null);
  const elapsed = useRef<HTMLSpanElement>(null);
  const refresh = usePoll(paused && feed ? null : "public", 5000, readLive, (data) => {
    setFeed(data);
    setOffline(false);
    if (resuming) {
      freeze(null);
      setResuming(false);
    }
  }, () => setOffline(true));

  useEffect(() => {
    if (frozen !== null || feed?.next == null) return;
    const timer = window.setTimeout(refresh, Math.max(0, feed.next - performance.now()));
    return () => clearTimeout(timer);
  }, [frozen, feed, refresh]);

  useEffect(() => {
    const surface = canvas.current;
    if (!feed || !surface) return;
    const { show, playing, start } = feed;
    let frame: number;
    const draw = (time: number) => {
      const ms = Math.max(0, (frozen ?? time) - start) % show.length;
      drawRoom(surface, show, playing?.positions, ms, overhead, image);
      if (marker.current) marker.current.style.insetInlineStart = `${100 * ms / show.length}%`;
      if (elapsed.current) elapsed.current.textContent = clock(ms, show.length);
      if (frozen === null) frame = requestAnimationFrame(draw);
    };
    const resize = new ResizeObserver(() => { if (frozen !== null) draw(frozen); });
    resize.observe(surface);
    draw(performance.now());
    return () => {
      resize.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [feed, frozen, overhead, image]);

  async function toggleFullScreen() {
    try {
      if (full) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen();
      setFullError(false);
    } catch {
      setFullError(true);
    }
  }

  const playing = feed?.playing;
  const status = paused ? "Paused" : offline ? "Reconnecting…" : resuming ? "Syncing…" : playing ? "Live" : "Preview";
  const bar = "flex flex-wrap items-center gap-x-6 gap-y-3 px-(--gutter) max-[761px]:gap-2.5 max-[761px]:justify-between";
  const overlay = full ? "absolute inset-x-0 py-3" : "";
  const fade = hidden ? "pointer-events-none opacity-0" : "";
  return (
    <main className="grid min-h-dvh grid-rows-[auto_1fr_auto] bg-mast text-mast-foreground [--gutter:clamp(14px,3vw,48px)] data-[idle=true]:cursor-none" data-idle={hidden}>
      <header hidden={full} className="flex items-center justify-between gap-6 px-(--gutter) pt-4 pb-2">
        <h1 className="display">Phosphor Phreak</h1>
        <a className="whitespace-nowrap focus-visible:outline-(--lilac)!" href="/admin">Admin login</a>
      </header>
      <section className={`grid min-h-[260px] ${full ? "row-span-full grid-rows-1" : "grid-rows-[auto_1fr]"}`} aria-label="Room visualization">
        {feed ? <>
          <div className={`${bar} ${full ? overlay : "py-1.5"} ${playing ? fade : ""}`} role="status">
            <strong className={status === "Live" ? "text-primary" : "text-(--lilac)"}>
              <span className="me-2 inline-block size-[9px] rounded-full bg-current" />{status}
            </strong>
            {playing ? <>
              <span>Show {playing.revision}</span>
              <span title="Assigned stands that reported playing this show in the last 30 seconds">
                <span className="me-2 inline-block size-[9px] rounded-full bg-primary" />
                {playing.positions.length === 1
                  ? playing.confirmed ? "1 stand confirmed" : "1 stand unconfirmed"
                  : `${playing.confirmed} of ${playing.positions.length} stands confirmed`}
              </span>
              {playing.confirmed < playing.positions.length && (
                <span className="inline-flex items-center gap-2 text-(--lilac)">
                  <span className="size-3 rounded-full border-2 border-solid border-current" />
                  Unconfirmed
                </span>
              )}
              {full && playing.top_edge && <span className="text-primary">↑ {playing.top_edge}</span>}
            </> : <span>{status === "Preview" ? "Waiting for the show to start" : "Stand preview"}</span>}
          </div>
          <div className="flex min-h-0 flex-col">
            {playing?.top_edge && (
              <div className={`px-3 text-center text-primary wrap-anywhere ${full && !hidden ? "invisible" : ""}`}>
                <span aria-hidden="true">↑ </span><span className="sr-only">Top edge faces </span>{playing.top_edge}
              </div>
            )}
            <canvas className="min-h-0 w-full flex-1 [contain:size]" ref={canvas} aria-label={playing ? `Show ${playing.revision} in the room` : "Chaos West stand preview"} />
          </div>
        </> : <p className="row-span-full place-self-center" role="status">{offline ? "Couldn't load the visualization. Retrying…" : "Loading show…"}</p>}
      </section>
      {feed && <footer className={`${bar} ${full ? `${overlay} bottom-0` : "py-4 max-[761px]:py-3"} ${fade} bg-background text-foreground has-focus-visible:pointer-events-auto has-focus-visible:opacity-100`}>
        <Button variant="default" onClick={() => {
          if (!paused && !resuming) freeze(performance.now());
          setResuming(paused);
        }}>
          {paused ? "Go live" : "Pause view"}
        </Button>
        {playing ? <>
          <div className="min-w-[180px] flex-1 max-[761px]:order-first max-[761px]:basis-full">
            <div className="flex justify-between">
              <span>Show loop</span>
              <span><span ref={elapsed} /> / {clock(feed.show.length)}</span>
            </div>
            <div className="relative mt-2 mb-1 h-3 bg-[image:var(--strip)]" style={{ "--strip": feed.strip } as CSSProperties} title="Color at the center of the room">
              <div className="absolute -inset-y-1 w-1 bg-mast-foreground outline outline-mast" ref={marker} />
            </div>
          </div>
          <div className="flex" role="group" aria-label="View">
            <Button variant={overhead ? "outline" : "default"} aria-pressed={!overhead} onClick={() => setOverhead(false)}>Room</Button>
            <Button variant={overhead ? "default" : "outline"} aria-pressed={overhead} onClick={() => setOverhead(true)}>Map</Button>
          </div>
        </> : <span className="flex-1" />}
        {document.fullscreenEnabled && <Button onClick={toggleFullScreen}>
          {full ? "Exit full screen" : "Full screen"}
        </Button>}
        {fullError && <span role="alert">Full screen unavailable.</span>}
      </footer>}
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<Live />);
