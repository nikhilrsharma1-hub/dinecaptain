import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent as RPointerEvent } from "react";
import { Circle, LayoutGrid, Pencil, Plus, RectangleHorizontal, RotateCw, Square, Trash2, Users } from "lucide-react";
import { cn } from "@/lib/cn";
import { Alert, Button, Field, Input, Select, Spinner } from "@/ui";
import { api, ApiError, type DiningTable, type Floor as FloorData, type Section, type Shape } from "../api";
import { confirmAsk } from "../components/Confirm";
import { Dialog } from "../components/Dialog";
import { Loading, Page } from "../components/Page";
import { StepBanner } from "../components/StepBanner";
import { toast } from "../toast";
import { useApi } from "../useApi";
import { useForm } from "../useForm";

const W = 1200, H = 800, GRID = 8;
const snap = (v: number) => Math.round(v / GRID) * GRID;
const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));
const SHAPES: { value: Shape; label: string; icon: typeof Square }[] = [
  { value: "square", label: "Square", icon: Square },
  { value: "round", label: "Round", icon: Circle },
  { value: "rect", label: "Long", icon: RectangleHorizontal },
];

export function Floor() {
  const floor = useApi<FloorData>("/floor");
  const [sectionId, setSectionId] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [dialog, setDialog] = useState<null | "section" | "rename" | "tables">(null);
  const [saving, setSaving] = useState<"idle" | "saving" | "saved">("idle");
  const data = floor.data;
  const section = data?.sections.find((s) => s.id === sectionId) ?? data?.sections[0] ?? null;
  const tables = useMemo(() => (data && section ? data.tables.filter((t) => t.section_id === section.id) : []), [data, section]);
  const sel = tables.find((t) => t.id === selected) ?? null;
  const seats = tables.reduce((n, t) => n + t.seats, 0);

  type Shape = Pick<DiningTable, "id" | "x" | "y" | "w" | "h" | "rotation">;
  const shape = ({ id, x, y, w, h, rotation }: DiningTable): Shape => ({ id, x, y, w, h, rotation });
  /** Moves waiting to be sent, and moves not yet confirmed by the server (waiting or on their way). */
  const pending = useRef<Map<string, Shape>>(new Map());
  const unsaved = useRef<Map<string, Shape>>(new Map());
  /** A reply to another edit can arrive before a move is saved: keep the unsaved position and size on screen. */
  const apply = (d: FloorData) => floor.setData({ ...d, tables: d.tables.map((t) => ({ ...t, ...unsaved.current.get(t.id) })) });
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const flush = async () => {
    const batch = [...pending.current.values()];
    pending.current.clear();
    if (!batch.length) return;
    setSaving("saving");
    try {
      await api("/floor/layout", { method: "PUT", body: { tables: batch } });
      for (const b of batch) if (unsaved.current.get(b.id) === b) unsaved.current.delete(b.id);
      // A newer move may already be waiting; only say "saved" when nothing is.
      setSaving(pending.current.size ? "saving" : "saved");
    } catch (e) {
      unsaved.current.clear();
      setSaving("idle");
      toast(e instanceof ApiError ? e.message : "Couldn't save the layout.", "crit");
      void floor.reload();
    }
  };
  /** Move/rotate locally at once, then save shortly after the last change. */
  const place = (t: DiningTable, patch: Partial<DiningTable> | ((now: DiningTable) => Partial<DiningTable>)) => {
    // Several key presses can arrive before the screen redraws, so each one builds on the latest unsaved position.
    const now = { ...t, ...unsaved.current.get(t.id) };
    const next = { ...now, ...(typeof patch === "function" ? patch(now) : patch) };
    floor.setData((d) => d && { ...d, tables: d.tables.map((x) => (x.id === t.id ? { ...x, ...shape(next) } : x)) });
    const s = shape(next);
    pending.current.set(t.id, s);
    unsaved.current.set(t.id, s);
    clearTimeout(timer.current);
    // Say so straight away: "All changes saved" must never show while an edit is still waiting to be sent.
    setSaving("saving");
    timer.current = setTimeout(flush, 600);
  };
  useEffect(() => () => { clearTimeout(timer.current); void flush(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (!data) return <Page title="Floor plan"><Loading error={floor.error} /></Page>;

  return (
    <Page title="Floor plan" sub="Sections, tables and where they sit. Guests and staff will see tables by these labels."
      action={section && (
        <div className="flex items-center gap-3">
          <span className="text-sm text-ink-3" aria-live="polite">{saving === "saving" ? "Saving…" : saving === "saved" ? "All changes saved" : ""}</span>
          <Button size="lg" icon={<Plus size={18} aria-hidden />} onClick={() => setDialog("tables")}>Add tables</Button>
        </div>
      )}>
      <StepBanner step="floors" ready={data.tables.length > 0} hint="Add your sections and tables, arrange them, then mark this step done." />

      {data.sections.length === 0 ? (
        <div className="grid place-items-center rounded-xl border border-dashed bg-surface px-6 py-16 text-center">
          <span className="grid h-14 w-14 place-items-center rounded-2xl bg-brand-soft text-brand"><LayoutGrid size={26} aria-hidden /></span>
          <h2 className="mt-4 text-lg font-bold">Start with a section</h2>
          <p className="mt-1 max-w-[380px] text-ink-2">A section is an area of your restaurant, like Indoor, Terrace or Family hall. Tables live inside sections.</p>
          <Button size="lg" className="mt-5" icon={<Plus size={18} aria-hidden />} onClick={() => setDialog("section")}>Add a section</Button>
        </div>
      ) : (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <div role="tablist" aria-label="Sections" className="flex flex-wrap gap-2">
              {data.sections.map((s) => {
                const n = data.tables.filter((t) => t.section_id === s.id).length;
                const on = s.id === section?.id;
                return (
                  <button key={s.id} role="tab" aria-selected={on} onClick={() => { setSectionId(s.id); setSelected(null); }}
                    className={cn("flex h-10 items-center gap-2 rounded-full border px-4 text-sm font-semibold transition", on ? "border-brand bg-brand text-brand-ink" : "bg-surface text-ink-2 hover:border-line-strong hover:text-ink")}>
                    {s.name}<span className={cn("tnum rounded-full px-1.5 text-2xs", on ? "bg-white/20" : "bg-surface-3")}>{n}</span>
                  </button>
                );
              })}
            </div>
            <Button variant="ghost" icon={<Plus size={16} aria-hidden />} onClick={() => setDialog("section")}>Section</Button>
            {section && (
              <span className="ml-auto flex items-center gap-1">
                <span className="mr-2 hidden text-sm text-ink-3 sm:inline"><span className="tnum font-semibold text-ink-2">{tables.length}</span> tables · <span className="tnum font-semibold text-ink-2">{seats}</span> seats</span>
                <Button variant="ghost" size="sm" icon={<Pencil size={14} aria-hidden />} onClick={() => setDialog("rename")}>Rename</Button>
                <Button variant="ghost" size="sm" className="text-crit" icon={<Trash2 size={14} aria-hidden />} onClick={async () => {
                  if (!(await confirmAsk({ title: `Delete ${section.name}?`, body: `This removes the section and its ${tables.length} ${tables.length === 1 ? "table" : "tables"}. Printed QR codes for those tables will stop working.`, cta: "Delete section", danger: true }))) return;
                  apply(await api<FloorData>(`/sections/${section.id}`, { method: "DELETE" }));
                  setSectionId(null);
                  toast("Section deleted");
                }}>Delete</Button>
              </span>
            )}
          </div>

          <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_320px]">
            <Canvas tables={tables} selected={selected} onSelect={setSelected} onPlace={place} onAdd={() => setDialog("tables")} sectionName={section?.name ?? ""} />
            <div className="grid content-start gap-5">
              {sel ? <TablePanel key={sel.id} table={sel} sections={data.sections} onChange={apply} onRotate={() => place(sel, { rotation: (sel.rotation + 45) % 360 })} onGone={() => setSelected(null)} />
                : <TableList tables={tables} onSelect={setSelected} />}
            </div>
          </div>
        </>
      )}

      <NameDialog open={dialog === "section"} title="Add a section" label="Section name" placeholder="e.g. Indoor, Terrace" cta="Add section" onClose={() => setDialog(null)}
        onSubmit={async (name) => {
          const d = await api<FloorData>("/sections", { body: { name } });
          apply(d);
          setSectionId(d.sections.find((s) => s.name === name)?.id ?? null);
          setSelected(null);
        }} />
      {section && <NameDialog open={dialog === "rename"} title="Rename section" label="Section name" initial={section.name} cta="Save" onClose={() => setDialog(null)}
        onSubmit={async (name) => apply(await api<FloorData>(`/sections/${section.id}`, { method: "PATCH", body: { name } }))} />}
      {section && <AddTablesDialog open={dialog === "tables"} section={section} onClose={() => setDialog(null)} onDone={(d) => { apply(d); toast("Tables added"); }} />}
    </Page>
  );
}

function Canvas({ tables, selected, onSelect, onPlace, onAdd, sectionName }: {
  tables: DiningTable[]; selected: string | null; onSelect: (id: string | null) => void;
  onPlace: (t: DiningTable, patch: Partial<DiningTable> | ((now: DiningTable) => Partial<DiningTable>)) => void; onAdd: () => void; sectionName: string;
}) {
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{ id: string; dx: number; dy: number } | null>(null);
  const toFloor = (e: RPointerEvent) => {
    const r = svg.current!.getBoundingClientRect();
    return { x: ((e.clientX - r.left) / r.width) * W, y: ((e.clientY - r.top) / r.height) * H };
  };
  const down = (e: RPointerEvent<SVGGElement>, t: DiningTable) => {
    e.stopPropagation();
    (e.currentTarget as Element).setPointerCapture(e.pointerId);
    const p = toFloor(e);
    drag.current = { id: t.id, dx: p.x - t.x, dy: p.y - t.y };
    onSelect(t.id);
  };
  const move = (e: RPointerEvent<SVGGElement>, t: DiningTable) => {
    if (drag.current?.id !== t.id) return;
    const p = toFloor(e);
    const x = clamp(snap(p.x - drag.current.dx), 0, W - t.w), y = clamp(snap(p.y - drag.current.dy), 0, H - t.h);
    if (x !== t.x || y !== t.y) onPlace(t, { x, y });
  };
  const key = (e: KeyboardEvent<SVGGElement>, t: DiningTable) => {
    const step = e.shiftKey ? GRID * 4 : GRID;
    const d: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    if (d[e.key]) {
      e.preventDefault();
      const [dx, dy] = d[e.key];
      onPlace(t, (now) => ({ x: clamp(now.x + dx, 0, W - now.w), y: clamp(now.y + dy, 0, H - now.h) }));
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onSelect(t.id);
    } else if (e.key.toLowerCase() === "r") onPlace(t, (now) => ({ rotation: (now.rotation + 45) % 360 }));
  };

  return (
    <div className="overflow-x-auto rounded-xl border bg-surface">
      <div className="min-w-[640px]">
        <svg ref={svg} viewBox={`0 0 ${W} ${H}`} className="block w-full touch-none select-none" role="group" aria-label={`Floor plan of ${sectionName}. Drag tables, or focus one and use the arrow keys.`}
          onPointerDown={() => onSelect(null)}>
          <defs>
            <pattern id="dots" width="24" height="24" patternUnits="userSpaceOnUse"><circle cx="1.5" cy="1.5" r="1.5" className="fill-line-strong" /></pattern>
          </defs>
          <rect width={W} height={H} className="fill-surface-2" />
          <rect width={W} height={H} fill="url(#dots)" />
          {tables.length === 0 && (
            <foreignObject x={W / 2 - 220} y={H / 2 - 90} width="440" height="180">
              <div className="flex h-full flex-col items-center justify-center text-center">
                <p className="text-lg font-bold text-ink">No tables in {sectionName} yet</p>
                <p className="mt-1 text-md text-ink-2">Add a batch, then drag them into place.</p>
                <Button className="mt-4" size="lg" onClick={onAdd} icon={<Plus size={18} aria-hidden />}>Add tables</Button>
              </div>
            </foreignObject>
          )}
          {tables.map((t) => {
            const on = t.id === selected;
            const cx = t.x + t.w / 2, cy = t.y + t.h / 2;
            return (
              <g key={t.id} tabIndex={0} role="button" aria-pressed={on} aria-label={`Table ${t.label}, ${t.seats} seats`}
                transform={`rotate(${t.rotation} ${cx} ${cy})`} className="cursor-grab outline-none active:cursor-grabbing [&:focus-visible>.body]:stroke-[4]"
                onPointerDown={(e) => down(e, t)} onPointerMove={(e) => move(e, t)} onPointerUp={() => { drag.current = null; }} onKeyDown={(e) => key(e, t)}>
                <Chairs t={t} />
                {t.shape === "round"
                  ? <ellipse cx={cx} cy={cy} rx={t.w / 2} ry={t.h / 2} strokeWidth={on ? 3 : 1.5} className={cn("body", on ? "fill-brand-soft stroke-brand" : "fill-surface stroke-line-strong")} />
                  : <rect x={t.x} y={t.y} width={t.w} height={t.h} rx={14} strokeWidth={on ? 3 : 1.5} className={cn("body", on ? "fill-brand-soft stroke-brand" : "fill-surface stroke-line-strong")} />}
                <g transform={`rotate(${-t.rotation} ${cx} ${cy})`} className="pointer-events-none">
                  <text x={cx} y={cy - 2} textAnchor="middle" className="fill-ink text-[22px] font-bold">{t.label}</text>
                  <text x={cx} y={cy + 22} textAnchor="middle" className="fill-ink-3 text-[15px] font-semibold">{t.seats} seats</text>
                </g>
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
}

/** Little chair marks around a table, spread evenly, so capacity reads at a glance. */
export function Chairs({ t }: { t: DiningTable }) {
  const n = Math.min(t.seats, 12);
  const cx = t.x + t.w / 2, cy = t.y + t.h / 2;
  const marks = [];
  if (t.shape === "round") {
    for (let i = 0; i < n; i++) {
      const a = (i / n) * Math.PI * 2 - Math.PI / 2;
      marks.push(<circle key={i} cx={cx + Math.cos(a) * (t.w / 2 + 12)} cy={cy + Math.sin(a) * (t.h / 2 + 12)} r={8} />);
    }
  } else {
    const top = Math.ceil(n / 2), bottom = n - top;
    for (let i = 0; i < top; i++) marks.push(<rect key={`t${i}`} x={t.x + ((i + 0.5) / top) * t.w - 14} y={t.y - 16} width={28} height={10} rx={5} />);
    for (let i = 0; i < bottom; i++) marks.push(<rect key={`b${i}`} x={t.x + ((i + 0.5) / bottom) * t.w - 14} y={t.y + t.h + 6} width={28} height={10} rx={5} />);
  }
  return <g className="fill-line-strong" aria-hidden>{marks}</g>;
}

function TableList({ tables, onSelect }: { tables: DiningTable[]; onSelect: (id: string) => void }) {
  return (
    <section className="rounded-xl border bg-surface">
      <header className="border-b px-5 py-4"><h2 className="font-bold">Tables</h2><p className="mt-0.5 text-sm text-ink-3">Select a table to rename it or change its seats.</p></header>
      {tables.length === 0 ? <p className="px-5 py-6 text-sm text-ink-3">Nothing here yet.</p> : (
        <ul className="max-h-[520px] divide-y overflow-y-auto">
          {tables.map((t) => (
            <li key={t.id}>
              <button onClick={() => onSelect(t.id)} className="flex w-full items-center gap-3 px-5 py-2.5 text-left hover:bg-surface-2">
                <span className="tnum w-16 truncate font-bold">{t.label}</span>
                <span className="flex items-center gap-1.5 text-sm text-ink-3"><Users size={14} aria-hidden />{t.seats}</span>
                <span className="ml-auto text-sm capitalize text-ink-3">{t.shape === "rect" ? "long" : t.shape}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function TablePanel({ table, sections, onChange, onRotate, onGone }: { table: DiningTable; sections: Section[]; onChange: (d: FloorData) => void; onRotate: () => void; onGone: () => void }) {
  const [label, setLabel] = useState(table.label);
  const [error, setError] = useState<string | null>(null);
  const patch = async (body: Partial<DiningTable>) => {
    try {
      onChange(await api<FloorData>(`/tables/${table.id}`, { method: "PATCH", body }));
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? (e.fields.label ?? e.message) : "Couldn't save.");
    }
  };
  return (
    <section className="rounded-xl border bg-surface" aria-label={`Table ${table.label}`}>
      <header className="flex items-center justify-between border-b px-5 py-4">
        <h2 className="font-bold">Table {table.label}</h2>
        <Button variant="ghost" size="sm" onClick={onGone}>Done</Button>
      </header>
      <div className="grid gap-5 px-5 py-5">
        <Field label="Label" name="label" error={error ?? undefined} hint="Up to 12 characters. Shown to guests and staff.">
          {(p) => <Input {...p} value={label} maxLength={12} onChange={(e) => setLabel(e.target.value)}
            onBlur={() => label.trim() && label !== table.label && patch({ label: label.trim() })}
            onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} />}
        </Field>
        <div>
          <p className="mb-1.5 text-sm font-semibold">Seats</p>
          <div className="flex items-center gap-3">
            <Button variant="secondary" aria-label="Fewer seats" disabled={table.seats <= 1} onClick={() => patch({ seats: table.seats - 1 })}>−</Button>
            <span className="tnum w-8 text-center text-lg font-bold" aria-live="polite">{table.seats}</span>
            <Button variant="secondary" aria-label="More seats" disabled={table.seats >= 40} onClick={() => patch({ seats: table.seats + 1 })}>+</Button>
          </div>
        </div>
        <div>
          <p className="mb-1.5 text-sm font-semibold">Shape</p>
          <div className="grid grid-cols-3 gap-2">
            {SHAPES.map(({ value, label: l, icon: Icon }) => (
              <button key={value} aria-pressed={table.shape === value} onClick={() => patch({ shape: value })}
                className={cn("flex flex-col items-center gap-1 rounded-lg border-2 py-2.5 text-xs font-semibold transition", table.shape === value ? "border-brand bg-brand-soft text-brand" : "border-line text-ink-2 hover:border-line-strong")}>
                <Icon size={18} aria-hidden />{l}
              </button>
            ))}
          </div>
        </div>
        {sections.length > 1 && (
          <Field label="Section">
            {(p) => <Select {...p} value={table.section_id} onChange={async (e) => { await patch({ section_id: e.target.value }); onGone(); }}>
              {sections.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </Select>}
          </Field>
        )}
        <div className="flex gap-2 border-t pt-4">
          <Button variant="secondary" icon={<RotateCw size={16} aria-hidden />} onClick={onRotate}>Rotate</Button>
          <Button variant="ghost" className="ml-auto text-crit" icon={<Trash2 size={16} aria-hidden />} onClick={async () => {
            onChange(await api<FloorData>(`/tables/${table.id}`, { method: "DELETE" }));
            onGone();
            toast(`Table ${table.label} removed`);
          }}>Remove</Button>
        </div>
      </div>
    </section>
  );
}

export function NameDialog({ open, title, label, placeholder, initial = "", cta, onClose, onSubmit }: {
  open: boolean; title: string; label: string; placeholder?: string; initial?: string; cta: string; onClose: () => void; onSubmit: (name: string) => Promise<void>;
}) {
  const f = useForm({ name: initial });
  useEffect(() => { if (open) f.set("name", initial); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  const submit = f.submit(async (v) => { await onSubmit(v.name.trim()); onClose(); }, (v) => ({ name: v.name.trim() ? undefined : "Enter a name." }));
  return (
    <Dialog open={open} onClose={onClose} title={title}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="name-form" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>{cta}</Button></>}>
      <form id="name-form" onSubmit={submit} noValidate className="grid gap-4">
        {f.formError && <Alert title={f.formError} />}
        <Field label={label} name="name" error={f.errors.name}>
          {(p) => <Input {...p} value={f.values.name} maxLength={60} placeholder={placeholder} onChange={(e) => f.set("name", e.target.value)} />}
        </Field>
      </form>
    </Dialog>
  );
}

function AddTablesDialog({ open, section, onClose, onDone }: { open: boolean; section: Section; onClose: () => void; onDone: (d: FloorData) => void }) {
  const f = useForm({ count: "8", prefix: "T", seats: "4", shape: "square" as Shape });
  const submit = f.submit(async (v) => {
    onDone(await api<FloorData>("/tables/bulk", { body: { section_id: section.id, count: Number(v.count), prefix: v.prefix.trim(), seats: Number(v.seats), shape: v.shape } }));
    onClose();
  }, (v) => ({
    count: Number.isInteger(Number(v.count)) && +v.count >= 1 && +v.count <= 60 ? undefined : "Enter a number from 1 to 60.",
    seats: Number.isInteger(Number(v.seats)) && +v.seats >= 1 && +v.seats <= 40 ? undefined : "Enter a number from 1 to 40.",
  }));
  return (
    <Dialog open={open} onClose={onClose} title={`Add tables to ${section.name}`}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="tables-form" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>Add tables</Button></>}>
      <form id="tables-form" onSubmit={submit} noValidate className="grid gap-5">
        {f.formError && <Alert title={f.formError} />}
        <div className="grid grid-cols-2 gap-4">
          <Field label="How many?" name="count" error={f.errors.count}>
            {(p) => <Input {...p} inputMode="numeric" value={f.values.count} onChange={(e) => f.set("count", e.target.value)} />}
          </Field>
          <Field label="Seats each" name="seats" error={f.errors.seats}>
            {(p) => <Input {...p} inputMode="numeric" value={f.values.seats} onChange={(e) => f.set("seats", e.target.value)} />}
          </Field>
        </div>
        <Field label="Label prefix" name="prefix" hint={`Tables are numbered for you: ${f.values.prefix}01, ${f.values.prefix}02… continuing from the ones you have.`}>
          {(p) => <Input {...p} maxLength={6} value={f.values.prefix} onChange={(e) => f.set("prefix", e.target.value)} />}
        </Field>
        <fieldset>
          <legend className="mb-1.5 text-sm font-semibold">Shape</legend>
          <div className="grid grid-cols-3 gap-2">
            {SHAPES.map(({ value, label, icon: Icon }) => (
              <label key={value} className={cn("flex cursor-pointer flex-col items-center gap-1 rounded-lg border-2 py-3 text-sm font-semibold transition", f.values.shape === value ? "border-brand bg-brand-soft text-brand" : "border-line text-ink-2")}>
                <input type="radio" name="shape" className="sr-only" checked={f.values.shape === value} onChange={() => f.set("shape", value)} />
                <Icon size={20} aria-hidden />{label}
              </label>
            ))}
          </div>
        </fieldset>
      </form>
    </Dialog>
  );
}
