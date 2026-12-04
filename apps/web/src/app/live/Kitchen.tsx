import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { AlertTriangle, ArrowLeft, Boxes, Check, ChefHat, Clock, Flame, ListOrdered, LogOut, Printer, Smartphone, User, Wifi, WifiOff } from "lucide-react";
import { cn } from "@/lib/cn";
import { tr } from "@/lib/i18n";
import { clock, mmss } from "@/lib/time";
import { paper, printedTickets, printHtml, rememberPrinted, setPaper, ticketHtml, type Paper } from "@/lib/print";
import { Alert, Spinner } from "@/ui";
import { api, ApiError, type Kds, type KdsTicket } from "../api";
import { useSession } from "../session";
import { toast } from "../toast";
import { useLive, useTick } from "./useLive";

/** Kitchen display: always dark, big type, readable from a pass two metres away. */
export function Kitchen() {
  const me = useSession((s) => s.me)!;
  const logout = useSession((s) => s.logout);
  const [station, setStation] = useState<string | null>(null);
  const [allDay, setAllDay] = useState(true);
  const live = useLive<Kds>(`/kds/tickets${station ? `?station=${station}` : ""}`, "/ops/events");
  useTick();
  useEffect(() => { document.title = `${me.active!.name} · Kitchen`; }, [me]);
  const kds = live.data;
  const stationName = kds?.stations.find((s) => s.id === station)?.name ?? null;
  const [printOpen, setPrintOpen] = useState(false);
  const [auto, setAuto] = useState(() => localStorage.getItem("dc:autoprint") === "1");
  const [roll, setRoll] = useState<Paper>(paper);
  const queue = useRef(Promise.resolve());
  const print = (t: KdsTicket) => { queue.current = queue.current.then(() => printHtml(ticketHtml(t, stationName, roll))); };
  // Auto-print: each new ticket once per device and station. Tickets already open when it's switched on are not printed.
  useEffect(() => {
    if (!kds || !auto) return;
    const seen = printedTickets(station);
    const fresh = kds.tickets.filter((t) => t.status === "new" && !seen.has(t.order_id));
    if (localStorage.getItem(`dc:printed:${station ?? "all"}`) === null) { kds.tickets.forEach((t) => seen.add(t.order_id)); rememberPrinted(station, seen); return; }
    fresh.forEach((t) => { seen.add(t.order_id); print(t); });
    if (fresh.length) rememberPrinted(station, seen);
  }, [kds, auto, station]); // eslint-disable-line react-hooks/exhaustive-deps
  const post = async (path: string, to: "preparing" | "ready") => {
    try { live.accept(await api<Kds>(path, { body: { to, station_id: station } })); } catch (e) {
      if (!(e instanceof ApiError && e.code === "nothing_to_do")) toast(e instanceof ApiError ? e.message : "That didn't work. Try again.", "crit");
      void live.reload();
    }
  };
  if (!kds) return <div data-theme="dark" className="grid min-h-dvh place-items-center bg-canvas text-ink" role="status" aria-label="Loading">{live.error ? <Alert title="Couldn't load the kitchen">{live.error.message}</Alert> : <Spinner size={28} />}</div>;

  const active = kds.tickets.filter((t) => t.status !== "ready");
  const waiting = kds.tickets.filter((t) => t.status === "ready");
  const counts = new Map<string, number>();
  active.flatMap((t) => t.items).filter((i) => i.status !== "ready").forEach((i) => counts.set(i.name, (counts.get(i.name) ?? 0) + i.qty));
  const lead = ["owner", "manager", "captain"].includes(me.active!.role);
  const tabs = [{ id: null as string | null, name: "All stations", open: kds.open }, ...kds.stations];

  return (
    <div data-theme="dark" className="flex h-dvh flex-col bg-canvas text-ink">
      <header className="flex shrink-0 items-center gap-3 border-b px-4 py-3">
        {lead && <Link to="/app" aria-label="Back to management" title="Back to management" className="grid h-12 w-10 place-items-center rounded-xl text-ink-2 hover:text-ink"><ArrowLeft size={20} aria-hidden /></Link>}
        <h1 className="flex items-center gap-2 pr-2 text-lg font-extrabold"><ChefHat size={22} className="text-accent" aria-hidden /> Kitchen</h1>
        <div role="tablist" aria-label="Station" className="flex min-w-0 flex-1 gap-1.5 overflow-x-auto scrollbar-none">
          {tabs.map((st) => (
            <button key={st.id ?? "all"} role="tab" aria-selected={station === st.id} onClick={() => setStation(st.id)}
              className={cn("flex h-12 shrink-0 items-center gap-2 rounded-xl px-4 text-md font-bold transition", station === st.id ? "bg-ink text-canvas" : "bg-surface-2 text-ink-2 hover:text-ink")}>
              {st.name}<span className={cn("tnum grid h-6 min-w-6 place-items-center rounded-full px-1.5 text-xs", station === st.id ? "bg-canvas/15" : "bg-surface-3")}>{st.open}</span>
            </button>
          ))}
        </div>
        <div className="relative">
          <button onClick={() => setPrintOpen((v) => !v)} aria-expanded={printOpen} aria-label="Printing" title="Printing"
            className={cn("flex h-12 items-center gap-2 rounded-xl px-3 text-sm font-bold", auto ? "bg-surface-3 text-ink" : "text-ink-2 hover:text-ink")}>
            <Printer size={18} aria-hidden /><span className="hidden lg:inline">{auto ? "Auto-print on" : "Print"}</span>
          </button>
          {printOpen && (
            <div role="dialog" aria-label="Printing" className="absolute right-0 top-14 z-20 w-[300px] rounded-xl border bg-surface p-4 shadow-card">
              <label className="flex items-start gap-3 text-sm">
                <input type="checkbox" className="mt-0.5 h-5 w-5" checked={auto} onChange={(e) => { setAuto(e.target.checked); localStorage.setItem("dc:autoprint", e.target.checked ? "1" : "0"); }} />
                <span><b className="block">{tr("Print new tickets automatically")}</b><span className="text-ink-2">On this device, for {stationName ?? "all stations"}. Tickets already open aren't printed.</span></span>
              </label>
              <label className="mt-3 block text-sm font-bold" htmlFor="kot-paper">{tr("Paper")}</label>
              <select id="kot-paper" value={roll} onChange={(e) => { const v = e.target.value as Paper; setRoll(v); setPaper(v); }} className="mt-1 h-10 w-full rounded-lg border bg-surface-2 px-2 text-sm">
                <option value="80">80 mm roll</option><option value="58">58 mm roll</option><option value="a4">A4 sheet</option>
              </select>
              <p className="mt-3 text-xs text-ink-2">Install the receipt printer on this device as a normal printer. To print without the dialog, open this screen in Chrome started with <code className="font-mono">--kiosk-printing</code>.</p>
            </div>
          )}
        </div>
        <button onClick={() => setAllDay((v) => !v)} aria-pressed={allDay} className={cn("hidden h-12 items-center gap-2 rounded-xl px-3 text-sm font-bold lg:flex", allDay ? "bg-surface-3 text-ink" : "text-ink-2")}><ListOrdered size={18} aria-hidden /> All-day</button>
        {["owner", "manager", "chef"].includes(me.active!.role) && <Link to="/app/inventory" className="flex h-12 shrink-0 items-center gap-2 rounded-xl px-3 text-sm font-bold text-ink-2 hover:text-ink"><Boxes size={18} aria-hidden /> <span className="hidden sm:inline">{tr("Stock")}</span><span className="sr-only sm:hidden">{tr("Stock")}</span></Link>}
        <div className="hidden text-right md:block">
          <p className="tnum text-lg font-extrabold">{clock(new Date())}</p>
          <p role="status" className={cn("flex items-center justify-end gap-1 text-2xs font-semibold", live.online ? "text-ok" : "text-warn")}>{live.online ? <><Wifi size={11} aria-hidden /> Live</> : <><WifiOff size={11} aria-hidden /> Reconnecting</>}</p>
        </div>
        <button onClick={() => void logout()} aria-label="Sign out" title="Sign out" className="grid h-12 w-10 place-items-center rounded-xl text-ink-2 hover:text-ink"><LogOut size={18} aria-hidden /></button>
      </header>

      <div className="flex min-h-0 flex-1 overflow-hidden">
        <main className="flex min-w-0 flex-1 items-start gap-3 overflow-x-auto p-3" aria-label="Tickets">
          {kds.tickets.length === 0 && (
            <div className="grid flex-1 place-items-center self-stretch text-center text-ink-2">
              <div><Check size={44} className="mx-auto text-ok" aria-hidden /><p className="mt-3 text-xl font-bold text-ink">{tr("No open tickets")}</p><p className="mt-1 text-md">New orders appear here the moment they're placed.</p></div>
            </div>
          )}
          {active.map((t) => <Ticket key={t.order_id} t={t} age={live.age(t.created_at)} onPrint={() => print(t)} onItem={(id, to) => void post(`/kds/items/${id}`, to)} onBump={(to) => void post(`/kds/tickets/${t.order_id}`, to)} />)}
          {waiting.length > 0 && (
            <section className="flex max-h-full shrink-0 flex-col gap-3 overflow-y-auto" aria-label="Ready, waiting for pickup">
              <h2 className="whitespace-nowrap px-1 pt-1 text-xs font-bold uppercase tracking-wide text-ink-2">Ready · waiting for pickup</h2>
              {waiting.map((t) => <Ticket key={t.order_id} t={t} age={live.age(t.created_at)} done />)}
            </section>
          )}
        </main>
        {allDay && (
          <aside aria-label="All-day counts" className="hidden w-[230px] shrink-0 overflow-y-auto border-l p-4 lg:block">
            <h2 className="text-xs font-bold uppercase tracking-wide text-ink-2">{tr("All-day")}</h2>
            <p className="mb-3 text-xs text-ink-2">{tr("Still to cook, all tickets")}</p>
            <ul className="space-y-2">
              {[...counts.entries()].sort((a, b) => b[1] - a[1]).map(([name, n]) => (
                <li key={name} className="flex items-baseline gap-3"><span className="tnum w-8 text-right text-xl font-extrabold text-accent">{n}</span><span className="text-md font-semibold leading-snug">{name}</span></li>
              ))}
              {counts.size === 0 && <li className="text-sm text-ink-2">{tr("Nothing waiting")}</li>}
            </ul>
          </aside>
        )}
      </div>
    </div>
  );
}

function Ticket({ t, age, done, onItem, onBump, onPrint }: { t: KdsTicket; age: number; done?: boolean; onItem?: (id: string, to: "preparing" | "ready") => void; onBump?: (to: "preparing" | "ready") => void; onPrint?: () => void }) {
  const ratio = age / 60 / t.prep_minutes;
  const state = done ? "done" : ratio > 1 ? "late" : ratio > 0.7 ? "warn" : "ok";
  const anyNew = t.items.some((i) => i.status === "queued");
  return (
    <article aria-label={`Order ${t.number}, table ${t.table_label}`}
      className={cn("flex max-h-full w-[300px] shrink-0 flex-col overflow-hidden rounded-2xl border-2 bg-surface", state === "late" ? "border-crit" : state === "warn" ? "border-warn" : state === "done" ? "border-ok/50" : "border-line-strong")}>
      <div className={cn("flex items-center gap-3 px-4 py-3", state === "late" ? "bg-crit text-canvas" : state === "warn" ? "bg-warn text-canvas" : state === "done" ? "bg-ok-soft" : "bg-surface-3")}>
        <div className="min-w-0 flex-1">
          <p className="flex items-baseline gap-2"><span className="text-2xl font-black leading-none tracking-tight">{t.table_label}</span><span className="text-xs font-bold">#{t.number}</span></p>
          {t.takeaway && <p className="text-xs font-bold">{t.contact_name}{t.pickup_at ? ` · pickup ${new Date(t.pickup_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}` : ""}</p>}
          <p className="mt-1 flex items-center gap-1.5 text-xs font-semibold">{t.source === "guest" ? <><Smartphone size={12} aria-hidden /> Guest phone</> : <><User size={12} aria-hidden /> Waiter</>}</p>
        </div>
        <div className="text-right">
          <p className="tnum flex items-center justify-end gap-1 text-2xl font-black leading-none">{state === "late" ? <Flame size={20} aria-hidden /> : <Clock size={18} className="opacity-70" aria-hidden />}{mmss(age)}</p>
          <p className="mt-1 text-2xs font-bold">{state === "late" ? `LATE · target ${t.prep_minutes} min` : state === "done" ? "Ready" : `Target ${t.prep_minutes} min`}</p>
        </div>
        {onPrint && <button onClick={onPrint} aria-label={`Print ticket ${t.number}`} title="Print ticket" className="grid h-10 w-9 shrink-0 place-items-center rounded-lg hover:bg-black/10"><Printer size={18} aria-hidden /></button>}
      </div>
      {t.allergy_note && <p className="flex items-start gap-2 bg-crit px-4 py-2 text-sm font-extrabold text-canvas"><AlertTriangle size={17} className="mt-0.5 shrink-0" aria-hidden /> ALLERGY · {t.allergy_note}</p>}
      {t.note && <p className="border-b px-4 py-2 text-sm italic text-ink-2">“{t.note}”</p>}
      <ul className="min-h-0 divide-y overflow-y-auto">
        {t.items.map((i) => (
          <li key={i.id}>
            <button disabled={i.status === "ready" || !onItem} onClick={() => onItem?.(i.id, i.status === "queued" ? "preparing" : "ready")}
              aria-label={`${i.qty} ${i.name}, ${i.status === "queued" ? "new, tap to start" : i.status === "preparing" ? "cooking, tap when ready" : "ready"}`}
              className={cn("flex w-full items-start gap-3 px-4 py-3 text-left transition", i.status === "ready" ? "bg-ok-soft/60" : "hover:bg-surface-2")}>
              <span className="tnum w-8 text-xl font-black leading-none">{i.qty}</span>
              <span className="min-w-0 flex-1">
                <span className={cn("block text-lg font-bold leading-snug", i.status === "ready" && "text-ink-2 line-through decoration-2")}>{i.name}</span>
                {i.modifiers.length > 0 && <span className="mt-0.5 block text-sm font-semibold text-accent">{i.modifiers.map((m) => m.name).join(" · ")}</span>}
                {i.note && <span className="mt-0.5 block text-sm italic text-ink-2">“{i.note}”</span>}
              </span>
              <span className={cn("mt-0.5 shrink-0 rounded-lg px-2 py-1 text-2xs font-extrabold uppercase", i.status === "queued" ? "bg-surface-3 text-ink" : i.status === "preparing" ? "bg-info-soft text-ink" : "bg-ok text-canvas")}>
                {i.status === "queued" ? "New" : i.status === "preparing" ? "Cooking" : "Ready"}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {!done && onBump && (
        <button onClick={() => onBump(anyNew ? "preparing" : "ready")} className="m-3 h-14 shrink-0 rounded-xl bg-ink text-md font-extrabold text-canvas transition active:scale-[0.99]">
          {anyNew ? tr("Start all") : tr("Mark all ready")}
        </button>
      )}
    </article>
  );
}
