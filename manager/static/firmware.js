import { get, post } from "./api.js";

const library = document.getElementById("firmware-library");
const form = document.getElementById("firmware-upload");
const result = document.getElementById("firmware-result");
const list = document.getElementById("firmware-images");
const path = "/api/firmware";
const downloadForm = document.getElementById("firmware-download");
const imageChoice = document.getElementById("download-image");
const standChoice = document.getElementById("download-stand");
const downloadStatus = document.getElementById("download-status");
const exclusions = document.getElementById("download-exclusions");
const cancel = document.getElementById("download-cancel");
const visual = document.getElementById("firmware-visual");
const history = document.getElementById("rollout-history");
let activeDownload = null;
let activeRollout = null;
let selectionId = null;
let isolationTarget = null;
let statusRequest = 0;
const stateLabels = {
  offered: "Offered", verified: "Download verified", rebooting: "Waiting for reboot",
  confirming: "Waiting for confirmation", unknown: "Outcome unknown", awaiting_visual: "Awaiting visual approval",
  approved: "Lights approved", rejected: "Lights rejected", rolled_back: "Returned to previous firmware",
  rebooted: "Unexpected reboot", ineligible: "Stand became ineligible", cancelled: "Download withdrawn",
  withdrawn: "Withdrawn after isolation", choosing: "Awaiting stand selection", running: "Running",
  paused: "Paused", stopped: "Stopped", complete: "Complete", queued: "Queued", active: "In progress",
  skipped: "Skipped (incomplete)", downloading: "Downloading", failed: "Download failed",
};
const stateLabel = state => stateLabels[state];
const queueAttemptLabel = state => state === "approved" ? "Confirmed" : stateLabel(state);
const targetLabel = target => target.state === "skipped" ? stateLabel("skipped") : queueAttemptLabel(target.attempt_state || target.state);

library.addEventListener("toggle", () => {
  if (library.open) refreshImages();
});

export async function refreshImages() {
  try {
    const images = await get(path);
    list.replaceChildren(...images.map(row));
    if (!images.length) list.textContent = "No firmware images stored.";
    const old = imageChoice.value;
    imageChoice.replaceChildren(...images.map(({ sha256, version }) =>
      new Option(`${version} · ${sha256}`, sha256)));
    if (images.some(({ sha256 }) => sha256 === old)) imageChoice.value = old;
    await refreshDownload();
  } catch (error) {
    list.textContent = `Can't load images: ${error.message}`;
  }
}

imageChoice.addEventListener("change", refreshDownload);
history.addEventListener("toggle", () => {
  if (history.open) refreshDownload();
});

export async function refreshDownload() {
  const request = ++statusRequest;
  const load = sha256 => get(`${path}/download?sha256=${encodeURIComponent(sha256)}&history=${history.open ? "1" : "0"}`);
  try {
    const image = activeRollout?.active ? activeRollout.sha256 : imageChoice.value;
    let status = await load(image);
    if (request !== statusRequest) return;
    if (status.rollout?.active && status.rollout.sha256 !== image) {
      status = await load(status.rollout.sha256);
      if (request !== statusRequest) return;
    }
    const old = standChoice.value;
    standChoice.replaceChildren(...status.targets.map(({ mac, number, name, reasons, trial_capable }) => {
      const option = new Option(`Stand ${number} · ${name}${reasons.length || !trial_capable ? " · ineligible" : ""}`, mac);
      option.disabled = reasons.length > 0 || !trial_capable;
      return option;
    }));
    if (status.targets.some(({ mac, reasons, trial_capable }) => mac === old && !reasons.length && trial_capable)) standChoice.value = old;
    exclusions.replaceChildren(...status.targets.filter(({ reasons, trial_capable }) => reasons.length || !trial_capable).map(({ number, reasons, trial_capable }) => {
      const li = document.createElement("li");
      li.textContent = `Stand ${number}: ${reasons.join(" ")}${trial_capable ? "" : " Firmware needs the trial-capable USB upgrade."}`;
      return li;
    }));
    activeDownload = status.attempt;
    activeRollout = status.rollout;
    const a = activeDownload;
    const note = a?.state === "unknown" ? " · Silence does not prove rollback." :
      a?.state === "rejected" ? " · Recover with a separate eligible signed rollout or USB." : "";
    downloadStatus.textContent = a ? `Stand ${a.number} · ${a.name} · firmware ${a.version} · SHA-256 ${a.sha256} · ${stateLabel(a.state)} · ${a.offset} / ${a.size} bytes${a.error ? ` · ${a.error}` : ""}${note}` : "No update started.";
    cancel.hidden = !a?.file || !["offered", "downloading", "verified"].includes(a.state);
    visual.hidden = a?.state !== "awaiting_visual";
    const r = activeRollout;
    const unresolved = r?.targets.find(target => target.attempt_state === "unknown" && target.attempt === a?.id);
    isolationTarget = a?.state === "unknown" ? { attempt: a.id, rollout: unresolved ? r.id : null } : null;
    document.getElementById("firmware-isolation").hidden = !isolationTarget;
    const busy = !!r?.active;
    if (busy) imageChoice.value = r.sha256;
    document.getElementById("download-start").disabled = busy || !!a?.file || !standChoice.value || standChoice.selectedOptions[0]?.disabled || !imageChoice.value;
    imageChoice.disabled = busy;
    renderRollout(r, status.targets);
    if (!history.open) return;
    document.getElementById("rollout-history-list").replaceChildren(...status.history.map(entry => {
      const item = document.createElement("p");
      const outcomes = entry.targets.map(target => {
        const attempts = target.attempts.map(attempt =>
          `attempt ${attempt.id}: ${queueAttemptLabel(attempt.state)}${attempt.error ? ` (${attempt.error})` : ""}${attempt.verification ? ` · ${attempt.verification.replace("_", " ")}: ${attempt.note}` : ""}`);
        return `Stand ${target.number}: ${targetLabel(target)}${attempts.length ? ` [${attempts.join(", ")}]` : ""}`;
      }).join(" · ");
      item.textContent = `Rollout ${entry.id} · ${entry.first.version} · SHA-256 ${entry.sha256} · first Stand ${entry.first.number}: ${stateLabel(entry.first.state)} · ${stateLabel(entry.state)}${outcomes ? ` · ${outcomes}` : ""}`;
      return item;
    }));
    document.getElementById("isolation-history").replaceChildren(...status.isolation_history.map(record => {
      const item = document.createElement("p");
      item.textContent = `Stand ${record.number} · attempt ${record.attempt} · SHA-256 ${record.sha256} · ${record.verification.replace("_", " ")} · ${record.note}`;
      return item;
    }));
  } catch (error) {
    if (request === statusRequest) downloadStatus.textContent = `Can't load download status: ${error.message}`;
  }
}

function renderRollout(r, targets) {
  document.getElementById("firmware-rollout").hidden = !r;
  if (!r) return;
  document.getElementById("rollout-status").textContent = `Rollout ${r.id} · SHA-256 ${r.sha256} · ${stateLabel(r.state)}${r.reason ? ` · ${r.reason}` : ""}`;
  const choosing = r.state === "choosing";
  document.getElementById("rollout-selection").hidden = !choosing;
  for (const action of ["pause", "resume", "stop"]) {
    document.getElementById(`rollout-${action}`).hidden = action === "pause" ? r.state !== "running" :
      action === "resume" ? r.state !== "paused" : !r.active;
  }
  const choices = document.getElementById("rollout-choices");
  if (choosing) {
    const selected = selectionId === r.id ? new Set([...choices.querySelectorAll("input:checked")].map(input => input.value)) : new Set();
    selectionId = r.id;
    choices.replaceChildren(...targets.filter(target => target.mac !== activeDownload?.mac).map(target => {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = target.mac;
      input.disabled = !!target.reasons.length || !target.trial_capable;
      input.checked = !input.disabled && selected.has(target.mac);
      label.append(input, ` Stand ${target.number} · ${target.name}${input.disabled ? ` · ${target.reasons.join(" ")}${target.trial_capable ? "" : " Firmware needs the trial-capable USB upgrade."}` : ""}`);
      return label;
    }));
  }
  document.getElementById("rollout-queue").replaceChildren(...r.targets.map(target => {
    const li = document.createElement("li");
    const progress = target.offset == null ? "" : ` · ${target.offset} / ${target.size} bytes`;
    li.textContent = `Stand ${target.number} · ${target.name} · ${targetLabel(target)}${progress}${target.error ? ` · ${target.error}` : ""}`;
    if (r.recovery?.position === target.position) {
      for (const action of r.recovery.can_retry ? ["retry", "skip"] : ["skip"]) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = `${action === "retry" ? "Retry" : "Skip"} Stand ${target.number}`;
        button.addEventListener("click", async () => {
          if (!confirm(`${action === "retry" ? "Retry" : "Skip"} Stand ${target.number}? Resume separately to continue.`)) return;
          try { await post(`${path}/rollout/control`, { id: r.id, action, position: target.position, attempt: target.attempt }); await refreshDownload(); }
          catch (error) { document.getElementById("rollout-status").textContent = `Recovery failed: ${error.message}`; }
        });
        li.append(" ", button);
      }
    }
    return li;
  }));
}

document.getElementById("firmware-isolation").addEventListener("submit", async event => {
  event.preventDefault();
  const target = isolationTarget;
  if (!target || !confirm("Have you personally verified this stand is powered off or isolated? Its unresolved attempt will be withdrawn.")) return;
  const verification = document.getElementById("isolation-kind").value;
  const note = document.getElementById("isolation-note").value;
  try {
    if (target.rollout) await post(`${path}/rollout/control`, { id: target.rollout, action: "isolate", attempt: target.attempt, verification, note });
    else await post(`${path}/download/isolate`, { id: target.attempt, verification, note });
    event.target.reset();
    await refreshDownload();
  } catch (error) { downloadStatus.textContent = `Verification not recorded: ${error.message}`; }
});

document.getElementById("rollout-select-all").addEventListener("click", () => {
  document.querySelectorAll("#rollout-choices input:not(:disabled)").forEach(input => { input.checked = true; });
});

for (const [id, all] of [["rollout-start", true], ["rollout-finish", false]]) {
  document.getElementById(id).addEventListener("click", async () => {
    const targets = all ? [...document.querySelectorAll("#rollout-choices input:checked")].map(input => input.value) : [];
    if (all && !targets.length) { document.getElementById("rollout-status").textContent = "Select at least one stand, or finish with the first stand only."; return; }
    if (!confirm(`Freeze this selection of ${targets.length} remaining stands?`)) return;
    try { await post(`${path}/rollout/start`, { id: activeRollout.id, targets }); await refreshDownload(); }
    catch (error) { document.getElementById("rollout-status").textContent = `Selection failed: ${error.message}`; }
  });
}

for (const action of ["pause", "resume", "stop"]) {
  document.getElementById(`rollout-${action}`).addEventListener("click", async () => {
    if (action === "stop" && !confirm("Stop this rollout and withdraw unswitched work?")) return;
    try { await post(`${path}/rollout/control`, { id: activeRollout.id, action }); await refreshDownload(); }
    catch (error) { document.getElementById("rollout-status").textContent = `Action failed: ${error.message}`; }
  });
}

downloadForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!confirm("Update this playing stand? It will reboot after download. The selected image may be an older build; downgrades use the same safeguards.")) return;
  try {
    await post(`${path}/download`, { mac: standChoice.value, sha256: imageChoice.value });
    await refreshDownload();
  } catch (error) { downloadStatus.textContent = `Download not started: ${error.message}`; }
});

for (const [id, approved] of [["firmware-approve", true], ["firmware-reject", false]]) {
  document.getElementById(id).addEventListener("click", async () => {
    const a = activeDownload;
    if (!a || a.state !== "awaiting_visual") return;
    if (!confirm(`${approved ? "Approve" : "Reject"} the lights on Stand ${a.number} for firmware ${a.version}?\nSHA-256: ${a.sha256}`)) return;
    try {
      await post(`${path}/visual`, { id: a.id, sha256: a.sha256, approved });
      await refreshDownload();
    } catch (error) { downloadStatus.textContent = `Visual decision failed: ${error.message}`; }
  });
}

cancel.addEventListener("click", async () => {
  if (!activeDownload) return;
  try {
    await post(`${path}/download/cancel`, { id: activeDownload.id });
    await refreshDownload();
  } catch (error) { downloadStatus.textContent = `Withdrawal failed: ${error.message}`; }
});

function row({ version, size, sha256 }) {
  const item = document.createElement("li");
  const hash = document.createElement("code");
  hash.textContent = `SHA-256: ${sha256}`;
  const remove = document.createElement("button");
  remove.textContent = "Delete image";
  remove.addEventListener("click", async () => {
    if (!confirm(`Delete firmware ${version} from the library?\nSHA-256: ${sha256}`)) return;
    remove.disabled = true;
    try {
      await post(`${path}/${sha256}/delete`);
      result.textContent = `Deleted firmware ${version}.`;
      await refreshImages();
    } catch (error) {
      result.textContent = `Delete failed: ${error.message}`;
      remove.disabled = false;
    }
  });
  item.append(`Firmware ${version} · ${size.toLocaleString("en-US")} bytes · Signature verified on upload`, hash, remove);
  return item;
}

// Add a signed image file to the library, where the Manager validates it.
// Resolves to { sha256, version, size }; also used by the USB setup panel.
export async function uploadImage(file) {
  if (file.size > 1966080) throw new Error("Signed image exceeds the 1,966,080-byte slot.");
  const image = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",")[1]);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
  const identity = await post(path, { image });
  await refreshImages();
  return identity;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const file = form.querySelector("input").files[0];
  const button = form.querySelector("button");
  button.disabled = true;
  result.textContent = "Validating…";
  try {
    const { version, sha256 } = await uploadImage(file);
    result.textContent = `Verified firmware ${version} in library. SHA-256: ${sha256}`;
    form.reset();
  } catch (error) {
    result.textContent = `Upload failed: ${error.message}`;
  } finally {
    button.disabled = false;
  }
});
