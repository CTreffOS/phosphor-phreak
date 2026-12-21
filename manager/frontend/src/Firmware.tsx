import { Button } from "@/components/ui/button";
import { useCallback, useEffect, useRef, useState } from "react";
import { get, post, message } from "./api";
import { usePoll } from "./usePoll";
import {
  download,
  path,
  uploadBundle,
  stateLabel,
  queueAttemptLabel,
  targetLabel,
  type Image,
  type Status,
  type Target,
  type Rollout,
} from "./firmwareApi";
import { UsbSetup } from "./UsbSetup";

function eligible(t: Target) {
  return !t.reasons.length && t.trial_capable;
}
function reasons(t: Target) {
  return t.reasons.join(" ") + (t.trial_capable ? "" : " Firmware needs the trial-capable USB upgrade.");
}
function Library({ images, refresh, error }: { images: Image[]; refresh: () => void; error: string }) {
  const [busy, setBusy] = useState(false);
  const [status, report] = useState("");
  async function remove(i: Image) {
    if (!confirm(`Delete firmware ${i.version} from the library?\nSHA-256: ${i.sha256}${i.bundle ? "\nThis version stays permanently reserved; only the identical bundle can be restored." : ""}`)) return;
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
      <summary>Firmware images</summary>
      <p>Import a signed ESP32-C3 firmware bundle (.zip, up to 3 MiB). Importing never starts an update.</p>
      <form
        id="firmware-upload"
        onSubmit={async (e) => {
          e.preventDefault();
          const form = e.currentTarget;
          setBusy(true);
          report("Validating…");
          try {
            const { version, sha256 } = await uploadBundle(new FormData(form).get("image") as File);
            report(`Verified firmware ${version} in library. SHA-256: ${sha256}`);
            form.reset();
            refresh();
          } catch (error) {
            report(`Upload failed: ${message(error)}`);
          } finally {
            setBusy(false);
          }
        }}
      >
        <input aria-label="Signed firmware bundle" type="file" name="image" accept=".zip" required />
        <Button type="submit" variant="default" disabled={busy}>
          Validate and upload
        </Button>
      </form>
      <p id="firmware-result" role="status">
        {status}
      </p>
      <ul id="firmware-images">
        {error ? (
          <li>{error}</li>
        ) : images.length ? (
          images.map((i) => (
            <li key={i.sha256}>
              Firmware {i.version} · {i.size.toLocaleString("en-US")} bytes · Signature verified on upload
              {i.bundle ? ` · Complete USB bundle · Source ${i.source_commit}` : " · Legacy image · Network updates only"}
              <code>SHA-256: {i.sha256}</code>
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
  const [error, report] = useState("");
  const available = targets.filter(eligible).map((t) => t.mac);
  const checked = available.filter((mac) => selected.includes(mac));
  if (checked.length !== selected.length) set(checked);
  function start(list: string[]) {
    if (!confirm(`Freeze this selection of ${list.length} remaining stands?`)) return;
    void act("rollout/start", { id, targets: list }, "Selection failed");
  }
  return (
    <div id="rollout-selection">
      <p>
        Choose the remaining stands for this rollout. The selection is fixed when started; later arrivals are
        not added.
      </p>
      <Button id="rollout-select-all" onClick={() => set(available)}>
        Select all eligible
      </Button>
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
      {error && !checked.length && <p role="alert">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <Button
          id="rollout-start"
          variant="default"
          onClick={() =>
            checked.length
              ? start(checked)
              : report("Select at least one stand, or finish with the first stand only.")
          }
        >
          Start selected stands
        </Button>
        <Button id="rollout-finish" onClick={() => start([])}>
          Finish with first stand only
        </Button>
      </div>
    </div>
  );
}
function Queue({ r, targets, act }: { r: Rollout; targets: Target[]; act: Action }) {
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
      <h3 className="section">Firmware rollout</h3>
      <p id="rollout-status" role="status">
        Rollout {r.id} · SHA-256 {r.sha256} · {stateLabel(r.state)}
        {r.reason && ` · ${r.reason}`}
      </p>
      {r.state === "choosing" && <Selection id={r.id} targets={targets} act={act} />}
      <ol id="rollout-queue">
        {r.targets.map((t) => (
          <li key={t.position}>
            Stand {t.number} · {t.name} · {targetLabel(t)}
            {t.offset != null && ` · ${t.offset} / ${t.size} bytes`}
            {t.error && ` · ${t.error}`}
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
    </section>
  );
}
function History({ data }: { data?: Status }) {
  return (
    <>
      <div id="rollout-history-list">
        {data?.history.map((entry) => {
          const outcomes = entry.targets
            .map((t) => {
              const attempts = t.attempts.map(
                (a) =>
                  `attempt ${a.id}: ${queueAttemptLabel(a.state)}${a.error ? ` (${a.error})` : ""}${a.verification ? ` · ${a.verification.replace("_", " ")}: ${a.note}` : ""}`,
              );
              return `Stand ${t.number}: ${targetLabel(t)}${attempts.length ? ` [${attempts.join(", ")}]` : ""}`;
            })
            .join(" · ");
          return (
            <p key={entry.id}>
              Rollout {entry.id} · {entry.first.version} · SHA-256 {entry.sha256} · first Stand{" "}
              {entry.first.number}: {stateLabel(entry.first.state)} · {stateLabel(entry.state)}
              {outcomes && ` · ${outcomes}`}
            </p>
          );
        })}
      </div>
      <div id="isolation-history">
        {data?.isolation_history.map((r) => (
          <p key={r.attempt}>
            Stand {r.number} · attempt {r.attempt} · SHA-256 {r.sha256} · {r.verification.replace("_", " ")} ·{" "}
            {r.note}
          </p>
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
  const sha = rollout?.active
    ? rollout.sha256
    : (images.find((i) => i.sha256 === image)?.sha256 ?? images[0]?.sha256 ?? "");
  const targets = data?.targets ?? [];
  const mac = targets.find((t) => t.mac === stand && eligible(t))?.mac ?? targets.find(eligible)?.mac ?? "";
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
      ? " · Silence does not prove rollback."
      : attempt?.state === "rejected"
        ? " · Recover with a separate eligible signed rollout or USB."
        : "";
  const progress = attempt
    ? `Stand ${attempt.number} · ${attempt.name} · firmware ${attempt.version} · SHA-256 ${attempt.sha256} · ${stateLabel(attempt.state)} · ${attempt.offset} / ${attempt.size} bytes${attempt.error ? ` · ${attempt.error}` : ""}${note}`
    : data
      ? "No update started."
      : "Loading…";
  return (
    <>
      <UsbSetup images={images} refresh={refresh} error={libraryError} />
      <Library images={images} refresh={refresh} error={libraryError} />
      <section id="firmware-updates" aria-label="Firmware updates">
        <h3 className="section">Update one playing stand</h3>
        <p>
          Playback continues during download. The stand reboots after verification; watch its lights and
          approve or reject the exact image below. Older signed builds use the same checks.
        </p>
        <fieldset className="m-0 border-none p-0" disabled={busy}>
          <form
            id="firmware-download"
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
            <label className="w-full">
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
                    {i.version} · {i.sha256}
                  </option>
                ))}
              </select>
            </label>
            <label className="w-full">
              Stand
              <select id="download-stand" required value={mac} onChange={(e) => chooseStand(e.target.value)}>
                {targets.map((t) => (
                  <option key={t.mac} value={t.mac} disabled={checkedImage !== sha || !eligible(t)}>
                    Stand {t.number} · {t.name}
                    {!eligible(t) && " · ineligible"}
                  </option>
                ))}
              </select>
            </label>
            <Button
              variant="default"
              type="submit"
              id="download-start"
              disabled={
                checkedImage !== sha || !!rollout?.active || !!attempt?.file || !mac || !sha || !!statusError || busy
              }
            >
              Start update
            </Button>
            {attempt?.file && ["offered", "downloading", "verified"].includes(attempt.state) && (
              <Button
                type="button"
                id="download-cancel"
                onClick={() => act("download/cancel", { id: attempt.id }, "Withdrawal failed")}
              >
                Withdraw download
              </Button>
            )}
          </form>
          <p id="download-status" role="status">
            {statusError || progress}
          </p>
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
              Does this stand display the correct colors? Approval applies only to this image and rollout.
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
          {rollout && <Queue key={rollout.id} r={rollout} targets={targets.filter((t) => t.mac !== attempt?.mac)} act={act} />}
        </fieldset>
        <details id="rollout-history" onToggle={(e) => showHistory(e.currentTarget.open)}>
          <summary>Firmware rollout history</summary>
          {history && <History data={data} />}
        </details>
        <ul id="download-exclusions">
          {targets
            .filter((t) => !eligible(t))
            .map((t) => (
              <li key={t.mac}>
                Stand {t.number}: {reasons(t)}
              </li>
            ))}
        </ul>
      </section>
    </>
  );
}
