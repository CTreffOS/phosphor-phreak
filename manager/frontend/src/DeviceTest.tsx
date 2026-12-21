import { Button } from "@/components/ui/button";
import { useState } from "react";
import { get, post, message } from "./api";
import { clearNotice, notify } from "./state";
import { usePoll } from "./usePoll";
import { useDraft } from "./draft";
import { placeLabel, type Device } from "./model";
const api = "/api/device-test";
type Answer = {
  targets: Device[];
  test: null | (Device & { id: number; remaining: number; ending: boolean; state: string; place: number });
};
export function useDeviceTest() {
  const [answer, set] = useState<Answer>({ targets: [], test: null });
  const [unknown, setUnknown] = useState(false);
  const [sending, send] = useState(false);
  function display(next: Answer) {
    set(next);
    setUnknown(false);
  }
  usePoll(
    sending ? null : api,
    answer.test ? 1000 : 3000,
    () => get<Answer>(api),
    display,
    () => {
      setUnknown(true);
      set({ ...answer, targets: [] });
    },
  );
  async function change(path: string, body: object) {
    send(true);
    try {
      display(await post<Answer>(path, body));
      clearNotice("device-test");
    } catch (error) {
      notify(`Device test: ${message(error)}`, "device-test");
    } finally {
      send(false);
    }
  }
  return { ...answer, unknown, sending, change };
}
type Props = { device: ReturnType<typeof useDeviceTest> };
export function DeviceBanner({ device: { test, unknown, sending, change } }: Props) {
  return (
    <div className="notice" id="test-banner" hidden={!test}>
      <span id="test-status">
        {test &&
          (unknown
            ? `Stand ${test.number} · ${test.name} · Manager unreachable; test status unknown`
            : `Place ${test.place} on Stand ${test.number ?? "?"} · ${test.name} · ${test.ending ? "ending · " : ""}${test.state} · ${Math.ceil(test.remaining / 1e6)}s ${test.state === "pending" ? "to start" : "remaining"}`)}
      </span>
      <Button
        variant="notice"
        id="test-end"
        disabled={sending || test?.ending}
        onClick={() => test && change(`${api}/end`, { id: test.id })}
      >
        End test
      </Button>
    </div>
  );
}
export function DeviceTest({ device: { test, targets, sending, change } }: Props) {
  const draft = useDraft();
  const [choice, choose] = useState<number>();
  const [override, setOverride] = useState("");
  const places = draft?.places ?? [];
  const place = places.find((p) => p.number === choice) ?? places[0];
  const stand =
    targets.find((t) => t.mac === override) ?? targets.find((t) => t.number === place?.stand) ?? targets[0];
  const busy = !!test && test.mac !== stand?.mac;
  function start() {
    if (
      place &&
      stand &&
      confirm(`Interrupt playback on Stand ${stand.number} · ${stand.name} for a two-minute draft test?`)
    )
      void change(api, { ...draft, place: place.number, mac: stand.mac });
  }
  return (
    <fieldset id="device-test" className="toolbar">
      <legend className="section">Test draft on a stand</legend>
      <label>
        Place
        <select
          id="test-place"
          value={place?.number ?? ""}
          onChange={(e) => {
            choose(+e.target.value);
            setOverride("");
          }}
        >
          {places.map((p) => (
            <option key={p.number} value={p.number}>
              {placeLabel(p)}
            </option>
          ))}
        </select>
      </label>
      <label>
        Stand
        <select id="test-stand" value={stand?.mac ?? ""} onChange={(e) => setOverride(e.target.value)}>
          {targets.map((t) => (
            <option key={t.mac} value={t.mac}>
              Stand {t.number} · {t.name}
            </option>
          ))}
        </select>
      </label>
      <Button id="test-start" disabled={sending || !place || !stand || busy} onClick={start}>
        {test && !busy ? "Update test" : "Start test"}
      </Button>
      <span id="test-hint" className="summary">
        {!place
          ? "Add a place in Room first."
          : !stand
            ? "Connect a compatible stand first."
            : busy
              ? "Wait for the other test to end."
              : test
                ? "Update the test to send your latest edits."
                : "Replaces playback on this stand for 2 minutes at show brightness."}
      </span>
    </fieldset>
  );
}
