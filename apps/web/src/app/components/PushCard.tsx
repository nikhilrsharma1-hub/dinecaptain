import { useEffect, useState } from "react";
import { Bell, BellOff, Send } from "lucide-react";
import { Button, Spinner } from "@/ui";
import { disablePush, enablePush, PUSH_HELP, pushState, type PushState } from "@/lib/push";
import { api, ApiError } from "../api";
import { toast } from "../toast";

/** "Notifications on this device": staff turn Web Push on or off for the phone or tablet in their hand. */
export function PushCard({ compact }: { compact?: boolean }) {
  const [state, setState] = useState<PushState | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { void pushState().then(setState); }, []);
  if (state === null || (compact && (state === "on" || state === "server-off" || state === "unsupported"))) return null;
  const run = async (fn: () => Promise<PushState>) => {
    setBusy(true);
    try { const s = await fn(); setState(s); if (s === "on") toast("Notifications are on for this device"); }
    catch (e) { toast(e instanceof ApiError ? e.message : "Couldn't change notifications. Try again.", "crit"); }
    setBusy(false);
  };
  const canToggle = state === "on" || state === "off";
  return (
    <section aria-label="Notifications on this device" className={compact ? "flex flex-wrap items-center gap-3 border-b bg-surface-2 px-4 py-2.5 text-sm" : "rounded-xl border bg-surface p-5"}>
      <div className={compact ? "flex min-w-0 flex-1 items-center gap-2" : "flex items-start gap-3"}>
        {state === "on" ? <Bell size={compact ? 16 : 20} className="shrink-0 text-ok" aria-hidden /> : <BellOff size={compact ? 16 : 20} className="shrink-0 text-ink-3" aria-hidden />}
        <div className="min-w-0">
          {!compact && <h2 className="text-md font-bold">Notifications on this device</h2>}
          <p className="text-ink-2">{PUSH_HELP[state]}</p>
        </div>
      </div>
      {canToggle && (
        <div className={compact ? "flex gap-2" : "mt-4 flex flex-wrap gap-2"}>
          <Button size={compact ? "sm" : undefined} variant={state === "on" ? "secondary" : "primary"} disabled={busy} icon={busy ? <Spinner /> : undefined}
            onClick={() => void run(state === "on" ? disablePush : enablePush)}>{state === "on" ? "Turn off" : "Turn on notifications"}</Button>
          {state === "on" && !compact && <Button variant="secondary" disabled={busy} icon={<Send size={16} aria-hidden />}
            onClick={async () => { try { await api("/push/test", { method: "POST" }); toast("Test sent. It arrives in a few seconds."); } catch (e) { toast(e instanceof ApiError ? e.message : "Couldn't send a test.", "crit"); } }}>Send a test</Button>}
        </div>
      )}
    </section>
  );
}
