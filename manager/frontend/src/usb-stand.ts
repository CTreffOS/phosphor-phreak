import type { ESPLoader } from "esptool-js";
import type { Rollout } from "./firmwareApi";
export type FlashFile = { address: number; data: Uint8Array };
type Choice = { number?: number; replace?: boolean };
export type UsbMode = "auto" | "setup" | "upgrade";
type Plan =
  | { refused: "secured" | "layout" | "usbRecovery" | "unsigned" | "unknown" | "number" | "network" | "needsSetup" | "needsNumber" }
  | { mode: "upgrade"; number: number; replace?: never; keeps?: never }
  | ({ mode: "setup"; keeps?: number } & Choice);
type Inspection = {
  secured: boolean;
  layout: "foreign" | "ours" | "blank";
  signed: boolean;
  number: number | null;
};
const encoder = new TextEncoder();
export const APP = 0x20000;
const SECOND_APP = 0x200000;
const OTA_DATA = 0xf000;
const RECOVERY_MARKER = 0x12000;
export const PARTITION_TABLE = 0x8000;
const IDENTITY = 0x11000;

export function rolloutWarning(mac: string, rollout: Rollout | null | undefined) {
  if (rollout === undefined) return "\n\nCould not check whether this stand is part of a running firmware rollout.";
  if (!rollout?.active) return "";
  return rollout.first.mac === mac || rollout.targets.some((target) => target.mac === mac)
    ? "\n\nThis stand is part of the running firmware rollout."
    : "";
}

export function testNetwork(ssid: string, password: string) {
  if (!ssid && !password) return null;
  const name = encoder.encode(ssid);
  const secret = encoder.encode(password);
  if (name.length < 1 || name.length > 32 || name.includes(0)) {
    throw new Error("The SSID must be 1–32 UTF-8 bytes without NUL.");
  }
  if (secret.length < 8 || secret.length > 63 || secret.includes(0)) {
    throw new Error("The WPA2 password must be 8–63 UTF-8 bytes without NUL.");
  }
  return { name, secret };
}

// The provisioning request's number and replace, as firmware/provision.py
// sends them for --number and --replace.
export function standChoice(numberText: string, replace: boolean): Choice {
  const text = numberText.trim();
  if (!text) {
    if (replace) throw new Error("Enter the stand number to take over.");
    return {};
  }
  const number = Number(text);
  if (!/^[0-9]+$/.test(text) || number < 1 || number > 63) {
    throw new Error("The stand number must be a whole number from 1 to 63.");
  }
  return replace ? { number, replace: true } : { number };
}

function crc32(data: Uint8Array) {
  let crc = -1;
  for (const byte of data) {
    crc ^= byte;
    for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
  }
  return ~crc >>> 0;
}

// Keep in step with firmware/provision.py and firmware/main/node.c.
export function identityRecord(number: number, key: string, wifi: ReturnType<typeof testNetwork>) {
  if (
    !Number.isInteger(number) ||
    number < 1 ||
    number > 63 ||
    typeof key !== "string" ||
    !/^[0-9a-f]{64}$/.test(key)
  ) {
    throw new Error("The Manager did not return a stand number and key.");
  }
  const data = new Uint8Array(4096).fill(0xff);
  const view = new DataView(data.buffer);
  data.set(encoder.encode("PPID"));
  data[4] = 1;
  data[5] = number;
  data.set(
    key.match(/../g)!.map((hex) => parseInt(hex, 16)),
    6,
  );
  view.setUint32(38, crc32(data.subarray(0, 38)), true);
  if (wifi) {
    data.fill(0, 64, 172);
    data.set(encoder.encode("PPW1"), 64);
    data.set(wifi.name, 68);
    data.set(wifi.secret, 101);
    crypto.getRandomValues(data.subarray(165, 172));
    view.setUint32(172, crc32(data.subarray(64, 172)), true);
  }
  return data;
}

// What a stand gets, from what is on it (inspectStand), the chosen image,
// the entered number (standChoice) and the number the Manager holds for its
// MAC. A USB upgrade keeps the identity record and needs a signed image the
// stand can recover with; anything else is a USB setup (GLOSSARY.md).
export function usbPlan(
  stand: Inspection,
  image: { signed: boolean; usbRecovery: boolean },
  choice: Choice,
  managerNumber: number | null,
  network: boolean,
  mode: UsbMode = "auto",
): Plan {
  if (stand.secured) return { refused: "secured" };
  if (stand.layout === "foreign") return { refused: "layout" };
  if (image.signed && !image.usbRecovery) return { refused: "usbRecovery" };
  // Unsigned firmware would silently turn off signature checks on updates.
  if (stand.signed && !image.signed) return { refused: "unsigned" };
  if (stand.layout === "ours" && stand.number !== null && image.signed && choice.number === undefined) {
    if (mode === "setup") return { refused: "needsNumber" };
    if (managerNumber === null) return { refused: "unknown" };
    if (managerNumber !== stand.number) return { refused: "number" };
    // The test network lives in the identity record, which an upgrade keeps.
    if (network) return { refused: "network" };
    return { mode: "upgrade", number: stand.number };
  }
  if (mode === "upgrade") return { refused: "needsSetup" };
  if (choice.number === undefined && managerNumber !== null) return { mode: "setup", keeps: managerNumber };
  return { mode: "setup", ...choice };
}

// The stand number in an identity record, or null if it is blank or damaged.
export function readIdentity(data: Uint8Array) {
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  const magic = new TextDecoder().decode(data.subarray(0, 4));
  if (
    data.length < 42 ||
    magic !== "PPID" ||
    data[4] !== 1 ||
    view.getUint32(38, true) !== crc32(data.subarray(0, 38))
  )
    return null;
  return data[5] >= 1 && data[5] <= 63 ? data[5] : null;
}

// A USB upgrade's writes, as firmware/upgrade.py makes them: first the
// recovery marker the signed image consumes, then (in a second write) both
// boot selectors cleared and the app in ota_0. Identity and NVS stay.
export function upgradeFiles(image: Uint8Array, sha256: string, nonce: Uint8Array) {
  const marker = new Uint8Array(4 + 64 + nonce.length);
  marker.set(encoder.encode("PPR4"));
  marker.set(encoder.encode(sha256), 4);
  marker.set(nonce, 68);
  return [
    [{ address: RECOVERY_MARKER, data: marker }],
    [
      { address: OTA_DATA, data: new Uint8Array(8192).fill(0xff) },
      { address: APP, data: image },
    ],
  ];
}

function erased(data: Uint8Array) {
  return data.every((byte) => byte === 0xff);
}

// What is on the stand, for usbPlan. Throws only for hardware USB setup
// cannot use at all. "ours" is this project's partition table; its app may be
// missing. A signed stand may run ota_1 after a network update.
export async function inspectStand(loader: ESPLoader, table: Uint8Array) {
  if (loader.chip.CHIP_NAME !== "ESP32-C3" || (await loader.detectFlashSize()) !== "4MB") {
    throw new Error("USB setup needs an ESP32-C3 with 4 MB flash.");
  }
  const { parsedFlags, flashCryptCnt } = await loader.getSecurityInfo();
  const secured = Boolean(parsedFlags.SECURE_BOOT_EN || parsedFlags.SECURE_DOWNLOAD_ENABLE || flashCryptCnt);
  const stand: Inspection = { secured, layout: "foreign", signed: false, number: null };
  if (secured) return stand;

  const existing = await loader.readFlash(PARTITION_TABLE, table.length);
  const header = await loader.readFlash(APP, 112);
  if (erased(existing)) {
    if (erased(header)) stand.layout = "blank";
    return stand;
  }
  if (!existing.every((byte, i) => byte === table[i])) return stand;
  stand.number = readIdentity(await loader.readFlash(IDENTITY, 64));
  // Only signed firmware updates over the network, so anything in ota_1 means
  // the stand ran signed firmware, even if ota_0 is blank, damaged or older.
  const ranSigned = !erased(await loader.readFlash(SECOND_APP, 24));
  if (erased(header)) {
    stand.layout = "ours";
    stand.signed = ranSigned;
    return stand;
  }
  // 24-byte image header, 8-byte segment header, then the app descriptor.
  const project = new TextDecoder().decode(header.subarray(80, 112)).split("\0")[0];
  if (header[0] !== 0xe9 || header[1] < 1 || header[1] > 16 || project !== "phosphor_phreak") return stand;
  // Walk the ESP image segment headers to find the sector where a signed
  // application has its signature block, past the checksum and digest.
  let offset = APP + 24;
  for (let segment = 0; segment < header[1]; segment++) {
    const bytes = await loader.readFlash(offset, 8);
    const length = new DataView(bytes.buffer, bytes.byteOffset, 8).getUint32(4, true);
    offset += 8 + length;
    if (offset >= SECOND_APP) return stand;
  }
  const imageEnd = Math.ceil((offset + 1) / 16) * 16 + (header[23] ? 32 : 0);
  const signature = Math.ceil(imageEnd / 4096) * 4096;
  stand.layout = "ours";
  stand.signed = ranSigned || (signature < SECOND_APP && (await loader.readFlash(signature, 4))[0] === 0xe7);
  return stand;
}

// A USB setup's writes: the standard bundle (bootloader, partition table,
// boot selector, app), the chosen app in its place, the identity record, and
// a cleared recovery marker so a signed app never finds a stale one.
export function setupFiles(bundleFiles: FlashFile[], app: Uint8Array, identity: Uint8Array) {
  return [
    ...bundleFiles.map((file) => (file.address === APP ? { address: APP, data: app } : file)),
    { address: IDENTITY, data: identity },
    { address: RECOVERY_MARKER, data: new Uint8Array(4096).fill(0xff) },
  ].sort((a, b) => a.address - b.address);
}
