import { Button } from "@/components/ui/button";
import { useCallback, useEffect, useRef, useState } from "react";
import { get, post, message } from "./api";
import { usePoll } from "./usePoll";
import {
  download,
  imageLabel,
  path,
  shortHash,
  slotSize,
  uploadImage,
  stateLabel,
  queueAttemptLabel,
  targetLabel,
  type Image,
  type ImageLibrary,
  type Status,
  type Target,
  type Rollout,
} from "./firmwareApi";
import { UsbSetup } from "./UsbSetup";
import { FleetSummary } from "./FleetSummary";
import { count } from "./model";

function Fingerprint({ sha, label = `SHA-256 ${shortHash(sha)}` }: { sha: string; label?: string }) {
  return (
    <details className="fingerprint">
      <summary>{label}</summary>
      <code>{sha}</code>
    </details>
  );
}

function eligible(t: Target) {
  return !t.reasons.length && t.trial_capable;
}
function reasons(t: Target) {
  return t.reasons.join(" ") + (t.trial_capable ? "" : " Firmware needs the trial-capable USB upgrade.");
}
type OnAdded = (image: Image) => void;

function Upload({ refresh, onAdded, close }: {
  refresh: () => Promise<Image[] | null>;
  onAdded: OnAdded;
  close: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [file, select] = useState<File>();
  const [busy, setBusy] = useState(false);
  const [error, report] = useState("");
  useEffect(() => {
    const el = dialog.current!;
    el.showModal();
    return () => el.close();
  }, []);
  async function upload() {
    if (!file || busy) return;
    setBusy(true);
    report("");
    try {
      const { sha256 } = await uploadImage(file);
      const images = await refresh();
      const image = images?.find((i) => i.sha256 === sha256);
      if (!image) {
        report("Upload complete. Reopen Firmware images to check the library.");
        return;
      }
      onAdded(image);
      dialog.current?.close();
    } catch (e) {
      report(`Upload failed: ${message(e)}`);
    } finally {
      setBusy(false);
    }
  }
  return (
    <dialog ref={dialog} aria-labelledby="upload-title" onClose={close}
      onCancel={(e) => { if (busy) e.preventDefault(); }}>
      <form id="firmware-upload" onSubmit={(e) => {
        e.preventDefault();
        void upload();
      }}>
        <h2 className="section" id="upload-title">Add signed image</h2>
        <div>Upload to the firmware library. This won't update any stands.</div>
        <label className="grid gap-1">
          Signed ESP32-C3 .bin file
          <input type="file" accept=".bin" required disabled={busy} onChange={(e) => {
            select(e.target.files?.[0]);
            report("");
          }} />
          <span className="text-muted-foreground">Maximum size: {slotSize}</span>
        </label>
        <div role="status" className="empty:hidden">{busy ? "Validating image…" : error}</div>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="default" disabled={busy || !file}>Validate and upload</Button>
          <Button type="button" disabled={busy} onClick={() => dialog.current?.close()}>Cancel</Button>
        </div>
      </form>
    </dialog>
  );
}

function Library({ images, refresh, error, addImage }: ImageLibrary) {
  const [busy, setBusy] = useState(false);
  const [status, report] = useState("");
  async function remove(i: Image) {
    if (!confirm(`Delete firmware ${i.version} from the library?\nSHA-256: ${i.sha256}`)) return;
    setBusy(true);
    try {
      await post(`${path}/${i.sha256}/delete`);
      report(`Deleted firmware ${i.version}.`);
      refresh();
    } catch (e) {
      report(`Delete failed: ${message(e)}`);
    } finally {
      setBusy(false);
    }
  }
  return (
    <details
      id="firmware-library"
      onToggle={(e) => {
        if (e.currentTarget.open) refresh();
      }}
    >
      <FleetSummary icon="image" title="Firmware images">
        {error ? "Unavailable" : count(images.length, "image")}
      </FleetSummary>
      <Button variant="default" disabled={busy} onClick={() => addImage(({ version, sha256 }) =>
        report(`Verified firmware ${version}. SHA-256: ${sha256}`))}>
        Add signed image
      </Button>
      <p id="firmware-result" role="status">
        {status}
      </p>
      <ul id="firmware-images">
        {error ? (
          <li>{error}</li>
        ) : images.length ? (
          images.map((i) => (
            <li key={i.sha256}>
              <div>
                <strong>{i.version}</strong> · Signature verified
                <div className="text-muted-foreground">
                  {i.size.toLocaleString("en-US")} bytes · {i.usb_recovery ? "USB and network" : "Network only"}
                </div>
                <Fingerprint sha={i.sha256} />
              </div>
              <Button disabled={busy} onClick={() => remove(i)}>
                Delete image
              </Button>
            </li>
          ))
        ) : (
          <li>No firmware images stored.</li>
        )}
      </ul>
    </details>
  );
}
type Action = (endpoint: string, body: object, failure: string) => Promise<void>;
function Selection({ targets, id, act }: { targets: Target[]; id: number; act: Action }) {
  const [selected, set] = useState<string[]>([]);
  const available = targets.filter(eligible).map((t) => t.mac);
  const checked = available.filter((mac) => selected.includes(mac));
  if (checked.length !== selected.length) set(checked);
  function start(list: string[]) {
    if (!confirm(list.length
      ? `Update ${count(list.length, "stand")}? You can't change the selection after starting.`
      : "Finish this rollout without updating any more stands?")) return;
    void act("rollout/start", { id, targets: list }, "Selection failed");
  }
  return (
    <div id="rollout-selection">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <strong>{checked.length} of {available.length} selected</strong>
        <Button id="rollout-select-all" disabled={!available.length}
          onClick={() => set(checked.length === available.length ? [] : available)}>
          {checked.length && checked.length === available.length ? "Clear selection" : "Select all eligible"}
        </Button>
      </div>
      <div id="rollout-choices">
        {targets.map((t) => (
          <label key={t.mac}>
            <input
              type="checkbox"
              value={t.mac}
              disabled={!eligible(t)}
              checked={checked.includes(t.mac)}
              onChange={(e) =>
                set(e.target.checked ? [...checked, t.mac] : checked.filter((v) => v !== t.mac))
              }
            />{" "}
            Stand {t.number} · {t.name}
            {!eligible(t) && ` · ${reasons(t)}`}
          </label>
        ))}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button
          id="rollout-start"
          variant="default"
          disabled={!checked.length}
          onClick={() => start(checked)}
        >
          {checked.length ? `Update ${count(checked.length, "stand")}` : "Update selected stands"}
        </Button>
        <Button id="rollout-finish" onClick={() => start([])}>
          Finish with first stand only
        </Button>
      </div>
    </div>
  );
}
function Withdraw({ id, act }: { id: number; act: Action }) {
  return (
    <Button id="download-cancel" onClick={() => act("download/cancel", { id }, "Withdrawal failed")}>
      Withdraw download
    </Button>
  );
}
function Queue({ r, targets, act, withdraw }: { r: Rollout; targets: Target[]; act: Action; withdraw?: number }) {
  const actions =
    r.state === "running"
      ? ["pause", "stop"]
      : r.state === "paused"
        ? ["resume", "stop"]
        : r.active
          ? ["stop"]
          : [];
  return (
    <section id="firmware-rollout" aria-label="Firmware rollout">
      {r.state === "choosing" && <h3 className="section">Choose remaining stands</h3>}
      <div id="rollout-status" role="status">
        {r.state !== "choosing" && <strong>Rollout {r.id} · {r.first.version} · {stateLabel(r.state)}</strong>}
        {r.reason && <div>{r.reason}</div>}
        <Fingerprint sha={r.sha256} />
      </div>
      {r.state === "choosing" && <Selection id={r.id} targets={targets} act={act} />}
      {actions.map((action) => (
        <Button
          key={action}
          id={`rollout-${action}`}
          onClick={() => {
            if (action !== "stop" || confirm("Stop this rollout and withdraw unswitched work?"))
              void act("rollout/control", { id: r.id, action }, "Action failed");
          }}
        >
          {action[0].toUpperCase() + action.slice(1)}
        </Button>
      ))}
      <ol id="rollout-queue">
        {r.targets.map((t) => (
          <li key={t.position}>
            <div className="flex flex-wrap justify-between gap-2">
              <strong>Stand {t.number} · {t.name}</strong>
              {targetLabel(t)}
            </div>
            {t.offset != null && <Transfer offset={t.offset} size={t.size} />}
            {t.error && <div>{t.error}</div>}
            {withdraw !== undefined && t.attempt === withdraw && <Withdraw id={withdraw} act={act} />}
            {r.recovery?.position === t.position &&
              (r.recovery.can_retry ? ["Retry", "Skip"] : ["Skip"]).map((label) => (
                <Button
                  key={label}
                  onClick={() => {
                    if (confirm(`${label} Stand ${t.number}? Resume separately to continue.`))
                      void act(
                        "rollout/control",
                        { id: r.id, action: label.toLowerCase(), position: t.position, attempt: t.attempt },
                        "Recovery failed",
                      );
                  }}
                >
                  {label} Stand {t.number}
                </Button>
              ))}
          </li>
        ))}
      </ol>
    </section>
  );
}
function Transfer({ offset, size }: { offset: number; size: number }) {
  return (
    <div className="flex flex-wrap items-center gap-2 text-muted-foreground">
      <progress className="flex-1" aria-label="Download" value={offset} max={size} />
      {offset} / {size} bytes
    </div>
  );
}
function History({ data }: { data?: Status }) {
  return (
    <>
      <div id="rollout-history-list">
        {data?.history.map((entry) => (
          <section key={entry.id}>
            <strong>Rollout {entry.id} · {entry.first.version} · {stateLabel(entry.state)}</strong>
            <div>Stand {entry.first.number}: {stateLabel(entry.first.state)}</div>
            {entry.targets.map((t) => (
              <div key={t.position}>
                Stand {t.number}: {targetLabel(t)}
                {t.attempts.map((a) => (
                  <div key={a.id} className="ps-4 text-muted-foreground">
                    Attempt {a.id}: {queueAttemptLabel(a.state)}
                    {a.error && `: ${a.error}`}
                    {a.verification && ` · ${a.verification.replace("_", " ")}: ${a.note}`}
                  </div>
                ))}
              </div>
            ))}
            <Fingerprint sha={entry.sha256} />
          </section>
        ))}
      </div>
      <div id="isolation-history">
        {data?.isolation_history.map((r) => (
          <section key={r.attempt}>
            <strong>Stand {r.number} · Attempt {r.attempt}</strong>
            <div>{r.verification.replace("_", " ")}: {r.note}</div>
            <Fingerprint sha={r.sha256} />
          </section>
        ))}
      </div>
    </>
  );
}
function useLibrary(active: boolean) {
  const [images, setImages] = useState<Image[]>([]);
  const [libraryError, setError] = useState("");
  const revision = useRef(0);
  const refresh = useCallback(async () => {
    const request = ++revision.current;
    try {
      const list = await get<Image[]>(path);
      if (request === revision.current) {
        setImages(list);
        setError("");
      }
      return list;
    } catch (error) {
      if (request === revision.current) setError(`Can't load images: ${message(error)}`);
      return null;
    }
  }, []);
  useEffect(() => {
    if (active) void refresh();
  }, [active, refresh]);
  return { images, libraryError, refresh };
}

export function Firmware({ active }: { active: boolean }) {
  const { images, libraryError, refresh } = useLibrary(active);
  const [onAdded, setOnAdded] = useState<OnAdded>();
  function addImage(callback: OnAdded) {
    setOnAdded(() => callback);
  }
  const library = { images, refresh, error: libraryError, addImage };
  const [image, chooseImage] = useState("");
  const [stand, chooseStand] = useState("");
  const [history, showHistory] = useState(false);
  const [data, setData] = useState<Status>();
  const [checkedImage, setCheckedImage] = useState<string>();
  const [statusError, report] = useState("");
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const attempt = data?.attempt,
    rollout = data?.rollout;
  const updates = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (rollout?.active || attempt?.file || statusError) updates.current!.open = true;
  }, [rollout?.active, attempt?.file, statusError]);
  const sha = rollout?.active
    ? rollout.sha256
    : (images.find((i) => i.sha256 === image)?.sha256 ?? images[0]?.sha256 ?? "");
  const targets = data?.targets ?? [];
  const first = targets.find((t) => t.mac === stand && eligible(t)) ?? targets.find(eligible);
  const mac = first?.mac ?? "";
  const reload = usePoll(
    active && !busy ? `${sha}:${history}` : null,
    2000,
    () => download(sha, history),
    (answer) => {
      setData(answer);
      setCheckedImage(answer.rollout?.active ? answer.rollout.sha256 : sha);
      if (answer.rollout?.active) chooseImage(answer.rollout.sha256);
      report("");
    },
    (e) => report(`Can't load download status: ${message(e)}`),
  );
  const act: Action = async (endpoint, body, failure) => {
    setBusy(true);
    setFailure("");
    try {
      await post(`${path}/${endpoint}`, body);
    } catch (error) {
      setFailure(`${failure}: ${message(error)}`);
    } finally {
      setBusy(false);
      reload();
    }
  };
  const note =
    attempt?.state === "unknown"
      ? "A silent stand may still be running the new firmware."
      : attempt?.state === "rejected"
        ? "Recover with a separate eligible signed rollout or USB."
        : "";
  const excluded = targets.filter((t) => !eligible(t));
  const starting = !rollout?.active && !attempt?.file;
  const step = rollout?.active ? 2 : attempt?.state === "awaiting_visual" ? 1 : 0;
  const queued = rollout?.active && attempt && rollout.targets.some((t) => t.attempt === attempt.id);
  const withdraw = attempt?.file && ["offered", "downloading", "verified"].includes(attempt.state)
    ? attempt.id : undefined;
  function updateSummary() {
    if (statusError) return "Unavailable";
    if (rollout?.state === "choosing") return "Select stands";
    if (rollout?.active) return stateLabel(rollout.state);
    if (attempt?.state === "awaiting_visual") return "Review";
    if (attempt?.file) return stateLabel(attempt.state);
    if (!data || checkedImage !== sha) return "Loading…";
    if (!sha) return "No image";
    return `${targets.length - excluded.length} eligible`;
  }
  return (
    <>
      {onAdded && <Upload refresh={refresh} onAdded={onAdded} close={() => setOnAdded(undefined)} />}
      <UsbSetup {...library} />
      <Library {...library} />
      <details id="firmware-updates" ref={updates}>
        <FleetSummary icon="update" title="Firmware updates">
          {updateSummary()}
        </FleetSummary>
        <ol className="update-steps" aria-label="Update steps">
          {["First stand", "Check lights", "Rollout"].map((label, index) => (
            <li key={label} aria-current={index === step ? "step" : undefined}>{label}</li>
          ))}
        </ol>
        <fieldset className="m-0 border-none p-0" disabled={busy}>
          {starting && (
            <div>
              {!sha && <p>{libraryError || "Add a signed image to check which stands can update."}</p>}
              <Button variant={sha ? "outline" : "default"} onClick={() => addImage((i) => chooseImage(i.sha256))}>
                Add signed image
              </Button>
            </div>
          )}
          <form
            id="firmware-download"
            hidden={!starting || !sha}
            className="grid gap-2 justify-items-start"
            onSubmit={(e) => {
              e.preventDefault();
              if (
                confirm(
                  "Update this playing stand? It will reboot after download. The selected image may be an older build; downgrades use the same safeguards.",
                )
              )
                void act("download", { mac, sha256: sha }, "Download not started");
            }}
          >
            <div className="fleet-fields w-full">
              <label>
                Image
                <select
                  id="download-image"
                  required
                  disabled={rollout?.active}
                  value={sha}
                  onChange={(e) => chooseImage(e.target.value)}
                >
                  {images.map((i) => (
                    <option key={i.sha256} value={i.sha256}>
                      {imageLabel(i)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                First stand
                <select id="download-stand" required value={mac} onChange={(e) => chooseStand(e.target.value)}>
                  {!mac && <option value="">No eligible stands</option>}
                  {targets.map((t) => (
                    <option key={t.mac} value={t.mac} disabled={checkedImage !== sha || !eligible(t)}>
                      Stand {t.number} · {t.name}
                      {!eligible(t) && " · ineligible"}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <Fingerprint sha={sha} label="Full SHA-256" />
            {checkedImage !== sha ? "Checking stands…" : mac
              ? "Only this stand will reboot. Check its lights before updating the rest."
              : "Choose another image or connect a playing stand."}
            <Button
              variant="default"
              type="submit"
              id="download-start"
              disabled={
                checkedImage !== sha || !!rollout?.active || !!attempt?.file || !mac || !sha || !!statusError || busy
              }
            >
              {first ? `Update Stand ${first.number}` : "Start update"}
            </Button>
          </form>
          <div id="download-status" role="status" hidden={!!queued && !statusError && attempt?.state !== "unknown"}>
            {statusError || (attempt ? (
              <>
                {starting && <div className="text-muted-foreground">Last update</div>}
                <strong>Stand {attempt.number} · {attempt.name} · {attempt.version}</strong>
                <div>{stateLabel(attempt.state)}</div>
                {withdraw !== undefined && <Transfer offset={attempt.offset} size={attempt.size} />}
                {attempt.error && <div>{attempt.error}</div>}
                {note && <div>{note}</div>}
                {!rollout?.active && <Fingerprint sha={attempt.sha256} />}
              </>
            ) : !data && "Loading…")}
          </div>
          {!queued && withdraw !== undefined && <Withdraw id={withdraw} act={act} />}
          {failure && <p role="alert">{failure}</p>}
          <form
            id="firmware-isolation"
            key={attempt?.id}
            hidden={attempt?.state !== "unknown"}
            onSubmit={(e) => {
              e.preventDefault();
              if (
                attempt?.state !== "unknown" ||
                !confirm(
                  "Have you personally verified this stand is powered off or isolated? Its unresolved attempt will be withdrawn.",
                )
              )
                return;
              const fields = Object.fromEntries(new FormData(e.currentTarget));
              const queued = rollout?.targets.some((t) => t.attempt_state === "unknown" && t.attempt === attempt.id);
              if (queued && rollout)
                void act(
                  "rollout/control",
                  { id: rollout.id, action: "isolate", attempt: attempt.id, ...fields },
                  "Verification not recorded",
                );
              else void act("download/isolate", { id: attempt.id, ...fields }, "Verification not recorded");
            }}
          >
            <p id="isolation-help">
              An unknown outcome blocks other updates. Verify the stand is powered off or isolated before
              withdrawing its attempt.
            </p>
            <label>
              Verification
              <select id="isolation-kind" name="verification" required>
                <option value="">Choose verification</option>
                <option value="powered_off">Powered off</option>
                <option value="isolated">Isolated</option>
              </select>
            </label>
            <label>
              How was this verified?
              <input id="isolation-note" name="note" maxLength={500} required />
            </label>
            <Button type="submit">Record verification and withdraw</Button>
          </form>
          <div id="firmware-visual" hidden={attempt?.state !== "awaiting_visual"}>
            <p>
              Does Stand {attempt?.number} show the correct colors? Approval lets you choose the remaining stands.
            </p>
            {["Approve", "Reject"].map((label) => (
              <Button
                key={label}
                variant={label === "Approve" ? "default" : "outline"}
                id={`firmware-${label.toLowerCase()}`}
                onClick={() => {
                  if (
                    attempt?.state === "awaiting_visual" &&
                    confirm(
                      `${label} the lights on Stand ${attempt.number} for firmware ${attempt.version}?\nSHA-256: ${attempt.sha256}`,
                    )
                  )
                    void act(
                      "visual",
                      { id: attempt.id, sha256: attempt.sha256, approved: label === "Approve" },
                      "Visual decision failed",
                    );
                }}
              >
                {label} lights
              </Button>
            ))}
          </div>
          {rollout && (
            <Queue key={rollout.id} r={rollout} targets={targets.filter((t) => t.mac !== rollout.first.mac)}
              act={act} withdraw={queued ? withdraw : undefined} />
          )}
        </fieldset>
        {starting && excluded.length > 0 && (
          <details>
            <summary>{count(excluded.length, "ineligible stand")}</summary>
            <ul id="download-exclusions">
              {excluded.map((t) => (
                <li key={t.mac}>Stand {t.number}: {reasons(t)}</li>
              ))}
            </ul>
          </details>
        )}
        <details id="rollout-history" onToggle={(e) => showHistory(e.currentTarget.open)}>
          <summary>Firmware rollout history</summary>
          {history && <History data={data} />}
        </details>
      </details>
    </>
  );
}
