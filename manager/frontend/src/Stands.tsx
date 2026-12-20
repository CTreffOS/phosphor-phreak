import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Fragment, useState, useRef, useEffect, type ReactNode } from "react";
import { post, notify, message } from "./api";
import { placeLabel, count, type Inventory, type Stand } from "./model";
import { addressText, lastSeen, networkText, clockText, playsText } from "./facts";
import { MapPanel } from "./Map";
import { Firmware } from "./Firmware";

type Refresh = { refresh: () => void };
function Level({ stand, value, refresh }: Refresh & { stand?: Stand; value?: number }) {
  const id = stand ? `adjust-${stand.mac}` : "fleet-brightness";
  const key = stand ? "adjustment" : "brightness";
  const path = stand ? `/api/stands/${stand.mac}/adjustment` : "/api/stands/brightness";
  const [local, set] = useState<number>();
  const [saving, save] = useState(false);
  const [dragging, drag] = useState(false);
  const [failed, fail] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  // Native change commits a drag once, while input updates the readout.
  useEffect(() => {
    const slider = input.current!;
    async function commit() {
      save(true);
      fail(false);
      try {
        const saved = await post<Record<string, number>>(path, { [key]: slider.valueAsNumber });
        set(saved[key]);
      } catch (error) {
        fail(true);
        notify(`Could not confirm brightness: ${message(error)}`);
      } finally {
        save(false);
        refresh();
      }
    }
    slider.addEventListener("change", commit);
    return () => slider.removeEventListener("change", commit);
  }, [key, path, refresh]);
  useEffect(() => {
    if (!dragging && !saving) set(undefined);
  }, [dragging, saving, value]);
  const level = local ?? value ?? 25;
  return (
    <div className="brightness">
      <label htmlFor={id}>{stand ? "Adjustment" : "Fleet brightness"} </label>
      <output id={stand ? undefined : "fleet-level"} htmlFor={id}>
        {failed
          ? "Save unconfirmed"
          : `${level}%${saving ? " · Saving…" : local === undefined && value !== undefined ? " · Saved" : ""}`}
      </output>
      <input
        ref={input}
        type="range"
        min={0}
        max={100}
        id={id}
        disabled={value === undefined || saving}
        value={level}
        aria-label={stand ? `${standName(stand)} adjustment` : undefined}
        aria-describedby="brightness-help"
        onPointerDown={() => {
          drag(true);
          set(level);
        }}
        onPointerCancel={() => drag(false)}
        onPointerUp={() => drag(false)}
        onChange={(e) => {
          fail(false);
          set(e.target.valueAsNumber);
        }}
      />
    </div>
  );
}
function standName(s: Stand) {
  return s.number == null ? s.name : `Stand ${s.number}`;
}
function Card({ stand: s, now, refresh }: Refresh & { stand: Stand; now: number }) {
  const [sent, setSent] = useState(0);
  const [busy, setBusy] = useState(false);
  async function identify() {
    setBusy(true);
    try {
      await post(`/api/stands/${s.mac}/identify`);
      setSent(Date.now());
    } catch (error) {
      notify(`Identify failed: ${message(error)}`);
    } finally {
      setBusy(false);
    }
  }
  const facts = {
    "Last seen": lastSeen(s.last_seen, now),
    Network: networkText(s),
    Signal: s.rssi == null ? null : `${s.rssi} dBm`,
    "Free memory": s.free_heap == null ? null : `${Math.round(s.free_heap / 1024)} KiB free`,
    Clock: clockText(s.clock),
    Firmware: s.firmware && `firmware ${s.firmware}${s.build ? ` (${s.build})` : ""}`,
  };
  const details = {
    Name: s.name,
    MAC: s.mac.match(/../g)?.join(":"),
    "Boot ID": s.boot_id ?? "–",
    "IPv4 address": addressText(s.ipv4_address, s.state),
    "Global IPv6 address": addressText(s.ipv6_address, s.state),
    "Setup hotspot": s.hotspot.ssid,
    "Hotspot password": s.hotspot.password,
  };
  return (
    <li className={cn("stand", s.problem && "problem")}>
      <span className="number">
        <span className="noun">Stand</span>
        {s.number ?? "–"}
      </span>
      <div className="where">
        {s.place ? placeLabel(s.place) : "No place"}{" "}
        <span className="badges">
          {s.state === "not seen" && <span className="badge">Not seen</span>}
          {s.state === "refused" && <span className="badge">Refused</span>}
          {s.renumbered && <span className="badge">Renumbered</span>}
        </span>
      </div>
      <Button
        variant="default"
        className="row-span-2"
        disabled={busy}
        aria-label={`Identify ${standName(s)}`}
        onClick={identify}
      >
        {Date.now() - sent < 6000 ? "Sent" : "Identify"}
      </Button>
      <div className="plays">{playsText(s.plays)}</div>
      <Level stand={s} value={s.adjustment} refresh={refresh} />
      <div className="brightness">
        Brightness {s.effective_brightness}% · {s.brightness_status}
      </div>
      <dl className="facts">
        {Object.entries(facts).map(
          ([name, value]) =>
            value != null && (
              <Fragment key={name}>
                <dt>{name}</dt>
                <dd>{value}</dd>
              </Fragment>
            ),
        )}
      </dl>
      <details>
        <summary>Details</summary>
        <dl>
          {Object.entries(details).map(([name, value]) => (
            <Fragment key={name}>
              <dt>{name}</dt>
              <dd>{value}</dd>
            </Fragment>
          ))}
        </dl>
      </details>
    </li>
  );
}
export function Stands({
  active,
  children,
  inventory,
  refresh,
}: Refresh & { active: boolean; children: ReactNode; inventory?: Inventory }) {
  const stands = inventory?.stands ?? [];
  return (
    <div className="grid items-start gap-4 min-[761px]:grid-cols-2">
      <MapPanel id="stands-map" title="Draft room map and assignments">
        <h3 className="section">Draft room map</h3>
        {children}
      </MapPanel>
      <div>
        <Firmware active={active} />
        <Level value={inventory?.brightness} refresh={refresh} />
        <p id="brightness-help">
          Release to save. At 0% the show is dark. Offline animation, the status pixel, stand number, Identify
          and setup displays stay visible.
        </p>
        <p className="summary" id="stands-summary">
          {!inventory
            ? "Loading…"
            : !stands.length
              ? "No stands yet. Provision one over USB."
              : `${count(stands.length, "stand")}, ${count(stands.filter((s) => s.problem).length, "problem")}`}
        </p>
        <ol className="stand-list" id="stand-list">
          {stands.map((s) => (
            <Card key={s.mac} stand={s} now={inventory!.now} refresh={refresh} />
          ))}
        </ol>
      </div>
    </div>
  );
}
