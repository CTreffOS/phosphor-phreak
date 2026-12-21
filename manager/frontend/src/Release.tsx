import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Fragment, useState, useRef, useEffect } from "react";
import { get, post, message } from "./api";
import { notify, clearNotice } from "./state";
import { usePoll } from "./usePoll";
import { count, countdown, managerOffset, placeLabel, type Cue, type Place } from "./model";

type Version = { revision: number; start_time: number };
type Status = {
  now: number;
  release: Version | null;
  playing: number | null;
  stands: number;
  picked_up: number;
};
type Review = {
  version: number;
  places: (Place & { state: string })[];
  differences: string[];
  problems: string[];
  approvable: boolean;
};
type Entry = Version & { approved: number; replaced: boolean; places: Place[]; cues: Cue[] };
type Candidate = {
  live: number;
  restore: number;
  places: Place[];
  cues: Cue[];
  changes: string[];
  stands: number[];
};
const dateTime = (us: number) =>
  new Date(us / 1000).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "medium" });
function Headline({ status, offset }: { status: Status; offset: number }) {
  const [now, tick] = useState(() => performance.now());
  const release = status.release;
  useEffect(() => {
    if (!release || release.start_time <= status.now) return;
    const timer = setInterval(() => tick(performance.now()), 250);
    return () => clearInterval(timer);
  }, [release, status.now]);
  if (!release)
    return (
      <p className="headline" id="release-headline">
        No release yet. Stands play the offline animation.
      </p>
    );
  const left = release.start_time - Math.max(status.now, now * 1000 + offset);
  const before =
    status.playing == null
      ? "Until then, stands play the offline animation."
      : `Until then, release ${status.playing} plays.`;
  return (
    <>
      <p className="headline" id="release-headline">
        Release {release.revision}{" "}
        {left > 0
          ? `starts in ${countdown(left)}. ${before}`
          : `playing since ${new Date(release.start_time / 1000).toLocaleTimeString("en-GB")}.`}
      </p>
      <p className="summary" id="release-pickup">
        {!status.stands
          ? "No stands yet."
          : `${status.picked_up} of ${count(status.stands, "stand")} picked up release ${release.revision}.`}
      </p>
    </>
  );
}
function Restore({
  candidate,
  close,
  refresh,
}: {
  candidate: Candidate;
  close: () => void;
  refresh: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [places, set] = useState(candidate.places);
  const [busy, send] = useState(false);
  const [error, report] = useState("");
  useEffect(() => {
    const el = dialog.current!;
    el.showModal();
    return () => el.close();
  }, []);
  const included = places.filter((p) => p.active);
  const assigned = new Set<number>();
  const problems = [];
  for (const p of included) {
    if (!p.stand) problems.push(`Choose a stand for Place ${p.number}.`);
    else if (assigned.has(p.stand)) problems.push(`Stand ${p.stand} is assigned twice.`);
    else assigned.add(p.stand);
  }
  async function approve() {
    send(true);
    const repairs = Object.fromEntries(included.map((p) => [p.number, p.stand]));
    try {
      await post("/api/release/approve", { restore: candidate.restore, live: candidate.live, repairs });
      close();
    } catch (e) {
      report(`${message(e)} Close and review again.`);
    } finally {
      send(false);
      refresh();
    }
  }
  return (
    <dialog
      id="restore"
      ref={dialog}
      aria-labelledby="restore-title"
      onCancel={(e) => {
        if (busy) e.preventDefault();
        else close();
      }}
    >
      <h2 className="section" id="restore-title">
        Restore release {candidate.restore}
      </h2>
      <p id="restore-summary">
        Restore the plan and {count(candidate.cues.length, "cue")} with assignments from live release{" "}
        {candidate.live}. Changes here apply only to the new release. Your draft stays unchanged.
      </p>
      <ul className="problems" id="restore-changes">
        {candidate.changes.map((c, i) => (
          <li key={i}>{c}</li>
        ))}
      </ul>
      <ol className="review-list" id="restore-places">
        {places.map((p, i) => (
          <li key={p.number} className={cn(p.active && !p.stand && "unassigned")}>
            <span className="where">{placeLabel(p)}</span>
            {p.active ? (
              <select
                aria-label={`Stand for ${placeLabel(p)}`}
                disabled={busy || !!error}
                value={p.stand ?? ""}
                onChange={(e) => set(places.with(i, { ...p, stand: +e.target.value || null }))}
              >
                <option value="">No stand</option>
                {candidate.stands.map((n) => (
                  <option key={n} value={n}>
                    Stand {n}
                  </option>
                ))}
              </select>
            ) : (
              "Excluded"
            )}
          </li>
        ))}
      </ol>
      <p id="restore-problem" role="alert">
        {error || problems.join(" ")}
      </p>
      <div className="row">
        <Button
          id="restore-approve"
          variant="default"
          disabled={busy || !!error || !included.length || !!problems.length}
          onClick={approve}
        >
          Approve restore
        </Button>
        <Button id="restore-cancel" disabled={busy} onClick={close}>
          Cancel
        </Button>
      </div>
    </dialog>
  );
}
function History({
  entry: r,
  status,
  review,
  disabled,
}: {
  entry: Entry;
  status: Status;
  review: () => void;
  disabled: boolean;
}) {
  const tag = r.replaced
    ? "Replaced"
    : r.revision === status.playing
      ? "Playing"
      : r.start_time > status.now
        ? "Pending"
        : "";
  const included = r.places.filter((p) => p.active);
  const start = r.replaced
    ? "never started"
    : `${r.start_time <= status.now ? "started" : "starts"} ${dateTime(r.start_time)}`;
  return (
    <li className="release">
      <div className="where">
        Release {r.revision} {tag && <span className={cn("badge", !r.replaced && "ok")}>{tag}</span>}
      </div>
      <dl className="facts">
        <dt>Approved</dt>
        <dd>approved {dateTime(r.approved)}</dd>
        <dt>Start</dt>
        <dd>{start}</dd>
        <dt>Places</dt>
        <dd>{count(included.length, "place")}</dd>
        <dt>Cues</dt>
        <dd>{count(r.cues.length, "cue")}</dd>
      </dl>
      <details>
        <summary>Places and stands</summary>
        <dl>
          {included.map((p) => (
            <Fragment key={p.number}>
              <dt>{placeLabel(p)}</dt>
              <dd>Stand {p.stand}</dd>
            </Fragment>
          ))}
        </dl>
      </details>
      <Button disabled={disabled} onClick={review}>
        Restore previous
      </Button>
    </li>
  );
}
type Snapshot = { status: Status; offset: number; review: Review; history: Entry[] };
export function Release() {
  const [data, set] = useState<Snapshot>();
  const [candidate, restore] = useState<Candidate>();
  const [busy, send] = useState(false);
  const refresh = usePoll(
    "release",
    2000,
    async () => {
      const sent = performance.now();
      const [status, review] = await Promise.all([
        get<Status>("/api/release/status"),
        get<Review>("/api/release/review"),
      ]);
      const offset = managerOffset(status.now, sent);
      const history =
        data && data.status.release?.revision === status.release?.revision
          ? data.history
          : await get<Entry[]>("/api/releases");
      return { status, review, history, offset };
    },
    (next) => {
      set(next);
      clearNotice("release");
    },
    () => notify("Can't reach the Manager. Trying again…", "release"),
  );
  if (!data) return <p role="status">Loading…</p>;
  const { status, review, history, offset } = data;
  const pending = !!status.release && status.release.revision !== status.playing;
  async function approve() {
    send(true);
    try {
      await post("/api/release/approve", { version: review.version });
    } catch (e) {
      notify(`Not approved: ${message(e)}`);
    } finally {
      send(false);
      refresh();
    }
  }
  async function reviewRestore(revision: number) {
    send(true);
    try {
      restore(await post<Candidate>("/api/release/restore/review", { restore: revision }));
    } catch (e) {
      notify(message(e));
    } finally {
      send(false);
    }
  }
  return (
    <>
      <div className="release-status" id="release-status" role="status">
        <Headline status={status} offset={offset} />
      </div>
      <div className="grid gap-x-8 min-[761px]:grid-cols-2">
        <div>
          <h3 className="section">Draft {review.version}</h3>
          <p className="summary" id="review-summary">
            {review.places.length ? count(review.places.length, "included place") : "No places included"}
            {!!review.differences.length && `. Changes since Live: ${review.differences.join(", ")}.`}
          </p>
          <ol className="review-list" id="review-list">
            {review.places.map((p) => (
              <li key={p.number} className={p.state.replace(" ", "-")}>
                <span className="where">{placeLabel(p)}</span>
                <span>
                  {p.state === "unassigned"
                    ? p.stand == null
                      ? "No stand"
                      : `Stand ${p.stand} is unknown`
                    : `Stand ${p.stand} · ${p.state}`}
                </span>
              </li>
            ))}
          </ol>
          {!!review.problems.length && (
            <div className="review-blockers" id="review-problems">
              <details open={!review.places.length}>
                <summary>{count(review.problems.length, "problem")} blocking approval</summary>
                <ul className="problems">
                  {review.problems.map((p, i) => (
                    <li key={i}>{p}</li>
                  ))}
                </ul>
              </details>
              <a href="#room">
                {review.places.length ? "Edit assignments in Room" : "Include a place in Room"}
              </a>
            </div>
          )}
          <Button
            variant="default"
            id="approve"
            aria-describedby={review.problems.length ? "review-problems" : undefined}
            disabled={busy || !review.approvable}
            title={review.approvable ? "" : "Fix the problems listed above first."}
            onClick={approve}
          >
            Approve release
          </Button>
        </div>
        <div>
          <h3 className="section">Release history</h3>
          <p className="summary" id="history-summary">
            {history.length ? count(history.length, "release") : "No approved releases."}
            {pending && ". Restore is available once the pending release starts."}
          </p>
          <ol className="history-list" id="history-list">
            {history.map((r) => (
              <History
                key={r.revision}
                entry={r}
                status={status}
                review={() => reviewRestore(r.revision)}
                disabled={busy || pending}
              />
            ))}
          </ol>
        </div>
      </div>
      {candidate && <Restore candidate={candidate} close={() => restore(undefined)} refresh={refresh} />}
    </>
  );
}
