import { Button } from "@/components/ui/button";
import { useState, type RefObject } from "react";
import {
  MAX_CUES,
  directions,
  rgb,
  validRGBW,
  whitePercent,
  withRGB,
  withWhite,
  type Cue,
} from "./model";
import type { Timing } from "./engine";
import { change } from "./draft";
const roles = { Solid: ["Color"], Fade: ["Start color", "End color"], Pulse: ["Base color", "Pulse color"] };
type Field<T> = { label: string; value: T; set: (value: T) => void };
function Color({ id, label, value, set }: Field<string> & { id: string }) {
  const [invalid, setInvalid] = useState<string>();
  const percent = whitePercent(value);
  return (
    <fieldset className="cue-color" id={id}>
      <legend>{label}</legend>
      <label>
        RGB
        <input
          className="rgb"
          aria-label={`${label}: RGB`}
          type="color"
          value={rgb(value)}
          onChange={(e) => set(withRGB(value, e.target.value))}
        />
      </label>
      <label>
        RGBW hex
        <input
          className="hex"
          aria-label={`${label}: RGBW hex`}
          maxLength={8}
          spellCheck={false}
          autoComplete="off"
          value={invalid ?? value}
          aria-invalid={invalid !== undefined}
          onBlur={() => setInvalid(undefined)}
          onChange={(e) => {
            const hex = e.target.value.toLowerCase();
            if (validRGBW(hex)) {
              setInvalid(undefined);
              set(hex);
            } else setInvalid(hex);
          }}
        />
      </label>
      <label>
        <span>
          White LED <span className="white-value">{percent}%</span>
        </span>
        <input
          className="white"
          aria-label={`${label}: white LED`}
          type="range"
          min={0}
          max={100}
          value={percent}
          onChange={(e) => set(withWhite(value, +e.target.value))}
        />
      </label>
    </fieldset>
  );
}
function NumberField({
  label,
  value,
  set,
  id,
  min,
  max,
}: Field<number> & { id: string; min: number; max: number }) {
  const [input, setInput] = useState<string>();
  const scale = 1 / min;
  const rounded = (n: number) => Math.round(n * scale) / scale;
  const valid = (n: number) => rounded(n) >= min && rounded(n) <= max;
  return (
    <label>
      {label}
      <input
        type="number"
        id={id}
        min={min}
        max={max}
        step={min}
        inputMode={min === 1 ? "numeric" : "decimal"}
        value={input ?? value}
        aria-invalid={input !== undefined && !valid(+input)}
        onBlur={() => setInput(undefined)}
        onChange={(e) => {
          setInput(e.target.value);
          if (valid(+e.target.value)) set(rounded(+e.target.value));
        }}
      />
    </label>
  );
}
type Props = {
  cues: Cue[];
  times: Timing;
  index: number;
  select: (i: number) => void;
  selectRef: RefObject<HTMLSelectElement | null>;
};
export function CueEditor({ cues, times, index, select, selectRef }: Props) {
  const cue = cues[index];
  function edit(fields: Partial<Cue>) {
    change({ cues: cues.with(index, { ...cue, ...fields }) });
  }
  function rearrange(next: Cue[], i: number) {
    change({ cues: next });
    select(i);
  }
  function move(step: number) {
    const other = index + step;
    rearrange(cues.with(index, cues[other]).with(other, cue), other);
  }
  if (!cue) return null;
  const [base, accent] = roles[cue.effect];
  return (
    <aside className="side-panel grid gap-3 min-[761px]:row-span-2" id="cue-editor" aria-label="Cue">
      <label>
        <span className="toolbar justify-between">
          <span className="section">Selected cue</span>
          <span id="cue-count" className="summary">
            {index + 1} of {cues.length} · {times.length / 1000}s loop
          </span>
        </span>
        <select ref={selectRef} id="cue-select" value={index} onChange={(e) => select(+e.target.value)}>
          {cues.map((c, i) => (
            <option key={i} value={i}>
              {i + 1}. {c.effect} ({times.durations[i] / 1000} s)
            </option>
          ))}
        </select>
      </label>
      <div className="grid grid-cols-2 gap-2">
        <Button
          id="cue-add"
          disabled={cues.length >= MAX_CUES}
          onClick={() => rearrange(cues.toSpliced(index + 1, 0, { ...cue }), index + 1)}
        >
          Duplicate
        </Button>
        <Button
          id="cue-remove"
          disabled={cues.length <= 1}
          onClick={() => rearrange(cues.toSpliced(index, 1), Math.min(index, cues.length - 2))}
        >
          Remove
        </Button>
        <Button id="cue-earlier" disabled={!index} onClick={() => move(-1)}>
          Earlier
        </Button>
        <Button id="cue-later" disabled={index >= cues.length - 1} onClick={() => move(1)}>
          Later
        </Button>
      </div>
      <div className="grid grid-cols-2 gap-2">
        <label>
          Effect
          <select
            id="cue-effect"
            value={cue.effect}
            onChange={(e) => edit({ effect: e.target.value as Cue["effect"] })}
          >
            {Object.keys(roles).map((r) => (
              <option key={r}>{r}</option>
            ))}
          </select>
        </label>
        <NumberField
          id="cue-seconds"
          label="Duration (s)"
          value={times.durations[index] / 1000}
          set={(seconds) => edit({ seconds })}
          min={0.1}
          max={3600}
        />
      </div>
      {cue.effect === "Pulse" && (
        <div id="cue-motion" className="grid grid-cols-2 gap-2">
          <label>
            Direction
            <select
              id="cue-direction"
              value={cue.direction}
              onChange={(e) => edit({ direction: directions[e.target.selectedIndex] })}
            >
              {directions.map((d) => (
                <option key={d}>{d}</option>
              ))}
            </select>
          </label>
          <NumberField
            id="cue-width"
            label="Width (%)"
            value={cue.width}
            set={(width) => edit({ width })}
            min={1}
            max={100}
          />
        </div>
      )}
      <Color id="cue-base" label={base} value={cue.base} set={(base) => edit({ base })} />
      {accent && (
        <Color id="cue-accent" label={accent} value={cue.accent} set={(accent) => edit({ accent })} />
      )}
    </aside>
  );
}
