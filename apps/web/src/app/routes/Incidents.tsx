import { useState } from "react";
import { AlertOctagon, Check, Plus } from "lucide-react";
import { cn } from "@/lib/cn";
import { Alert, Badge, Button, Field, Input, Select, Spinner } from "@/ui";
import { api, ApiError } from "../api";
import { Dialog } from "../components/Dialog";
import { Loading, Page, Panel } from "../components/Page";
import { useSession } from "../session";
import { toast } from "../toast";
import { useForm } from "../useForm";
import { useLive } from "../live/useLive";

interface Incident {
  id: string; kind: string; severity: "low" | "normal" | "high"; title: string; details: string; table_label: string | null; status: "open" | "resolved";
  resolution: string; created_at: string; resolved_at: string | null; reported_by_name: string; resolved_by_name: string;
}
interface Data { incidents: Incident[]; open: number; id?: string; now: string }
const KIND: Record<string, string> = { complaint: "Guest complaint", safety: "Safety", equipment: "Equipment", staff: "Staff", hygiene: "Hygiene", other: "Other" };
const when = (iso: string) => new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

/** What went wrong in service, who reported it, and what was done about it. */
export function Incidents() {
  const me = useSession((s) => s.me)!;
  const live = useLive<Data>("/incidents", "/ops/events");
  const [adding, setAdding] = useState(false);
  const [resolving, setResolving] = useState<Incident | null>(null);
  const lead = ["owner", "manager", "captain"].includes(me.active?.role ?? "");
  const d = live.data;
  if (!d) return <Page title="Incidents"><Loading error={live.error} /></Page>;
  return (
    <Page title="Incidents" sub={d.open ? `${d.open} open` : "Nothing open"} action={<Button icon={<Plus size={16} aria-hidden />} onClick={() => setAdding(true)}>Report an incident</Button>}>
      <Panel>
        {d.incidents.length === 0 ? <p className="py-6 text-center text-ink-2">No incidents recorded.</p> : (
          <ul className="-my-2 divide-y" aria-label="Incidents">
            {d.incidents.map((i) => (
              <li key={i.id} className="flex flex-wrap items-start gap-3 py-3" aria-label={i.title}>
                <span className={cn("grid h-10 w-10 shrink-0 place-items-center rounded-xl", i.status === "resolved" ? "bg-ok-soft" : i.severity === "high" ? "bg-crit text-ink-inverse" : "bg-warn-soft")}>
                  {i.status === "resolved" ? <Check size={18} aria-hidden /> : <AlertOctagon size={18} aria-hidden />}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="font-bold">{i.title} {i.severity === "high" && i.status === "open" && <Badge tone="crit" className="ml-1">Urgent</Badge>}</p>
                  <p className="text-sm text-ink-2">{KIND[i.kind] ?? i.kind}{i.table_label ? ` · table ${i.table_label}` : ""} · {when(i.created_at)}{i.reported_by_name ? ` · reported by ${i.reported_by_name}` : ""}</p>
                  {i.details && <p className="mt-1 text-sm">{i.details}</p>}
                  {i.status === "resolved" && <p className="mt-1 text-sm text-ok">Resolved{i.resolved_by_name ? ` by ${i.resolved_by_name}` : ""}: {i.resolution}</p>}
                </div>
                {i.status === "open" && lead && <Button size="sm" variant="secondary" onClick={() => setResolving(i)}>Resolve</Button>}
              </li>
            ))}
          </ul>
        )}
      </Panel>
      {adding && <ReportDialog onClose={() => setAdding(false)} onDone={(r) => { live.accept(r); setAdding(false); toast("Incident recorded"); }} />}
      {resolving && <ResolveDialog incident={resolving} onClose={() => setResolving(null)} onDone={(r) => { live.accept(r); setResolving(null); toast("Marked as resolved"); }} />}
    </Page>
  );
}

function ReportDialog({ onClose, onDone }: { onClose: () => void; onDone: (d: Data) => void }) {
  const f = useForm({ kind: "complaint", severity: "normal", title: "", details: "" });
  const submit = f.submit(async (v) => onDone(await api<Data>("/incidents", { body: { kind: v.kind, severity: v.severity, title: v.title.trim(), details: v.details.trim() } })),
    (v) => ({ title: v.title.trim().length >= 3 ? undefined : "Say briefly what happened." }));
  return (
    <Dialog open onClose={onClose} title="Report an incident"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="incident-form" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>Record</Button></>}>
      <form id="incident-form" onSubmit={submit} noValidate className="grid gap-4">
        {f.formError && <Alert title={f.formError} />}
        <div className="grid grid-cols-2 gap-4">
          <Field label="Type" name="kind">{(p) => <Select {...p} value={f.values.kind} onChange={(e) => f.set("kind", e.target.value)}>{Object.entries(KIND).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
          <Field label="How serious" name="severity">{(p) => <Select {...p} value={f.values.severity} onChange={(e) => f.set("severity", e.target.value)}><option value="low">Minor</option><option value="normal">Normal</option><option value="high">Urgent</option></Select>}</Field>
        </div>
        <Field label="What happened" name="title" error={f.errors.title}>{(p) => <Input {...p} data-autofocus maxLength={120} value={f.values.title} onChange={(e) => f.set("title", e.target.value)} />}</Field>
        <Field label="Details" name="details" optional>{(p) => <Input {...p} maxLength={2000} value={f.values.details} onChange={(e) => f.set("details", e.target.value)} />}</Field>
      </form>
    </Dialog>
  );
}

function ResolveDialog({ incident, onClose, onDone }: { incident: Incident; onClose: () => void; onDone: (d: Data) => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open onClose={onClose} title={`Resolve: ${incident.title}`}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button disabled={busy || text.trim().length < 3} onClick={async () => {
        setBusy(true);
        try { onDone(await api<Data>(`/incidents/${incident.id}/resolve`, { body: { resolution: text.trim() } })); } catch (e) { toast(e instanceof ApiError ? e.message : "Couldn't save.", "crit"); }
        setBusy(false);
      }}>Mark resolved</Button></>}>
      <Field label="What was done" name="resolution">{(p) => <Input {...p} data-autofocus maxLength={1000} value={text} onChange={(e) => setText(e.target.value)} />}</Field>
    </Dialog>
  );
}
