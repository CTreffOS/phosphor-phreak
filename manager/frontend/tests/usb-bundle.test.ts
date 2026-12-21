import assert from "node:assert/strict";
import test from "node:test";
import { loadBundle } from "../src/usb.ts";
import { setupFiles, upgradeFiles } from "../src/usb-stand.ts";

test("USB setup and upgrade use the selected bundle's matching files", async (t) => {
  const first = new Uint8Array([1, 2]);
  const second = new Uint8Array([3, 4]);
  const hash = async (data: Uint8Array<ArrayBuffer>) =>
    Buffer.from(await crypto.subtle.digest("SHA-256", data)).toString("hex");
  const sha = await hash(second);
  const supportSha = await hash(first);
  const root = `/api/firmware/${sha}/bundle/`;
  const requests: string[] = [];
  t.mock.method(globalThis, "fetch", async (url: string) => {
    requests.push(url);
    if (url === root + "manifest.json") return Response.json({
      version: "1.2.3",
      source_commit: "a".repeat(40),
      files: [
        { role: "bootloader", name: "bootloader.bin", address: 0, size: 2, sha256: supportSha },
        { role: "partition_table", name: "partition-table.bin", address: 0x8000, size: 2, sha256: supportSha },
        { role: "ota_data", name: "ota-data.bin", address: 0xf000, size: 2, sha256: supportSha },
        { role: "application", name: "application.bin", address: 0x20000, size: 2, sha256: sha },
      ],
    });
    return new Response(url === root + "application.bin" ? second : first);
  });
  const bundle = await loadBundle(sha);
  assert.equal(bundle.version, "1.2.3");
  assert.deepEqual(requests, [
    root + "manifest.json", root + "bootloader.bin", root + "partition-table.bin",
    root + "ota-data.bin", root + "application.bin",
  ]);
  const app = bundle.fileArray.find(({ address }) => address === 0x20000)!.data;
  const setup = setupFiles(bundle.fileArray, new Uint8Array([9]));
  assert.deepEqual(setup.map(({ address }) => address), [0, 0x8000, 0xf000, 0x11000, 0x12000, 0x20000]);
  assert.deepEqual(setup[0].data, first);
  assert.deepEqual(setup[3].data, new Uint8Array([9]));
  assert.deepEqual(setup[5].data, second);
  const upgrade = upgradeFiles(app, sha, new Uint8Array(16));
  assert.deepEqual(upgrade.map((step) => step.map(({ address }) => address)), [[0x12000], [0xf000, 0x20000]]);
  assert.equal(new TextDecoder().decode(upgrade[0][0].data.subarray(0, 68)), "PPR4" + sha);
  assert.deepEqual(upgrade[1][1].data, second);
});
