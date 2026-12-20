import { Button } from "@/components/ui/button";
import { useState } from "react";
import { message } from "./api";
import { uploadImage, type Image } from "./firmwareApi";
import { loadBundle, install } from "./usb";

type Props = { images: Image[]; refresh: () => Promise<Image[] | null>; error: string };
export function UsbSetup({ images, refresh, error }: Props) {
  const [bundle, ready] = useState<Awaited<ReturnType<typeof loadBundle>>>();
  const [selected, choose] = useState("standard");
  const missing = selected !== "standard" && !images.some((i) => i.sha256 === selected && i.usb_recovery);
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
      report("Ready. Plug in one stand.");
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
      <summary>USB setup</summary>
      <p>
        Install firmware on one ESP32-C3 stand over USB. A set-up stand that gets a signed image keeps its
        stand number, test network and stored release (USB upgrade); otherwise the stand is set up and
        registered (USB setup). The mode is shown before anything is written.
      </p>
      <p>
        The browser writes the image the Manager supplies. To check a signed image against your own public key
        instead, use the USB upgrader (<code>python -m firmware.upgrade</code>).
      </p>
      <form
        id="usb-setup-form"
        autoComplete="off"
        onSubmit={async (e) => {
          e.preventDefault();
          if (busy || !bundle || missing || error) return;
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
              report,
            );
          } finally {
            setBusy(false);
          }
        }}
      >
        <fieldset id="usb-setup-fields" disabled={!bundle || busy} className="grid gap-3">
          <fieldset>
            <legend>Firmware</legend>
            <label>
              Image
              <select id="usb-image" value={selected} onChange={(e) => choose(e.target.value)}>
                {missing && <option disabled value={selected}>Choose another image</option>}
                {bundle && <option value="standard">Standard firmware {bundle.version} (unsigned)</option>}
                {images.map((i) => (
                  <option key={i.sha256} value={i.sha256} disabled={!i.usb_recovery}>
                    {i.version} signed · SHA-256 {i.sha256.slice(0, 12)}…
                    {!i.usb_recovery && " · network updates only (no USB recovery)"}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Or add a signed image to the library
              <input
                id="usb-upload"
                type="file"
                accept=".bin"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) void upload(file);
                  e.target.value = "";
                }}
              />
            </label>
            <p>
              Only signed images with USB recovery can be installed. A stand with signed firmware never gets
              the unsigned standard firmware.
            </p>
          </fieldset>
          <fieldset>
            <legend>Stand number</legend>
            <label>
              Number
              <input id="usb-number" name="number" inputMode="numeric" maxLength={2} size={3} />
            </label>
            <label>
              <input id="usb-replace" type="checkbox" name="replace" /> Take this number from the stand that
              has it
            </label>
            <p>
              Leave the number blank: a set-up stand keeps its number, a new one gets the lowest free number.
              Entering a number always means a USB setup. To replace a broken stand, enter its number and tick
              the box.
            </p>
          </fieldset>
          <fieldset>
            <legend>Optional WPA2 test network (USB setup only)</legend>
            <label>
              SSID
              <input id="usb-ssid" name="ssid" />
            </label>
            <label>
              Password
              <input id="usb-password" name="password" type="password" autoComplete="new-password" />
            </label>
            <p>
              Leave both fields blank to keep the saved test network. A USB upgrade always keeps it; change it
              with a USB setup or the stand's setup hotspot.
            </p>
          </fieldset>
          <Button type="submit" variant="default" disabled={missing || !!error}>
            Choose USB port and write
          </Button>
        </fieldset>
      </form>
      <p id="usb-setup-status" role="status">
        {error || status}
      </p>
    </details>
  );
}
