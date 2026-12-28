import { useState } from "react";
import { usePoll } from "./usePoll";

type Floorplan = { image: ImageBitmap; etag: string };

export function useFloorplan(active = true) {
  const [plan, setPlan] = useState<Floorplan>();
  const [failed, setFailed] = useState(false);
  const refresh = usePoll(active ? "map" : null, 15000, async () => {
    const response = await fetch("/api/public/map", {
      cache: "no-store",
      headers: plan ? { "If-None-Match": plan.etag } : {},
    });
    if (response.status === 304) return plan;
    if (response.status === 204) return undefined;
    if (!response.ok) throw new Error(response.statusText);
    return {
      image: await createImageBitmap(await response.blob()),
      etag: response.headers.get("ETag")!,
    };
  }, (next) => {
    setPlan(next);
    setFailed(false);
  }, () => setFailed(true));
  return { image: plan?.image, refresh, failed };
}
