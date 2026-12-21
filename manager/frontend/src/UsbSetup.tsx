import { Button } from "@/components/ui/button";
import { useState } from "react";
import { message } from "./api";
import { uploadImage, type Image } from "./firmwareApi";
import { loadBundle, install } from "./usb";
import type { UsbMode } from "./usb-stand";
import { FleetSummary } from "./FleetSummary";

type Props = { images: Image[]; refresh: () => Promise<Image[] | null>; error: string };
const modes = [["auto", "Auto"], ["setup", "Set up"], ["upgrade", "Upgrade"]] as const;
export function UsbSetup({ images, refresh, error }: Props) {
  const [mode, setMode] = useState<UsbMode>("auto");
  const [manualNumber, setManualNumber] = useState(false);
  const [network, setNetwork] = useState(false);
  const [bundle, ready] = useState<Awaited<ReturnType<typeof loadBundle>>>();
  const [selected, choose] = useState("standard");
  const missing = selected !== "standard" && !images.some((i) => i.sha256 === selected && i.usb_recovery);
  const needsSigned = mode === "upgrade" && selected === "standard";
  const [busy, setBusy] = useState(false);
  const [status, report] = useState("");
  async function open() {
    if (busy) return;
    if (bundle) return refresh();
    if (!window.isSecureContext || !navigator.serial) {
      report("USB setup needs Chrome or Edge over HTTPS (or localhost).");
      return;
    }
    setBusy(true);
    report("Loading bundled firmware…");
    try {
      const [files, list] = await Promise.all([loadBundle(), refresh()]);
      if (!list) return;
      choose(list.find((i) => i.usb_recovery)?.sha256 ?? "standard");
      ready(files);
      report("");
    } catch {
      report("USB setup files unavailable. Reopen this panel to retry or use the Manager container image.");
    } finally {
      setBusy(false);
    }
  }
  async function upload(file: File) {
    setBusy(true);
    report("Uploading to the firmware library…");
    try {
      const { sha256, version } = await uploadImage(file);
      const list = await refresh();
      const image = list?.find((i) => i.sha256 === sha256);
      if (!image) {
        report("Could not find the uploaded image in the library.");
        return;
      }
      if (image.usb_recovery) choose(sha256);
      report(image.usb_recovery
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
        hidden={!bundle}
        onReset={() => {
          setManualNumber(false);
          setNetwork(false);
        }}
        onSubmit={async (e) => {
          e.preventDefault();
          if (busy || !bundle || missing || needsSigned || error) return;
          const entry = images.find((i) => i.sha256 === selected);
          setBusy(true);
          try {
            await install(
              bundle,
              entry
                ? {
                    signed: true,
                    sha256: entry.sha256,
                    usbRecovery: entry.usb_recovery,
                    label: `signed firmware ${entry.version}`,
                  }
                : { signed: false, usbRecovery: false, label: `standard firmware ${bundle.version}` },
              e.currentTarget,
              mode,
              report,
            );
          } finally {
            setBusy(false);
          }
        }}
      >
        <fieldset id="usb-setup-fields" disabled={!bundle || busy} className="m-0 grid gap-3 border-none p-0">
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
            Firmware image
            <select id="usb-image" value={selected} onChange={(e) => {
              choose(e.target.value);
              report("");
            }}>
              {missing && <option disabled value={selected}>Choose another image</option>}
              {bundle && (
                <option disabled={mode === "upgrade"} value="standard">
                  {mode === "upgrade" ? "Choose a signed image" : `Standard firmware ${bundle.version} (unsigned)`}
                </option>
              )}
              {images.map((i) => (
                <option key={i.sha256} value={i.sha256} disabled={!i.usb_recovery}>
                  {i.version} signed · SHA-256 {i.sha256.slice(0, 12)}…
                  {!i.usb_recovery && " · network updates only (no USB recovery)"}
                </option>
              ))}
            </select>
          </label>
          {needsSigned && <p role="alert">Choose or add a signed image with USB recovery.</p>}
          <details>
            <summary>Add a signed image</summary>
            <input
              aria-label="Upload a signed image to the library"
              id="usb-upload"
              type="file"
              accept=".bin"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) void upload(file);
                e.target.value = "";
              }}
            />
            <p>Signed images need USB recovery. Stands running signed firmware require a signed image.</p>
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
          <Button type="submit" variant="default" disabled={missing || needsSigned || !!error}>
            Choose USB port and review
          </Button>
        </fieldset>
      </form>
      <p id="usb-setup-status" role="status">{error || status}</p>
    </details>
  );
}
