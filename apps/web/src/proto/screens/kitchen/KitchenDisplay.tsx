import { useState } from "react";
import { AlertTriangle, Clock, Smartphone, User, Wifi, Flame, Check, ChefHat, ListOrdered } from "lucide-react";
import { cn } from "@/lib/cn";
import { mmss } from "@/lib/time";
import { STATIONS, menuItem } from "../../data";
import { modName, useStore } from "../../store";
import type { OrderItem, StationId } from "../../types";

type Filter = "all" | StationId;
interface Ticket { key: string; orderId: string; tableId: string; station: StationId; source: "guest" | "waiter"; firedAt: number; items: OrderItem[] }

export function KitchenDisplay({ compact }: { compact?: boolean }) {
  const s = useStore();
  const [filter, setFilter] = useState<Filter>("all");
  const [showAllDay, setShowAllDay] = useState(!compact);
  const live = s.items.filter((i) => i.state === "received" || i.state === "preparing" || i.state === "ready");
  const map = new Map<string, Ticket>();
  for (const i of live) {
    const k = `${i.orderId}|${i.station}`;
    const o = s.orders.find((x) => x.id === i.orderId)!;
    const t = map.get(k) ?? { key: k, orderId: i.orderId, tableId: i.tableId, station: i.station, source: o.source, firedAt: i.firedAt, items: [] };
    t.items.push(i);
    map.set(k, t);
  }
  const tickets = [...map.values()].filter((t) => filter === "all" || t.station === filter);
  const active = tickets.filter((t) => t.items.some((i) => i.state !== "ready")).sort((a, b) => a.firedAt - b.firedAt);
  const waiting = tickets.filter((t) => t.items.every((i) => i.state === "ready")).sort((a, b) => a.firedAt - b.firedAt);
  const allDay = new Map<string, number>();
  live.filter((i) => i.state !== "ready" && (filter === "all" || i.station === filter)).forEach((i) => allDay.set(i.menuId, (allDay.get(i.menuId) ?? 0) + i.qty));
  const count = (st: Filter) => [...map.values()].filter((t) => (st === "all" || t.station === st) && t.items.some((i) => i.state !== "ready")).length;

  return (
    <div data-theme="dark" className="flex h-full flex-col bg-canvas text-ink">
      <header className="flex shrink-0 items-center gap-3 border-b px-4 py-3">
        <span className="flex items-center gap-2 pr-2 text-lg font-extrabold"><ChefHat size={22} className="text-accent" /> Kitchen</span>
        <div role="tablist" aria-label="Station" className="flex min-w-0 flex-1 gap-1.5 overflow-x-auto scrollbar-none">
          {([{ id: "all", name: "All stations" }, ...STATIONS] as { id: Filter; name: string }[]).map((st) => (
            <button key={st.id} role="tab" aria-selected={filter === st.id} onClick={() => setFilter(st.id)}
              className={cn("flex h-12 shrink-0 items-center gap-2 rounded-xl px-4 text-[15px] font-bold transition", filter === st.id ? "bg-ink text-canvas" : "bg-surface-2 text-ink-2 hover:text-ink")}>
              {st.name}<span className={cn("tnum grid h-6 min-w-6 place-items-center rounded-full px-1.5 text-xs", filter === st.id ? "bg-canvas/15" : "bg-surface-3")}>{count(st.id)}</span>
            </button>
          ))}
        </div>
        <button onClick={() => setShowAllDay((v) => !v)} aria-pressed={showAllDay} className={cn("hidden h-12 items-center gap-2 rounded-xl px-3 text-sm font-bold lg:flex", compact && "lg:hidden", showAllDay ? "bg-surface-3 text-ink" : "text-ink-3")}><ListOrdered size={18} /> All-day</button>
        <div className={cn("hidden text-right md:block", compact && "md:hidden")}>
          <div className="tnum text-lg font-extrabold">{new Date(s.now).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}</div>
          <div className="flex items-center justify-end gap-1 text-2xs font-semibold text-ok"><Wifi size={11} /> Live</div>
        </div>
      </header>

      <div className="flex min-h-0 flex-1 overflow-hidden">
        <div className="flex min-w-0 flex-1 items-start gap-3 overflow-x-auto p-3">
          {active.length === 0 && waiting.length === 0 && (
            <div className="grid flex-1 place-items-center text-center text-ink-3"><div><Check size={44} className="mx-auto text-ok" /><p className="mt-3 text-xl font-bold text-ink">No open tickets</p><p className="mt-1">New orders appear here the moment they are confirmed.</p></div></div>
          )}
          {active.map((t) => <TicketCard key={t.key} t={t} now={s.now} showStation={filter === "all"} />)}
          {waiting.length > 0 && (
            <div className="flex shrink-0 flex-col gap-3">
              <div className="whitespace-nowrap px-1 pt-1 text-xs font-bold uppercase tracking-wide text-ink-3">Ready · waiting for pickup</div>
              {waiting.map((t) => <TicketCard key={t.key} t={t} now={s.now} showStation={filter === "all"} compact />)}
            </div>
          )}
        </div>
        {showAllDay && (
          <aside aria-label="All-day counts" className="hidden w-[220px] shrink-0 overflow-y-auto border-l p-4 lg:block">
            <h2 className="text-xs font-bold uppercase tracking-wide text-ink-3">All-day</h2>
            <p className="mb-3 text-2xs text-ink-3">Still to cook, all tickets</p>
            <ul className="space-y-2">
              {[...allDay.entries()].sort((a, b) => b[1] - a[1]).map(([id, n]) => (
                <li key={id} className="flex items-baseline gap-3"><span className="tnum w-8 text-right text-xl font-extrabold text-accent">{n}</span><span className="text-[15px] font-semibold leading-tight">{menuItem(id).name}</span></li>
              ))}
              {allDay.size === 0 && <li className="text-sm text-ink-3">Nothing waiting</li>}
            </ul>
          </aside>
        )}
      </div>
    </div>
  );
}

function TicketCard({ t, now, showStation, compact }: { t: Ticket; now: number; showStation: boolean; compact?: boolean }) {
  const s = useStore();
  const st = STATIONS.find((x) => x.id === t.station)!;
  const age = (now - t.firedAt) / 1000;
  const ratio = age / 60 / st.targetMin;
  const state = compact ? "done" : ratio > 1 ? "late" : ratio > 0.7 ? "warn" : "ok";
  const allergy = t.items.find((i) => i.allergy);
  return (
    <article className={cn("flex max-h-full w-[290px] shrink-0 flex-col overflow-hidden rounded-2xl border-2 bg-surface", state === "late" ? "border-crit" : state === "warn" ? "border-warn" : state === "done" ? "border-ok/50 opacity-80" : "border-line-strong")}>
      <div className={cn("flex items-center gap-3 px-4 py-3", state === "late" ? "bg-crit text-canvas" : state === "warn" ? "bg-warn text-canvas" : state === "done" ? "bg-ok-soft" : "bg-surface-3")}>
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline gap-2"><span className="text-[26px] font-black leading-none tracking-tight">T{t.tableId.slice(1)}</span><span className="text-xs font-bold">#{t.orderId.replace(/\D/g, "")}</span></div>
          <div className="mt-1 flex items-center gap-1.5 text-xs font-semibold">{t.source === "guest" ? <Smartphone size={12} /> : <User size={12} />}{t.source === "guest" ? "QR" : "Waiter"}{showStation && <> · {st.name}</>}</div>
        </div>
        <div className="text-right">
          <div className="tnum flex items-center gap-1 text-[24px] font-black leading-none">{state === "late" ? <Flame size={20} /> : <Clock size={18} className="opacity-70" />}{mmss(age)}</div>
          <div className="mt-1 text-2xs font-bold">{state === "late" ? `LATE · target ${st.targetMin}m` : state === "done" ? "Ready" : `Target ${st.targetMin}m`}</div>
        </div>
      </div>
      {allergy && <div className="flex items-center gap-2 bg-crit px-4 py-2 text-sm font-extrabold text-canvas"><AlertTriangle size={17} /> ALLERGY · {allergy.allergy}</div>}
      <ul className="min-h-0 divide-y overflow-y-auto">
        {t.items.map((i) => (
          <li key={i.id}>
            <button onClick={() => s.advanceItem(i.id)} disabled={i.state === "ready"} className={cn("flex w-full items-start gap-3 px-4 py-3 text-left transition", i.state === "ready" ? "bg-ok-soft/60" : "hover:bg-surface-2 active:bg-surface-3")}>
              <span className="tnum w-8 text-[22px] font-black leading-none">{i.qty}</span>
              <span className="min-w-0 flex-1">
                <span className={cn("block text-[17px] font-bold leading-snug", i.state === "ready" && "text-ink-3 line-through decoration-2")}>{menuItem(i.menuId).name}</span>
                {i.mods.length > 0 && <span className="mt-0.5 block text-sm font-semibold text-accent">{i.mods.map(modName).join(" · ")}</span>}
                {i.note && <span className="mt-0.5 block text-sm italic text-ink-2">“{i.note}”</span>}
              </span>
              <span className={cn("mt-0.5 shrink-0 rounded-lg px-2 py-1 text-2xs font-extrabold uppercase", i.state === "received" ? "bg-surface-3 text-ink-2" : i.state === "preparing" ? "bg-brand-soft text-brand" : "bg-ok text-canvas")}>
                {i.state === "received" ? "New" : i.state === "preparing" ? "Cooking" : "Ready"}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {!compact && (
        <button onClick={() => s.bumpTicket(t.orderId, t.station)} className="m-3 h-14 rounded-xl bg-ink text-[16px] font-extrabold text-canvas transition active:scale-[0.99]">
          {t.items.some((i) => i.state === "received") ? "Start all" : "Mark all ready"}
        </button>
      )}
    </article>
  );
}
