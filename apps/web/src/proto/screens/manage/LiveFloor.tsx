import { useState } from "react";
import { X, Users, Cctv, CircleAlert, Hand, CalendarClock, ShieldCheck, Timer, Utensils, Wallet, Brush, Eye, AlertTriangle } from "lucide-react";
import { cn } from "@/lib/cn";
import { fmt } from "@/lib/money";
import { mmss } from "@/lib/time";
import { Avatar, Badge, Button, Segmented, type Tone } from "@/ui";
import { firstName, menuItem, staffName } from "../../data";
import { billFor, modName, tableStatus, taskLabel, useStore, type TableStatus } from "../../store";
import type { Table } from "../../types";
import { TASK_ICON } from "./EOperator";

const toneCls: Record<TableStatus["tone"], { card: string; chip: string }> = {
  crit: { card: "border-crit bg-crit-soft ring-2 ring-crit/25", chip: "bg-crit text-ink-inverse" },
  ok: { card: "border-ok/60 bg-ok-soft", chip: "bg-ok text-ink-inverse" },
  accent: { card: "border-accent/70 bg-accent-soft", chip: "bg-accent text-accent-ink" },
  brand: { card: "border-brand/35 bg-brand-soft", chip: "bg-brand text-brand-ink" },
  warn: { card: "border-warn/60 bg-warn-soft", chip: "bg-warn text-ink-inverse" },
  info: { card: "border-info/50 bg-info-soft", chip: "bg-info text-ink-inverse" },
  neutral: { card: "border-line-strong bg-surface", chip: "bg-surface-3 text-ink-2" },
  reserved: { card: "border-dashed border-ink-3/60 bg-surface", chip: "bg-surface-3 text-ink-2" },
};
const badgeTone = (t: TableStatus["tone"]): Tone => (t === "reserved" ? "neutral" : t);

export function LiveFloor({ selected, onSelect }: { selected: string | null; onSelect: (id: string | null) => void }) {
  const s = useStore();
  const [section, setSection] = useState<"all" | "hall" | "garden">("all");
  const [attention, setAttention] = useState(false);
  const statuses = Object.fromEntries(s.tables.map((t) => [t.id, tableStatus(s, t)]));
  const visible = (t: Table) => (section === "all" || t.section === section) && (!attention || ["crit", "ok", "accent", "warn"].includes(statuses[t.id].main.tone));
  const seatedGuests = s.sessions.filter((x) => s.tables.some((t) => t.sessionId === x.id)).reduce((a, x) => a + x.guests, 0);
  const sel = s.tables.find((t) => t.id === selected) ?? null;

  return (
    <div className="flex min-h-[calc(100dvh-113px)]">
      <div className="min-w-0 flex-1 px-4 py-6 md:px-6">
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl font-extrabold tracking-tight">Live floor</h1>
            <p className="text-sm text-ink-2">{s.tables.filter((t) => t.sessionId).length} of {s.tables.length} tables seated · {seatedGuests} guests · updated live</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Segmented label="Section" value={section} onChange={setSection} options={[{ value: "all", label: "All" }, { value: "hall", label: "Main hall" }, { value: "garden", label: "Garden" }]} />
            <button onClick={() => setAttention((a) => !a)} aria-pressed={attention}
              className={cn("inline-flex h-10 items-center gap-2 rounded-lg border px-3 text-sm font-semibold transition", attention ? "border-crit bg-crit-soft text-crit" : "bg-surface text-ink-2 hover:text-ink")}>
              <CircleAlert size={16} /> Needs action
            </button>
          </div>
        </div>

        <div className="overflow-x-auto rounded-2xl border bg-surface p-3 md:p-4">
          <div className="relative mx-auto aspect-[1000/600] min-w-[820px] max-w-[1180px] rounded-xl bg-surface-2 [background-image:radial-gradient(hsl(var(--line-strong))_1px,transparent_1px)] [background-size:20px_20px]">
            <Zone x={30} y={20} w={590} h={560} label="Main hall" />
            <Zone x={660} y={20} w={300} h={560} label="Garden" />
            <div className="absolute flex items-center justify-center rounded-md bg-surface-3 text-2xs font-bold uppercase tracking-wide text-ink-3" style={{ left: "13%", top: "6.5%", width: "36%", height: "4%" }}>Kitchen pass</div>
            <div className="absolute flex items-center justify-center rounded-lg border border-dashed border-line-strong text-xs font-semibold text-ink-3" style={{ left: "45%", top: "71%", width: "15%", height: "14%" }}>Reception</div>
            <div className="absolute bottom-[1%] text-2xs font-bold uppercase tracking-wide text-ink-3" style={{ left: "6%" }}>Entrance ↓</div>
            {s.tables.map((t) => {
              const st = statuses[t.id];
              const dim = !visible(t);
              const sess = s.sessions.find((x) => x.id === t.sessionId);
              const isSel = t.id === selected;
              const allergy = s.items.some((i) => i.tableId === t.id && i.allergy && i.state !== "served");
              return (
                <button
                  key={t.id}
                  onClick={() => onSelect(isSel ? null : t.id)}
                  aria-pressed={isSel}
                  aria-label={`${t.id}, ${st.main.label}`}
                  className={cn(
                    "absolute flex flex-col justify-between border-[1.5px] p-2 text-left transition-all duration-200 hover:-translate-y-0.5 hover:shadow-pop",
                    t.round ? "rounded-[28px] px-3" : "rounded-xl",
                    toneCls[st.main.tone].card,
                    st.main.tone === "crit" && "animate-pulse-ring",
                    dim && "opacity-25",
                    isSel && "outline outline-[3px] outline-offset-2 outline-ink",
                  )}
                  style={{ left: `${(t.x / 1000) * 100}%`, top: `${(t.y / 600) * 100}%`, width: `${(t.w / 1000) * 100}%`, height: `${(t.h / 600) * 100}%` }}
                >
                  <span className="flex items-start justify-between gap-1">
                    <span className="text-[15px] font-extrabold leading-none tracking-tight">{t.id}</span>
                    <span className="flex items-center gap-1 text-ink-3">
                      {allergy && <AlertTriangle size={13} className="text-crit" aria-label="Allergy on order" />}
                      {t.camera === "stale" && <Cctv size={13} className="text-warn" aria-label="Camera stale" />}
                      {sess && <span className="tnum text-[11px] font-semibold text-ink-2">{sess.guests}<Users size={11} className="ml-0.5 inline -translate-y-px" /></span>}
                    </span>
                  </span>
                  <span className={cn("self-start truncate rounded-full px-2 py-0.5 text-[10.5px] font-bold leading-tight", toneCls[st.main.tone].chip, "max-w-full")}>{t.round ? st.main.short : st.main.label}</span>
                  {!t.round && (
                    <span className="flex items-center justify-between text-[10.5px] text-ink-3">
                      <span className="truncate">{firstName(t.primary)}</span>
                      {st.secondary.length > 0 && <span className="font-semibold text-ink-2">+{st.secondary.length}</span>}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </div>
        <Legend />
      </div>

      {sel && (
        <div className="fixed inset-0 z-50 2xl:hidden">
          <button aria-label="Close table detail" className="absolute inset-0 bg-ink/30 animate-fade-in" onClick={() => onSelect(null)} />
          <div className="absolute inset-y-0 right-0 w-[420px] max-w-full overflow-y-auto bg-surface shadow-pop animate-slide-up">
            <button aria-label="Close" onClick={() => onSelect(null)} className="absolute right-4 top-5 z-10 grid h-9 w-9 place-items-center rounded-full bg-surface-3 text-ink-2 hover:text-ink"><X size={18} /></button>
            <TableDetail t={sel} />
          </div>
        </div>
      )}
      <aside aria-label="Table detail" className="hidden border-l bg-surface 2xl:sticky 2xl:top-[113px] 2xl:block 2xl:h-[calc(100dvh-113px)] 2xl:w-[400px] 2xl:shrink-0 2xl:overflow-y-auto">
        {sel ? <TableDetail t={sel} /> : (
          <div className="grid h-full min-h-[240px] place-items-center p-8 text-center">
            <div>
              <span className="mx-auto mb-4 grid h-14 w-14 place-items-center rounded-2xl bg-surface-3 text-ink-3"><Eye size={24} /></span>
              <p className="font-bold">Select a table</p>
              <p className="mt-1 text-sm text-ink-3">See occupancy, session, orders, requests, payment and cleaning side by side.</p>
            </div>
          </div>
        )}
      </aside>
    </div>
  );
}

function Zone({ x, y, w, h, label }: { x: number; y: number; w: number; h: number; label: string }) {
  return (
    <div className="absolute rounded-2xl border border-line-strong/70" style={{ left: `${x / 10}%`, top: `${(y / 600) * 100}%`, width: `${w / 10}%`, height: `${(h / 600) * 100}%` }}>
      <span className="absolute -top-0 right-3 -translate-y-1/2 bg-surface-2 px-1.5 text-2xs font-bold uppercase tracking-wide text-ink-3">{label}</span>
    </div>
  );
}

function Legend() {
  const items: [TableStatus["tone"], string][] = [["crit", "Needs service"], ["ok", "Food ready"], ["accent", "Bill pending"], ["warn", "Awaiting order"], ["brand", "Dining / preparing"], ["info", "Cleaning"], ["reserved", "Reserved"], ["neutral", "Available"]];
  return (
    <ul className="mt-4 flex flex-wrap gap-x-5 gap-y-2 text-sm text-ink-2" aria-label="Legend">
      {items.map(([tone, l]) => <li key={l} className="flex items-center gap-2"><span className={cn("h-3.5 w-3.5 rounded border-[1.5px]", toneCls[tone].card)} />{l}</li>)}
    </ul>
  );
}

function TableDetail({ t }: { t: Table }) {
  const s = useStore();
  const st = tableStatus(s, t);
  const sess = s.sessions.find((x) => x.id === t.sessionId);
  const tasks = s.tasks.filter((k) => k.tableId === t.id && k.state !== "completed");
  const items = s.items.filter((i) => i.tableId === t.id);
  const bill = billFor(s, t.id);
  const mins = sess ? Math.round((s.now - sess.startedAt) / 60000) : 0;
  const prepping = items.filter((i) => i.state === "received" || i.state === "preparing").length;
  const ready = items.filter((i) => i.state === "ready").length;
  const served = items.filter((i) => i.state === "served").length;

  const rows: { icon: typeof Users; label: string; value: React.ReactNode; tone?: Tone }[] = [
    { icon: Cctv, label: "Occupancy", value: t.camera === "stale" ? "Unknown: camera stale" : t.occupancy === "occupied" ? `Occupied · about ${t.guestEstimate} guests (camera)` : "Vacant (camera)", tone: t.camera === "stale" ? "warn" : undefined },
    { icon: ShieldCheck, label: "Dining session", value: sess ? `Open ${mins} min · ${sess.guests} guests (host confirmed)` : t.reservation ? `None · reserved for ${t.reservation.name}, ${t.reservation.party} at ${t.reservation.at}` : "None" },
    { icon: Utensils, label: "Orders", value: items.length ? `${prepping} preparing · ${ready} ready · ${served} served` : sess ? "Nothing ordered yet" : "—", tone: ready ? "ok" : undefined },
    { icon: Hand, label: "Service", value: tasks.length ? tasks.map((k) => `${taskLabel(k.type)} (${k.state === "assigned" ? "waiting" : "acknowledged"})`).join(", ") : "No open requests", tone: tasks.some((k) => k.state === "assigned") ? "crit" : undefined },
    { icon: Wallet, label: "Payment", value: sess?.paid ? "Paid, verified by provider" : sess?.billRequested ? `Bill requested · ${fmt(bill.total)}` : items.length ? `Running total ${fmt(bill.total)}` : "—", tone: sess?.billRequested && !sess.paid ? "accent" : undefined },
    { icon: Brush, label: "Cleaning", value: t.needsCleaning ? "Reset in progress (Sunita)" : "Clean" },
  ];

  return (
    <div className="p-5 md:p-6">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-2xl font-extrabold tracking-tight">Table {t.id.slice(1)}</h2>
            <Badge tone={badgeTone(st.main.tone)}>{st.main.label}</Badge>
          </div>
          <p className="mt-1 text-sm text-ink-3">{t.section === "hall" ? "Main hall" : "Garden"} · {t.seats} seats</p>
        </div>
      </div>

      <div className="mt-4 flex items-center gap-3 rounded-xl border p-3">
        <Avatar name={staffName(t.primary)} size={36} />
        <div className="min-w-0 flex-1 text-sm">
          <div className="font-bold">{staffName(t.primary)}</div>
          <div className="text-ink-3">Primary · backup {firstName(t.backup)} · captain Vikram</div>
        </div>
        <Button variant="secondary" size="sm">Reassign</Button>
      </div>

      <h3 className="mb-2 mt-5 text-xs font-bold text-ink-3">Table state, tracked separately</h3>
      <dl className="divide-y rounded-xl border">
        {rows.map((r) => (
          <div key={r.label} className="flex gap-3 p-3">
            <r.icon size={17} className={cn("mt-0.5 shrink-0", r.tone === "crit" ? "text-crit" : r.tone === "warn" ? "text-warn" : r.tone === "ok" ? "text-ok" : r.tone === "accent" ? "text-accent-text" : "text-ink-3")} />
            <div className="min-w-0">
              <dt className="text-xs font-semibold text-ink-3">{r.label}</dt>
              <dd className={cn("text-sm font-medium", r.tone === "crit" && "text-crit")}>{r.value}</dd>
            </div>
          </div>
        ))}
      </dl>

      {tasks.length > 0 && (
        <>
          <h3 className="mb-2 mt-5 text-xs font-bold text-ink-3">Open requests</h3>
          <ul className="space-y-2">
            {tasks.map((k) => {
              const Icon = TASK_ICON[k.type];
              return (
                <li key={k.id} className={cn("flex items-center gap-3 rounded-xl p-3", k.state === "assigned" ? "bg-crit-soft" : "bg-surface-3")}>
                  <Icon size={18} className={k.state === "assigned" ? "text-crit" : "text-ink-2"} />
                  <div className="min-w-0 flex-1 text-sm">
                    <div className="font-bold">{taskLabel(k.type)}</div>
                    <div className="text-ink-2">{k.state === "assigned" ? `Waiting for ${firstName(k.assignee)}` : `${firstName(k.assignee)} acknowledged`}{k.confidence ? ` · camera ${Math.round(k.confidence * 100)}%` : ""}</div>
                  </div>
                  <span className="tnum flex items-center gap-1 text-sm font-bold"><Timer size={14} />{mmss((s.now - k.createdAt) / 1000)}</span>
                </li>
              );
            })}
          </ul>
        </>
      )}

      {items.length > 0 && (
        <>
          <h3 className="mb-2 mt-5 text-xs font-bold text-ink-3">Order</h3>
          <ul className="divide-y rounded-xl border text-sm">
            {items.map((i) => (
              <li key={i.id} className="flex items-center gap-3 px-3 py-2.5">
                <span className="tnum w-6 font-bold">{i.qty}×</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{menuItem(i.menuId).name}</span>
                  {(i.mods.length > 0 || i.allergy) && <span className="block truncate text-xs text-ink-3">{[...i.mods.map(modName), i.allergy].filter(Boolean).join(" · ")}</span>}
                </span>
                <Badge tone={i.state === "ready" ? "ok" : i.state === "served" ? "neutral" : "brand"}>{i.state === "received" ? "Queued" : i.state[0].toUpperCase() + i.state.slice(1)}</Badge>
              </li>
            ))}
            <li className="flex justify-between px-3 py-2.5 font-bold"><span>Total incl. GST</span><span className="tnum">{fmt(bill.total)}</span></li>
          </ul>
        </>
      )}

      <div className="mt-5 grid grid-cols-2 gap-2">
        {!sess ? <Button className="col-span-2" icon={<CalendarClock size={16} />}>Seat guests</Button> : (
          <>
            <Button variant="secondary" onClick={() => s.request(t.id, "gesture", "camera", 0.88)} icon={<Hand size={16} />}>Simulate gesture</Button>
            <Button variant="secondary" onClick={() => s.requestBill(t.id)} disabled={sess.billRequested} icon={<Wallet size={16} />}>Request bill</Button>
          </>
        )}
      </div>
      <p className="mt-3 text-xs text-ink-3">Camera readings never close a session, mark a table paid or free it. Those need staff confirmation.</p>
    </div>
  );
}
