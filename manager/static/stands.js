// The Stands tab: every stand, refreshed every 2 s, with Identify per stand.
import { get, notify, post } from "./api.js";

const REFRESH_MS = 2000;
const list = document.getElementById("stand-list");
const summary = document.getElementById("stands-summary");

let timer = null;
let running = false;
// Stands whose details are open, and when Identify was last sent, by MAC.
const open = new Set();
const identified = new Map();

export function start() {
  if (running) return;
  running = true;
  refresh();
}

export function stop() {
  running = false;
  clearTimeout(timer);
}

async function refresh() {
  clearTimeout(timer);
  try {
    const answer = await get("/api/stands");
    if (!running) return;
    render(answer.stands, answer.now);
    notify(null);
  } catch {
    if (running) notify("Can't reach the Manager. Trying again…");
  }
  if (running) timer = setTimeout(refresh, REFRESH_MS);
}

document.addEventListener("visibilitychange", () => {
  if (running && !document.hidden) refresh();
});

function render(stands, now) {
  const problems = stands.filter(isProblem).length;
  summary.textContent =
    stands.length === 0
      ? "No stands yet. Provision one over USB."
      : `${count(stands.length, "stand")}, ${count(problems, "problem")}`;
  list.replaceChildren(...stands.map((stand) => card(stand, now)));
}

function isProblem(stand) {
  return stand.state !== "seen" || stand.renumbered;
}

function card(stand, now) {
  const item = el("li", { className: isProblem(stand) ? "stand problem" : "stand" });

  item.append(el("span", { className: "number", textContent: stand.number ?? "–" }));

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
  button.textContent = sent && Date.now() - sent < 6000 ? "Sent" : "Identify";
  button.setAttribute("aria-label", `Identify stand ${stand.number ?? stand.mac}`);
  button.addEventListener("click", () => identify(stand, button));
  item.append(button);

  item.append(el("div", { className: "plays", textContent: playsText(stand.plays) }));

  const facts = el("dl", { className: "facts" });
  fact(facts, "Last seen", lastSeen(stand.last_seen, now));
  fact(facts, "Network", networkText(stand));
  fact(facts, "Signal", stand.rssi == null ? null : `${stand.rssi} dBm`);
  fact(facts, "Free heap", stand.free_heap == null ? null : `${Math.round(stand.free_heap / 1024)} KiB heap`);
  fact(facts, "Clock", clockText(stand.clock));
  fact(facts, "Firmware", stand.firmware && `fw ${stand.firmware}${stand.build ? ` (${stand.build})` : ""}`);
  item.append(facts);

  const details = el("details");
  details.open = open.has(stand.mac);
  details.addEventListener("toggle", () => {
    if (details.open) open.add(stand.mac);
    else open.delete(stand.mac);
  });
  details.append(el("summary", { textContent: "Details" }));
  const more = el("dl");
  for (const [name, value] of [
    ["MAC", macText(stand.mac)],
    ["Boot ID", stand.boot_id ?? "–"],
    ["Round trip", stand.clock?.rtt == null ? "–" : `${(stand.clock.rtt / 1000).toFixed(1)} ms`],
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

function placeText(place) {
  if (!place) return "No place";
  return place.name ? `Place ${place.number} · ${place.name}` : `Place ${place.number}`;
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
