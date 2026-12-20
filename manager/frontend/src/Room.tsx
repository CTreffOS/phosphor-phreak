import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { useLayoutEffect, useRef, type PointerEvent } from "react";
import * as draft from "./draft";
import { post, message } from "./api";
import { notify } from "./state";
import { useIdentify } from "./useIdentify";
import { assign, MAX_PLACES, newPlace, placeLabel, type Draft, type Place, type Stand } from "./model";
import { drawRoom } from "./drawRoom";
import { pick, size, clamp, moved, type Point } from "./plan";

const arrows: Record<string, number[]> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
};
function pointer(e: PointerEvent<HTMLCanvasElement>): Point {
  const box = e.currentTarget.getBoundingClientRect();
  return [e.clientX - box.left, e.clientY - box.top];
}
type Props = { stands: Stand[]; selected: number; select: (index: number) => void; compact: boolean };
export function Room({ stands, selected, select, compact }: Props) {
  const current = draft.useDraft();
  const places = current?.places ?? [];
  const index = Math.max(0, Math.min(selected, places.length - 1));
  const place = places[index];
  const canvas = useRef<HTMLCanvasElement>(null);
  const drag = useRef<{
    at: Point;
    origin: Point;
    generation: number;
    position?: Point;
  } | null>(null);
  const { sending, identify } = useIdentify();
  const numbered = stands.filter((s) => s.number != null).sort((a, b) => a.number! - b.number!);
  const stand = numbered.find((s) => s.number === place?.stand);
  const assignments = new Map(places.map((p) => [p.stand, p]));
  const full = !current || places.length >= MAX_PLACES;
  useLayoutEffect(() => {
    const element = canvas.current!;
    const draw = () => drawRoom(element, current, index);
    draw();
    const observer = new ResizeObserver(draw);
    observer.observe(element);
    document.fonts.addEventListener("loadingdone", draw);
    return () => {
      observer.disconnect();
      document.fonts.removeEventListener("loadingdone", draw);
    };
  }, [current, index]);
  function edit(fields: Partial<Place>) {
    draft.change({ places: places.with(index, { ...place, ...fields }) });
  }
  function grow(total: number) {
    if (!current || !Number.isInteger(total) || total <= places.length || total > MAX_PLACES) return;
    const next = places.slice();
    while (next.length < total) next.push(newPlace(next.length));
    draft.change({ places: next });
    select(places.length);
  }
  function assignStand(number: number | null) {
    const previous = number && assignments.get(number);
    draft.change({ places: assign(places, index, number) });
    if (previous && previous !== place)
      notify(
        `Stand ${number} moved from place ${previous.number} to place ${place.number}. Place ${previous.number} has no stand now.`,
      );
  }
  async function reset() {
    if (!confirm("Throw away the draft and start again from the current release?")) return;
    try {
      draft.adopt(await post<Draft>("/api/draft/reset"));
      notify("The draft is back to the current release.");
    } catch (error) {
      notify(`Not reset: ${message(error)}`);
    }
  }
  return (
    <div
      id="room-editor"
      className={cn("grid items-start gap-4", !compact && "min-[761px]:grid-cols-[1fr_300px]")}
    >
      <canvas
        id="room-plan"
        ref={canvas}
        tabIndex={0}
        aria-label="Room plan. Drag a place to move it; arrow keys move the selected place."
        onPointerDown={(e) => {
          if (!e.isPrimary) return;
          const at = pointer(e),
            bounds = size(e.currentTarget);
          const best = pick(places, at[0], at[1], bounds);
          if (best === null) return;
          select(best);
          drag.current = { at, origin: [places[best].x, places[best].y], generation: draft.generation };
          e.currentTarget.setPointerCapture(e.pointerId);
          e.preventDefault();
          e.currentTarget.focus();
        }}
        onPointerMove={(e) => {
          const d = drag.current;
          if (!current || !e.isPrimary || !d || d.generation !== draft.generation) return;
          const [px, py] = pointer(e);
          d.position = moved(d.origin, px - d.at[0], py - d.at[1], size(e.currentTarget));
          const [x, y] = d.position;
          drawRoom(e.currentTarget, { ...current, places: places.with(index, { ...place, x, y }) }, index);
        }}
        onLostPointerCapture={() => {
          const d = drag.current;
          drag.current = null;
          if (d?.position && d.generation === draft.generation) {
            const [x, y] = d.position;
            edit({ x, y });
          }
        }}
        onKeyDown={(e) => {
          const step = arrows[e.key];
          if (!step || !place) return;
          e.preventDefault();
          const by = e.shiftKey ? 0.05 : 0.01;
          edit({ x: clamp(place.x + step[0] * by), y: clamp(place.y + step[1] * by) });
        }}
      />
      <aside className="side-panel grid gap-3" aria-label="Place">
        <div className="flex items-center gap-3">
          <Button id="place-add" disabled={full} onClick={() => grow(places.length + 1)}>
            Add place
          </Button>
          <span className="summary" id="place-count">
            {places.filter((p) => p.active).length} included / {places.length} places
          </span>
        </div>
        <form
          id="plan-grow"
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            grow(Number(new FormData(e.currentTarget).get("size")));
          }}
        >
          <label>
            Total places
            <input
              key={places.length}
              id="plan-size"
              name="size"
              type="number"
              min={places.length}
              max={MAX_PLACES}
              required
              disabled={full}
              defaultValue={places.length}
            />
          </label>
          <Button type="submit" id="plan-grow-submit" disabled={full}>
            Set plan size
          </Button>
        </form>
        <label>
          Top edge faces
          <input
            id="room-reference"
            maxLength={40}
            autoComplete="off"
            disabled={!current}
            placeholder="Such as the stage or main entrance"
            value={current?.top_edge ?? ""}
            onChange={(e) => draft.change({ top_edge: e.target.value })}
          />
        </label>
        <label>
          Place
          <select id="place-select" value={index} onChange={(e) => select(+e.target.value)}>
            {places.map((p, i) => (
              <option key={p.number} value={i}>
                {placeLabel(p)}
              </option>
            ))}
          </select>
        </label>
        {place && (
          <div id="place-fields" className="grid gap-3">
            <label>
              Place name
              <input
                id="place-name"
                maxLength={40}
                autoComplete="off"
                placeholder="Optional, such as the group sitting there"
                value={place.name}
                onChange={(e) => edit({ name: e.target.value })}
              />
            </label>
            <label className="check">
              <input
                type="checkbox"
                id="place-active"
                checked={place.active}
                onChange={(e) => edit({ active: e.target.checked })}
              />
              Included in the show
            </label>
            <label>
              Stand
              <select
                id="place-stand"
                value={place.stand ?? ""}
                onChange={(e) => assignStand(+e.target.value || null)}
              >
                <option value="">No stand</option>
                {numbered.map((s) => {
                  const other = assignments.get(s.number);
                  return (
                    <option key={s.mac} value={s.number!}>
                      Stand {s.number} · {s.name}
                      {other && other !== place ? ` (at place ${other.number})` : ""}
                    </option>
                  );
                })}
                {!stand && place.stand != null && (
                  <option value={place.stand}>Stand {place.stand} (not known)</option>
                )}
              </select>
            </label>
            <Button
              variant="default"
              id="place-identify"
              disabled={!stand || sending}
              onClick={() => stand && identify(stand.mac, () =>
                notify(`Stand ${stand.number} will identify itself within a few seconds.`))}
            >
              Identify this stand
            </Button>
          </div>
        )}
        <Button id="draft-reset" onClick={reset}>
          Reset draft to current release
        </Button>
      </aside>
    </div>
  );
}
