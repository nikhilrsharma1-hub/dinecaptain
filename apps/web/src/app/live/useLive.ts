import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";

/**
 * Live data: load once, then reload whenever the server says something changed.
 * The event stream only carries hints; data always comes from the normal endpoint.
 * A slow poll and a reload on returning to the tab cover a dropped stream.
 */
export function useLive<T extends { now: string }>(path: string | null, eventsPath: string, onEvent?: (kind: string) => void) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [online, setOnline] = useState(false);
  const skew = useRef(0);
  const cb = useRef(onEvent);
  cb.current = onEvent;

  const accept = useCallback((d: T) => {
    skew.current = new Date(d.now).getTime() - Date.now();
    setData(d);
    setError(null);
  }, []);
  const reload = useCallback(async () => {
    if (path === null) return;
    try { accept(await api<T>(path)); } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, "unknown", "Couldn't load this."));
    }
  }, [path, accept]);

  useEffect(() => {
    if (path === null) return;
    void reload();
    let timer = 0;
    const soon = () => { window.clearTimeout(timer); timer = window.setTimeout(() => void reload(), 120); };
    const es = new EventSource(`/api/v1${eventsPath}`);
    es.addEventListener("hello", () => { setOnline(true); soon(); });
    es.onmessage = (e) => { try { cb.current?.(JSON.parse(e.data).k); } catch { /* hint only */ } soon(); };
    es.onerror = () => setOnline(false);
    const poll = window.setInterval(() => void reload(), 20_000);
    const seen = () => { if (document.visibilityState === "visible") void reload(); };
    document.addEventListener("visibilitychange", seen);
    return () => { es.close(); window.clearTimeout(timer); window.clearInterval(poll); document.removeEventListener("visibilitychange", seen); };
  }, [path, eventsPath, reload]);

  /** Seconds since a server timestamp, corrected for this device's clock being off. */
  const age = useCallback((iso: string) => Math.max(0, (Date.now() + skew.current - new Date(iso).getTime()) / 1000), []);
  return { data, accept, error, reload, online, age };
}

/** Re-render once a second so timers tick. */
export function useTick(ms = 1000) {
  const [, set] = useState(0);
  useEffect(() => { const id = window.setInterval(() => set((n) => n + 1), ms); return () => window.clearInterval(id); }, [ms]);
}

export const newKey = () =>
  typeof crypto.randomUUID === "function" ? crypto.randomUUID() : [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join("");
