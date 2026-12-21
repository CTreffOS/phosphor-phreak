import { get, post } from "./api";
import type { Device } from "./model";
export type Image = {
  version: string; sha256: string; size: number; usb_recovery: boolean;
  bundle?: boolean; bundle_id?: string; source_commit?: string;
};
export type ImageLibrary = {
  images: Image[];
  refresh: () => Promise<Image[] | null>;
  error: string;
  uploading: boolean;
  setUploading: (busy: boolean) => void;
};
export type Target = Device & { reasons: string[]; trial_capable: boolean };
type AttemptState =
  | "offered" | "downloading" | "verified" | "rebooting" | "confirming" | "unknown"
  | "awaiting_visual" | "approved" | "rejected" | "rolled_back" | "rebooted"
  | "ineligible" | "cancelled" | "withdrawn" | "failed";
type QueueState = "queued" | "active" | "failed" | "complete" | "skipped";
type RolloutState = "choosing" | "running" | "paused" | "stopped" | "complete" | "rejected";
type Attempt = {
  id: number;
  state: AttemptState;
  offset: number;
  error: string | null;
  verification: string | null;
  note: string | null;
};
type QueueItem = Device & {
  position: number;
  state: QueueState;
  attempt_state: AttemptState | null;
  attempt: number | null;
  attempts: Attempt[];
  offset: number | null;
  size: number;
  error: string | null;
};
export type Rollout = {
  id: number;
  active: boolean;
  state: RolloutState;
  sha256: string;
  reason: string | null;
  targets: QueueItem[];
  first: Device & { version: string; state: AttemptState };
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
const bundleBytes = 3 * 1024 * 1024;
export const bundleSize = "3 MiB";
export const shortHash = (sha: string) => `${sha.slice(0, 12)}…`;
export const imageLabel = (image: Image) => `${image.version} · ${shortHash(image.sha256)}`;
export async function download(sha: string, history: boolean) {
  const read = (id: string) =>
    get<Status>(`${path}/download?sha256=${encodeURIComponent(id)}&history=${Number(history)}`);
  const status = await read(sha);
  return status.rollout?.active && status.rollout.sha256 !== sha ? read(status.rollout.sha256) : status;
}
type State = AttemptState | QueueState | RolloutState;
const stateLabels: Record<State, string> = {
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
export const stateLabel = (state: State) => stateLabels[state];
export const queueAttemptLabel = (state: AttemptState | QueueState) => (state === "approved" ? "Confirmed" : stateLabel(state));
export const targetLabel = (target: QueueItem) =>
  target.state === "skipped"
    ? stateLabel("skipped")
    : queueAttemptLabel(target.attempt_state || target.state);

export async function uploadBundle(file: File) {
  if (file.size > bundleBytes) throw new Error(`Signed firmware bundle exceeds ${bundleSize}.`);
  const bundle = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
  return post<Image>(path, { bundle });
}
