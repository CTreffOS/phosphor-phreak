import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { message } from "./api";
import { bundleSize, uploadBundle, type Image, type ImageLibrary } from "./firmwareApi";

type Props = Pick<ImageLibrary, "refresh" | "uploading" | "setUploading"> & {
  onAdded: (image: Image) => void;
};

export function ImageUpload({ refresh, uploading, setUploading, onAdded }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const [ready, setReady] = useState(false);
  const [status, report] = useState("");

  async function upload() {
    const picker = input.current!;
    const file = picker.files?.[0];
    if (!file || uploading) return;
    setUploading(true);
    report("Validating bundle…");
    try {
      const { sha256 } = await uploadBundle(file);
      const image = (await refresh())?.find((i) => i.sha256 === sha256);
      picker.value = "";
      setReady(false);
      if (!image) {
        report("Upload complete. Reopen Firmware images to check the library.");
        return;
      }
      report("");
      onAdded(image);
    } catch (e) {
      report(`Upload failed: ${message(e)}`);
    } finally {
      setUploading(false);
    }
  }

  return (
    <div className="image-upload">
      <div>Signed ESP32-C3 firmware bundle (.zip) up to {bundleSize}. Importing won't start an update.</div>
      <div className="flex flex-wrap items-center gap-2">
        <input ref={input} type="file" accept=".zip" aria-label="Signed firmware bundle"
          disabled={uploading} onChange={(e) => {
            setReady(!!e.target.files?.length);
            report("");
          }} />
        <Button type="button" variant="default" disabled={!ready || uploading} onClick={upload}>
          Validate and upload
        </Button>
      </div>
      <div role="status" className="empty:hidden">{status}</div>
    </div>
  );
}
