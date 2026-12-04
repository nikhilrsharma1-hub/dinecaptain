import { useEffect, useState } from "react";
import { Alert, Button, Input, Select, Spinner } from "@/ui";
import { api, ApiError, type Outlet } from "../api";
import { Panel } from "./Page";
import { toast } from "../toast";
import { useApi } from "../useApi";

interface Rules { escalate: [number, number, number]; late_food_minutes: number; clear_hold_minutes: number }

/** How fast unanswered calls move up the chain, when the kitchen hears about late food, how long a table waits to be cleared. */
export function ServiceRules() {
  const r = useApi<Rules>("/tenant/service-rules");
  const [v, setV] = useState<Rules | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (r.data) setV(r.data); }, [r.data]);
  if (!v) return null;
  const num = (s: string) => Math.max(0, Math.round(Number(s) || 0));
  const field = (label: string, value: number, set: (n: number) => void, unit: string, id: string) => (
    <label className="grid gap-1 text-sm" htmlFor={id}><span className="font-semibold">{label}</span>
      <span className="flex items-center gap-2"><Input id={id} type="number" min={0} value={value} onChange={(e) => set(num(e.target.value))} className="!w-24" /><span className="text-ink-2">{unit}</span></span>
    </label>
  );
  return (
    <Panel title="Service timings" sub="When an unanswered call reminds the waiter, goes to the backup, then to the captain; when the kitchen is told food is late.">
      <div className="grid gap-4 sm:grid-cols-3">
        {field("Remind the waiter after", v.escalate[0], (n) => setV({ ...v, escalate: [n, v.escalate[1], v.escalate[2]] }), "seconds", "rule-remind")}
        {field("Send to the backup after", v.escalate[1], (n) => setV({ ...v, escalate: [v.escalate[0], n, v.escalate[2]] }), "seconds", "rule-backup")}
        {field("Send to the captain after", v.escalate[2], (n) => setV({ ...v, escalate: [v.escalate[0], v.escalate[1], n] }), "seconds", "rule-captain")}
        {field("Alert the kitchen when food is late by", v.late_food_minutes, (n) => setV({ ...v, late_food_minutes: n }), "minutes past its target", "rule-late")}
        {field("Hold a table for clearing up to", v.clear_hold_minutes, (n) => setV({ ...v, clear_hold_minutes: n }), "minutes (0 = don't hold)", "rule-hold")}
      </div>
      <div className="mt-4 flex justify-end"><Button disabled={busy} icon={busy ? <Spinner /> : undefined} onClick={async () => {
        setBusy(true);
        try { setV(await api<Rules>("/tenant/service-rules", { method: "PUT", body: v })); toast("Service timings saved"); }
        catch (e) { toast(e instanceof ApiError ? (Object.values(e.fields ?? {})[0] as string) || e.message : "Couldn't save.", "crit"); }
        setBusy(false);
      }}>Save timings</Button></div>
    </Panel>
  );
}

const DAYS = [["mon", "Monday"], ["tue", "Tuesday"], ["wed", "Wednesday"], ["thu", "Thursday"], ["fri", "Friday"], ["sat", "Saturday"], ["sun", "Sunday"]] as const;
type Hours = Record<string, [string, string][]>;

/** Weekly opening hours per branch (one span a day, or closed). Shown to guests. */
export function OpeningHours({ outlets, onSaved }: { outlets: Outlet[]; onSaved: () => Promise<void> }) {
  const [id, setId] = useState(outlets[0]?.id ?? "");
  const outlet = outlets.find((o) => o.id === id) ?? outlets[0];
  const [h, setH] = useState<Hours>({});
  const [busy, setBusy] = useState(false);
  useEffect(() => { setH((outlet?.hours as Hours | null) ?? Object.fromEntries(DAYS.map(([d]) => [d, [["11:00", "23:00"]]]))); }, [outlet]);
  if (!outlet) return null;
  return (
    <Panel title="Opening hours" sub="Shown on your menu and takeaway pages.">
      {outlets.length > 1 && <Select aria-label="Branch for opening hours" value={id} onChange={(e) => setId(e.target.value)} className="mb-4 max-w-xs">{outlets.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</Select>}
      {!outlet.hours && <Alert tone="info" className="mb-3" title="Not set yet">These are suggested hours. Change them and save.</Alert>}
      <ul className="grid gap-2">
        {DAYS.map(([d, label]) => {
          const span = h[d]?.[0];
          return (
            <li key={d} className="flex flex-wrap items-center gap-3 text-sm">
              <span className="w-24 font-semibold">{label}</span>
              <label className="flex items-center gap-2"><input type="checkbox" className="h-5 w-5" checked={!!span} onChange={(e) => setH({ ...h, [d]: e.target.checked ? [["11:00", "23:00"]] : [] })} />Open</label>
              {span && <>
                <Input type="time" aria-label={`${label} opens`} value={span[0]} onChange={(e) => setH({ ...h, [d]: [[e.target.value, span[1]]] })} className="!w-32" />
                <span>to</span>
                <Input type="time" aria-label={`${label} closes`} value={span[1]} onChange={(e) => setH({ ...h, [d]: [[span[0], e.target.value]] })} className="!w-32" />
              </>}
            </li>
          );
        })}
      </ul>
      <div className="mt-4 flex justify-end"><Button disabled={busy} onClick={async () => {
        setBusy(true);
        try { await api(`/outlets/${outlet.id}`, { method: "PATCH", body: { name: outlet.name, address: outlet.address, timezone: outlet.timezone, hours: h } }); await onSaved(); toast("Opening hours saved"); }
        catch (e) { toast(e instanceof ApiError ? e.message : "Couldn't save.", "crit"); }
        setBusy(false);
      }}>Save hours</Button></div>
    </Panel>
  );
}
