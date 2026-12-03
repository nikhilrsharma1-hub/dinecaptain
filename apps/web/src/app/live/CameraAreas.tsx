import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { Link, useParams } from "react-router";
import { ArrowLeft, Camera as CameraIcon, Check, CircleAlert, RefreshCw, Square, Trash2, Undo2 } from "lucide-react";
import { cn } from "@/lib/cn";
import { ago } from "@/lib/time";
import { Alert, Badge, Button } from "@/ui";
import { api, ApiError, type CamerasData, type Polygon } from "../api";
import { Loading, Page, Panel } from "../components/Page";
import { toast } from "../toast";
import { STATUS } from "./Cameras";
import { useLive } from "./useLive";

const clamp = (v: number) => Math.min(1, Math.max(0, Math.round(v * 1000) / 1000));
const centre = (p: Polygon): [number, number] => [p.reduce((a, q) => a + q[0], 0) / p.length, p.reduce((a, q) => a + q[1], 0) / p.length];
const same = (a: Record<string, Polygon>, b: Record<string, Polygon>) => JSON.stringify(Object.entries(a).sort()) === JSON.stringify(Object.entries(b).sort());

/** Tell a camera where each table sits in its picture, check it against what the camera sees, then confirm. */
export function CameraAreas() {
  const { cameraId = "" } = useParams();
  const live = useLive<CamerasData>("/cameras", "/ops/events");
  const cam = live.data?.cameras.find((c) => c.id === cameraId);
  const [zones, setZones] = useState<Record<string, Polygon> | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const [draft, setDraft] = useState<Polygon>([]);
  const [busy, setBusy] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const drag = useRef<number | null>(null);
  const version = cam?.mapping_version;
  // Start from what is saved; pick it up again whenever the saved areas change (for example after saving).
  useEffect(() => { if (cam) setZones(Object.fromEntries(cam.zones.map((z) => [z.table_id, z.polygon]))); }, [version]); // eslint-disable-line react-hooks/exhaustive-deps

  const d = live.data;
  if (!d || !zones) return <Page title="Table areas"><Loading error={live.error} /></Page>;
  if (!cam) return <Page title="Table areas"><Alert title="This camera no longer exists.">It may have been removed. <Link to="/app/cameras" className="font-bold underline">Back to cameras</Link></Alert></Page>;

  const edit = d.can_manage;
  const saved = Object.fromEntries(cam.zones.map((z) => [z.table_id, z.polygon]));
  const dirty = !same(zones, saved);
  const count = Object.keys(zones).length;
  const elsewhere = new Map(d.cameras.filter((c) => c.id !== cam.id).flatMap((c) => c.zones.map((z) => [z.table_id, c.name] as const)));
  const table = d.tables.find((t) => t.id === picked);
  const waiting = !!cam.snapshot_requested_at && (!cam.snapshot_at || cam.snapshot_at < cam.snapshot_requested_at);
  const st = STATUS[cam.status];
  const at = (e: { clientX: number; clientY: number }): [number, number] => {
    const r = box.current!.getBoundingClientRect();
    return [clamp((e.clientX - r.left) / r.width), clamp((e.clientY - r.top) / r.height)];
  };
  const setPoly = (id: string, p: Polygon | null) => setZones((z) => { const n = { ...z! }; if (p) n[id] = p; else delete n[id]; return n; });
  const run = async (path: string, init: { method?: string; body?: unknown }, done: string) => {
    setBusy(true);
    try { live.accept(await api<CamerasData>(path, init)); toast(done); } catch (e) { toast(e instanceof ApiError ? e.message : "That didn't work. Try again.", "crit"); }
    setBusy(false);
  };
  const clickPicture = (e: PointerEvent) => { if (edit && picked && !zones[picked] && cam.has_snapshot && e.target === e.currentTarget) setDraft((p) => (p.length < 12 ? [...p, at(e)] : p)); };
  const finish = () => { if (picked && draft.length >= 3) { setPoly(picked, draft); setDraft([]); } };
  const useBox = () => { if (picked) { setPoly(picked, [[0.35, 0.35], [0.65, 0.35], [0.65, 0.65], [0.35, 0.65]]); setDraft([]); } };
  const nudge = (e: KeyboardEvent, i: number) => {
    const step = e.shiftKey ? 0.05 : 0.01;
    const move = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
    if (!move || !picked || !zones[picked]) return;
    e.preventDefault();
    setPoly(picked, zones[picked].map((q, n) => (n === i ? [clamp(q[0] + move[0]), clamp(q[1] + move[1])] : q)));
  };

  return (
    <Page title={<span className="flex flex-wrap items-center gap-3">Table areas · {cam.name} <Badge tone={st.tone} className={st.tone === "neutral" ? "" : "!text-ink"}>{st.label}</Badge></span>}
      sub={<Link to="/app/cameras" className="inline-flex items-center gap-1 font-semibold text-brand hover:underline"><ArrowLeft size={15} aria-hidden /> All cameras</Link>}>
      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_360px]">
        <section aria-label="Camera picture" className="min-w-0">
          <div ref={box} onPointerDown={clickPicture}
            className={cn("relative select-none overflow-hidden rounded-xl border bg-surface-3", edit && picked && !zones[picked] && cam.has_snapshot && "cursor-crosshair")}
            style={{ aspectRatio: cam.width && cam.height ? `${cam.width} / ${cam.height}` : "16 / 9" }}>
            {cam.has_snapshot ? <img src={`/api/v1/cameras/${cam.id}/snapshot?v=${encodeURIComponent(cam.snapshot_at ?? "")}`} alt={`Still picture from ${cam.name}`} draggable={false} className="pointer-events-none absolute inset-0 h-full w-full" />
              : <div className="pointer-events-none absolute inset-0 grid place-items-center p-6 text-center text-md text-ink-2"><span><CameraIcon size={28} className="mx-auto mb-2" aria-hidden />No picture from this camera yet.<br />Ask for one to start drawing.</span></div>}
            <svg viewBox="0 0 1000 1000" preserveAspectRatio="none" className="pointer-events-none absolute inset-0 h-full w-full" aria-hidden>
              {Object.entries(zones).map(([id, p]) => (
                <polygon key={id} points={p.map((q) => `${q[0] * 1000},${q[1] * 1000}`).join(" ")} vectorEffect="non-scaling-stroke"
                  className={cn("stroke-[3]", id === picked ? "fill-[hsl(var(--accent)/0.3)] stroke-[hsl(var(--accent))]" : "fill-[hsl(var(--brand)/0.22)] stroke-[hsl(var(--brand))]")} />
              ))}
              {draft.length > 0 && <polyline points={draft.map((q) => `${q[0] * 1000},${q[1] * 1000}`).join(" ")} vectorEffect="non-scaling-stroke" fill="none" strokeDasharray="6 5" className="stroke-[hsl(var(--accent))] stroke-[3]" />}
            </svg>
            {Object.entries(zones).map(([id, p]) => {
              const [cx, cy] = centre(p);
              const seen = cam.seen.find((s) => s.table_id === id);
              const label = d.tables.find((t) => t.id === id)?.label ?? "?";
              return (
                <button key={id} type="button" onClick={() => { setPicked(id); setDraft([]); }} aria-label={`Area for table ${label}`} aria-pressed={id === picked}
                  style={{ left: `${cx * 100}%`, top: `${cy * 100}%` }}
                  className={cn("absolute -translate-x-1/2 -translate-y-1/2 rounded-lg px-2 py-1 text-center text-sm font-extrabold shadow-card", id === picked ? "bg-accent text-ink" : "bg-surface text-ink")}>
                  {label}
                  {seen && <span className="block text-2xs font-semibold">{seen.state === "occupied" ? `${seen.guest_count} seated` : "empty"}</span>}
                </button>
              );
            })}
            {draft.map((q, i) => <span key={i} style={{ left: `${q[0] * 100}%`, top: `${q[1] * 100}%` }} className="pointer-events-none absolute h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-surface bg-accent" aria-hidden />)}
            {edit && picked && zones[picked]?.map((q, i) => (
              <button key={i} type="button" aria-label={`Corner ${i + 1} of table ${table?.label}. Arrow keys move it.`}
                style={{ left: `${q[0] * 100}%`, top: `${q[1] * 100}%` }}
                className="absolute h-6 w-6 -translate-x-1/2 -translate-y-1/2 cursor-grab touch-none rounded-full border-[3px] border-surface bg-accent shadow-card active:cursor-grabbing"
                onKeyDown={(e) => nudge(e, i)}
                onPointerDown={(e) => { e.stopPropagation(); e.currentTarget.setPointerCapture(e.pointerId); drag.current = i; }}
                onPointerMove={(e) => { if (drag.current === i) { const pos = at(e); setPoly(picked, zones[picked].map((o, n) => (n === i ? pos : o))); } }}
                onPointerUp={() => { drag.current = null; }} />
            ))}
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-3">
            {edit && <Button variant="secondary" disabled={busy || waiting || !["ok", "degraded"].includes(cam.status)} icon={<RefreshCw size={16} className={waiting ? "animate-spin" : ""} aria-hidden />}
              onClick={() => void run(`/cameras/${cam.id}/snapshot/request`, { method: "POST" }, "Asked the camera for a fresh picture")}>{waiting ? "Waiting for the picture" : cam.has_snapshot ? "Take a fresh picture" : "Take a picture"}</Button>}
            <p className="text-sm text-ink-2">{cam.snapshot_at ? `Picture taken ${ago(live.age(cam.snapshot_at))}. ` : ""}Pictures are only taken when you ask, and only the latest one is kept.</p>
          </div>
          {!["ok", "degraded"].includes(cam.status) && <Alert className="mt-3" tone="warn" title={`${st.label}: ${cam.health_detail || st.help}`} />}
        </section>

        <div className="grid content-start gap-5">
          <Panel title="Tables" sub={edit ? "Choose a table, then mark where its guests sit in the picture." : "Where each table sits in this camera's picture."} className="[&>div]:p-0">
            {d.tables.length === 0 ? <p className="p-5 text-md text-ink-2">Add tables in Floor plan first.</p> : (
              <ul className="max-h-[320px] divide-y overflow-y-auto" aria-label="Tables">
                {d.tables.map((t) => {
                  const other = elsewhere.get(t.id);
                  const seen = cam.seen.find((s) => s.table_id === t.id);
                  return (
                    <li key={t.id}>
                      <button type="button" disabled={!!other} aria-pressed={picked === t.id} onClick={() => { setPicked(t.id); setDraft([]); }}
                        className={cn("flex w-full items-center gap-3 px-5 py-2.5 text-left transition hover:bg-surface-2 disabled:opacity-60", picked === t.id && "bg-brand-soft")}>
                        <span className="grid h-9 min-w-9 place-items-center rounded-lg bg-surface-3 px-1.5 text-sm font-extrabold">{t.label}</span>
                        <span className="min-w-0 flex-1 text-sm">
                          <span className="block font-semibold">{other ? `Covered by ${other}` : zones[t.id] ? "Area drawn" : "No area"}</span>
                          {zones[t.id] && <span className="block text-ink-2">{seen ? `Camera sees: ${seen.state === "occupied" ? `${seen.guest_count} seated` : "empty"}` : "No reading yet"}</span>}
                        </span>
                        {zones[t.id] && <Check size={16} className="text-ok" aria-hidden />}
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </Panel>

          {edit && table && (
            <Panel title={`Table ${table.label}`}>
              {zones[table.id] ? (
                <>
                  <p className="text-md text-ink-2">Drag the corners so the area covers the seats, not the aisle. A person only counts once they have sat still inside it for a few seconds.</p>
                  <Button className="mt-4" variant="secondary" icon={<Trash2 size={16} aria-hidden />} onClick={() => setPoly(table.id, null)}>Remove this area</Button>
                </>
              ) : !cam.has_snapshot ? <p className="text-md text-ink-2">Take a picture first, so you can see where the table is.</p> : (
                <>
                  <p className="text-md text-ink-2">Click each corner of the seating area on the picture ({draft.length} so far), then finish. Or start from a box and adjust it.</p>
                  <div className="mt-4 flex flex-wrap gap-3">
                    <Button disabled={draft.length < 3} onClick={finish}>Finish area</Button>
                    <Button variant="secondary" disabled={draft.length === 0} icon={<Undo2 size={16} aria-hidden />} onClick={() => setDraft((p) => p.slice(0, -1))}>Undo</Button>
                    <Button variant="secondary" icon={<Square size={16} aria-hidden />} onClick={useBox}>Start from a box</Button>
                  </div>
                </>
              )}
            </Panel>
          )}

          <Panel title="Before this camera can act" className="self-start">
            <ol className="grid gap-3 text-base">
              <Step done={cam.has_snapshot}>A picture from the camera</Step>
              <Step done={count > 0 && !dirty}>Table areas drawn and saved</Step>
              <Step done={!!cam.mapping_checked_at && !dirty}>Checked by a manager against what the camera sees</Step>
            </ol>
            {cam.mapping_checked_at && !dirty ? <p className="mt-4 text-sm text-ink-2">Confirmed. Changing any area pauses the camera until it is confirmed again.</p>
              : <p className="mt-4 text-sm text-ink-2">Until then its readings are recorded for you to check here, and nothing is sent to staff.</p>}
            {edit && (
              <div className="mt-4 flex flex-wrap gap-3">
                <Button disabled={busy || !dirty} onClick={() => void run(`/cameras/${cam.id}/zones`, { method: "PUT", body: { zones: Object.entries(zones).map(([table_id, polygon]) => ({ table_id, polygon })) } }, "Areas saved")}>Save areas</Button>
                <Button variant="success" disabled={busy || dirty || count === 0 || !cam.has_snapshot || !!cam.mapping_checked_at}
                  onClick={() => void run(`/cameras/${cam.id}/zones/confirm`, { method: "POST" }, "Areas confirmed. The camera can now raise tasks.")}>Confirm areas</Button>
              </div>
            )}
          </Panel>
        </div>
      </div>
    </Page>
  );
}

function Step({ done, children }: { done: boolean; children: string }) {
  return (
    <li className="flex items-start gap-3">
      <span className={cn("mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full", done ? "bg-ok text-ink-inverse" : "border-2 border-line-strong text-ink-2")}>{done ? <Check size={14} strokeWidth={3} aria-hidden /> : <CircleAlert size={0} aria-hidden />}</span>
      <span className={done ? "text-ink" : "text-ink-2"}>{children}<span className="sr-only">{done ? " (done)" : " (to do)"}</span></span>
    </li>
  );
}
