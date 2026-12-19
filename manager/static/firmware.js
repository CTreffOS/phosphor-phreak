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
let activeDownload = null;

library.addEventListener("toggle", refreshImages);

export async function refreshImages() {
  if (!library.open) return;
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

export async function refreshDownload() {
  if (!library.open) return;
  try {
    const status = await get(`${path}/download?sha256=${encodeURIComponent(imageChoice.value)}`);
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
    const a = activeDownload;
    const note = a?.state === "unknown" ? " · Outcome unknown; silence does not prove rollback." :
      a?.state === "rejected" ? " · Lights rejected. Recover with a separate eligible signed rollout or USB." : "";
    downloadStatus.textContent = a ? `Stand ${a.number} · ${a.name} · firmware ${a.version} · SHA-256 ${a.sha256} · ${a.state} · ${a.offset} / ${a.size} bytes${a.error ? ` · ${a.error}` : ""}${note}` : "No update started.";
    cancel.hidden = !a?.file || !["offered", "downloading", "verified"].includes(a.state);
    visual.hidden = a?.state !== "awaiting_visual";
    document.getElementById("download-start").disabled = !!a?.file || !standChoice.value || standChoice.selectedOptions[0]?.disabled || !imageChoice.value;
  } catch (error) {
    downloadStatus.textContent = `Can't load download status: ${error.message}`;
  }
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

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const file = form.querySelector("input").files[0];
  if (file.size > 1966080) {
    result.textContent = "Signed image exceeds the 1,966,080-byte slot.";
    return;
  }
  const button = form.querySelector("button");
  button.disabled = true;
  result.textContent = "Validating…";
  try {
    const image = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result.split(",")[1]);
      reader.onerror = () => reject(reader.error);
      reader.readAsDataURL(file);
    });
    const { version, sha256 } = await post(path, { image });
    result.textContent = `Verified firmware ${version} in library. SHA-256: ${sha256}`;
    form.reset();
    await refreshImages();
  } catch (error) {
    result.textContent = `Upload failed: ${error.message}`;
  } finally {
    button.disabled = false;
  }
});
