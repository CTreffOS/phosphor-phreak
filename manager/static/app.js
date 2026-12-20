// The page shell: four tabs, chosen by the URL's hash.
import * as release from "./release.js";
import * as room from "./room.js";
import * as stands from "./stands.js";
import * as timeline from "./timeline.js";
import "./usb-setup.js";

const tabs = [...document.querySelectorAll('[role="tab"]')];
const views = { room, timeline, stands, release };
const roomEditor = document.getElementById("room-editor");
const roomPanel = document.getElementById("room");
const standsMap = document.getElementById("stands-map");
const phone = matchMedia("(max-width: 760px)");
const maps = document.querySelectorAll(".collapsible-map");

for (const map of maps) map.open = !phone.matches;
phone.addEventListener("change", () => {
  for (const map of maps) {
    if (!phone.matches) map.dataset.phoneOpen = String(map.open);
    map.open = !phone.matches || map.dataset.phoneOpen === "true";
  }
});

function show(name) {
  if (!tabs.some((tab) => tab.getAttribute("aria-controls") === name)) name = "room";
  if (name === "room") roomPanel.append(roomEditor);
  if (name === "stands") standsMap.append(roomEditor);
  for (const tab of tabs) {
    const panel = tab.getAttribute("aria-controls");
    const selected = panel === name;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    document.getElementById(panel).hidden = !selected;
    if (selected) views[panel]?.start();
    else views[panel]?.stop();
  }
  if (name === "stands") room.start(false);
}

for (const tab of tabs) {
  tab.addEventListener("click", () => {
    location.hash = tab.getAttribute("aria-controls");
  });
  // Arrow keys move between tabs, as for any tablist.
  tab.addEventListener("keydown", (event) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!step) return;
    const next = tabs[(tabs.indexOf(tab) + step + tabs.length) % tabs.length];
    next.focus();
    next.click();
  });
}

addEventListener("hashchange", () => show(location.hash.slice(1)));
show(location.hash.slice(1));
