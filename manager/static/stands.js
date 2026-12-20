// The Stands tab: every stand, refreshed every 2 s, with Identify per stand.
import { clearNotice, get, notify, post } from "./api.js";
import { placeLabel } from "./labels.js";
import { refreshImages, refreshDownload } from "./firmware.js";
import { setStands } from "./room.js";

const REFRESH_MS = 2000;
// How long an Identify button says "Sent": about one poll and a margin.
const SENT_MS = 6000;
const list = document.getElementById("stand-list");
const summary = document.getElementById("stands-summary");
const slider = document.getElementById("fleet-brightness");
const level = document.getElementById("fleet-level");
bindLevel(slider, level, "/api/stands/brightness", "brightness");

function bindLevel(input, output, path, key) {
  // Touch drags don't reliably match :active. Keep the control through refreshes.
  input.addEventListener("pointerdown", () => input.dataset.dragging = "true");
  for (const event of ["pointerup", "pointercancel"]) {
    input.addEventListener(event, () => delete input.dataset.dragging);
  }
  input.addEventListener("input", () => {
    output.value = `${input.value}%`;
  });
  input.addEventListener("change", async () => {
    input.dataset.saving = "true";
    input.disabled = true;
    output.value = `${input.value}% · Saving…`;
    try {
      const saved = await post(path, { [key]: input.valueAsNumber });
      output.value = `${saved[key]}% · Saved`;
    } catch (error) {
      output.value = "Save unconfirmed";
      notify(`Could not confirm brightness: ${error.message}`);
    } finally {
      delete input.dataset.saving;
      input.disabled = false;
      if (running) refresh();
    }
  });
}

let timer = null;
let running = false;
// Each refresh loop gets a number; a loop that isn't the latest stops.
let loop = 0;
// Stands whose details are open, and when Identify was last sent, by MAC.
const openDetails = new Set();
const identified = new Map();

export function start() {
  if (running) return;
  running = true;
  refreshImages();
  refresh();
}

export function stop() {
  running = false;
  loop += 1;
  clearTimeout(timer);
}

async function refresh() {
  clearTimeout(timer);
  const mine = ++loop;
  try {
    const answer = await get("/api/stands");
    if (mine !== loop) return;
    setStands(answer.stands);
    const busy = "[data-dragging], [data-saving]";
    if (!slider.matches(busy)) {
      slider.value = answer.brightness;
      slider.disabled = false;
      level.value = `${answer.brightness}% · Saved`;
    }
    if (!list.querySelector(busy)) render(answer.stands, answer.now);
    refreshDownload();
    clearNotice("stands");
  } catch {
    if (mine !== loop) return;
    notify("Can't reach the Manager. Trying again…", "stands");
  }
  timer = setTimeout(refresh, REFRESH_MS);
}

document.addEventListener("visibilitychange", () => {
  if (running && !document.hidden) refresh();
});

function render(stands, now) {
  const problems = stands.filter((stand) => stand.problem).length;
  summary.textContent =
    stands.length === 0
      ? "No stands yet. Provision one over USB."
      : `${count(stands.length, "stand")}, ${count(problems, "problem")}`;
  // Cards are rebuilt; keep keyboard focus on the same control of the same stand.
  const focused = document.activeElement?.closest?.("[data-focus]");
  const keep = focused && list.contains(focused) && focused.dataset.focus;
  list.replaceChildren(...stands.map((stand) => card(stand, now)));
  if (keep) list.querySelector(`[data-focus="${CSS.escape(keep)}"]`)?.focus();
}

function card(stand, now) {
  const item = el("li", { className: stand.problem ? "stand problem" : "stand" });

  const number = el("span", { className: "number" });
  number.append(
    el("span", { className: "noun", textContent: "Stand" }),
    el("span", { textContent: stand.number ?? "–" }),
  );
  item.append(number);

  const where = el("div", { className: "where" });
  where.append(placeText(stand.place), " ");
  const badges = el("span", { className: "badges" });
  if (stand.state === "not seen") badges.append(badge("Not seen"));
  if (stand.state === "refused") badges.append(badge("Refused"));
  if (stand.renumbered) badges.append(badge("Renumbered"));
  where.append(badges);
  item.append(where);

  const button = el("button", { className: "identify primary", type: "button" });
  const sent = identified.get(stand.mac);
  button.textContent = sent && Date.now() - sent < SENT_MS ? "Sent" : "Identify";
  button.dataset.focus = `identify ${stand.mac}`;
  button.setAttribute("aria-label", `Identify ${standName(stand)}`);
  button.addEventListener("click", () => identify(stand, button));
  item.append(button);

  item.append(el("div", { className: "plays", textContent: playsText(stand.plays) }));
  const adjustment = el("input", {
    type: "range", min: 0, max: 100, value: stand.adjustment, id: `adjust-${stand.mac}`,
  });
  adjustment.dataset.focus = adjustment.id;
  adjustment.setAttribute("aria-label", `${standName(stand)} adjustment`);
  adjustment.setAttribute("aria-describedby", "brightness-help");
  const output = el("output", { value: `${stand.adjustment}% · Saved` });
  output.htmlFor.add(adjustment.id);
  bindLevel(adjustment, output, `/api/stands/${stand.mac}/adjustment`, "adjustment");
  const controls = el("div", { className: "brightness" });
  controls.append(el("label", { htmlFor: adjustment.id, textContent: "Adjustment " }), output, adjustment);
  item.append(controls);
  item.append(el("div", {
    className: "brightness",
    textContent: `Brightness ${stand.effective_brightness}% · ${stand.brightness_status}`,
  }));

  const facts = el("dl", { className: "facts" });
  fact(facts, "Last seen", lastSeen(stand.last_seen, now));
  fact(facts, "Network", networkText(stand));
  fact(facts, "Signal", stand.rssi == null ? null : `${stand.rssi} dBm`);
  fact(facts, "Free memory", stand.free_heap == null ? null : `${Math.round(stand.free_heap / 1024)} KiB free`);
  fact(facts, "Clock", clockText(stand.clock));
  fact(facts, "Firmware", stand.firmware && `firmware ${stand.firmware}${stand.build ? ` (${stand.build})` : ""}`);
  item.append(facts);

  const details = el("details");
  details.open = openDetails.has(stand.mac);
  details.addEventListener("toggle", () => {
    if (details.open) openDetails.add(stand.mac);
    else openDetails.delete(stand.mac);
  });
  const toggle = el("summary", { textContent: "Details" });
  toggle.dataset.focus = `details ${stand.mac}`;
  details.append(toggle);
  const more = el("dl");
  for (const [name, value] of [
    ["Name", stand.name],
    ["MAC", macText(stand.mac)],
    ["Boot ID", stand.boot_id ?? "–"],
    ["IPv4 address", addressText(stand.ipv4_address, stand.state)],
    ["Global IPv6 address", addressText(stand.ipv6_address, stand.state)],
    // Hold BOOT about 4 s and release to open it.
    ["Setup hotspot", stand.hotspot.ssid],
    ["Hotspot password", stand.hotspot.password],
  ]) {
    more.append(el("dt", { textContent: name }), el("dd", { textContent: value }));
  }
  details.append(more);
  item.append(details);
  return item;
}

async function identify(stand, button) {
  button.disabled = true;
  try {
    await post(`/api/stands/${stand.mac}/identify`);
    identified.set(stand.mac, Date.now());
    button.textContent = "Sent";
  } catch (error) {
    notify(`Identify failed: ${error.message}`);
  } finally {
    button.disabled = false;
  }
}

function standName(stand) {
  return stand.number == null ? stand.name : `Stand ${stand.number}`;
}

function placeText(place) {
  return place ? placeLabel(place) : "No place";
}

function playsText(plays) {
  if (plays == null) return "Hasn't polled yet";
  if (plays && typeof plays === "object") return `Plays release ${plays.release}`;
  if (plays === "waiting for start") return "Waiting for the start time";
  return "Plays the offline animation";
}

function lastSeen(at, now) {
  if (at == null) return "never seen";
  const seconds = Math.max(0, Math.round((now - at) / 1e6));
  if (seconds < 60) return `seen ${seconds} s ago`;
  if (seconds < 3600) return `seen ${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `seen ${Math.floor(seconds / 3600)} h ago`;
  return `seen ${Math.floor(seconds / 86400)} d ago`;
}

function networkText(stand) {
  if (stand.network == null) return null;
  const network = stand.network === "40C3" ? "40C3" : "test network";
  const families = [stand.ipv4 && "IPv4", stand.ipv6_global && "IPv6"].filter(Boolean);
  return `${network} · ${families.length ? families.join(" + ") : "no address"}`;
}

function addressText(address, state) {
  if (!address) return "Not reported";
  return state === "seen" ? address : `${address} (last reported)`;
}

function clockText(clock) {
  if (!clock || clock.offset == null) return null;
  // Manager time = the stand's time + offset (µs).
  const ms = Math.abs(clock.offset) / 1000;
  const sign = clock.offset >= 0 ? "+" : "−";
  const size = ms < 1000 ? `${ms.toFixed(1)} ms` : `${(ms / 1000).toFixed(1)} s`;
  const ppm = clock.ppm == null ? "" : ` · ${clock.ppm.toFixed(1)} ppm`;
  return `clock ${sign}${size}${ppm}`;
}

function macText(mac) {
  return mac.match(/../g).join(":");
}

function fact(list, name, value) {
  if (value == null) return;
  list.append(el("dt", { textContent: name }), el("dd", { textContent: value }));
}

function badge(text) {
  return el("span", { className: "badge", textContent: text });
}

function count(n, noun) {
  return `${n} ${noun}${n === 1 ? "" : "s"}`;
}

function el(tag, props = {}) {
  return Object.assign(document.createElement(tag), props);
}
