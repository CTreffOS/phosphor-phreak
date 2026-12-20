import { useCallback, useEffect, useEffectEvent, useState } from "react";

export function usePoll<T>(
  key: string | null,
  delay: number,
  read: () => Promise<T>,
  accept: (data: T) => void,
  failed: (error: unknown) => void,
) {
  const [revision, setRevision] = useState(0);
  const request = useEffectEvent(read),
    success = useEffectEvent(accept),
    failure = useEffectEvent(failed);
  const interval = useEffectEvent(() => delay);
  useEffect(() => {
    if (key === null) return;
    let serial = 0,
      timer: number | undefined;
    async function run() {
      const mine = ++serial;
      clearTimeout(timer);
      try {
        const data = await request();
        if (mine === serial) success(data);
      } catch (error) {
        if (mine === serial) failure(error);
      }
      if (mine === serial && interval()) timer = window.setTimeout(run, interval());
    }
    function visible() {
      if (!document.hidden && interval()) void run();
    }
    document.addEventListener("visibilitychange", visible);
    void run();
    return () => {
      serial++;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [key, revision]);
  return useCallback(() => setRevision((n) => n + 1), []);
}
