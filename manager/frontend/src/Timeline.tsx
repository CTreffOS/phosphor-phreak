import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { get, notify, message, clearNotice, usePoll } from "./api";
import { change, useDraft, generation } from "./draft";
import { load, Show } from "./engine";
import { drawPreview, drawStrip, fetchShow } from "./preview";
import { cueMs, loopMs, countdown, MAX_CUES, type Cue, type Place } from "./model";
import { CueEditor } from "./CueEditor";
import { MapPanel } from "./Map";

type Presets = Record<string, Cue[]>;
type Release = { start_time: number; revision: number; places: Place[]; pp01: string };
type Live = { now: number; playing: Release | null; next: Release | null };
async function fetchLive() {
  const sent = performance.now();
  const answer = await get<Live>("/api/live");
  const offset = answer.now - (sent + performance.now()) * 500;
  await load();
  function decode(r: Release | null) {
    return r && { ...r, show: new Show(Uint8Array.from(atob(r.pp01), (c) => c.charCodeAt(0))) };
  }
  return { offset, playing: decode(answer.playing), next: decode(answer.next) };
}
const clock = (ms: number) => (ms / 1000).toFixed(1);
export function Timeline({ active }: { active: boolean }) {
  const draft = useDraft();
  const [selected, select] = useState(0);
  const [live, setLive] = useState(false);
  const [feed, setFeed] = useState<Awaited<ReturnType<typeof fetchLive>>>();
  const [presets, setPresets] = useState<Presets>();
  const [preset, choose] = useState("");
  const [audition, setAudition] = useState<{ show: Show; start: number }>();
  const [show, setShow] = useState<Show | null>(null);
  const [playing, play] = useState(false);
  const [position, seek] = useState(0);
  const start = useRef(0);
  const map = useRef<HTMLCanvasElement>(null),
    strip = useRef<HTMLCanvasElement>(null);
  const scrub = useRef<HTMLInputElement>(null),
    status = useRef<HTMLSpanElement>(null);
  const cueSelect = useRef<HTMLSelectElement>(null),
    presetSelect = useRef<HTMLSelectElement>(null);
  const places = draft?.places,
    cues = draft?.cues;
  const index = Math.max(0, Math.min(selected, (cues?.length ?? 0) - 1));
  const additions = presets?.[preset];
  const fits = (cues?.length ?? 0) + (additions?.length ?? 0) <= MAX_CUES;
  const editable = !live && !preset;
  usePoll(
    active && !presets ? "presets" : null,
    0,
    () => get<Presets>("/api/presets"),
    (data) => {
      setPresets(data);
      clearNotice("presets");
    },
    (e) => notify(`Can't load timeline presets: ${message(e)}`, "presets"),
  );
  usePoll(
    active && live ? "live" : null,
    5000,
    fetchLive,
    (data) => {
      setFeed(data);
      clearNotice("live");
    },
    (e) => notify(`Can't load what plays now: ${message(e)}`, "live"),
  );
  useEffect(() => {
    if (!active) return;
    void load().catch((e) => notify(`Can't load the preview engine: ${message(e)}`, "preview"));
  }, [active]);
  useEffect(() => {
    if (!active || !places || !cues) return;
    let stale = false;
    const timer = setTimeout(async () => {
      try {
        const next = await fetchShow(places, cues);
        if (!stale) {
          setShow(next);
          clearNotice("preview");
        }
      } catch (error) {
        if (!stale) {
          setShow(null);
          notify(`No preview: ${message(error)}`, "preview");
        }
      }
    }, 150);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [active, places, cues]);
  useEffect(() => {
    choose("");
  }, [active, generation]);
  useEffect(() => {
    setAudition(undefined);
    if (!active || !places || !additions) return;
    let stale = false;
    clearNotice("preset");
    fetchShow(places, additions)
      .then((next) => {
        if (!stale) setAudition({ show: next, start: performance.now() });
      })
      .catch((error) => {
        if (!stale) {
          choose("");
          notify(`Can't preview ${preset}: ${message(error)}`, "preset");
        }
      });
    return () => {
      stale = true;
    };
  }, [active, preset, places, additions]);
  function move(ms: number) {
    start.current = performance.now() - ms;
    seek(ms);
  }
  function apply(replace: boolean) {
    if (!cues || !additions || (!replace && !fits)) return;
    if (replace && !confirm(`Replace the draft timeline with ${preset}?`)) return;
    change({ cues: replace ? additions : [...cues, ...additions] });
    select(replace ? 0 : cues.length);
    if (replace) move(0);
    choose("");
    requestAnimationFrame(() => cueSelect.current?.focus());
  }
  // Keep the frame clock off React's render path. Redraw paused frames
  // on resize, font load, and changes of the effective color scheme.
  useLayoutEffect(() => {
    if (!active) return;
    let frame = 0;
    function draw() {
      const now = performance.now();
      let scene = show,
        points = places ?? [],
        ms = show ? (playing ? now - start.current : position) % show.length : 0;
      let text = show ? `Draft · ${clock(ms)} of ${clock(show.length)} s` : "Draft · no preview yet";
      if (live) {
        const time = now * 1000 + (feed?.offset ?? 0);
        const next = feed?.next;
        const release = next && next.start_time <= time ? next : feed?.playing;
        scene = release?.show ?? null;
        points = release?.places ?? [];
        ms = release ? (Math.max(0, time - release.start_time) / 1000) % release.show.length : 0;
        text = release
          ? `Live · release ${release.revision} · ${clock(ms)} of ${clock(release.show.length)} s`
          : feed
            ? "Live · no release plays yet"
            : "Live · loading…";
        if (next && next.start_time > time)
          text += ` · release ${next.revision} starts in ${countdown(next.start_time - time)}`;
      } else if (preset) {
        scene = audition?.show ?? null;
        ms = audition ? (now - audition.start) % audition.show.length : 0;
        text = scene ? `Preset · ${preset}` : `Preset · loading ${preset}…`;
      }
      if (status.current!.textContent !== text) status.current!.textContent = text;
      scrub.current!.max = String(scene?.length ?? 0);
      scrub.current!.value = String(Math.floor(ms));
      drawPreview(map.current!, draft?.top_edge ?? "", points, scene, ms, live);
      if (strip.current) drawStrip(strip.current, additions ?? cues ?? [], scene, preset ? -1 : index, ms);
    }
    function tick() {
      draw();
      if (live || playing || audition) frame = requestAnimationFrame(tick);
    }
    tick();
    const resize = new ResizeObserver(draw);
    resize.observe(map.current!);
    if (strip.current) resize.observe(strip.current);
    const theme = new MutationObserver(draw);
    theme.observe(document.documentElement, { attributeFilter: ["data-theme"] });
    document.fonts.addEventListener("loadingdone", draw);
    return () => {
      cancelAnimationFrame(frame);
      resize.disconnect();
      theme.disconnect();
      document.fonts.removeEventListener("loadingdone", draw);
    };
  }, [active, draft, places, cues, index, show, position, playing, preset, additions, audition, live, feed]);
  return (
    <div className={cn("grid items-start gap-4", editable && "min-[761px]:grid-cols-[1fr_300px]")}>
      <div className="grid gap-2">
        <div className="toolbar">
          <div className="switch" role="group" aria-label="Preview">
            <Button id="view-draft" aria-pressed={!live} onClick={() => setLive(false)}>
              Draft
            </Button>
            <Button
              id="view-live"
              aria-pressed={live}
              onClick={() => {
                choose("");
                setLive(true);
              }}
            >
              Live
            </Button>
          </div>
          <Button
            variant="default"
            id="play"
            disabled={!editable || !show}
            onClick={() => {
              if (playing && show) seek((performance.now() - start.current) % show.length);
              else start.current = performance.now() - position;
              play(!playing);
            }}
          >
            {playing && editable ? "Pause" : "Play"}
          </Button>
          <span className="summary" id="preview-status" ref={status} />
        </div>
        {!live && (
          <div className="toolbar" id="presets">
            <label>
              Timeline presets
              <select
                ref={presetSelect}
                id="preset-select"
                disabled={!presets || !draft}
                value={preset}
                onChange={(e) => choose(e.target.value)}
              >
                <option value="">Choose a preset</option>
                {Object.keys(presets ?? {}).map((name) => (
                  <option key={name}>{name}</option>
                ))}
              </select>
            </label>
            {preset && (
              <>
                <Button
                  id="preset-append"
                  disabled={!fits}
                  aria-describedby={fits ? undefined : "preset-limit"}
                  onClick={() => apply(false)}
                >
                  Append
                </Button>
                <Button id="preset-replace" onClick={() => apply(true)}>
                  Replace timeline
                </Button>
                <Button
                  id="preset-end"
                  onClick={() => {
                    choose("");
                    presetSelect.current?.focus();
                  }}
                >
                  End preview
                </Button>
                {!fits && (
                  <span className="summary" id="preset-limit">
                    A timeline can hold 32 cues.
                  </span>
                )}
              </>
            )}
          </div>
        )}
        <MapPanel title="Show preview on the room map" expanded={!!preset}>
          <canvas id="preview-plan" ref={map} aria-label="Preview of the show on the room plan" />
        </MapPanel>
        <input
          id="scrub"
          ref={scrub}
          type="range"
          min={0}
          step={100}
          disabled={!editable || !show}
          aria-label="Position in the loop"
          onInput={(e) => move(e.currentTarget.valueAsNumber)}
        />
        {!live && (
          <canvas
            id="cue-strip"
            ref={strip}
            tabIndex={preset ? -1 : 0}
            aria-label="Cue sequence. Click a cue to edit it and move the preview there; arrow keys pick the previous or next cue."
            onPointerDown={(e) => {
              if (!editable || !cues) return;
              const box = e.currentTarget.getBoundingClientRect();
              const clicked = (loopMs(cues) * (e.clientX - box.left)) / Math.max(1, box.width);
              let end = 0;
              for (const [i, c] of cues.entries()) {
                end += cueMs(c);
                if (clicked < end || i === cues.length - 1) {
                  select(i);
                  break;
                }
              }
              if (show) move(Math.min(show.length - 1, Math.max(0, clicked)));
            }}
            onKeyDown={(e) => {
              const step = e.key === "ArrowLeft" ? -1 : e.key === "ArrowRight" ? 1 : 0;
              if (editable && step && cues && index + step >= 0 && index + step < cues.length) {
                e.preventDefault();
                select(index + step);
              }
            }}
          />
        )}
      </div>
      {editable && cues && <CueEditor cues={cues} index={index} select={select} selectRef={cueSelect} />}
    </div>
  );
}
