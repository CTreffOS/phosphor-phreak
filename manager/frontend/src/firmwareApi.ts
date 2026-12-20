import { get, post } from "./api";
import type { Device } from "./model";
export type Image = { version: string; sha256: string; size: number; usb_recovery: boolean };
export type Target = Device & { reasons: string[]; trial_capable: boolean };
type Attempt = {
  id: number;
  state: string;
  offset: number;
  error: string | null;
  verification: string | null;
  note: string | null;
};
type QueueItem = Device & {
  position: number;
  state: string;
  attempt_state: string | null;
  attempt: number | null;
  attempts: Attempt[];
  offset: number | null;
  size: number;
  error: string | null;
};
export type Rollout = {
  id: number;
  active: boolean;
  state: string;
  sha256: string;
  reason: string | null;
  targets: QueueItem[];
  first: Device & { version: string; state: string };
  recovery: { position: number; can_retry: boolean } | null;
};
export type Status = {
  targets: Target[];
  attempt: (Device & Attempt & Image & { file: string | null }) | null;
  rollout: Rollout | null;
  history: Rollout[];
  isolation_history: {
    number: number;
    attempt: number;
    sha256: string;
    verification: string;
    note: string;
  }[];
};
export const path = "/api/firmware";
export async function download(sha: string, history: boolean) {
  const read = (id: string) =>
    get<Status>(`${path}/download?sha256=${encodeURIComponent(id)}&history=${Number(history)}`);
  const status = await read(sha);
  return status.rollout?.active && status.rollout.sha256 !== sha ? read(status.rollout.sha256) : status;
}
const stateLabels: Record<string, string> = {
  offered: "Offered",
  verified: "Download verified",
  rebooting: "Waiting for reboot",
  confirming: "Waiting for confirmation",
  unknown: "Outcome unknown",
  awaiting_visual: "Awaiting visual approval",
  approved: "Lights approved",
  rejected: "Lights rejected",
  rolled_back: "Returned to previous firmware",
  rebooted: "Unexpected reboot",
  ineligible: "Stand became ineligible",
  cancelled: "Download withdrawn",
  withdrawn: "Withdrawn after isolation",
  choosing: "Awaiting stand selection",
  running: "Running",
  paused: "Paused",
  stopped: "Stopped",
  complete: "Complete",
  queued: "Queued",
  active: "In progress",
  skipped: "Skipped (incomplete)",
  downloading: "Downloading",
  failed: "Download failed",
};
export const stateLabel = (state: string) => stateLabels[state];
export const queueAttemptLabel = (state: string) => (state === "approved" ? "Confirmed" : stateLabel(state));
export const targetLabel = (target: QueueItem) =>
  target.state === "skipped"
    ? stateLabel("skipped")
    : queueAttemptLabel(target.attempt_state || target.state);

// Add a signed image file to the library, where the Manager validates it.
// Resolves to { sha256, version, size }; also used by the USB setup panel.
export async function uploadImage(file: File) {
  if (file.size > 1966080) throw new Error("Signed image exceeds the 1,966,080-byte slot.");
  const image = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
  return post<Image>(path, { image });
}
