import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { useLayoutEffect, useRef, useState, type PointerEvent } from "react";
import { useFloorplan } from "./useFloorplan";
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
  const { image, refresh, failed } = useFloorplan();
  const fileInput = useRef<HTMLInputElement>(null);
  const [savingMap, setSavingMap] = useState(false);
  async function saveMap(file: File | null) {
    if (!file && !confirm("Remove the map from the Manager and the public view?")) return;
    setSavingMap(true);
    try {
      if (file && file.size > 3 * 1024 * 1024) throw new Error("Choose a file up to 3 MiB.");
      const encoded = file && await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result).split(",")[1]);
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(file);
      });
      await post("/api/map", { image: encoded });
      refresh();
      notify(file ? "Map published." : "Map removed.");
    } catch (error) {
      notify(`Map unchanged: ${message(error)}`);
    } finally {
      setSavingMap(false);
    }
  }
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
    const draw = () => drawRoom(element, current, index, image);
    draw();
    const observer = new ResizeObserver(draw);
    observer.observe(element);
    document.fonts.addEventListener("loadingdone", draw);
    return () => {
      observer.disconnect();
      document.fonts.removeEventListener("loadingdone", draw);
    };
  }, [current, index, image]);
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
      notify(`Stand ${number} moved to place ${place.number}. Place ${previous.number} now has no stand.`);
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
      className={cn("grid items-start gap-4", !compact && "with-inspector")}
    >
      <div className="grid gap-3">
        <div className="toolbar">
          {!compact && <h3 className="section">Room plan</h3>}
          {!!places.length && (
            <span className="summary" id="place-count">
              {places.filter((p) => p.active).length} of {places.length} included
            </span>
          )}
          <Button
            className="ms-auto"
            variant="default"
            id="place-add"
            disabled={full}
            onClick={() => grow(places.length + 1)}
          >
            Add place
          </Button>
        </div>
        <div className="relative">
          <canvas
            id="room-plan"
            ref={canvas}
            tabIndex={place ? 0 : -1}
            className={cn(place && "touch-none")}
            aria-label="Room plan. Drag a place to move it; arrow keys move the selected place."
            onPointerDown={(e) => {
              if (!e.isPrimary) return;
              const at = pointer(e),
                bounds = size(e.currentTarget, image);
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
              d.position = moved(d.origin, px - d.at[0], py - d.at[1], size(e.currentTarget, image));
              const [x, y] = d.position;
              drawRoom(
                e.currentTarget,
                { ...current, places: places.with(index, { ...place, x, y }) },
                index,
                image,
              );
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
          {!place && (
            <div className="map-empty">{current ? "Add a place for each stand." : "Loading room…"}</div>
          )}
        </div>
        {place && (
          <div className="toolbar text-muted-foreground">
            <span className="map-key">No stand</span>
            <span className="ms-auto">Drag to move or use arrow keys.</span>
          </div>
        )}
      </div>
      <aside className="side-panel grid gap-3" aria-label="Place">
        {place && (
          <>
            <label>
              <span className="section">Selected place</span>
              <select id="place-select" value={index} onChange={(e) => select(+e.target.value)}>
                {places.map((p, i) => (
                  <option key={p.number} value={i}>
                    {placeLabel(p)}
                  </option>
                ))}
              </select>
            </label>
            <div id="place-fields" className="grid gap-3">
              <label>
                Place name
                <input
                  id="place-name"
                  maxLength={40}
                  autoComplete="off"
                  placeholder="Optional"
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
                Include in show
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
              {!numbered.length && !compact ? (
                <a href="#stands">Set up a stand via USB</a>
              ) : (
                <Button
                  id="place-identify"
                  disabled={!stand || sending}
                  onClick={() =>
                    stand &&
                    identify(stand.mac, () =>
                      notify(`Stand ${stand.number} will identify itself within a few seconds.`),
                    )
                  }
                >
                  Identify stand
                </Button>
              )}
            </div>
          </>
        )}
        <h3 className="section">Plan settings</h3>
        <div className="grid gap-2">
          <div className="flex flex-wrap gap-2">
            <input hidden ref={fileInput} type="file" accept="image/png,image/jpeg" onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void saveMap(file);
              event.target.value = "";
            }} />
            <Button disabled={savingMap || failed} onClick={() => fileInput.current?.click()}>
              {savingMap ? "Saving…" : image ? "Replace map" : "Upload map"}
            </Button>
            {image && <Button disabled={savingMap} onClick={() => saveMap(null)}>Remove map</Button>}
          </div>
          <p className="summary">PNG or JPEG up to 3 MiB and 16 megapixels. Uploads go public immediately.</p>
          {failed && <Button onClick={refresh}>Retry loading map</Button>}
        </div>
        <label>
          Top edge faces (public)
          <input
            id="room-reference"
            maxLength={40}
            autoComplete="off"
            disabled={!current}
            placeholder="Stage or entrance"
            value={current?.top_edge ?? ""}
            onChange={(e) => draft.change({ top_edge: e.target.value })}
          />
        </label>
        <form
          id="plan-grow"
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            grow(Number(new FormData(e.currentTarget).get("size")));
          }}
        >
          <label className="flex-1">
            Total places
            <input
              key={places.length}
              id="plan-size"
              name="size"
              type="number"
              min={places.length + 1}
              max={MAX_PLACES}
              required
              disabled={full}
              placeholder={String(places.length)}
            />
          </label>
          <Button type="submit" id="plan-grow-submit" disabled={full}>
            Add places
          </Button>
        </form>
        <Button id="draft-reset" onClick={reset}>
          Reset draft to current release
        </Button>
      </aside>
    </div>
  );
}
