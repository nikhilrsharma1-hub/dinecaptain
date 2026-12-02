import { useState } from "react";
import { Bell, LayoutGrid, Plus, Check, Cctv, Smartphone, ChefHat, User, Volume2, ArrowRightLeft, Languages, Search } from "lucide-react";
import { cn } from "@/lib/cn";
import { fmt } from "@/lib/money";
import { mmss } from "@/lib/time";
import { Avatar, Button, Sheet } from "@/ui";
import { StatusBar } from "../../Devices";
import { MENU, firstName, menuItem } from "../../data";
import { ESCALATION, modName, tableStatus, useStore, unitPrice, type CartLine } from "../../store";
import type { Task } from "../../types";
import { tr, type Lang } from "../../i18n";
import { TASK_ICON } from "../manage/EOperator";
import { VegMark, Stepper } from "../guest/GuestApp";

const ME = "rahul";
type Tab = "tasks" | "tables" | "order";

export function WaiterApp() {
  const [tab, setTab] = useState<Tab>("tasks");
  const [lang, setLang] = useState<Lang>("en");
  const [duty, setDuty] = useState(true);
  const s = useStore();
  const mine = s.tasks.filter((t) => t.assignee === ME && t.state !== "completed").sort((a, b) => (a.state === b.state ? a.createdAt - b.createdAt : a.state === "assigned" ? -1 : 1));
  const handedOff = s.tasks.filter((t) => t.assignee !== ME && t.state === "assigned" && t.escalation >= 2 && s.tables.find((x) => x.id === t.tableId)?.primary === ME);
  const doneToday = s.tasks.filter((t) => t.state === "completed" && t.assignee === ME).length + 14;
  const [orderTable, setOrderTable] = useState<string | null>(null);

  return (
    <div className="relative flex h-full flex-col bg-canvas" lang={lang}>
      <div className="bg-brand text-brand-ink">
        <StatusBar onBrand />
        <header className="flex items-center gap-3 px-4 pb-4 pt-2">
          <Avatar name="Rahul Verma" size={40} className="ring-2 ring-white/30" />
          <div className="min-w-0 flex-1">
            <div className="font-bold leading-tight">Rahul Verma</div>
            <button onClick={() => setDuty((d) => !d)} className="mt-0.5 inline-flex items-center gap-1.5 text-xs font-semibold">
              <span className={cn("h-2 w-2 rounded-full", duty ? "bg-[#5ee0a0]" : "bg-accent")} />{duty ? tr("onDuty", lang) : tr("onBreak", lang)} · Main hall
            </button>
          </div>
          <button onClick={() => setLang(lang === "en" ? "hi" : "en")} className="flex h-9 items-center gap-1.5 rounded-full bg-white/12 px-3 text-sm font-semibold" aria-label="Change language"><Languages size={15} />{lang === "en" ? "हिं" : "EN"}</button>
        </header>
        <div className="grid grid-cols-3 gap-px border-t border-white/10 text-center text-xs">
          <div className="py-2.5"><div className="tnum text-lg font-extrabold">{mine.filter((t) => t.state === "assigned").length}</div><div className="font-medium">New</div></div>
          <div className="py-2.5"><div className="tnum text-lg font-extrabold">{mine.filter((t) => t.state === "acknowledged").length}</div><div className="font-medium">In progress</div></div>
          <div className="py-2.5"><div className="tnum text-lg font-extrabold">{doneToday}</div><div className="font-medium">{tr("done", lang)}</div></div>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto scrollbar-none">
        {tab === "tasks" && (
          <div className="space-y-3 p-4 pb-6">
            {mine.length === 0 && handedOff.length === 0 && (
              <div className="mt-10 text-center">
                <span className="mx-auto grid h-16 w-16 place-items-center rounded-full bg-ok-soft text-ok"><Check size={30} /></span>
                <p className="mt-4 text-lg font-bold">{tr("allClear", lang)}</p>
                <p className="mx-auto mt-1 max-w-[260px] text-sm text-ink-3">{tr("allClearSub", lang)}</p>
              </div>
            )}
            {mine.map((t) => <TaskCard key={t.id} t={t} lang={lang} />)}
            {handedOff.map((t) => (
              <div key={t.id} className="flex items-center gap-3 rounded-2xl border border-dashed p-4 text-sm text-ink-2">
                <ArrowRightLeft size={18} className="text-warn" />
                <span>Table {t.tableId.slice(1)} went to {firstName(t.assignee)} after 60s without acknowledgement.</span>
              </div>
            ))}
            <p className="flex items-center justify-center gap-1.5 pt-2 text-xs text-ink-3"><Volume2 size={13} /> Sound and vibration on · push enabled on this phone</p>
          </div>
        )}
        {tab === "tables" && <MyTables onOrder={(id) => { setOrderTable(id); setTab("order"); }} />}
        {tab === "order" && <QuickOrder tableId={orderTable ?? "T07"} setTable={setOrderTable} lang={lang} onSent={() => setTab("tables")} />}
      </div>

      <nav aria-label="Staff" className="safe-b grid shrink-0 grid-cols-3 border-t bg-surface pt-1.5">
        {([["tasks", tr("tasks", lang), Bell, mine.filter((t) => t.state === "assigned").length], ["tables", tr("tables", lang), LayoutGrid, 0], ["order", tr("order", lang), Plus, 0]] as const).map(([id, l, Icon, n]) => (
          <button key={id} onClick={() => setTab(id)} aria-current={tab === id ? "page" : undefined} className={cn("relative flex flex-col items-center gap-0.5 py-1 text-[11px] font-semibold", tab === id ? "text-brand" : "text-ink-3")}>
            <Icon size={22} strokeWidth={tab === id ? 2.4 : 2} />{l}
            {n > 0 && <span className="tnum absolute left-1/2 top-0 ml-2 grid h-[18px] min-w-[18px] place-items-center rounded-full bg-crit px-1 text-[10px] font-bold text-ink-inverse">{n}</span>}
          </button>
        ))}
      </nav>
    </div>
  );
}

function TaskCard({ t, lang }: { t: Task; lang: Lang }) {
  const s = useStore();
  const Icon = TASK_ICON[t.type];
  const age = (s.now - t.createdAt) / 1000;
  const fresh = t.state === "assigned";
  const urgent = fresh && ["gesture", "assist", "water"].includes(t.type);
  const items = (t.itemIds ?? []).map((id) => s.items.find((i) => i.id === id)!).filter(Boolean);
  const pct = Math.min(1, age / ESCALATION.backupAt);
  return (
    <article className={cn("overflow-hidden rounded-2xl border bg-surface animate-slide-up", urgent ? "border-crit/60 shadow-[0_0_0_3px_hsl(var(--crit)/0.12)]" : fresh ? "border-warn/50" : "")}>
      <div className="flex items-start gap-3 p-4">
        <div className={cn("grid h-14 w-14 shrink-0 place-items-center rounded-2xl", urgent ? "bg-crit text-ink-inverse" : fresh ? "bg-warn-soft text-warn" : "bg-surface-3 text-ink-2")}>
          <span className="text-2xs font-bold leading-none">{tr("table", lang)}</span>
          <span className="tnum text-[22px] font-extrabold leading-none">{t.tableId.slice(1)}</span>
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5 text-[16px] font-bold"><Icon size={17} className={urgent ? "text-crit" : "text-ink-2"} />{tr(t.type, lang)}</div>
          <div className="mt-0.5 flex items-center gap-1.5 text-sm text-ink-3">
            {t.source === "camera" ? <><Cctv size={13} /> Camera · {Math.round((t.confidence ?? 0) * 100)}%</> : t.source === "guest" ? <><Smartphone size={13} /> Guest QR</> : t.source === "kitchen" ? <><ChefHat size={13} /> Kitchen</> : <><User size={13} /> Host</>}
            {t.escalation >= 2 && <span className="font-semibold text-warn">· reassigned to you</span>}
          </div>
        </div>
        <div className="text-right">
          <div className={cn("tnum text-[17px] font-extrabold", urgent ? "text-crit" : "text-ink")}>{mmss(age)}</div>
          <div className="text-2xs text-ink-3">{tr("waiting", lang)}</div>
        </div>
      </div>
      {items.length > 0 && (
        <ul className="mx-4 mb-3 space-y-1 rounded-xl bg-surface-2 p-3 text-sm">
          {items.map((i) => <li key={i.id} className="flex gap-2"><span className="tnum font-bold">{i.qty}×</span><span className="flex-1">{menuItem(i.menuId).name}</span>{i.state === "served" && <Check size={15} className="text-ok" />}</li>)}
        </ul>
      )}
      {fresh && t.escalation < 2 && (
        <div className="mx-4 mb-3">
          <div className="h-1.5 overflow-hidden rounded-full bg-surface-3"><div className={cn("h-full rounded-full transition-[width] duration-1000 ease-linear", pct > 0.5 ? "bg-crit" : "bg-warn")} style={{ width: `${pct * 100}%` }} /></div>
          <p className="mt-1 text-2xs text-ink-3">{age < ESCALATION.remindAt ? `${tr("remindIn", lang)} ${mmss(ESCALATION.remindAt - age)}` : `${tr("backupIn", lang)} ${mmss(ESCALATION.backupAt - age)}`}</p>
        </div>
      )}
      <div className="border-t p-3">
        {fresh ? <Button block size="lg" variant={urgent ? "danger" : "primary"} onClick={() => s.ack(t.id)}>{tr("ack", lang)}</Button>
          : <Button block size="lg" variant="success" icon={<Check size={18} />} onClick={() => s.complete(t.id)}>{tr(t.type === "pickup" ? "served" : t.type === "cleaning" ? "reset" : "attended", lang)}</Button>}
      </div>
    </article>
  );
}

function MyTables({ onOrder }: { onOrder: (id: string) => void }) {
  const s = useStore();
  const mine = s.tables.filter((t) => t.primary === ME);
  return (
    <div className="grid grid-cols-2 gap-3 p-4">
      {mine.map((t) => {
        const st = tableStatus(s, t).main;
        const sess = s.sessions.find((x) => x.id === t.sessionId);
        return (
          <button key={t.id} onClick={() => sess && onOrder(t.id)} className={cn("rounded-2xl border bg-surface p-4 text-left", st.tone === "crit" && "border-crit/60 bg-crit-soft")}>
            <div className="flex items-baseline justify-between"><span className="text-xl font-extrabold">{t.id}</span>{sess && <span className="tnum text-sm text-ink-3">{sess.guests} guests</span>}</div>
            <div className={cn("mt-2 text-sm font-bold", st.tone === "crit" ? "text-crit" : st.tone === "ok" ? "text-ok" : st.tone === "warn" ? "text-warn" : "text-ink-2")}>{st.label}</div>
            {sess && <div className="mt-3 flex items-center gap-1 text-xs font-semibold text-brand"><Plus size={13} /> Add order</div>}
          </button>
        );
      })}
    </div>
  );
}

function QuickOrder({ tableId, setTable, lang, onSent }: { tableId: string; setTable: (id: string) => void; lang: Lang; onSent: () => void }) {
  const s = useStore();
  const [q, setQ] = useState("");
  const [lines, setLines] = useState<CartLine[]>([]);
  const [review, setReview] = useState(false);
  const seated = s.tables.filter((t) => t.primary === ME && t.sessionId);
  const items = MENU.filter((i) => i.available && (!q || `${i.name} ${i.hi}`.toLowerCase().includes(q.toLowerCase())));
  const qty = (id: string) => lines.find((l) => l.menuId === id)?.qty ?? 0;
  const setQty = (id: string, n: number) => setLines((ls) => (n <= 0 ? ls.filter((l) => l.menuId !== id) : ls.some((l) => l.menuId === id) ? ls.map((l) => (l.menuId === id ? { ...l, qty: n } : l)) : [...ls, { menuId: id, qty: n, mods: menuItem(id).mods?.includes("spice") ? ["medium"] : [] }]));
  const total = lines.reduce((a, l) => a + unitPrice(l.menuId, l.mods) * l.qty, 0);
  return (
    <div className="pb-28">
      <div className="sticky top-0 z-10 space-y-3 border-b bg-canvas/95 p-4 backdrop-blur">
        <div className="flex gap-2 overflow-x-auto scrollbar-none">
          {seated.map((t) => <button key={t.id} onClick={() => setTable(t.id)} className={cn("h-9 shrink-0 rounded-full px-4 text-sm font-bold", tableId === t.id ? "bg-ink text-surface" : "border bg-surface")}>{t.id}</button>)}
        </div>
        <label className="relative block"><Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink-3" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a dish (English or हिंदी)" className="h-11 w-full rounded-xl border bg-surface pl-9 pr-3 text-md outline-none focus:border-brand" /></label>
      </div>
      <ul className="divide-y bg-surface">
        {items.map((it) => (
          <li key={it.id} className="flex items-center gap-3 px-4 py-3">
            <VegMark veg={it.veg} />
            <div className="min-w-0 flex-1"><div className="font-semibold">{lang === "hi" ? it.hi : it.name}</div><div className="tnum text-sm text-ink-3">{fmt(it.price)}</div></div>
            {qty(it.id) ? <Stepper qty={qty(it.id)} onChange={(n) => setQty(it.id, n)} /> : <button onClick={() => setQty(it.id, 1)} className="grid h-9 w-9 place-items-center rounded-lg border text-brand" aria-label={`Add ${it.name}`}><Plus size={18} /></button>}
          </li>
        ))}
      </ul>
      {lines.length > 0 && (
        <div className="absolute inset-x-3 bottom-[76px] z-20"><Button block size="lg" onClick={() => setReview(true)}>Review {lines.reduce((a, l) => a + l.qty, 0)} items for {tableId} · {fmt(total)}</Button></div>
      )}
      <Sheet open={review} onClose={() => setReview(false)} title={`Confirm order for ${tableId}`} footer={<Button block size="lg" onClick={() => { s.placeOrder(tableId, lines, "waiter"); setLines([]); setReview(false); onSent(); }}>{tr("send", lang)}</Button>}>
        <ul className="divide-y">{lines.map((l) => <li key={l.menuId} className="flex justify-between py-3"><span><b className="tnum">{l.qty}×</b> {menuItem(l.menuId).name}{l.mods.length > 0 && <span className="text-ink-3"> · {l.mods.map(modName).join(", ")}</span>}</span><span className="tnum">{fmt(unitPrice(l.menuId, l.mods) * l.qty)}</span></li>)}</ul>
        <p className="mt-2 text-xs text-ink-3">Prices are checked again on the server before the kitchen sees the order.</p>
      </Sheet>
    </div>
  );
}
