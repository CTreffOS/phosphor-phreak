import { get, post } from "./api.ts";
import type { Status } from "./firmwareApi";
import type { Inventory } from "./model";
import {
  APP,
  PARTITION_TABLE,
  identityRecord,
  inspectStand,
  rolloutWarning,
  setupFiles,
  standChoice,
  testNetwork,
  upgradeFiles,
  usbPlan,
  type UsbMode,
} from "./usb-stand.ts";

import type { FlashFile } from "./usb-stand.ts";
import type { ESPLoader, Transport } from "esptool-js";
type Bundle = {
  version: string;
  fileArray: FlashFile[];
};
type UsbLibrary = { ESPLoader: typeof ESPLoader; Transport: typeof Transport };
type ImageChoice = { signed: true; usbRecovery: boolean; label: string; sha256: string };
const directory = "/static/usb/";
const library = "/api/firmware";

const refusals = {
  needsSetup: "This stand needs USB setup. Select Set up and check the stand number.",
  needsNumber: "Enter a stand number to set up this registered stand, or select Upgrade to keep its identity.",
  secured: "This stand is hardware-secured; USB setup can't write to it.",
  layout:
    "This stand has another partition layout or foreign firmware. Both browser and offline upgrades require a matching layout. See docs/rettung.md before recovery. Stand data may be lost.",
  usbRecovery: "This image has no USB recovery. Choose an image that can be installed over USB.",
  unsigned: "This stand runs signed firmware. Choose a signed image.",
  unknown: "The Manager doesn't know this stand. Do a USB setup to give this stand a number: enter one.",
  number:
    "The Manager has another stand number for this stand. Do a USB setup to give this stand a number: enter one.",
  network:
    "A USB upgrade keeps the stand's test network. Change it with a USB setup or the stand's setup hotspot, or clear the test network fields.",
};
async function hex(data: Uint8Array<ArrayBuffer>) {
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", data));
  return Array.from(hash, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

async function fetchBytes(url: string, sha256: string) {
  const response = await fetch(url, { cache: "no-store" });
  if (!response.ok) throw new Error("Firmware file unavailable.");
  const data = new Uint8Array(await response.arrayBuffer());
  if ((await hex(data)) !== sha256) throw new Error("Firmware files changed while loading.");
  return data;
}

export async function loadBundle(sha: string): Promise<Bundle> {
  const root = `${library}/${sha}/bundle/`;
  const { version, files } = await get<{
    version: string;
    files: { name: string; address: number; size: number; sha256: string }[];
  }>(`${root}manifest.json`);
  if (files.find(({ address }) => address === APP)?.sha256 !== sha) {
    throw new Error("Firmware bundle does not match the selected application.");
  }
  const fileArray = await Promise.all(
    files.map(async ({ address, name, size, sha256 }) => {
      const data = await fetchBytes(root + encodeURIComponent(name), sha256);
      if (data.length !== size) throw new Error("Firmware file size changed while loading.");
      return { address, data };
    }),
  );
  return { version, fileArray };
}

export async function loadUsbLibrary(): Promise<UsbLibrary> {
  return import(/* @vite-ignore */ `${directory}esptool.js`);
}

async function write(
  loader: ESPLoader,
  fileArray: FlashFile[],
  progress: (index: number, count: number, percent: number) => void,
) {
  await loader.writeFlash({
    fileArray,
    flashMode: "keep",
    flashFreq: "keep",
    flashSize: "keep",
    eraseAll: false,
    compress: true,
    reportProgress: (index, written, total) =>
      progress(index, fileArray.length, Math.floor((100 * written) / total)),
  });
  for (const { address, data } of fileArray) {
    const readBack = await loader.readFlash(address, data.length);
    if (readBack.length !== data.length || !readBack.every((byte, i) => byte === data[i])) {
      throw new Error(`Write verification failed at 0x${address.toString(16)}.`);
    }
  }
}

export async function install(
  usb: UsbLibrary,
  image: ImageChoice,
  form: HTMLFormElement,
  mode: UsbMode,
  status: (text: string) => void,
) {
  const data = new FormData(form);
  let transport, loader, identity;
  let writing = false;
  try {
    const choice = standChoice(String(data.get("number") ?? ""), data.has("replace"));
    const wifi = testNetwork(String(data.get("ssid") ?? ""), String(data.get("password") ?? ""));

    // The chooser must be called while the submit still has user activation.
    const port = await navigator.serial.requestPort();
    status("Loading the selected firmware bundle…");
    const bundle = await loadBundle(image.sha256);
    const app = bundle.fileArray.find(({ address }) => address === APP)!.data;
    transport = new usb.Transport(port);
    loader = new usb.ESPLoader({ transport, baudrate: 460800 });
    status("Connecting to the stand…");
    await loader.main();
    const table = bundle.fileArray.find(({ address }) => address === PARTITION_TABLE)!.data;
    const stand = await inspectStand(loader, table);
    const macText = (await loader.chip.readMac(loader)).toLowerCase();
    const mac = macText.replaceAll(":", "");
    const { stands } = await get<Inventory>("/api/stands");
    const plan = usbPlan(
      stand,
      image,
      choice,
      stands.find((entry) => entry.mac === mac)?.number ?? null,
      Boolean(wifi),
      mode,
    );
    if ("refused" in plan) throw new Error(refusals[plan.refused]);

    const download = await get<Status>("/api/firmware/download?history=0").catch(() => undefined);
    const warning = rolloutWarning(mac, download?.rollout);
    const upgrade = plan.mode === "upgrade";
    const target = plan.number
      ? ` as Stand ${plan.number}${plan.replace ? ", taking the number from the stand that has it" : ""}`
      : plan.keeps
        ? ` as Stand ${plan.keeps} (keeps its number)`
        : " with the lowest free stand number";
    const preview =
      upgrade
        ? `USB upgrade of Stand ${plan.number} (${macText}) to ${image.label}.\nIts stand number, test network and stored release stay.`
        : `USB setup of ${macText}${target} with ${image.label}.\nA new identity record is written; the stored release stays.`;
    if (!window.confirm(`${preview}${warning}\n\nWrite now?`)) {
      status("Nothing written.");
      return;
    }

    let number = plan.number;
    let steps;
    if (upgrade) {
      if (!image.signed) throw new Error(refusals.unsigned);
      steps = upgradeFiles(app, image.sha256, crypto.getRandomValues(new Uint8Array(16)));
    } else {
      status(`Registering ${macText} with the Manager…`);
      const registered = await post<{ number: number; key: string }>("/api/provision", { mac, ...choice });
      number = registered.number;
      identity = identityRecord(number, registered.key, wifi);
      steps = [setupFiles(bundle.fileArray, identity)];
    }
    writing = true;
    for (const fileArray of steps) {
      await write(loader, fileArray, (index, count, percent) => {
        status(`Writing Stand ${number} · file ${index + 1}/${count} (${percent}%)`);
      });
    }
    form.reset();
    const done =
      upgrade
        ? `Stand ${number} upgraded. Check the strip.`
        : `Stand ${number} set up. Check the strip and put on the stand number sticker.`;
    try {
      await loader.after();
      status(done);
    } catch {
      status(`Press Reset on the stand. ${done}`);
    }
  } catch (reason) {
    const error = reason instanceof Error ? reason : new Error(String(reason));
    if (error.name === "NotFoundError" && !transport) {
      status("No USB port selected.");
    } else {
      const help = writing
        ? "Keep the stand in USB download mode and retry."
        : "If the stand stays in its bootloader, press Reset.";
      status(`${error.message} ${help}`);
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
  }
}
