import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "./api";

/** Loads JSON from the API. Pass null to skip (e.g. when the viewer isn't allowed to see it). */
export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const reload = useCallback(async () => {
    if (path === null) return;
    try {
      setData(await api<T>(path));
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, "unknown", "Couldn't load this."));
    }
  }, [path]);
  useEffect(() => { void reload(); }, [reload]);
  return { data, setData, error, reload };
}
