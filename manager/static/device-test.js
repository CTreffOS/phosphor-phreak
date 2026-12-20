import { clearNotice, get, post, notify } from "./api.js";
import * as draft from "./draft.js";
import { placeLabel } from "./labels.js";

const $ = (id) => document.getElementById(id);
const place = $("test-place");
const stand = $("test-stand");
const start = $("test-start");
const end = $("test-end");
const api = "/api/device-test";
let targets = [];
let test = null;
let sending = false;
let generation = 0;

function controls() {
  const busy = test && test.mac !== stand.value;
  start.disabled = sending || !place.value || !stand.value || busy;
  end.disabled = sending || Boolean(test?.ending);
  $("test-hint").textContent = !place.value ? "Add a place in Room first."
    : !stand.value ? "No reachable compatible stand."
    : busy ? "Wait for the other test to end."
    : "2 minutes at show brightness. Press Test again to send later edits.";
}

function suggest() {
  const selected = draft.current()?.places.find((p) => p.number === Number(place.value));
  const match = targets.find((s) => s.number === selected?.stand);
  if (match) stand.value = match.mac;
  controls();
}

export function testPlaces({ places }) {
  const previous = place.value;
  place.replaceChildren(...places.map((p) => new Option(placeLabel(p), p.number)));
  if (places.some((p) => p.number === Number(previous))) place.value = previous;
  suggest();
}
draft.onLoad(testPlaces);
place.addEventListener("change", suggest);
stand.addEventListener("change", controls);

function display(answer) {
  test = answer.test;
  $("test-banner").hidden = !test;
  if (test) {
    const seconds = Math.ceil(test.remaining / 1e6);
    const action = test.ending ? "ending · " : "";
    const until = test.state === "pending" ? "to start" : "remaining";
    $("test-status").textContent =
      `Place ${test.place} on Stand ${test.number ?? "?"} · ${test.name} · ` +
      `${action}${test.state} · ${seconds}s ${until}`;
  }
  if (JSON.stringify(targets) !== JSON.stringify(answer.targets)) {
    targets = answer.targets;
    const previous = stand.value;
    stand.replaceChildren(...targets.map((s) => new Option(`Stand ${s.number} · ${s.name}`, s.mac)));
    if (targets.some((s) => s.mac === previous)) stand.value = previous;
    else suggest();
  }
  controls();
}

async function change(path, body) {
  generation++;
  sending = true;
  controls();
  try {
    display(await post(path, body));
    clearNotice("device-test");
  } catch (error) {
    notify(`Device test: ${error.message}`, "device-test");
  } finally {
    sending = false;
    controls();
  }
}

start.addEventListener("click", () => {
  const target = stand.selectedOptions[0].textContent;
  if (!confirm(`Interrupt playback on ${target} for a two-minute draft test?`)) return;
  // post serializes synchronously, including any edit still waiting for autosave.
  change(api, { ...draft.current(), place: Number(place.value), mac: stand.value });
});
end.addEventListener("click", () => change(`${api}/end`, { id: test.id }));

async function refresh() {
  const sent = generation;
  try {
    const answer = await get(api);
    if (sent === generation && !sending) display(answer);
  } catch {
    if (sent === generation && !sending) {
      display({ targets: [], test });
      if (test) $("test-status").textContent =
        `Stand ${test.number} · ${test.name} · Manager unreachable; test status unknown`;
    }
  }
  setTimeout(refresh, test ? 1000 : 3000);
}
refresh();
