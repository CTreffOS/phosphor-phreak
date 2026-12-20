const encoder = new TextEncoder();
const APP = 0x20000;
const SECOND_APP = 0x200000;

export function testNetwork(ssid, password) {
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
export function standChoice(numberText, replace) {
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

function crc32(data) {
  let crc = -1;
  for (const byte of data) {
    crc ^= byte;
    for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
  }
  return ~crc >>> 0;
}

// Keep in step with firmware/provision.py and firmware/main/node.c.
export function identityRecord(number, key, wifi) {
  if (!Number.isInteger(number) || number < 1 || number > 63 ||
      typeof key !== "string" || !/^[0-9a-f]{64}$/.test(key)) {
    throw new Error("The Manager did not return a stand number and key.");
  }
  const data = new Uint8Array(4096).fill(0xff);
  const view = new DataView(data.buffer);
  data.set(encoder.encode("PPID"));
  data[4] = 1;
  data[5] = number;
  data.set(key.match(/../g).map((hex) => parseInt(hex, 16)), 6);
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

function erased(data) {
  return data.every((byte) => byte === 0xff);
}

export async function checkStand(loader, fileArray) {
  if (loader.chip.CHIP_NAME !== "ESP32-C3" || await loader.detectFlashSize() !== "4MB") {
    throw new Error("USB setup requires an ESP32-C3 with 4 MB flash.");
  }
  const { parsedFlags, flashCryptCnt } = await loader.getSecurityInfo();
  if (parsedFlags.SECURE_BOOT_EN || parsedFlags.SECURE_DOWNLOAD_ENABLE || flashCryptCnt) {
    throw new Error("USB setup is unavailable on hardware-secured stands.");
  }
  const refuse = "Existing firmware is signed, uses another layout, or is damaged. Use the USB upgrader (python -m firmware.upgrade).";
  const table = fileArray.find(({ address }) => address === 0x8000).data;
  const existing = await loader.readFlash(0x8000, table.length);
  if (!erased(existing) && !existing.every((byte, i) => byte === table[i])) throw new Error(refuse);
  if (!erased(await loader.readFlash(SECOND_APP, 24)) ||
      !erased(await loader.readFlash(0x12000, 4096))) throw new Error(refuse);

  const header = await loader.readFlash(APP, 112);
  if (erased(header)) return;
  // 24-byte image header, 8-byte segment header, then the app descriptor.
  const project = new TextDecoder().decode(header.subarray(80, 112)).split("\0")[0];
  if (header[0] !== 0xe9 || header[1] < 1 || header[1] > 16 || project !== "phosphor_phreak") {
    throw new Error(refuse);
  }
  // Walk the ESP image segment headers to find the sector where a signed
  // application would have its signature block, past the checksum and digest.
  let offset = APP + 24;
  for (let segment = 0; segment < header[1]; segment++) {
    const bytes = await loader.readFlash(offset, 8);
    const length = new DataView(bytes.buffer, bytes.byteOffset, 8).getUint32(4, true);
    offset += 8 + length;
    if (offset >= SECOND_APP) throw new Error(refuse);
  }
  const imageEnd = Math.ceil((offset + 1) / 16) * 16 + (header[23] ? 32 : 0);
  const signature = Math.ceil(imageEnd / 4096) * 4096;
  if (signature < SECOND_APP && (await loader.readFlash(signature, 4))[0] === 0xe7) {
    throw new Error(refuse);
  }
}
