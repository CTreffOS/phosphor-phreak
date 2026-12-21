import { Button } from "@/components/ui/button";
import { useState } from "react";
import { message } from "./api";
import { uploadBundle, type Image } from "./firmwareApi";
import { loadUsbLibrary, install } from "./usb";
import type { UsbMode } from "./usb-stand";
import { FleetSummary } from "./FleetSummary";

const usbBundle = (image: Image) => image.bundle && image.usb_recovery;
type Props = { images: Image[]; refresh: () => Promise<Image[] | null>; error: string };
const modes = [["auto", "Auto"], ["setup", "Set up"], ["upgrade", "Upgrade"]] as const;
export function UsbSetup({ images, refresh, error }: Props) {
  const [mode, setMode] = useState<UsbMode>("auto");
  const [manualNumber, setManualNumber] = useState(false);
  const [network, setNetwork] = useState(false);
  const [usb, ready] = useState<Awaited<ReturnType<typeof loadUsbLibrary>>>();
  const [selected, choose] = useState("");
  const bundles = images.filter(usbBundle);
  const missing = !bundles.some((i) => i.sha256 === selected);
  const [busy, setBusy] = useState(false);
  const [status, report] = useState("");
  async function open() {
    if (busy) return;
    if (usb) {
      const list = await refresh();
      if (list && !list.some((i) => i.sha256 === selected && usbBundle(i)))
        choose(list.find(usbBundle)?.sha256 ?? "");
      return;
    }
    if (!window.isSecureContext || !navigator.serial) {
      report("USB setup needs Chrome or Edge over HTTPS (or localhost).");
      return;
    }
    setBusy(true);
    report("Loading USB support…");
    try {
      const [library, list] = await Promise.all([loadUsbLibrary(), refresh()]);
      if (!list) return;
      choose(list.find(usbBundle)?.sha256 ?? "");
      ready(library);
      report("USB support ready. Choose a signed firmware bundle and plug in one stand.");
    } catch {
      report("USB flashing library unavailable. Reopen this panel to retry.");
    } finally {
      setBusy(false);
    }
  }
  async function upload(file: File) {
    setBusy(true);
    report("Uploading to the firmware library…");
    try {
      const { sha256, version } = await uploadBundle(file);
      const list = await refresh();
      const image = list?.find((i) => i.sha256 === sha256);
      if (!image) {
        report("Could not find the uploaded bundle in the library.");
        return;
      }
      if (usbBundle(image)) choose(sha256);
      report(usbBundle(image)
        ? `Firmware ${version} is in the library and selected.`
        : `Firmware ${version} is in the library, but can't be installed over USB.`);
    } catch (error) {
      report(`Upload failed: ${message(error)}`);
    } finally {
      setBusy(false);
    }
  }
  return (
    <details
      id="usb-setup"
      onToggle={(e) => {
        if (e.currentTarget.open) void open();
      }}
    >
      <FleetSummary icon="usb" title="USB setup">{busy ? "Busy" : "ESP32-C3"}</FleetSummary>
      <form
        id="usb-setup-form"
        autoComplete="off"
        hidden={!usb}
        onReset={() => {
          setManualNumber(false);
          setNetwork(false);
        }}
        onSubmit={async (e) => {
          e.preventDefault();
          if (busy || !usb || missing || error) return;
          const entry = bundles.find((i) => i.sha256 === selected);
          if (!entry) return;
          setBusy(true);
          try {
            await install(
              usb,
              {
                signed: true,
                sha256: entry.sha256,
                usbRecovery: entry.usb_recovery,
                label: `signed firmware ${entry.version}`,
              },
              e.currentTarget,
              mode,
              report,
            );
          } finally {
            setBusy(false);
          }
        }}
      >
        <fieldset id="usb-setup-fields" disabled={!usb || busy} className="m-0 grid gap-3 border-none p-0">
          <div className="usb-modes" role="radiogroup" aria-label="USB mode">
            {modes.map(([value, name]) => (
              <label key={value}>
                <input
                  type="radio"
                  name="mode"
                  value={value}
                  checked={mode === value}
                  onChange={() => {
                    setMode(value);
                    report("");
                  }}
                />
                {name}
              </label>
            ))}
          </div>
          <p>
            {mode === "auto"
              ? "Connect one stand. Review the proposed setup or upgrade before writing."
              : mode === "setup"
                ? "Register the stand and write a new identity. The stored release stays."
                : "Update only the firmware. Keep the stand number, test network and release."}
          </p>
          <label>
            Signed bundle
            <select id="usb-image" value={selected} onChange={(e) => {
              choose(e.target.value);
              report("");
            }}>
              {missing && <option disabled value={selected}>Choose a signed bundle</option>}
              {bundles.map((i) => (
                <option key={i.sha256} value={i.sha256}>
                  {i.version} signed · SHA-256 {i.sha256.slice(0, 12)}…
                </option>
              ))}
            </select>
          </label>
          {!bundles.length && <p>No complete signed bundles stored. Import a signed firmware bundle (.zip) here or in Firmware images. Legacy image-only records remain available for network updates, not USB installation.</p>}
          <details>
            <summary>Import a signed firmware bundle (.zip)</summary>
            <input
              aria-label="Upload a signed bundle to the library"
              id="usb-upload"
              type="file"
              accept=".zip"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) void upload(file);
                e.target.value = "";
              }}
            />
            <p>USB installation uses the selected signed bundle's own application and matching support files.</p>
            <p>To install a local build with your own key, run <code>python -m firmware.upgrade --help</code>.</p>
          </details>
          <fieldset hidden={mode !== "setup"} disabled={mode !== "setup"} className="m-0 grid gap-2 border-none p-0">
            <label className="usb-option">
              <input type="checkbox" checked={manualNumber} onChange={(e) => setManualNumber(e.target.checked)} />
              Assign a specific stand number
            </label>
            {manualNumber ? (
              <div className="flex items-end gap-3">
                <label>
                  Stand number
                  <input id="usb-number" name="number" required placeholder="1 to 63" inputMode="numeric" maxLength={2} />
                </label>
                <label className="usb-option">
                  <input id="usb-replace" type="checkbox" name="replace" /> Take this number from another stand
                </label>
              </div>
            ) : <p>Keep the current number or use the lowest free one.</p>}
            <label className="usb-option">
              <input type="checkbox" checked={network} onChange={(e) => setNetwork(e.target.checked)} />
              Set a WPA2 test network
            </label>
            {network && (
              <div className="fleet-fields">
                <label>
                  SSID
                  <input id="usb-ssid" name="ssid" required />
                </label>
                <label>
                  Password
                  <input id="usb-password" name="password" type="password" required autoComplete="new-password" />
                </label>
              </div>
            )}
          </fieldset>
          <Button type="submit" variant="default" disabled={missing || !!error}>
            Choose USB port and review
          </Button>
        </fieldset>
      </form>
      <p id="usb-setup-status" role="status">{error || status}</p>
    </details>
  );
}
