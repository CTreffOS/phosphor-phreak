import { get, post } from "./api.js";
import { uploadImage } from "./firmware.js";
import {
  APP, PARTITION_TABLE, identityRecord, inspectStand, setupFiles, standChoice, testNetwork, upgradeFiles, usbPlan,
} from "./usb-stand.js";

const panel = document.getElementById("usb-setup");
const form = document.getElementById("usb-setup-form");
const fields = document.getElementById("usb-setup-fields");
const imageChoice = document.getElementById("usb-image");
const upload = document.getElementById("usb-upload");
const numberInput = document.getElementById("usb-number");
const replace = document.getElementById("usb-replace");
const ssid = document.getElementById("usb-ssid");
const password = document.getElementById("usb-password");
const status = document.getElementById("usb-setup-status");
const directory = "/static/usb/";
const library = "/api/firmware";
const STANDARD = "standard";
const refusals = {
  secured: "This stand is hardware-secured; USB setup can't write to it.",
  layout: "This stand has another partition layout or foreign firmware. Use the USB upgrader (python -m firmware.upgrade).",
  usbRecovery: "This image has no USB recovery. Choose an image that can be installed over USB.",
  unsigned: "This stand runs signed firmware. Choose a signed image.",
  unknown: "The Manager doesn't know this stand. Do a USB setup to give this stand a number: enter one.",
  number: "The Manager has another stand number for this stand. Do a USB setup to give this stand a number: enter one.",
  network: "A USB upgrade keeps the stand's test network. Change it with a USB setup or the stand's setup hotspot, or clear the test network fields.",
};
let bundle;
let images = [];
let loading = false;

async function hex(data) {
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", data));
  return Array.from(hash, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

async function fetchBytes(url, sha256) {
  const response = await fetch(url, { cache: "no-store" });
  if (!response.ok) throw new Error("Firmware file unavailable.");
  const data = new Uint8Array(await response.arrayBuffer());
  if (await hex(data) !== sha256) throw new Error("Firmware files changed while loading.");
  return data;
}

async function loadBundle() {
  const { version, files } = await get(`${directory}manifest.json`);
  const fileArray = await Promise.all(files.map(async ({ address, name, sha256 }) => (
    { address, data: await fetchBytes(directory + name, sha256) }
  )));
  const { ESPLoader, Transport } = await import(`${directory}esptool.js`);
  return { version, fileArray, ESPLoader, Transport };
}

async function refreshUsbImages(select) {
  images = await get(library);
  const standard = new Option(`Standard firmware ${bundle.version} (unsigned)`, STANDARD);
  const options = images.map(({ sha256, version, usb_recovery }) => {
    const option = new Option(
      `${version} signed · SHA-256 ${sha256.slice(0, 12)}…${usb_recovery ? "" : " · network updates only (no USB recovery)"}`,
      sha256,
    );
    option.disabled = !usb_recovery;
    return option;
  });
  imageChoice.replaceChildren(standard, ...options);
  // The library lists the most recently uploaded image first.
  const usable = images.filter(({ usb_recovery }) => usb_recovery).map(({ sha256 }) => sha256);
  imageChoice.value = usable.includes(select) ? select : usable[0] ?? STANDARD;
}

panel.addEventListener("toggle", async () => {
  if (!panel.open || bundle || loading) return;
  if (!window.isSecureContext || !navigator.serial) {
    status.textContent = "USB setup needs Chrome or Edge over HTTPS (or localhost).";
    return;
  }
  loading = true;
  status.textContent = "Loading bundled firmware…";
  try {
    bundle = await loadBundle();
    await refreshUsbImages();
    status.textContent = "Ready. Plug in one stand.";
    fields.disabled = false;
  } catch {
    bundle = undefined;
    status.textContent = "USB setup files unavailable. Reopen this panel to retry or use the Manager container image.";
  } finally {
    loading = false;
  }
});

// A local signed.bin goes into the library first, where the Manager checks it.
upload.addEventListener("change", async () => {
  const [file] = upload.files;
  if (!file) return;
  fields.disabled = true;
  status.textContent = "Uploading to the firmware library…";
  try {
    const { version, sha256 } = await uploadImage(file);
    await refreshUsbImages(sha256);
    const usable = images.find((entry) => entry.sha256 === sha256)?.usb_recovery;
    status.textContent = usable ? `Firmware ${version} is in the library and selected.`
      : `Firmware ${version} is in the library, but can't be installed over USB.`;
  } catch (error) {
    status.textContent = `Upload failed: ${error.message}`;
  } finally {
    upload.value = "";
    fields.disabled = false;
  }
});

function chosenImage() {
  if (imageChoice.value === STANDARD) return { signed: false, usbRecovery: false, label: `standard firmware ${bundle.version}` };
  const entry = images.find(({ sha256 }) => sha256 === imageChoice.value);
  return { signed: true, usbRecovery: entry.usb_recovery, sha256: entry.sha256, label: `signed firmware ${entry.version}` };
}

async function rolloutWarning(mac) {
  try {
    const { rollout } = await get("/api/firmware/download?history=0");
    return rollout?.active && rollout.targets.some((target) => target.mac === mac)
      ? "\n\nThis stand is part of the running firmware rollout." : "";
  } catch {
    return "";
  }
}

async function write(loader, fileArray, progress) {
  await loader.writeFlash({
    fileArray,
    flashMode: "keep", flashFreq: "keep", flashSize: "keep",
    eraseAll: false, compress: true,
    reportProgress: (index, written, total) => progress(index, fileArray.length, Math.floor(100 * written / total)),
  });
  for (const { address, data } of fileArray) {
    const readBack = await loader.readFlash(address, data.length);
    if (readBack.length !== data.length || !readBack.every((byte, i) => byte === data[i])) {
      throw new Error(`Write verification failed at 0x${address.toString(16)}.`);
    }
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (fields.disabled || !bundle) return;
  fields.disabled = true;
  let transport, loader, identity;
  let writing = false;
  try {
    const choice = standChoice(numberInput.value, replace.checked);
    const wifi = testNetwork(ssid.value, password.value);
    const image = chosenImage();
    // The chooser must be called while the submit still has user activation.
    const port = await navigator.serial.requestPort();
    const app = image.signed ? await fetchBytes(`${library}/${image.sha256}`, image.sha256)
      : bundle.fileArray.find(({ address }) => address === APP).data;
    transport = new bundle.Transport(port);
    loader = new bundle.ESPLoader({ transport, baudrate: 460800 });
    status.textContent = "Connecting to the stand…";
    await loader.main();
    const table = bundle.fileArray.find(({ address }) => address === PARTITION_TABLE).data;
    const stand = await inspectStand(loader, table);
    const macText = (await loader.chip.readMac(loader)).toLowerCase();
    const mac = macText.replaceAll(":", "");
    const { stands } = await get("/api/stands");
    const plan = usbPlan(stand, image, choice, stands.find((entry) => entry.mac === mac)?.number ?? null, Boolean(wifi));
    if (plan.refused) throw new Error(refusals[plan.refused]);

    const warning = await rolloutWarning(mac);
    const target = plan.number ? ` as Stand ${plan.number}${plan.replace ? ", taking the number from the stand that has it" : ""}`
      : plan.keeps ? ` as Stand ${plan.keeps} (keeps its number)` : " with the lowest free stand number";
    const preview = plan.mode === "upgrade"
      ? `USB upgrade of Stand ${plan.number} (${macText}) to ${image.label}.\nIts stand number, test network and stored release stay.`
      : `USB setup of ${macText}${target} with ${image.label}.\nA new identity record is written; the stored release stays.`;
    if (!window.confirm(`${preview}${warning}\n\nWrite now?`)) {
      status.textContent = "Nothing written.";
      return;
    }

    let number = plan.number;
    let steps;
    if (plan.mode === "upgrade") {
      steps = upgradeFiles(app, image.sha256, crypto.getRandomValues(new Uint8Array(16)));
    } else {
      status.textContent = `Registering ${macText} with the Manager…`;
      const registered = await post("/api/provision", { mac, ...choice });
      number = registered.number;
      identity = identityRecord(number, registered.key, wifi);
      steps = [setupFiles(bundle.fileArray, app, identity)];
    }
    writing = true;
    for (const fileArray of steps) {
      await write(loader, fileArray, (index, count, percent) => {
        status.textContent = `Writing Stand ${number} · file ${index + 1}/${count} (${percent}%)`;
      });
    }
    form.reset();
    const done = plan.mode === "upgrade"
      ? `Stand ${number} upgraded. Check the strip.`
      : `Stand ${number} set up. Check the strip and put on the stand number sticker.`;
    try {
      await loader.after();
      status.textContent = done;
    } catch {
      status.textContent = `Press Reset on the stand. ${done}`;
    }
  } catch (error) {
    if (error.name === "NotFoundError" && !transport) {
      status.textContent = "No USB port selected.";
    } else {
      const help = writing ? "Keep the stand in USB download mode and retry."
        : "If the stand stays in its bootloader, press Reset.";
      status.textContent = `${error.message} ${help}`;
    }
  } finally {
    identity?.fill(0);
    try {
      if (!writing && loader?.IS_STUB) await loader.after();
    } catch {
      // The port may have gone away; the operator can reset the stand.
    }
    try {
      await transport?.disconnect();
    } catch {
      // A hard reset or unplug can detach the port before disconnect.
    }
    fields.disabled = false;
  }
});
