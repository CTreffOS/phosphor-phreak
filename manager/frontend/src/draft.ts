// The one draft every tab edits, saved about 500 ms after the last change.
import { clearNotice, get, notify, store } from "./api";
import type { Draft } from "./model";

const SAVE_DELAY_MS = 500;
const RETRY_MS = 5000;
// Browsers refuse a keepalive request body above 64 KiB.
const KEEPALIVE_LIMIT = 60 * 1024;

const draft = store<Draft | null>(null);
export const useDraft = draft.useValue;
// Raised whenever the draft is replaced, so a late answer about an older one is ignored.
export let generation = 0;
let timer: number | undefined;
let saving: Promise<boolean> | null = null;
let unsaved = false;

// Fetch the draft, unless there are edits not saved yet.
export async function load() {
  if (unsaved || saving) return;
  const loaded = generation;
  const previous = draft.get();
  const next = await get<Draft>("/api/draft");
  if (!unsaved && !saving && generation === loaded && draft.get() === previous) replace(next);
}

export function change(edit: Partial<Omit<Draft, "version">>) {
  const current = draft.get();
  if (!current) return;
  draft.set({ ...current, ...edit });
  unsaved = true;
  schedule(SAVE_DELAY_MS);
}

// Take the draft the server sent (after a reset, for example) in place of ours.
export function adopt(next: Draft) {
  unsaved = false;
  clearTimeout(timer);
  replace(next);
}

function replace(next: Draft) {
  generation += 1;
  draft.set(next);
}

function schedule(delay: number) {
  clearTimeout(timer);
  timer = window.setTimeout(save, delay);
}

function body() {
  const current = draft.get()!;
  return JSON.stringify({ ...current, top_edge: current.top_edge.trim() });
}

async function save() {
  // One save at a time; an edit made meanwhile is saved after it.
  if (saving || !unsaved) return;
  unsaved = false;
  saving = send(body());
  let reached;
  try {
    reached = await saving;
  } finally {
    saving = null;
  }
  if (!reached) unsaved = true;
  if (unsaved) schedule(reached ? SAVE_DELAY_MS : RETRY_MS);
}

// Send the draft; false if the Manager couldn't be reached.
async function send(json: string, keepalive = false) {
  const sent = generation;
  let response;
  try {
    response = await fetch("/api/draft", {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-Manager": "1" },
      body: json,
      keepalive,
    });
  } catch {
    notify("Can't reach the Manager. Your edit isn't saved yet; trying again…", "draft");
    return false;
  }
  const answer = await response.json().catch(() => ({}));
  // The draft was replaced meanwhile (a reset or a reload): this answer is about an older one.
  if (sent !== generation) return true;
  if (response.ok) {
    draft.set({ ...draft.get()!, version: answer.version });
    clearNotice("draft");
    return true;
  }
  // Refused: show what the server holds, so the page never differs from it unnoticed.
  try {
    adopt(answer.draft ?? (await get("/api/draft")));
  } catch {
    return false;
  }
  notify(
    response.status === 409
      ? "The draft was changed on another device. It's reloaded; edits since its last save are gone."
      : `Not saved: ${answer.error || `error ${response.status}.`} The draft is reloaded.`,
  );
  return true;
}

// Ask before leaving with an edit not saved yet…
addEventListener("beforeunload", (event) => {
  if (unsaved || saving) event.preventDefault();
});

// …and where the browser doesn't ask (a phone switching apps), send it on the way out.
addEventListener("pagehide", () => {
  if (!unsaved) return;
  const json = body();
  if (json.length > KEEPALIVE_LIMIT) return;
  clearTimeout(timer);
  unsaved = false;
  send(json, true);
});
