// The Release tab: review and approve the draft, follow the start time, read the history.
import { clearNotice, get, notify, post } from "./api.js";
import { placeLabel } from "./labels.js";

const REFRESH_MS = 2000;
// The countdown ticks between refreshes on the page's own clock.
const TICK_MS = 250;

const headline = document.getElementById("release-headline");
const pickup = document.getElementById("release-pickup");
const reviewSummary = document.getElementById("review-summary");
const reviewList = document.getElementById("review-list");
const problemList = document.getElementById("review-problems");
const approveButton = document.getElementById("approve");
const historySummary = document.getElementById("history-summary");
const historyList = document.getElementById("history-list");
const restore = document.getElementById("restore");
const restoreApprove = document.getElementById("restore-approve");
const restoreCancel = document.getElementById("restore-cancel");
const restoreProblem = document.getElementById("restore-problem");

let running = false;
let timer = null;
let ticker = null;
// Each refresh loop gets a number; a loop that isn't the latest stops.
let loop = 0;
let status = null;
let review = null;
// Manager time − the page's monotonic clock (µs), from the latest status.
let offset = 0;
// The newest revision the history was read for, so it's read again only after an approval.
let historyFor;
let history = [];
// The history's tags as last drawn; it's drawn again when one changes.
let drawnTags = null;
// Releases whose "Places and stands" are open, by revision, kept across redraws.
const openDetails = new Set();
let approving = false;

export function start() {
  if (running) return;
  running = true;
  historyFor = undefined;
  drawnTags = null;
  refresh();
  ticker = setInterval(renderStatus, TICK_MS);
}

export function stop() {
  running = false;
  loop += 1;
  clearTimeout(timer);
  clearInterval(ticker);
}

document.addEventListener("visibilitychange", () => {
  if (running && !document.hidden) refresh();
});

function pageNow() {
  return performance.now() * 1000;
}

function managerNow() {
  return pageNow() + offset;
}

async function refresh() {
  clearTimeout(timer);
  const mine = ++loop;
  try {
    const sent = pageNow();
    const [nextStatus, nextReview] = await Promise.all([
      get("/api/release/status"),
      get("/api/release/review"),
    ]);
    if (mine !== loop) return;
    // The Manager's clock as of the middle of the request.
    offset = nextStatus.now - (sent + pageNow()) / 2;
    status = nextStatus;
    review = nextReview;
    const newest = status.release?.revision ?? null;
    if (newest !== historyFor) {
      const releases = await get("/api/releases");
      if (mine !== loop) return;
      historyFor = newest;
      history = releases;
      drawnTags = null;
    }
    renderHistory();
    renderStatus();
    renderReview();
    clearNotice("release");
  } catch {
    if (mine !== loop) return;
    notify("Can't reach the Manager. Trying again…", "release");
  }
  timer = setTimeout(refresh, REFRESH_MS);
}

function renderStatus() {
  if (!status) return;
  const release = status.release;
  if (!release) {
    headline.textContent = "No release yet. Stands play the offline animation.";
    pickup.textContent = "";
    return;
  }
  const left = release.start_time - managerNow();
  if (left > 0) {
    const before =
      status.playing == null
        ? "Until then, stands play the offline animation."
        : `Until then, release ${status.playing} plays.`;
    headline.textContent = `Release ${release.revision} starts in ${countdown(left)}. ${before}`;
  } else {
    headline.textContent = `Release ${release.revision} playing since ${clockTime(release.start_time)}.`;
  }
  pickup.textContent =
    status.stands === 0
      ? "No stands yet."
      : `${status.picked_up} of ${count(status.stands, "stand")} picked up release ${release.revision}.`;
}

function renderReview() {
  const places = review.places;
  reviewSummary.textContent =
    places.length === 0
      ? "No place is included in the show."
      : `${count(places.length, "included place")}, draft version ${review.version}.`;
  if (review.differences.length) {
    reviewSummary.append(` Draft differs from Live: ${review.differences.join(", ")}.`);
  }
  reviewList.replaceChildren(
    ...places.map((place) => {
      // Only an unassigned place blocks approval; a stand not seen doesn't.
      const item = el("li", { className: place.state.replace(" ", "-") });
      item.append(
        el("span", { className: "where", textContent: placeLabel(place) }),
        el("span", { textContent: standText(place) }),
      );
      return item;
    }),
  );
  problemList.replaceChildren(
    ...review.problems.map((problem) => el("li", { textContent: problem })),
  );
  approveButton.disabled = approving || !review.approvable;
  approveButton.title = review.approvable ? "" : "Fix the problems listed above first.";
}

function standText(place) {
  if (place.state === "unassigned") return place.stand == null ? "No stand" : `Stand ${place.stand} is unknown`;
  return `Stand ${place.stand} · ${place.state}`;
}

approveButton.addEventListener("click", async () => {
  if (!review?.approvable || approving) return;
  approving = true;
  approveButton.disabled = true;
  try {
    // The status line above says when it starts.
    await post("/api/release/approve", { version: review.version });
  } catch (error) {
    notify(`Not approved: ${error.message}`);
  } finally {
    approving = false;
    if (running) refresh();
  }
});

function renderHistory() {
  const tags = history.map((release) => historyTag(release)?.text).join();
  if (tags === drawnTags) return;
  drawnTags = tags;
  historySummary.textContent =
    history.length === 0 ? "Nothing approved yet." : count(history.length, "release");
  if (status.release && status.release.revision !== status.playing) {
    historySummary.append(". Restore is available once the pending release starts.");
  }
  historyList.replaceChildren(...history.map(historyItem));
}

function historyItem(release) {
  const item = el("li", { className: "release" });
  const title = el("div", { className: "where" });
  title.append(`Release ${release.revision} `, el("span", { className: "badges" }));
  const tag = historyTag(release);
  if (tag) title.lastChild.append(el("span", { className: tag.className, textContent: tag.text }));
  item.append(title);

  const facts = el("dl", { className: "facts" });
  fact(facts, "Approved", `approved ${dateTime(release.approved)}`);
  fact(facts, "Start", startText(release));
  const included = release.places.filter((place) => place.active);
  fact(facts, "Places", count(included.length, "place"));
  fact(facts, "Cues", count(release.cues.length, "cue"));
  item.append(facts);

  const details = el("details");
  details.open = openDetails.has(release.revision);
  details.addEventListener("toggle", () => {
    if (details.open) openDetails.add(release.revision);
    else openDetails.delete(release.revision);
  });
  details.append(el("summary", { textContent: "Places and stands" }));
  const list = el("dl");
  for (const place of included) {
    list.append(
      el("dt", { textContent: placeLabel(place) }),
      el("dd", { textContent: `Stand ${place.stand}` }),
    );
  }
  details.append(list);
  item.append(details);
  const button = el("button", {
    textContent: "Restore previous",
    disabled: status.release?.revision !== status.playing,
  });
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      const candidate = await post("/api/release/restore/review", { restore: release.revision });
      if (running && button.isConnected && !restore.open) reviewRestore(candidate);
    } catch (error) {
      notify(error.message);
    } finally {
      button.disabled = status.release?.revision !== status.playing;
    }
  });
  item.append(button);
  return item;
}

restoreCancel.onclick = () => restore.close();
restore.oncancel = (event) => {
  if (restoreCancel.disabled) event.preventDefault();
};

function reviewRestore(candidate) {
  const { live, places, cues, changes, stands } = candidate;
  document.getElementById("restore-title").textContent = `Restore release ${candidate.restore}`;
  document.getElementById("restore-summary").textContent =
    `Restore the plan and ${count(cues.length, "cue")} with assignments from live release ${live}. ` +
    "Changes here apply only to the new release. Your draft stays unchanged.";
  document.getElementById("restore-changes").replaceChildren(
    ...changes.map((textContent) => el("li", { textContent })),
  );
  const included = places.filter((p) => p.active);
  function validate() {
    const assigned = new Set();
    const problems = [];
    for (const p of included) {
      if (!p.stand) problems.push(`Choose a stand for Place ${p.number}.`);
      else if (assigned.has(p.stand)) problems.push(`Stand ${p.stand} is assigned twice.`);
      else assigned.add(p.stand);
    }
    restoreProblem.textContent = problems.join(" ");
    restoreApprove.disabled = !included.length || problems.length > 0;
  }
  const list = document.getElementById("restore-places");
  list.replaceChildren();
  for (const p of places) {
    const item = el("li");
    const label = placeLabel(p);
    item.append(el("span", { className: "where", textContent: label }));
    if (p.active) {
      const select = el("select");
      select.setAttribute("aria-label", `Stand for ${label}`);
      select.add(new Option("No stand", ""));
      for (const n of stands) select.add(new Option(`Stand ${n}`, n));
      select.value = p.stand ?? "";
      select.onchange = () => {
        p.stand = Number(select.value) || null;
        item.classList.toggle("unassigned", !p.stand);
        validate();
      };
      item.classList.toggle("unassigned", !p.stand);
      item.append(select);
    } else {
      item.append("Excluded");
    }
    list.append(item);
  }
  validate();
  restoreApprove.onclick = async () => {
    restoreApprove.disabled = restoreCancel.disabled = true;
    for (const select of list.querySelectorAll("select")) select.disabled = true;
    const repairs = Object.fromEntries(included.map((p) => [p.number, p.stand]));
    try {
      await post("/api/release/approve", { restore: candidate.restore, live, repairs });
      restore.close();
    } catch (error) {
      restoreProblem.textContent = `${error.message} Close and review again.`;
    } finally {
      restoreCancel.disabled = false;
      if (running) refresh();
    }
  };
  restore.showModal();
}

// What became of a release, as of the latest status.
function historyTag(release) {
  if (release.replaced) return { text: "Replaced", className: "badge" };
  if (release.revision === status?.playing) return { text: "Playing", className: "badge ok" };
  if (release.start_time > (status?.now ?? 0)) return { text: "Pending", className: "badge ok" };
  return null;
}

function startText(release) {
  if (release.replaced) return "never started";
  const started = release.start_time <= (status?.now ?? 0);
  return `${started ? "started" : "starts"} ${dateTime(release.start_time)}`;
}

function countdown(us) {
  const seconds = Math.ceil(us / 1e6);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

function clockTime(us) {
  return new Date(us / 1000).toLocaleTimeString("en-GB");
}

function dateTime(us) {
  return new Date(us / 1000).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "medium" });
}

function fact(list, name, value) {
  list.append(el("dt", { textContent: name }), el("dd", { textContent: value }));
}

function count(n, noun) {
  return `${n} ${noun}${n === 1 ? "" : "s"}`;
}

function el(tag, props = {}) {
  return Object.assign(document.createElement(tag), props);
}
