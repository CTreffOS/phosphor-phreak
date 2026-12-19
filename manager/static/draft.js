// The one draft every tab edits, saved about 500 ms after the last change.
import { clearNotice, get, notify } from "./api.js";

const SAVE_DELAY_MS = 500;
const RETRY_MS = 5000;

let draft = null;
let timer = null;
let saving = null;
let unsaved = false;
const listeners = new Set();

// Calls `listener(draft)` whenever the draft is loaded or reloaded.
export function onLoad(listener) {
  listeners.add(listener);
}

export function current() {
  return draft;
}

// Fetch the draft, unless there are edits not saved yet.
export async function load() {
  if (unsaved || saving) return draft;
  replace(await get("/api/draft"));
  return draft;
}

// Change the draft in place with `edit(draft)`, then save it soon.
export function change(edit) {
  edit(draft);
  unsaved = true;
  clearTimeout(timer);
  timer = setTimeout(save, SAVE_DELAY_MS);
}

function replace(next) {
  draft = next;
  for (const listener of listeners) listener(draft);
}

async function save() {
  // One save at a time; an edit made meanwhile is saved after it.
  if (saving) return;
  unsaved = false;
  saving = send({ version: draft.version, places: draft.places, cues: draft.cues });
  let reached;
  try {
    reached = await saving;
  } finally {
    saving = null;
  }
  if (!reached) unsaved = true;
  if (unsaved) {
    clearTimeout(timer);
    timer = setTimeout(save, reached ? SAVE_DELAY_MS : RETRY_MS);
  }
}

// Send the draft; false if the Manager couldn't be reached.
async function send(body, keepalive = false) {
  let response;
  try {
    response = await fetch("/api/draft", {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-Manager": "1" },
      body: JSON.stringify(body),
      keepalive,
    });
  } catch {
    notify("Can't reach the Manager. Your edit isn't saved yet; trying again…", "draft");
    return false;
  }
  const answer = await response.json().catch(() => ({}));
  if (response.ok) {
    draft.version = answer.version;
    clearNotice("draft");
  } else if (response.status === 409) {
    unsaved = false;
    clearTimeout(timer);
    replace(answer.draft);
    notify("The draft was changed on another device. It's reloaded; make your last edit again.");
  } else {
    notify(`Not saved: ${answer.error || response.status}`, "draft");
  }
  return true;
}

// Replace the draft with what the server sent (after a reset, for example).
export function reloaded(next) {
  unsaved = false;
  clearTimeout(timer);
  replace(next);
}

// Don't lose an edit made in the last half second when the page goes away.
addEventListener("pagehide", () => {
  if (!unsaved || saving) return;
  clearTimeout(timer);
  unsaved = false;
  send({ version: draft.version, places: draft.places, cues: draft.cues }, true);
});
