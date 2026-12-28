import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { get, message } from "./api";
import { notify, clearNotice } from "./state";
import { usePoll } from "./usePoll";
import { change, useDraft, generation } from "./draft";
import { load, Show, timing } from "./engine";
import { drawPreview, drawStrip, fetchShow } from "./preview";
import { useFloorplan } from "./useFloorplan";
import { countdown, MAX_CUES, type Cue } from "./model";
import { CueEditor } from "./CueEditor";
import { useLive } from "./useLive";
import { MapPanel } from "./Map";

type Presets = Record<string, Cue[]>;
const cueLabelWidth = 92;
const clock = (ms: number) => (ms / 1000).toFixed(1);
export function Timeline({ active, children }: { active: boolean; children: ReactNode }) {
  const draft = useDraft();
  const { image } = useFloorplan(active);
  const [selected, select] = useState(0);
  const [live, setLive] = useState(false);
  const feed = useLive(active && live);
  const [presets, setPresets] = useState<Presets>();
  const [preset, choose] = useState("");
  const [audition, setAudition] = useState<{ show: Show; start: number }>();
  const [show, setShow] = useState<Show | null>(null);
  const [previewFailed, setPreviewFailed] = useState(false);
  const [attempt, retry] = useState(0);
  const [stripWidth, setStripWidth] = useState(0);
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
  const sequence = additions ?? cues ?? [];
  const times = timing(sequence, preset ? audition?.show ?? null : show);
  const compact = times.durations.some((ms) => stripWidth * ms < cueLabelWidth * times.length);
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
  useEffect(() => {
    if (!active) return;
    void load().catch((e) => notify(`Can't load the preview engine: ${message(e)}`, "preview"));
  }, [active]);
  useEffect(() => {
    if (!active || !places || !cues) return;
    setPreviewFailed(false);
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
          play(false);
          setPreviewFailed(true);
          notify(`No preview: ${message(error)}`, "preview");
        }
      }
    }, 150);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [active, places, cues, attempt]);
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
  useLayoutEffect(() => {
    if (!active) return;
    let frame = 0;
    function draw() {
      const now = performance.now();
      let scene = show,
        points = places ?? [],
        ms = show ? (playing ? now - start.current : position) % show.length : 0;
      let text = show
        ? `${clock(ms)} / ${clock(show.length)} s`
        : previewFailed
          ? "Preview unavailable"
          : "Preparing preview…";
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
            ? "No live release yet"
            : "Loading…";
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
      drawPreview(map.current!, draft?.top_edge ?? "", points, scene, ms, live, image);
      if (strip.current) drawStrip(strip.current, sequence, times, scene, preset ? -1 : index, ms, compact);
    }
    function tick() {
      draw();
      if (live || playing || audition) frame = requestAnimationFrame(tick);
    }
    tick();
    const resize = new ResizeObserver(() => {
      if (strip.current) setStripWidth(strip.current.clientWidth);
      draw();
    });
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
  }, [
    active,
    image,
    draft,
    places,
    sequence,
    index,
    show,
    position,
    playing,
    preset,
    audition,
    live,
    feed,
    previewFailed,
    compact,
  ]);
  return (
    <div
      className={cn("grid items-start gap-4", editable && "with-inspector min-[761px]:grid-rows-[auto_1fr]")}
    >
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
          {editable && (
            <Button
              variant="default"
              id="play"
              disabled={!show}
              onClick={() => {
                if (playing && show) seek((performance.now() - start.current) % show.length);
                else start.current = performance.now() - position;
                play(!playing);
              }}
            >
              {playing ? "Pause" : "Play"}
            </Button>
          )}
          <span className="summary" id="preview-status" ref={status} />
          {editable && previewFailed && <Button onClick={() => retry((n) => n + 1)}>Retry preview</Button>}
          {!live && (
            <div className="toolbar ms-auto" id="presets">
              <label>
                <span className="sr-only">Timeline presets</span>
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
                    Add to end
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
                      Adding this preset would exceed {MAX_CUES} cues.
                    </span>
                  )}
                </>
              )}
            </div>
          )}
        </div>
        <MapPanel
          title="Room preview"
          expandOn={live ? "live" : preset ? `preset:${preset}` : playing ? "draft" : undefined}
        >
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
              const clicked = (times.length * (e.clientX - box.left)) / Math.max(1, box.width);
              let end = 0;
              for (const [i, duration] of times.durations.entries()) {
                end += duration;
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
        {!live && compact && (
          <div className="flex flex-wrap gap-2">
            {sequence.map((cue, i) => {
              const label = `${i + 1}. ${cue.effect}`;
              return preset ? (
                <span key={i}>{label}</span>
              ) : (
                <Button
                  key={i}
                  variant={i === index ? "default" : "outline"}
                  aria-pressed={i === index}
                  onClick={() => {
                    select(i);
                    move(times.durations.slice(0, i).reduce((sum, ms) => sum + ms, 0));
                  }}
                >
                  {label}
                </Button>
              );
            })}
          </div>
        )}
      </div>
      {editable && cues && (
        <CueEditor key={generation} cues={cues} times={times} index={index} select={select} selectRef={cueSelect} />
      )}
      {children}
    </div>
  );
}
