import type { Stand } from "./model";
export function playsText(plays: Stand["plays"]) {
  if (plays == null) return "Hasn't polled yet";
  if (plays && typeof plays === "object") return `Plays release ${plays.release}`;
  if (plays === "waiting for start") return "Waiting for the start time";
  return "Plays the offline animation";
}

export function lastSeen(at: number | null, now: number) {
  if (at == null) return "never seen";
  const seconds = Math.max(0, Math.round((now - at) / 1e6));
  if (seconds < 60) return `seen ${seconds} s ago`;
  if (seconds < 3600) return `seen ${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `seen ${Math.floor(seconds / 3600)} h ago`;
  return `seen ${Math.floor(seconds / 86400)} d ago`;
}

export function networkText(stand: Stand) {
  if (stand.network == null) return null;
  const network = stand.network === "40C3" ? "40C3" : "test network";
  const families = [stand.ipv4 && "IPv4", stand.ipv6_global && "IPv6"].filter(Boolean);
  return `${network} · ${families.length ? families.join(" + ") : "no address"}`;
}

export function addressText(address: string | null, state: string) {
  if (!address) return "Not reported";
  return state === "seen" ? address : `${address} (last reported)`;
}

export function clockText(clock: Stand["clock"]) {
  if (!clock || clock.offset == null) return null;
  const managerMinusStandUs = clock.offset;
  const ms = Math.abs(managerMinusStandUs) / 1000;
  const sign = managerMinusStandUs >= 0 ? "+" : "−";
  const size = ms < 1000 ? `${ms.toFixed(1)} ms` : `${(ms / 1000).toFixed(1)} s`;
  const ppm = clock.ppm == null ? "" : ` · ${clock.ppm.toFixed(1)} ppm`;
  return `clock ${sign}${size}${ppm}`;
}
