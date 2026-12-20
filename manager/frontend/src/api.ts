import { useCallback, useEffect, useEffectEvent, useState, useSyncExternalStore } from "react";

export async function get<T>(path: string): Promise<T> {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

export async function post<T = void>(path: string, body: object = {}): Promise<T> {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Manager": "1" },
    body: JSON.stringify(body),
  });
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(answer.error || `${path}: ${response.status}`);
  return answer;
}

export function message(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

export function store<T>(initial: T) {
  let snapshot = initial;
  const listeners = new Set<() => void>();
  const subscribe = (listener: () => void) => {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  };
  const get = () => snapshot;
  return {
    get,
    useValue: () => useSyncExternalStore(subscribe, get),
    set(value: T) {
      snapshot = value;
      for (const listener of listeners) listener();
    },
  };
}
export const notice = store<{ text: string; source: string } | null>(null);

export function notify(text: string, source = "page") {
  notice.set({ text, source });
}

export function clearNotice(source: string) {
  if (notice.get()?.source === source) notice.set(null);
}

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
