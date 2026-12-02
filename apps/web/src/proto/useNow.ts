import { useEffect } from "react";
import { useStore } from "./store";

/** Drives the simulation clock (timers and escalation) once per second. */
export function useSimulationClock() {
  const tick = useStore((s) => s.tick);
  useEffect(() => {
    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, [tick]);
}
export const useNow = () => useStore((s) => s.now);
export const secsSince = (now: number, at: number) => Math.max(0, (now - at) / 1000);
