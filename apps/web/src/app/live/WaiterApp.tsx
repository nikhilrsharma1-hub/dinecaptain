import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { Bell, BellRing, Brush, Cctv, Check, ChefHat, Droplets, Hand, LayoutGrid, LogOut, MessageSquare, Mic, Plus, Receipt, Search, Smartphone, Users, Utensils, Volume2, VolumeX, WifiOff } from "lucide-react";
import { cn } from "@/lib/cn";
import { tr } from "@/lib/i18n";
import { fmt } from "@/lib/money";
import { mmss } from "@/lib/time";
import { Alert, Avatar, Button, Spinner } from "@/ui";
import { api, ApiError, ROLE_LABEL, type Board, type BoardTable, type LiveMenu, type LiveMenuItem, type LiveTask, type TaskKind } from "../api";
import { confirmAsk } from "../components/Confirm";
import { Dialog } from "../components/Dialog";
import { DietMark } from "../components/DietMark";
import { useSession } from "../session";
import { toast } from "../toast";
import { addLine, cartCount, cartTotal, findItem, ITEM_STATUS, ItemSheet, needsChoice, optionNames, setQty, Stepper, TASK_LABEL, unitPrice, type CartLine } from "./order";
import { ReasonDialog } from "./Billing";
import { listenOnce, parseOrder, speechSupported } from "@/lib/voice";
import { PushCard } from "../components/PushCard";
import { newKey, useLive, useTick } from "./useLive";

type Tab = "tasks" | "tables" | "order";
export const TASK_ICON: Record<TaskKind, typeof Hand> = { call_waiter: Hand, water: Droplets, bill: Receipt, serve: Utensils, clean: Brush, other: MessageSquare, greet: Users };
export const STATE_LABEL = { free: "Free", seated: "Seated", ordered: "Dining", attention: "Needs attention", cleaning: "Needs reset" } as const;
const ESCALATE = [30, 60, 120];
const NEXT_STEP = ["Reminder in", "Goes to backup in", "Goes to captain in"];
const DONE_LABEL: Record<TaskKind, string> = { call_waiter: "Attended", water: "Water served", bill: "Bill delivered", serve: "Served", clean: "Table is ready", other: "Done", greet: "Greeted" };
const LEADS = ["owner", "manager", "captain"];

/** A short two-tone chime, made in the browser so there is no audio file to load. Silent if the browser blocks it. */
function chime() {
  try {
    const ctx = new AudioContext();
    [880, 1175].forEach((f, i) => {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.frequency.value = f; o.connect(g); g.connect(ctx.destination);
      g.gain.setValueAtTime(0.0001, ctx.currentTime + i * 0.16);
      g.gain.exponentialRampToValueAtTime(0.25, ctx.currentTime + i * 0.16 + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + i * 0.16 + 0.3);
      o.start(ctx.currentTime + i * 0.16); o.stop(ctx.currentTime + i * 0.16 + 0.32);
    });
    window.setTimeout(() => void ctx.close(), 900);
    navigator.vibrate?.([180, 80, 180]);
  } catch { /* no audio on this device */ }
}

export function WaiterApp() {
  const me = useSession((s) => s.me)!;
  const logout = useSession((s) => s.logout);
  const role = me.active!.role;
  const lead = LEADS.includes(role);
  const canOrder = lead || role === "waiter";
  const [tab, setTab] = useState<Tab>("tasks");
  const [orderFor, setOrderFor] = useState<string | null>(null);
  const [detail, setDetail] = useState<string | null>(null);
  const [sound, setSound] = useState(() => { try { return localStorage.getItem("dc-sound") !== "off"; } catch { return true; } });
  const live = useLive<Board>("/ops/board", "/ops/events");
  useTick();
  const board = live.data;

  // Ring when a task we haven't seen before arrives.
  const seen = useRef<Set<string> | null>(null);
  useEffect(() => {
    if (!board) return;
    const open = board.tasks.filter((t) => t.status === "open").map((t) => t.id);
    if (seen.current && sound && open.some((id) => !seen.current!.has(id))) chime();
    seen.current = new Set(open);
  }, [board, sound]);
  useEffect(() => { document.title = `${me.active!.name} · Floor`; }, [me]);

  const [closing, setClosing] = useState<BoardTable | null>(null);
  const act = async (path: string, done?: string, body?: unknown) => {
    try { live.accept(await api<Board>(path, { method: "POST", body })); if (done) toast(done); } catch (e) {
      toast(e instanceof ApiError ? e.message : "That didn't work. Try again.", "crit");
      void live.reload();
    }
  };

  if (!board) return <div className="grid min-h-dvh place-items-center text-brand" role="status" aria-label="Loading">{live.error ? <Alert title="Couldn't load the floor">{live.error.message}</Alert> : <Spinner size={28} />}</div>;

  const fresh = board.tasks.filter((t) => t.status === "open");
  const mine = board.tasks.filter((t) => t.status === "acked" && t.mine);
  const others = board.tasks.filter((t) => t.status === "acked" && !t.mine);
  const table = board.tables.find((t) => t.id === detail) ?? null;
  const TABS = [["tasks", "Tasks", Bell, fresh.length], ["tables", "Tables", LayoutGrid, 0], ...(canOrder ? [["order", "Order", Plus, 0] as const] : [])] as const;

  return (
    <div className="min-h-dvh bg-surface-3">
      <div className="mx-auto flex min-h-dvh w-full max-w-[560px] flex-col bg-canvas shadow-card">
        <PushCard compact />
        <div className="bg-brand text-brand-ink">
          <header className="flex items-center gap-3 px-4 pb-3 pt-4">
            <Avatar name={me.user.full_name || me.user.email} size={40} className="ring-2 ring-white/30" />
            <div className="min-w-0 flex-1">
              <p className="truncate text-md font-bold leading-tight">{me.user.full_name || me.user.email}</p>
              <p className="truncate text-xs font-semibold">{ROLE_LABEL[role]} · {me.active!.name}</p>
            </div>
            {!live.online && <span className="flex items-center gap-1 text-xs font-semibold" role="status"><WifiOff size={13} aria-hidden /> Reconnecting</span>}
            <select aria-label="My availability" value={board.my_availability ?? "on_duty"} className="h-10 rounded-full border-0 bg-white/15 px-3 text-xs font-bold text-brand-ink"
              onChange={async (e) => {
                try { await api("/staff/availability", { method: "PUT", body: { availability: e.target.value } }); void live.reload(); toast(e.target.value === "on_duty" ? "You're on duty" : e.target.value === "on_break" ? "On a break: new calls go to your backup" : "You're off: no new calls"); }
                catch { toast("Couldn't change that. Try again.", "crit"); }
              }}>
              <option className="text-ink" value="on_duty">{tr("On duty")}</option><option className="text-ink" value="on_break">{tr("On break")}</option><option className="text-ink" value="off">{tr("Off")}</option>
            </select>
            <button onClick={() => { const v = !sound; setSound(v); try { localStorage.setItem("dc-sound", v ? "on" : "off"); } catch { /* ignore */ } if (v) chime(); }}
              aria-pressed={sound} aria-label="Sound alerts" title="Sound alerts" className="grid h-10 w-10 place-items-center rounded-full bg-white/15">
              {sound ? <Volume2 size={18} aria-hidden /> : <VolumeX size={18} aria-hidden />}
            </button>
            <button onClick={() => void logout()} aria-label="Sign out" title="Sign out" className="grid h-10 w-10 place-items-center rounded-full bg-white/15"><LogOut size={18} aria-hidden /></button>
          </header>
          <dl className="grid grid-cols-3 border-t border-white/15 text-center text-xs">
            <div className="py-2.5"><dd className="tnum text-lg font-extrabold">{fresh.length}</dd><dt className="font-medium">{tr("New")}</dt></div>
            <div className="py-2.5"><dd className="tnum text-lg font-extrabold">{mine.length}</dd><dt className="font-medium">{tr("In progress")}</dt></div>
            <div className="py-2.5"><dd className="tnum text-lg font-extrabold">{board.tables.filter((t) => t.session).length}</dd><dt className="font-medium">{tr("Tables seated")}</dt></div>
          </dl>
        </div>

        <main className="min-h-0 flex-1 pb-24">
          {tab === "tasks" && (
            <div className="space-y-3 p-4">
              <h1 className="sr-only">{tr("Tasks")}</h1>
              {board.tasks.length === 0 && (
                <div className="mt-12 text-center">
                  <span className="mx-auto grid h-16 w-16 place-items-center rounded-full bg-ok-soft text-ok"><Check size={30} aria-hidden /></span>
                  <p className="mt-4 text-lg font-bold">{tr("All clear")}</p>
                  <p className="mx-auto mt-1 max-w-[280px] text-sm text-ink-2">Table calls and food ready to serve appear here the moment they happen.</p>
                </div>
              )}
              {[...fresh, ...mine].map((t) => <TaskCard key={t.id} t={t} age={live.age(t.created_at)} onAck={() => void act(`/ops/tasks/${t.id}/ack`)} onDone={() => void act(`/ops/tasks/${t.id}/done`, "Done")} board={board} />)}
              {others.length > 0 && <h2 className="pt-2 text-xs font-bold uppercase tracking-wide text-ink-2">{tr("Being handled by the team")}</h2>}
              {others.map((t) => <TaskCard key={t.id} t={t} age={live.age(t.created_at)} onAck={() => undefined} onDone={() => void act(`/ops/tasks/${t.id}/done`, "Done")} board={board} />)}
              {lead && <p className="pt-2 text-center text-sm"><Link to="/app" className="font-semibold text-brand underline-offset-2 hover:underline">{tr("Open the management view")}</Link></p>}
            </div>
          )}
          {tab === "tables" && <Tables board={board} onOpen={setDetail} />}
          {tab === "order" && canOrder && <QuickOrder board={board} tableId={orderFor} setTable={setOrderFor} onSent={(b) => { live.accept(b); setTab("tables"); }} />}
        </main>

        <nav aria-label="Sections" className="safe-b fixed inset-x-0 bottom-0 z-30 mx-auto grid w-full max-w-[560px] auto-cols-fr grid-flow-col border-t bg-surface pt-1.5">
          {TABS.map(([id, label, Icon, n]) => (
            <button key={id} onClick={() => setTab(id)} aria-current={tab === id ? "page" : undefined}
              className={cn("relative flex min-h-12 flex-col items-center justify-center gap-0.5 text-xs font-semibold", tab === id ? "text-brand" : "text-ink-2")}>
              <Icon size={22} strokeWidth={tab === id ? 2.4 : 2} aria-hidden />{tr(label)}
              {n > 0 && <span className="tnum absolute left-1/2 top-0 ml-2 grid h-[18px] min-w-[18px] place-items-center rounded-full bg-crit px-1 text-2xs font-bold text-ink-inverse">{n}<span className="sr-only"> new</span></span>}
            </button>
          ))}
        </nav>
      </div>

      <TableSheet table={table} lead={lead} canOrder={canOrder} onClose={() => setDetail(null)}
        onOrder={(id) => { setOrderFor(id); setDetail(null); setTab("order"); }}
        onSeat={(id) => void act(`/ops/tables/${id}/seat`, "Table marked as seated")}
        onClose2={async (t) => {
          setDetail(null);
          if (!settled(t)) { setClosing(t); return; }
          if (!(await confirmAsk({ title: `Close table ${t.label}?`, body: "The guests' phones are signed out of this table and it goes to the reset list.", cta: "Close table" }))) return;
          await act(`/ops/sessions/${t.session!.id}/close`, `Table ${t.label} closed`);
        }} />
      {closing && <CloseUnpaid table={closing} onClose={() => setClosing(null)}
        onSubmit={async (reason) => { const t = closing; setClosing(null); await act(`/ops/sessions/${t.session!.id}/close`, `Table ${t.label} closed`, { reason }); }} />}
    </div>
  );
}

function TaskCard({ t, age, onAck, onDone, board }: { t: LiveTask; age: number; onAck: () => void; onDone: () => void; board: Board }) {
  const Icon = TASK_ICON[t.kind];
  const fresh = t.status === "open";
  const urgent = fresh && (t.escalation_level >= 1 || ["call_waiter", "water", "other"].includes(t.kind));
  const order = t.order_id ? board.tables.find((x) => x.id === t.table_id)?.session?.orders.find((o) => o.id === t.order_id) : null;
  const ready = order?.items.filter((i) => i.status === "ready") ?? [];
  const next = ESCALATE[t.escalation_level];
  const pct = next ? Math.min(1, age / next) : 1;
  return (
    <article aria-label={`${tr(TASK_LABEL[t.kind])}, table ${t.table_label}`}
      className={cn("animate-slide-up overflow-hidden rounded-2xl border bg-surface", urgent ? "border-crit/60 shadow-[0_0_0_3px_hsl(var(--crit)/0.12)]" : fresh ? "border-warn/60" : "")}>
      <div className="flex items-start gap-3 p-4">
        <div className={cn("grid h-14 min-w-14 shrink-0 place-items-center rounded-2xl px-2", urgent ? "bg-crit text-ink-inverse" : fresh ? "bg-warn-soft text-ink" : "bg-surface-3 text-ink")}>
          <span className="text-center"><span className="block text-2xs font-bold leading-none">{tr("Table")}</span><span className="tnum block text-xl font-extrabold leading-tight">{t.table_label}</span></span>
        </div>
        <div className="min-w-0 flex-1">
          <h3 className="flex items-center gap-1.5 text-md font-bold"><Icon size={17} className={urgent ? "text-crit" : "text-ink-2"} aria-hidden />{tr(TASK_LABEL[t.kind])}</h3>
          <p className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-sm text-ink-2">
            {t.source === "camera" ? <><Cctv size={13} aria-hidden /> Camera{t.confidence !== null && `, ${Math.round(t.confidence * 100)}% sure`}</> : t.source === "guest" ? <><Smartphone size={13} aria-hidden /> Guest phone</> : t.source === "kitchen" ? <><ChefHat size={13} aria-hidden /> Kitchen</> : <>{tr("Floor")}</>}
            {t.escalation_level >= 2 && fresh && <span className="font-semibold text-crit">· escalated</span>}
            {!fresh && <span className="font-semibold text-ink">· {t.mine ? "you're on it" : `${t.acked_by_name || "A teammate"} is on it`}</span>}
          </p>
          {t.note && t.source === "guest" && <p className="mt-1 text-sm text-ink">“{t.note}”</p>}
          {t.source === "camera" && <p className="mt-1 text-sm text-ink">{t.kind === "greet" ? "The camera sees people sitting here and the table isn't open yet." : "The camera saw what looks like a raised hand. Please check."}</p>}
        </div>
        <div className="text-right">
          <p className={cn("tnum text-lg font-extrabold", urgent ? "text-crit" : "text-ink")}>{mmss(age)}</p>
          <p className="text-2xs text-ink-2">waiting</p>
        </div>
      </div>
      {ready.length > 0 && (
        <ul className="mx-4 mb-3 space-y-1 rounded-xl bg-surface-2 p-3 text-sm">
          {ready.map((i) => <li key={i.id} className="flex gap-2"><span className="tnum font-bold">{i.qty}×</span><span className="flex-1">{i.name}{i.modifiers.length > 0 && <span className="text-ink-2"> · {i.modifiers.map((m) => m.name).join(", ")}</span>}</span></li>)}
        </ul>
      )}
      {fresh && (
        <div className="mx-4 mb-3">
          <div className="h-1.5 overflow-hidden rounded-full bg-surface-3" aria-hidden><div className={cn("h-full rounded-full transition-[width] duration-1000 ease-linear", t.escalation_level >= 1 ? "bg-crit" : "bg-warn")} style={{ width: `${pct * 100}%` }} /></div>
          <p className="mt-1 text-xs text-ink-2">{next && age < next ? `${tr(NEXT_STEP[t.escalation_level])} ${mmss(next - age)}` : t.escalation_level >= 3 ? "Escalated to the captain" : "Escalating now"}</p>
        </div>
      )}
      <div className="border-t p-3">
        {fresh ? <Button block size="lg" variant={urgent ? "danger" : "primary"} onClick={onAck}>{tr("I'm on it")}</Button>
          : <Button block size="lg" variant="success" icon={<Check size={18} aria-hidden />} onClick={onDone}>{tr(DONE_LABEL[t.kind])}</Button>}
      </div>
    </article>
  );
}

const STATE_CARD: Record<BoardTable["state"], string> = {
  free: "bg-surface", seated: "border-brand/40 bg-brand-soft", ordered: "border-ok/50 bg-ok-soft", attention: "border-crit/60 bg-crit-soft", cleaning: "border-warn/60 bg-warn-soft",
};

function Tables({ board, onOpen }: { board: Board; onOpen: (id: string) => void }) {
  return (
    <div className="p-4">
      <h1 className="sr-only">{tr("Tables")}</h1>
      {board.sections.map((s) => {
        const tables = board.tables.filter((t) => t.section_id === s.id);
        if (!tables.length) return null;
        return (
          <section key={s.id} className="mb-5" aria-label={s.name}>
            <h2 className="mb-2 text-xs font-bold uppercase tracking-wide text-ink-2">{s.name}</h2>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              {tables.map((t) => (
                <button key={t.id} onClick={() => onOpen(t.id)} className={cn("rounded-2xl border p-4 text-left transition active:scale-[0.98]", STATE_CARD[t.state])}>
                  <span className="flex items-baseline justify-between"><span className="text-xl font-extrabold">{t.label}</span><span className="tnum text-sm text-ink-2">{t.seats} seats</span></span>
                  <span className="mt-2 flex items-center gap-1.5 text-sm font-bold text-ink">{t.state === "attention" && <BellRing size={14} className="text-crit" aria-hidden />}{tr(STATE_LABEL[t.state])}</span>
                  <span className="tnum mt-1 block text-sm text-ink-2">{t.session ? fmt(t.session.bill.total_paise) : " "}</span>
                </button>
              ))}
            </div>
          </section>
        );
      })}
      {board.tables.length === 0 && <p className="py-12 text-center text-md text-ink-2">No tables yet. A manager can add them in Floor plan.</p>}
    </div>
  );
}

/** Nothing left to collect: paid in full, or nothing was ordered. */
export const settled = (t: BoardTable) => !t.session || t.session.bill.status === "paid" || t.session.bill.total_paise === 0;

/** Closing a table that still owes money is a lead's call and needs a reason, which goes on record. */
export function CloseUnpaid({ table, onClose, onSubmit }: { table: BoardTable; onClose: () => void; onSubmit: (reason: string) => Promise<void> }) {
  return <ReasonDialog title={`Close table ${table.label} without full payment?`} cta="Close unpaid"
    hint={`${fmt(table.session!.bill.status === "open" ? table.session!.bill.total_paise : table.session!.bill.balance_paise)} hasn't been paid. Take payment in Billing first if you can. Otherwise say why; this is kept in the audit log.`}
    onClose={onClose} onSubmit={onSubmit} />;
}

export function TableSheet({ table, lead, canOrder, onClose, onOrder, onSeat, onClose2, onCancelItem }: {
  table: BoardTable | null; lead: boolean; canOrder: boolean; onClose: () => void; onOrder?: (id: string) => void; onSeat: (id: string) => void; onClose2: (t: BoardTable) => void | Promise<void>;
  onCancelItem?: (item: { id: string; name: string }) => void;
}) {
  if (!table) return null;
  const s = table.session;
  return (
    <Dialog open onClose={onClose} title={`Table ${table.label}`}
      footer={<div className="flex w-full flex-wrap gap-3">
        {lead && s && <Button variant="secondary" size="lg" onClick={() => void onClose2(table)}>{tr("Close table")}</Button>}
        {canOrder && !s && <Button variant="secondary" size="lg" onClick={() => onSeat(table.id)}>{tr("Seat guests")}</Button>}
        {canOrder && onOrder && <Button size="lg" className="flex-1" icon={<Plus size={18} aria-hidden />} onClick={() => onOrder(table.id)}>{tr("Take order")}</Button>}
      </div>}>
      <p className="text-md font-semibold">{tr(STATE_LABEL[table.state])} <span className="font-normal text-ink-2">· {table.seats} seats</span></p>
      {table.vision && (
        <p className={cn("mt-2 flex items-start gap-2 rounded-lg px-3 py-2 text-sm", table.vision.looks_empty ? "bg-warn-soft text-ink" : "bg-surface-2 text-ink-2")}>
          <Cctv size={15} className="mt-0.5 shrink-0" aria-hidden />
          <span>{table.vision.looks_empty ? "Paid, and the camera has seen nobody here for a few minutes. Close the table once you've checked."
            : table.vision.state === "occupied" ? `Camera sees about ${table.vision.guest_count} ${table.vision.guest_count === 1 ? "person" : "people"} seated.`
            : table.vision.state === "vacant" ? "Camera sees nobody seated." : `Camera view unknown: ${table.vision.reason.toLowerCase()}.`}</span>
        </p>
      )}
      {!s ? <p className="mt-3 text-md text-ink-2">Nobody is seated here. Guests can scan the QR code, or you can take their order.</p> : s.orders.length === 0 ? <p className="mt-3 text-md text-ink-2">{tr("Seated, nothing ordered yet.")}</p> : (
        <>
          {s.orders.map((o) => (
            <section key={o.id} className="mt-4" aria-label={`Order ${o.number}`}>
              <h3 className="text-sm font-bold text-ink-2">Order #{o.number} · {o.source === "guest" ? "guest phone" : "taken by staff"}</h3>
              {o.allergy_note && <p className="mt-1 rounded-lg bg-crit-soft px-3 py-2 text-sm font-semibold text-ink">Allergy: {o.allergy_note}</p>}
              <ul className="mt-1 divide-y">
                {o.items.map((i) => (
                  <li key={i.id} className="flex items-start justify-between gap-3 py-2">
                    <span className={cn("text-md", i.status === "cancelled" && "text-ink-2 line-through")}><b className="tnum">{i.qty}×</b> {i.name}
                      {i.modifiers.length > 0 && <span className="block text-sm text-ink-2">{i.modifiers.map((m) => m.name).join(", ")}</span>}</span>
                    <span className="flex shrink-0 items-center gap-2">
                      <span className={cn("text-sm font-semibold", i.status === "ready" ? "text-ok" : "text-ink-2")}>{tr(ITEM_STATUS[i.status])}</span>
                      {onCancelItem && ["queued", "preparing"].includes(i.status) && <button onClick={() => onCancelItem(i)} className="h-8 rounded border px-2 text-xs font-semibold text-ink hover:bg-surface-3" aria-label={`Cancel ${i.name}`}>{tr("Cancel")}</button>}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          ))}
          <dl className="mt-3 border-t pt-3">
            <div className="flex justify-between text-md font-extrabold"><dt>{s.bill.status === "open" ? "Total so far" : `Bill ${s.bill.invoice_number}`}</dt><dd className="tnum">{fmt(s.bill.total_paise)}</dd></div>
            {s.bill.status === "issued" && <div className="flex justify-between text-base font-semibold"><dt>{tr("Left to pay")}</dt><dd className="tnum">{fmt(s.bill.balance_paise)}</dd></div>}
            {s.bill.status === "paid" && <div className="flex items-center gap-1.5 text-base font-semibold text-ok"><Check size={16} aria-hidden /> Paid in full</div>}
          </dl>
        </>
      )}
    </Dialog>
  );
}

function QuickOrder({ board, tableId, setTable, onSent }: { board: Board; tableId: string | null; setTable: (id: string) => void; onSent: (b: Board) => void }) {
  const [menu, setMenu] = useState<LiveMenu | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [cart, setCart] = useState<CartLine[]>([]);
  const [open, setOpen] = useState<LiveMenuItem | null>(null);
  const [review, setReview] = useState(false);
  const [busy, setBusy] = useState(false);
  const [allergy, setAllergy] = useState("");
  const key = useRef(newKey());
  const sig = JSON.stringify([cart, tableId]);
  useEffect(() => { key.current = newKey(); }, [sig]);
  const load = async () => { try { setMenu(await api<LiveMenu>("/ops/menu")); setError(null); } catch (e) { setError(e instanceof ApiError ? e.message : "Couldn't load the menu."); } };
  useEffect(() => { void load(); }, []);
  const table = board.tables.find((t) => t.id === tableId);
  const items = useMemo(() => (menu?.categories ?? []).flatMap((c) => c.items).filter((i) => !q.trim() || i.name.toLowerCase().includes(q.trim().toLowerCase())), [menu, q]);
  const qtyOf = (id: string) => cart.filter((l) => l.item_id === id).reduce((a, l) => a + l.qty, 0);
  const add = (it: LiveMenuItem) => (needsChoice(it) ? setOpen(it) : setCart((c) => addLine(c, { item_id: it.id, qty: 1, option_ids: [], note: "" })));
  const [listening, setListening] = useState<null | (() => void)>(null);
  const voice = async () => {
    if (listening) { listening(); return; }
    const all = (menu?.categories ?? []).flatMap((c) => c.items).filter((i) => i.available !== false);
    const l = listenOnce();
    setListening(() => l.stop);
    try {
      const text = await l.result;
      if (!text.trim()) { toast("Didn't hear anything. Tap the mic and say, for example: two paneer tikka and one butter naan.", "crit"); return; }
      const { lines, missed } = parseOrder(text, all);
      const simple = lines.filter((h) => !needsChoice(h.item));
      setCart((c) => simple.reduce((acc, h) => addLine(acc, { item_id: h.item.id, qty: h.qty, option_ids: [], note: "" }), c));
      const choice = lines.find((h) => needsChoice(h.item));
      if (choice) setOpen(choice.item);
      const got = lines.map((h) => `${h.qty} × ${h.item.name}`).join(", ");
      toast(`${got ? `Added ${got}.` : "No dishes recognised."}${choice ? ` Choose options for ${choice.item.name}.` : ""}${missed.length ? ` Didn't catch: ${missed.join(", ")}.` : ""}`, got ? undefined : "crit");
    } catch (e) {
      toast(e instanceof Error && e.message === "not-allowed" ? "Allow the microphone for this site to order by voice." : "Voice input stopped. Try again.", "crit");
    } finally { setListening(null); }
  };
  const send = async () => {
    setBusy(true);
    try {
      const b = await api<Board>("/ops/orders", { body: { table_id: tableId, idempotency_key: key.current, allergy_note: allergy.trim(), items: cart.map((l) => ({ item_id: l.item_id, qty: l.qty, option_ids: l.option_ids, note: l.note })) } });
      setCart([]); setAllergy(""); setReview(false);
      toast(`Order sent to the kitchen for table ${table?.label}`);
      onSent(b);
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "Couldn't send the order.", "crit");
      void load();
    } finally { setBusy(false); }
  };
  if (error) return <div className="p-4"><Alert title="The menu isn't available">{error}</Alert></div>;
  if (!menu) return <div className="grid min-h-[40vh] place-items-center text-brand" role="status" aria-label="Loading menu"><Spinner size={26} /></div>;
  return (
    <div>
      <h1 className="sr-only">{tr("Take an order")}</h1>
      <div className="sticky top-0 z-10 space-y-3 border-b bg-canvas/95 p-4 backdrop-blur">
        <div className="flex gap-2 overflow-x-auto scrollbar-none" role="radiogroup" aria-label="Table">
          {board.tables.map((t) => (
            <button key={t.id} role="radio" aria-checked={tableId === t.id} onClick={() => setTable(t.id)}
              className={cn("h-10 shrink-0 rounded-full px-4 text-sm font-bold", tableId === t.id ? "bg-ink text-surface" : "border bg-surface text-ink")}>{t.label}</button>
          ))}
        </div>
        <label className="relative block">
          <span className="sr-only">{tr("Find a dish")}</span>
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink-2" aria-hidden />
          <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a dish" className={cn("h-11 w-full rounded-xl border bg-surface pl-9 text-md outline-none focus:border-brand", speechSupported() ? "pr-12" : "pr-3")} />
          {speechSupported() && (
            <button type="button" onClick={() => void voice()} aria-pressed={!!listening} aria-label={listening ? "Stop listening" : "Order by voice"} title="Order by voice"
              className={cn("absolute right-1.5 top-1/2 grid h-8 w-8 -translate-y-1/2 place-items-center rounded-lg", listening ? "animate-pulse bg-crit text-white" : "text-ink-2 hover:bg-surface-3")}>
              <Mic size={18} aria-hidden />
            </button>
          )}
        </label>
        {listening && <p role="status" className="text-sm font-semibold text-crit">Listening… say the dishes, e.g. “two paneer tikka and one butter naan”. Tap the mic to finish.</p>}
      </div>
      <ul className="divide-y bg-surface">
        {items.map((it) => {
          const n = qtyOf(it.id);
          const last = [...cart].reverse().find((l) => l.item_id === it.id);
          return (
            <li key={it.id} className="flex items-center gap-3 px-4 py-3">
              <DietMark diet={it.diet} />
              <div className="min-w-0 flex-1"><p className={cn("text-md font-semibold", !it.available && "text-ink-2 line-through")}>{it.name}</p><p className="tnum text-sm text-ink-2">{fmt(it.price_paise)}{!it.available && " · Sold out"}</p></div>
              {!it.available ? null : n > 0 && last ? <Stepper qty={n} label={it.name} onChange={(x) => (x > n ? add(it) : setCart((c) => setQty(c, last.key, last.qty - 1)))} />
                : <button onClick={() => add(it)} aria-label={`Add ${it.name}`} className="grid h-10 w-10 place-items-center rounded-lg border text-brand"><Plus size={18} strokeWidth={2.6} aria-hidden /></button>}
            </li>
          );
        })}
        {items.length === 0 && <li className="px-4 py-10 text-center text-md text-ink-2">{tr("No dishes match.")}</li>}
      </ul>
      {cart.length > 0 && (
        <div className="fixed inset-x-0 bottom-[68px] z-20 mx-auto w-full max-w-[560px] px-3">
          <Button block size="lg" disabled={!table} onClick={() => setReview(true)}>{table ? `Review ${cartCount(cart)} for table ${table.label} · ${fmt(cartTotal(menu, cart))}` : "Choose a table first"}</Button>
        </div>
      )}
      <ItemSheet item={open} onClose={() => setOpen(null)} onAdd={(l) => { setCart((c) => addLine(c, l)); setOpen(null); }} />
      <Dialog open={review} onClose={() => setReview(false)} title={`Order for table ${table?.label ?? ""}`}
        footer={<Button block size="lg" disabled={busy} onClick={() => void send()}>{busy ? "…" : tr("Send to kitchen")}</Button>}>
        <ul className="divide-y">
          {cart.map((l) => {
            const it = findItem(menu, l.item_id);
            if (!it) return null;
            return (
              <li key={l.key} className="flex items-start justify-between gap-3 py-3">
                <span className="text-md"><b className="tnum">{l.qty}×</b> {it.name}
                  {l.option_ids.length > 0 && <span className="block text-sm text-ink-2">{optionNames(it, l.option_ids).join(", ")}</span>}
                  {l.note && <span className="block text-sm italic text-ink-2">“{l.note}”</span>}</span>
                <span className="tnum text-md">{fmt(unitPrice(it, l.option_ids) * l.qty)}</span>
              </li>
            );
          })}
        </ul>
        <label className="mt-3 block">
          <span className="mb-2 block text-md font-bold">{tr("Allergies")} <span className="text-sm font-medium text-ink-2">(optional)</span></span>
          <input value={allergy} maxLength={300} onChange={(e) => setAllergy(e.target.value)} placeholder="e.g. peanut allergy" className="h-12 w-full rounded-xl border bg-surface px-3 text-md outline-none focus:border-brand" />
        </label>
        <p className="mt-3 text-xs text-ink-2">Prices are checked again on the server before the kitchen sees the order.</p>
      </Dialog>
    </div>
  );
}
