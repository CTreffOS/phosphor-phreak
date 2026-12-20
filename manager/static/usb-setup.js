import { get, post } from "./api.js";
import { checkStand, identityRecord, standChoice, testNetwork } from "./usb-stand.js";

const panel = document.getElementById("usb-setup");
const form = document.getElementById("usb-setup-form");
const fields = document.getElementById("usb-setup-fields");
const numberInput = document.getElementById("usb-number");
const replace = document.getElementById("usb-replace");
const ssid = document.getElementById("usb-ssid");
const password = document.getElementById("usb-password");
const status = document.getElementById("usb-setup-status");
const directory = "/static/usb/";
let bundle;
let loading = false;

async function loadBundle() {
  const { version, files } = await get(`${directory}manifest.json`);
  const fileArray = await Promise.all(files.map(async ({ address, name, sha256 }) => {
    const response = await fetch(directory + name, { cache: "no-store" });
    if (!response.ok) throw new Error("Firmware file unavailable.");
    const data = new Uint8Array(await response.arrayBuffer());
    const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", data));
    const hex = Array.from(hash, (byte) => byte.toString(16).padStart(2, "0")).join("");
    if (hex !== sha256) throw new Error("Firmware files changed while loading.");
    return { address, data };
  }));
  const { ESPLoader, Transport } = await import(`${directory}esptool.js`);
  return { version, fileArray, ESPLoader, Transport };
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
    status.textContent = `Firmware ${bundle.version} ready. Plug in one stand.`;
    fields.disabled = false;
  } catch {
    status.textContent = "USB setup files unavailable. Reopen this panel to retry or use the Manager container image.";
  } finally {
    loading = false;
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (fields.disabled || !bundle) return;
  fields.disabled = true;
  let transport, loader, identity;
  let writing = false;
  try {
    const choice = standChoice(numberInput.value, replace.checked);
    const wifi = testNetwork(ssid.value, password.value);
    // The chooser must be called while the submit still has user activation.
    const port = await navigator.serial.requestPort();
    transport = new bundle.Transport(port);
    loader = new bundle.ESPLoader({ transport, baudrate: 460800 });
    status.textContent = "Connecting to the stand…";
    await loader.main();
    await checkStand(loader, bundle.fileArray);
    const macText = (await loader.chip.readMac(loader)).toLowerCase();
    status.textContent = `Registering ${macText} with the Manager…`;
    const mac = macText.replaceAll(":", "");
    const { number, key } = await post("/api/provision", { mac, ...choice });
    identity = identityRecord(number, key, wifi);
    const fileArray = [...bundle.fileArray, { address: 0x11000, data: identity }];
    writing = true;
    await loader.writeFlash({
      fileArray,
      flashMode: "keep", flashFreq: "keep", flashSize: "keep",
      eraseAll: false, compress: true,
      reportProgress: (index, written, total) => {
        status.textContent = `Flashing Stand ${number} · file ${index + 1}/${fileArray.length} (${Math.floor(100 * written / total)}%)`;
      },
    });
    status.textContent = `Verifying Stand ${number}…`;
    for (const { address, data } of fileArray) {
      const readBack = await loader.readFlash(address, data.length);
      if (readBack.length !== data.length || !readBack.every((byte, i) => byte === data[i])) {
        throw new Error(`Flash verification failed at 0x${address.toString(16)}.`);
      }
    }
    form.reset();
    const done = `Stand ${number} flashed. Check the strip and put on the stand number sticker.`;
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
      const help = writing ? "Keep the stand in USB download mode and retry setup."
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
