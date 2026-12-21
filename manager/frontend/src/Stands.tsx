import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Fragment, useState, useRef, useEffect, type ReactNode } from "react";
import { post, message } from "./api";
import { notify } from "./state";
import { useIdentify } from "./useIdentify";
import { placeLabel, count, type Inventory, type Stand } from "./model";
import { addressText, lastSeen, networkText, clockText, playsText } from "./facts";
import { MapPanel } from "./Map";
import { Firmware } from "./Firmware";

type Refresh = { refresh: () => void };
function Level({ stand, value, refresh, inventory }: Refresh & { stand?: Stand; value?: number; inventory?: Inventory }) {
  const id = stand ? `adjust-${stand.mac}` : "fleet-brightness";
  const key = stand ? "adjustment" : "brightness";
  const path = stand ? `/api/stands/${stand.mac}/adjustment` : "/api/stands/brightness";
  const [local, setLocal] = useState<number>();
  const [saving, setSaving] = useState(false);
  const [result, setResult] = useState<{ saved?: number }>();
  useEffect(() => {
    setResult(undefined);
  }, [inventory]);
  const input = useRef<HTMLInputElement>(null);
  // Native change commits a drag once, while input updates the readout.
  useEffect(() => {
    const slider = input.current!;
    async function commit() {
      setSaving(true);
      setResult(undefined);
      try {
        const saved = await post<Record<string, number>>(path, { [key]: slider.valueAsNumber });
        setResult({ saved: saved[key] });
      } catch (error) {
        setResult({});
        notify(`Could not confirm brightness: ${message(error)}`);
      } finally {
        setLocal(undefined);
        setSaving(false);
        refresh();
      }
    }
    slider.addEventListener("change", commit);
    return () => slider.removeEventListener("change", commit);
  }, [key, path, refresh]);
  const level = local ?? result?.saved ?? value ?? 25;
  return (
    <div className="brightness">
      <label htmlFor={id}>{stand ? "Adjustment" : "Fleet brightness"} </label>
      <output id={stand ? undefined : "fleet-level"} htmlFor={id}>
        {result && result.saved === undefined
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
        onPointerCancel={() => setLocal(undefined)}
        onChange={(e) => {
          setResult(undefined);
          setLocal(e.target.valueAsNumber);
        }}
      />
    </div>
  );
}
function standName(s: Stand) {
  return s.number == null ? s.name : `Stand ${s.number}`;
}
function Readings({ values }: { values: Record<string, ReactNode> }) {
  return Object.entries(values).map(([name, value]) => value != null && (
    <Fragment key={name}>
      <dt>{name}</dt>
      <dd>{value}</dd>
    </Fragment>
  ));
}
function Card({ stand: s, inventory, refresh }: Refresh & { stand: Stand; inventory: Inventory }) {
  const [sent, setSent] = useState(0);
  const { sending, identify } = useIdentify();
  const facts = {
    "Last seen": lastSeen(s.last_seen, inventory.now),
    Network: networkText(s),
    Signal: s.rssi == null ? null : `${s.rssi} dBm`,
    Clock: clockText(s.clock),
  };
  const details = {
    Firmware: s.firmware && `${s.firmware}${s.build ? ` (${s.build})` : ""}`,
    "Free memory": s.free_heap == null ? null : `${Math.round(s.free_heap / 1024)} KiB`,
    MAC: s.mac.match(/../g)?.join(":"),
    "Boot ID": s.boot_id ?? "–",
    IPv4: addressText(s.ipv4_address, s.state),
    "Global IPv6": addressText(s.ipv6_address, s.state),
    "Setup hotspot": s.hotspot.ssid,
    Password: s.hotspot.password,
  };
  return (
    <li className={cn("stand", s.problem && "problem")}>
      <span className="number">
        <span className="noun">Stand</span>
        {s.number ?? "–"}
      </span>
      <div className="where">
        {s.name}
        <div className="text-muted-foreground font-normal">
          {s.place ? placeLabel(s.place) : "No place in release"}
        </div>
        <span className="badges">
          {s.state === "not seen" && <span className="badge">Not seen</span>}
          {s.state === "refused" && <span className="badge">Refused</span>}
          {s.renumbered && <span className="badge">Renumbered</span>}
        </span>
      </div>
      <Button
        variant="default"
        className="row-span-2"
        disabled={sending}
        aria-label={`Identify ${standName(s)}`}
        onClick={() => identify(s.mac, () => setSent(Date.now()))}
      >
        {Date.now() - sent < 6000 ? "Sent" : "Identify"}
      </Button>
      <div className="plays">{playsText(s.plays)}</div>
      <Level stand={s} value={s.adjustment} inventory={inventory} refresh={refresh} />
      <div className="brightness">
        Brightness {s.effective_brightness}% · {s.brightness_status}
      </div>
      <dl className="facts">
        <Readings values={facts} />
      </dl>
      <details>
        <summary>Device and hotspot</summary>
        <dl>
          <Readings values={details} />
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
      <MapPanel id="stands-map" title="Draft room map">
        <h3 className="section">Draft room map</h3>
        {children}
      </MapPanel>
      <div className="fleet">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <h3 className="section">Fleet</h3>
          <p className="summary" id="stands-summary">
            {!inventory
              ? "Loading…"
              : !stands.length
                ? "No stands yet. Connect a stand and open USB setup."
                : `${count(stands.length, "stand")}, ${count(stands.filter((s) => s.problem).length, "problem")}`}
          </p>
        </div>
        <Level value={inventory?.brightness} inventory={inventory} refresh={refresh} />
        <p id="brightness-help">
          Release to save. At 0%, only the show goes dark.
        </p>
        <Firmware active={active} />
        <ol className="stand-list" id="stand-list">
          {stands.map((s) => (
            <Card key={s.mac} stand={s} inventory={inventory!} refresh={refresh} />
          ))}
        </ol>
      </div>
    </div>
  );
}
