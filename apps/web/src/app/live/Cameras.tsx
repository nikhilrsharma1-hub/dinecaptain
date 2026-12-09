import { useEffect, useState } from "react";
import { Link } from "react-router";
import { Cctv, Check, Copy, Hand, KeyRound, LayoutGrid, Pencil, Play, Plus, Search, Server, Trash2, Users } from "lucide-react";
import { cn } from "@/lib/cn";
import { ago, clock } from "@/lib/time";
import { Alert, Badge, Button, Field, Input, Select, Spinner, type Tone } from "@/ui";
import { api, ApiError, type Camera, type CamerasData, type CameraStatus, type VisionModule } from "../api";
import { confirmAsk } from "../components/Confirm";
import { Dialog } from "../components/Dialog";
import { Loading, Page, Panel } from "../components/Page";
import { toast } from "../toast";
import { useForm } from "../useForm";
import { Connectors } from "./Connectors";
import { LiveView } from "./LiveView";
import { useLive } from "./useLive";

export const STATUS: Record<CameraStatus, { label: string; tone: Tone; help: string }> = {
  ok: { label: "Live", tone: "ok", help: "Pictures are arriving and being read." },
  degraded: { label: "Slow", tone: "warn", help: "Pictures are arriving slowly. Readings may lag." },
  waiting: { label: "Not connected yet", tone: "neutral", help: "No worker has reported on this camera yet." },
  offline: { label: "Offline", tone: "crit", help: "The worker has stopped reporting. Its tables show as unknown, not empty." },
  frozen: { label: "Frozen picture", tone: "crit", help: "The picture isn't changing. The camera or recorder may be stuck." },
  dark: { label: "Black picture", tone: "crit", help: "The lens may be covered, or the lights are off." },
  unreachable: { label: "Can't connect", tone: "crit", help: "The worker can't reach this camera." },
  off: { label: "Switched off", tone: "neutral", help: "This camera is paused and raises nothing." },
};
const MODULE: Record<VisionModule, { label: string; help: string; icon: typeof Hand }> = {
  raised_hand: { label: "Raised hand", help: "A guest holding a hand up becomes a call for their waiter.", icon: Hand },
  occupancy: { label: "Seated guests", help: "Shows who is seated, and reminds staff when nobody has greeted a table.", icon: Users },
};
const OUTCOME: Record<string, string> = {
  task_created: "Task sent to staff", duplicate_request: "Already being handled", low_confidence: "Not sure enough to act on",
  unchecked_mapping: "Table areas not confirmed", stale: "Arrived too late", module_off: "Switched off", recorded: "Recorded",
};

/** Camera registry: what is connected, whether it is healthy, and what it is allowed to do. */
export function Cameras() {
  const live = useLive<CamerasData>("/cameras", "/ops/events");
  const [modal, setModal] = useState<null | "add" | "worker" | "connector" | { edit: Camera }>(null);
  const [token, setToken] = useState<{ value: string; kind: "worker" } | null>(null);
  const [watching, setWatching] = useState<Camera | null>(null);
  const d = live.data;
  if (!d) return <Page title="Cameras"><Loading error={live.error} /></Page>;

  const send = async (path: string, init: { method?: string; body?: unknown }, done?: string) => {
    try { const r = await api<CamerasData>(path, init); live.accept(r); if (done) toast(done); return r; } catch (e) {
      toast(e instanceof ApiError ? e.message : "That didn't work. Try again.", "crit");
      return null;
    }
  };
  const remove = async (c: Camera) => {
    if (await confirmAsk({ title: `Remove ${c.name}?`, body: "Its table areas and stored picture are deleted. Tables it covered go back to QR and waiter calls only.", cta: "Remove camera", danger: true }))
      await send(`/cameras/${c.id}`, { method: "DELETE" }, "Camera removed");
  };
  const sectionName = (id: string | null) => d.sections.find((s) => s.id === id)?.name;

  return (
    <Page title="Cameras" sub="Use the CCTV you already have to notice raised hands and seated guests."
      action={<div className="flex gap-2">{d.cameras.length > 0 && <Link to="/app/cameras/wall"><Button variant="secondary" icon={<LayoutGrid size={18} aria-hidden />}>Camera wall</Button></Link>}
        {d.can_manage && <Button icon={<Plus size={18} aria-hidden />} onClick={() => setModal("add")}>Add camera</Button>}</div>}>
      <Alert tone="info" title="Cameras suggest. People decide.">
        A camera's reading is an estimate. It can send staff to check a table. It never opens, closes or bills a table, and it does nothing until a manager has confirmed its table areas.
      </Alert>

      {d.cameras.length === 0 ? (
        <Panel className="mt-5">
          <div className="mx-auto max-w-md py-8 text-center">
            <span className="mx-auto grid h-14 w-14 place-items-center rounded-2xl bg-brand-soft text-brand"><Cctv size={26} aria-hidden /></span>
            <h2 className="mt-4 text-lg font-bold">No cameras yet</h2>
            <p className="mt-1 text-md text-ink-2">Everything works without them. Add one when you want raised hands and seated guests noticed automatically.</p>
            {d.can_manage && (
              <div className="mt-5 flex flex-col items-center gap-2">
                <Button size="lg" icon={<Search size={18} aria-hidden />} onClick={() => setModal(d.connectors.length ? "add" : "connector")}>{d.connectors.length ? "Add your first camera" : "Find my cameras automatically"}</Button>
                {d.connectors.length === 0 && <button className="text-sm font-semibold text-brand hover:underline" onClick={() => setModal("add")}>Or type a camera's address</button>}
              </div>
            )}
          </div>
        </Panel>
      ) : (
        <ul className="mt-5 grid gap-5 lg:grid-cols-2" aria-label="Cameras">
          {d.cameras.map((c) => {
            const st = STATUS[c.status];
            const areas = c.zones.length === 0 ? "No table areas drawn" : c.mapping_checked_at ? `${c.zones.length} ${c.zones.length === 1 ? "table" : "tables"} covered` : `${c.zones.length} ${c.zones.length === 1 ? "area needs" : "areas need"} confirming`;
            return (
              <li key={c.id} className="overflow-hidden rounded-xl border bg-surface" aria-label={c.name}>
                <div className="relative aspect-video bg-surface-3">
                  {c.source_kind === "connector" && c.enabled ? <ConnectorPicture camera={c} />
                    : c.has_snapshot ? <img src={`/api/v1/cameras/${c.id}/snapshot?v=${encodeURIComponent(c.snapshot_at ?? "")}`} alt={`Latest still picture from ${c.name}`} className="h-full w-full object-cover" />
                    : <div className="grid h-full place-items-center text-sm text-ink-2"><span className="flex items-center gap-2"><Cctv size={18} aria-hidden /> No picture yet</span></div>}
                  <Badge tone={st.tone} className={cn("absolute left-3 top-3 shadow-card", st.tone !== "neutral" && "!bg-surface !text-ink")}>
                    <span className={cn("h-2 w-2 rounded-full", { ok: "bg-ok", warn: "bg-warn", crit: "bg-crit", neutral: "bg-ink-3" }[st.tone as "ok" | "warn" | "crit" | "neutral"])} aria-hidden />{st.label}
                  </Badge>
                </div>
                <div className="p-5">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <h2 className="truncate text-md font-bold">{c.name}</h2>
                      <p className="truncate text-sm text-ink-2">{[sectionName(c.section_id), c.source_kind === "fixture" ? "Recorded test clip" : c.source_kind === "connector" ? `Through ${d.connectors.find((x) => x.id === c.connector_id)?.name ?? "the site connector"}` : c.network === "onsite" ? "On the restaurant's network" : "Over the internet"].filter(Boolean).join(" · ")}</p>
                    </div>
                    {d.can_manage && (
                      <div className="flex shrink-0 gap-1">
                        <button aria-label={`Edit ${c.name}`} onClick={() => setModal({ edit: c })} className="grid h-9 w-9 place-items-center rounded-md text-ink-2 hover:bg-surface-3 hover:text-ink"><Pencil size={16} /></button>
                        <button aria-label={`Remove ${c.name}`} onClick={() => void remove(c)} className="grid h-9 w-9 place-items-center rounded-md text-ink-2 hover:bg-surface-3 hover:text-crit"><Trash2 size={16} /></button>
                      </div>
                    )}
                  </div>
                  <p className="mt-2 text-sm text-ink-2">{c.health_detail || st.help}</p>
                  <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-sm">
                    <dt className="text-ink-2">Address</dt><dd className="truncate font-mono text-xs leading-5" title={c.stream_label}>{c.stream_label}</dd>
                    <dt className="text-ink-2">Last picture read</dt><dd>{c.last_frame_at ? ago(live.age(c.last_frame_at)) : "Never"}</dd>
                    {c.source_kind === "connector" && <><dt className="text-ink-2">Relay</dt><dd>{c.relay_status || "Waiting for the connector"}</dd></>}
                    {c.stages && c.stages.s0_frames > 0 && <><dt className="text-ink-2">Model use</dt><dd title="The quick change check looks at every picture. The person detector only runs when something changed, someone is seated, or on a regular check.">{ladder(c.stages)}</dd></>}
                    <dt className="text-ink-2">Tables</dt><dd className={cn(c.zones.length > 0 && !c.mapping_checked_at && "font-semibold text-warn")}>{areas}</dd>
                  </dl>
                  <fieldset className="mt-4 grid gap-2" disabled={!d.can_manage}>
                    <legend className="mb-1 text-xs font-bold uppercase tracking-wide text-ink-2">What it watches for</legend>
                    {(Object.keys(MODULE) as VisionModule[]).map((m) => {
                      const on = c.modules.includes(m);
                      return (
                        <label key={m} className="flex cursor-pointer items-start gap-3 rounded-lg border p-3 has-[:checked]:border-brand has-[:checked]:bg-brand-soft has-[:disabled]:cursor-default">
                          <input type="checkbox" className="mt-0.5 h-5 w-5 accent-[hsl(var(--brand))]" checked={on}
                            onChange={() => void send(`/cameras/${c.id}`, { method: "PATCH", body: { modules: on ? c.modules.filter((x) => x !== m) : [...c.modules, m] } })} />
                          <span><span className="block text-sm font-bold text-ink">{MODULE[m].label}</span><span className="block text-sm text-ink-2">{MODULE[m].help}</span></span>
                        </label>
                      );
                    })}
                  </fieldset>
                  <div className="mt-4 flex flex-wrap gap-3">
                    <Link to={`/app/cameras/${c.id}`}><Button variant={c.zones.length > 0 && c.mapping_checked_at ? "secondary" : "primary"}>{c.zones.length === 0 ? "Draw table areas" : c.mapping_checked_at ? "Table areas" : "Check and confirm areas"}</Button></Link>
                    {c.source_kind === "connector" && <Button variant="secondary" icon={<Play size={16} aria-hidden />} onClick={() => setWatching(c)}>Watch live</Button>}
                    {d.can_manage && <Button variant="secondary" onClick={() => void send(`/cameras/${c.id}`, { method: "PATCH", body: { enabled: !c.enabled } }, c.enabled ? "Camera paused" : "Camera switched on")}>{c.enabled ? "Pause" : "Switch on"}</Button>}
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      )}

      <Connectors data={d} age={live.age} onData={live.accept} onAdd={() => setModal("connector")} />

      <div className="mt-5 grid gap-5 lg:grid-cols-2">
        <Panel title={d.cloud_ai ? "Camera AI" : "Vision workers"}
          sub={d.cloud_ai ? "DineCaptain reads the pictures from your connector's cameras in the cloud. There is nothing to install or switch on." : "The program that reads the cameras. It runs on a small computer at the restaurant, or in the cloud."}
          footer={d.can_manage ? <Button variant={d.cloud_ai ? "ghost" : "secondary"} icon={<KeyRound size={16} aria-hidden />} onClick={() => setModal("worker")}>{d.cloud_ai ? "Run a worker of your own instead" : "Add worker"}</Button> : undefined}>
          {d.workers.length === 0 ? <p className="text-md text-ink-2">{d.cloud_ai ? "It starts by itself within a minute of the first camera being added through a connector." : "No worker yet. Cameras stay \"not connected\" until one is running."}</p> : (
            <ul className="-my-2 divide-y">
              {d.workers.map((w) => (
                <li key={w.id} className="flex items-center gap-3 py-3">
                  <span className={cn("grid h-10 w-10 shrink-0 place-items-center rounded-xl", w.online ? "bg-ok-soft text-ink" : "bg-surface-3 text-ink-2")}><Server size={18} aria-hidden /></span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-base font-bold">{w.name}</p>
                    <p className="text-sm text-ink-2">{w.online ? (w.cloud ? "Reading your cameras" : "Running") : w.last_seen_at ? `Last heard from ${ago(live.age(w.last_seen_at))}` : "Never connected"}{!w.cloud && w.version && ` · version ${w.version}`}</p>
                  </div>
                  {d.can_manage && !w.cloud && <Button size="sm" variant="secondary" aria-label={`Revoke ${w.name}`} onClick={async () => {
                    if (await confirmAsk({ title: `Revoke ${w.name}?`, body: "Its token stops working at once. Cameras it was reading go offline until another worker takes over.", cta: "Revoke", danger: true }))
                      await send(`/vision/workers/${w.id}`, { method: "DELETE" }, "Worker revoked");
                  }}>Revoke</Button>}
                </li>
              ))}
            </ul>
          )}
        </Panel>

        <Panel title="What the cameras noticed" sub={`Raised hands count from ${Math.round(d.thresholds.raised_hand * 100)}% sure. Newest first.`}>
          {d.recent.length === 0 ? <p className="text-md text-ink-2">Nothing yet.</p> : (
            <ul className="-my-2 divide-y">
              {d.recent.map((e) => (
                <li key={e.id} className="flex items-center gap-3 py-2.5 text-base">
                  <span className="tnum w-[4.5rem] shrink-0 text-sm text-ink-2">{clock(new Date(e.observed_at))}</span>
                  <span className="min-w-0 flex-1"><b>Table {e.table_label}</b> · {e.kind === "raised_hand" ? "raised hand" : "guests seated, not greeted"} <span className="tnum text-ink-2">({Math.round(e.confidence * 100)}% sure)</span></span>
                  <span className={cn("shrink-0 text-sm font-semibold", e.outcome === "task_created" ? "text-ok" : "text-ink-2")}>{OUTCOME[e.outcome] ?? e.outcome}</span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>

      {(modal === "add" || (modal && typeof modal === "object")) && <CameraDialog data={d} camera={typeof modal === "object" ? modal.edit : null} onClose={() => setModal(null)} onSaved={(r) => { live.accept(r); setModal(null); }} />}
      {modal === "worker" && <WorkerDialog onClose={() => setModal(null)} onMade={(r) => { live.accept(r); setModal(null); if (r.token) setToken({ value: r.token, kind: "worker" }); }} />}
      {modal === "connector" && <ConnectorDialog onClose={() => setModal(null)} onMade={(r) => { live.accept(r); setModal(null); toast("Connector added. Download it below."); }} />}
      {token && <TokenDialog token={token.value} onClose={() => setToken(null)} />}
      {watching && <LiveView camera={watching} picture={!(d.media.live && d.media.publish_ready)} onClose={() => setWatching(null)} />}
    </Page>
  );
}

/** A connector camera's newest picture, refreshed every few seconds, so the card shows what the camera sees now. */
function ConnectorPicture({ camera }: { camera: Camera }) {
  const [tick, setTick] = useState(0);
  const [state, setState] = useState<"loading" | "ok" | "none">("loading");
  useEffect(() => {
    const t = window.setInterval(() => { if (!document.hidden) setTick((n) => n + 1); }, 3000);
    return () => window.clearInterval(t);
  }, []);
  return (
    <>
      <img src={`/api/v1/cameras/${camera.id}/frame?t=${tick}`} alt={`Latest picture from ${camera.name}`} className={cn("h-full w-full object-cover", state !== "ok" && "invisible")}
        onLoad={() => setState("ok")} onError={() => setState("none")} />
      {state !== "ok" && <div className="absolute inset-0 grid place-items-center px-4 text-center text-sm text-ink-2"><span className="flex items-center gap-2"><Cctv size={18} aria-hidden />{state === "loading" ? "Loading the picture…" : "No recent picture. Check that the connector's computer is on."}</span></div>}
    </>
  );
}

function CameraDialog({ data, camera, onClose, onSaved }: { data: CamerasData; camera: Camera | null; onClose: () => void; onSaved: (d: CamerasData) => void }) {
  const f = useForm({ name: camera?.name ?? "", section_id: camera?.section_id ?? "", network: camera?.network ?? "onsite", stream_url: "", source_kind: camera?.source_kind ?? "rtsp", connector_id: camera?.connector_id ?? data.connectors[0]?.id ?? "" });
  const submit = f.submit(async (v) => {
    const common = { name: v.name.trim(), section_id: v.section_id || null };
    onSaved(camera
      ? await api<CamerasData>(`/cameras/${camera.id}`, { method: "PATCH", body: { ...common, ...(v.stream_url.trim() ? { stream_url: v.stream_url.trim(), network: v.network } : {}) } })
      : await api<CamerasData>("/cameras", { body: { ...common, network: v.source_kind === "connector" ? "onsite" : v.network, source_kind: v.source_kind, stream_url: v.stream_url.trim(), ...(v.source_kind === "connector" ? { connector_id: v.connector_id } : {}) } }));
    toast(camera ? "Camera saved" : "Camera added");
  }, (v) => ({
    name: v.name.trim() ? undefined : "Give the camera a name staff will recognise.",
    stream_url: camera || v.stream_url.trim() ? undefined : "Enter the camera's stream address.",
  }));
  const clip = f.values.source_kind === "fixture";
  const relayed = f.values.source_kind === "connector";
  return (
    <Dialog open onClose={onClose} title={camera ? `Edit ${camera.name}` : "Add a camera"} wide
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="camera-form" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>{camera ? "Save" : "Add camera"}</Button></>}>
      <form id="camera-form" onSubmit={submit} noValidate className="grid gap-4">
        {f.formError && <Alert title={f.formError} />}
        <Field label="Name" name="name" error={f.errors.name} hint="For example: Main hall, Terrace left.">
          {(p) => <Input {...p} data-autofocus maxLength={60} value={f.values.name} onChange={(e) => f.set("name", e.target.value)} />}
        </Field>
        <Field label="Section" optional name="section_id">
          {(p) => <Select {...p} value={f.values.section_id} onChange={(e) => f.set("section_id", e.target.value)}><option value="">Not set</option>{data.sections.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</Select>}
        </Field>
        {!camera && (data.fixtures_allowed || data.connectors.length > 0) && (
          <Field label="Source" name="source_kind" hint={clip ? "A drawn demonstration clip. For trying things out without a real camera." : relayed ? "The site connector reads the camera on the restaurant's network and relays it to the cloud." : undefined}>
            {(p) => <Select {...p} value={f.values.source_kind} onChange={(e) => { f.set("source_kind", e.target.value as Camera["source_kind"]); f.set("stream_url", e.target.value === "fixture" ? "fixture:demo" : ""); }}>
              <option value="rtsp">Network camera or recorder (RTSP)</option>
              {data.connectors.length > 0 && <option value="connector">Through a site connector</option>}
              {data.fixtures_allowed && <option value="fixture">Recorded test clip</option>}</Select>}
          </Field>
        )}
        {relayed && !camera && (
          <Field label="Site connector" name="connector_id" error={f.errors.connector_id}>
            {(p) => <Select {...p} value={f.values.connector_id} onChange={(e) => f.set("connector_id", e.target.value)}>{data.connectors.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</Select>}
          </Field>
        )}
        {!clip && !relayed && camera?.source_kind !== "connector" && (
          <Field label="Where is the camera reached?" name="network" hint={f.values.network === "onsite" ? "The worker runs on a computer inside the restaurant, next to the cameras. Nothing is opened to the internet." : "Only for a stream that is meant to be reached from outside. Private addresses are refused."}>
            {(p) => <Select {...p} value={f.values.network} onChange={(e) => f.set("network", e.target.value as "onsite" | "internet")}>
              <option value="onsite">On the restaurant's network</option><option value="internet">Over the internet</option></Select>}
          </Field>
        )}
        <Field label="Stream address" name="stream_url" error={f.errors.stream_url}
          hint={camera ? "Leave empty to keep the saved address. It is stored encrypted and never shown again." : "Starts with rtsp://. It may include the camera's username and password; it is stored encrypted and never shown again."}>
          {(p) => <Input {...p} className="font-mono !text-sm" autoComplete="off" spellCheck={false} readOnly={clip} placeholder={camera ? camera.stream_label : "rtsp://user:password@192.168.1.50:554/stream1"} value={f.values.stream_url} onChange={(e) => f.set("stream_url", e.target.value)} />}
        </Field>
      </form>
    </Dialog>
  );
}

function WorkerDialog({ onClose, onMade }: { onClose: () => void; onMade: (d: CamerasData) => void }) {
  const f = useForm({ name: "" });
  const submit = f.submit(async (v) => onMade(await api<CamerasData>("/vision/workers", { body: { name: v.name.trim() } })), (v) => ({ name: v.name.trim() ? undefined : "Name the computer it will run on." }));
  return (
    <Dialog open onClose={onClose} title="Add a vision worker"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="worker-form" disabled={f.busy}>Create token</Button></>}>
      <form id="worker-form" onSubmit={submit} noValidate className="grid gap-4">
        {f.formError && <Alert title={f.formError} />}
        <Field label="Where will it run?" name="name" error={f.errors.name} hint="For example: Back office PC.">
          {(p) => <Input {...p} data-autofocus maxLength={60} value={f.values.name} onChange={(e) => f.set("name", e.target.value)} />}
        </Field>
      </form>
    </Dialog>
  );
}

function ladder(st: NonNullable<Camera["stages"]>): string {
  const skipped = Math.max(0, Math.round((1 - st.s1_runs / st.s0_frames) * 100));
  return `Detector ran on ${st.s1_runs} of ${st.s0_frames} pictures (${skipped}% skipped)${st.s1_p95_ms != null ? `, ${Math.round(st.s1_p95_ms)} ms each` : ""}`;
}

function ConnectorDialog({ onClose, onMade }: { onClose: () => void; onMade: (d: CamerasData) => void }) {
  const f = useForm({ name: "" });
  const submit = f.submit(async (v) => onMade(await api<CamerasData>("/vision/connectors", { body: { name: v.name.trim() } })), (v) => ({ name: v.name.trim() ? undefined : "Name the computer it will run on." }));
  return (
    <Dialog open onClose={onClose} title="Add a site connector"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="connector-form" disabled={f.busy}>Add connector</Button></>}>
      <form id="connector-form" onSubmit={submit} noValidate className="grid gap-4">
        {f.formError && <Alert title={f.formError} />}
        <p className="text-base text-ink-2">Next you download it and open it on that computer. It finds the cameras by itself.</p>
        <Field label="Which computer will it run on?" name="name" error={f.errors.name} hint="One that stays on, on the same network as the cameras. For example: Billing counter PC.">
          {(p) => <Input {...p} data-autofocus maxLength={60} value={f.values.name} onChange={(e) => f.set("name", e.target.value)} />}
        </Field>
      </form>
    </Dialog>
  );
}

function TokenDialog({ token, onClose }: { token: string; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <Dialog open onClose={onClose} title="Worker token" wide footer={<Button onClick={onClose}>I've saved it</Button>}>
      <Alert tone="warn" title="Copy this now. It won't be shown again.">Anyone with this token can report camera readings for your restaurant. Keep it on that computer only. You can revoke it here at any time.</Alert>
      <div className="mt-4 flex items-center gap-2">
        <code className="min-w-0 flex-1 rounded-md bg-surface-2 px-3 py-2.5 font-mono text-sm [overflow-wrap:anywhere]" aria-label="Worker token">{token}</code>
        <Button variant="secondary" icon={copied ? <Check size={16} aria-hidden /> : <Copy size={16} aria-hidden />} onClick={() => { void navigator.clipboard?.writeText(token).then(() => setCopied(true)); }}>{copied ? "Copied" : "Copy"}</Button>
      </div>
      <p className="mt-4 text-sm text-ink-2">On the worker computer, start the DineCaptain vision worker with this token (it reads it from <code className="font-mono">DCV_TOKEN</code>). Most restaurants don't need a worker: a site connector sends the cameras to DineCaptain's cloud instead.</p>
    </Dialog>
  );
}
