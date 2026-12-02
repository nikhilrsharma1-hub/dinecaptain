import { useMemo, useState } from "react";
import { Sparkles, ArrowUp, Hand, UtensilsCrossed, ReceiptText, Brush, Bell, Droplets, CircleAlert, Cctv, Timer, ChevronRight, Database } from "lucide-react";
import { cn } from "@/lib/cn";
import { fmt } from "@/lib/money";
import { ago, mmss } from "@/lib/time";
import { Badge, Button, Card, Dot } from "@/ui";
import { STATIONS, firstName } from "../../data";
import { ESCALATION, taskLabel, useStore } from "../../store";
import type { Task, TaskType, TimelineEvent } from "../../types";
import { ask, briefing, lateTickets, SUGGESTIONS } from "./briefing";

export const TASK_ICON: Record<TaskType, typeof Hand> = { gesture: Hand, assist: Bell, water: Droplets, bill: ReceiptText, pickup: UtensilsCrossed, cleaning: Brush, greeting: Sparkles };
const sourceLabel = (t: Task) => (t.source === "camera" ? `Camera · ${Math.round((t.confidence ?? 0) * 100)}% confidence` : t.source === "guest" ? "Guest QR" : t.source === "kitchen" ? "Kitchen" : t.source === "host" ? "Host" : "Rule");

export function EOperator({ onOpenTable }: { onOpenTable: (id: string) => void }) {
  const s = useStore();
  const [q, setQ] = useState("");
  const [answer, setAnswer] = useState<{ q: string; answer: string; sources: string[] } | null>(null);
  const parts = briefing(s);
  const seated = s.tables.filter((t) => t.sessionId).length;
  const guests = s.sessions.filter((x) => s.tables.some((t) => t.sessionId === x.id)).reduce((a, x) => a + x.guests, 0);
  const open = s.tasks.filter((t) => t.state !== "completed").sort((a, b) => (a.state === b.state ? a.createdAt - b.createdAt : a.state === "assigned" ? -1 : 1));
  const acked = s.tasks.filter((t) => t.ackAt);
  const avgAck = acked.length ? Math.round(acked.reduce((a, t) => a + (t.ackAt! - t.createdAt), 0) / acked.length / 1000) : 0;
  const late = lateTickets(s);
  const submit = (text: string) => { if (!text.trim()) return; setAnswer({ q: text, ...ask(s, text) }); setQ(""); };

  return (
    <div className="mx-auto max-w-[1320px] px-4 py-6 md:px-6 md:py-8">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-extrabold tracking-tight md:text-3xl">Good afternoon, Meera</h1>
          <p className="mt-1 text-ink-2">Lunch service · Indiranagar · {new Date(s.now).toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" })}</p>
        </div>
        <DemoControls />
      </div>

      <section data-theme="light" aria-label="E-Operator briefing" className="relative overflow-hidden rounded-2xl bg-brand text-brand-ink">
        <svg aria-hidden className="absolute -right-10 -top-16 h-[260px] w-[260px] opacity-[0.08]" viewBox="0 0 100 100"><circle cx="50" cy="50" r="48" fill="none" stroke="currentColor" strokeWidth="1"/><circle cx="50" cy="50" r="34" fill="none" stroke="currentColor" strokeWidth="1"/><circle cx="50" cy="50" r="20" fill="none" stroke="currentColor" strokeWidth="1"/></svg>
        <div className="relative grid gap-6 p-5 md:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)] md:p-7">
          <div className="min-w-0">
            <div className="mb-3 flex items-center gap-2 text-sm font-semibold opacity-90">
              <span className="grid h-7 w-7 place-items-center rounded-lg bg-accent text-accent-ink"><Sparkles size={15} /></span>
              Your E-Operator
              <span className="ml-1 inline-flex items-center gap-1.5 rounded-full bg-white/12 px-2 py-0.5 text-2xs font-semibold"><Dot tone="ok" /> Live</span>
            </div>
            <ul className="space-y-2.5">
              {parts.map((p, i) => (
                <li key={i} className="flex gap-3">
                  <span className={cn("mt-[9px] h-1.5 w-1.5 shrink-0 rounded-full", p.tone === "critical" ? "bg-[#ff8a94]" : p.tone === "attention" ? "bg-accent" : "bg-white/50")} />
                  <p className={cn("text-[17px] leading-relaxed", i === 0 ? "font-semibold" : "opacity-95")}>
                    {p.text}
                    {p.tableId && (
                      <button onClick={() => onOpenTable(p.tableId!)} className="ml-2 inline-flex items-center text-sm font-semibold text-accent underline-offset-4 hover:underline">
                        Open {p.tableId}<ChevronRight size={14} />
                      </button>
                    )}
                  </p>
                </li>
              ))}
            </ul>
            <p className="mt-4 flex items-center gap-1.5 text-xs opacity-90"><Database size={12} /> Built from live tasks, kitchen tickets, payments and camera health. Status says “acknowledged” or “attended” only when staff confirm it.</p>
          </div>

          <div className="min-w-0 rounded-xl bg-white/[0.07] p-4 ring-1 ring-white/10">
            <form onSubmit={(e) => { e.preventDefault(); submit(q); }} className="flex items-center gap-2 rounded-lg bg-surface p-1.5 pl-3 text-ink shadow-pop">
              <input aria-label="Ask E-Operator" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask your E-Operator…" className="h-9 min-w-0 flex-1 bg-transparent text-[15px] outline-none placeholder:text-ink-3" />
              <Button type="submit" size="sm" aria-label="Ask" className="h-9 w-9 px-0"><ArrowUp size={18} /></Button>
            </form>
            {answer ? (
              <div className="mt-3 animate-fade-in">
                <p className="text-xs font-semibold opacity-90">{answer.q}</p>
                <p className="mt-1 text-[15px] leading-relaxed">{answer.answer}</p>
                <p className="mt-2 flex flex-wrap gap-1.5">{answer.sources.map((x) => <span key={x} className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-2xs">{x}</span>)}</p>
              </div>
            ) : (
              <p className="mt-3 text-sm opacity-90">Read-only answers from your restaurant’s live records, with the source shown. Try one:</p>
            )}
            <div className="mt-3 flex flex-wrap gap-2">
              {SUGGESTIONS.map((x) => (
                <button key={x} onClick={() => submit(x)} className="rounded-full bg-white/10 px-3 py-1.5 text-left text-xs font-semibold transition hover:bg-white/20">{x}</button>
              ))}
            </div>
          </div>
        </div>
      </section>

      <section aria-label="Key figures" className="mt-5 grid grid-cols-2 overflow-hidden rounded-xl border bg-surface sm:grid-cols-3 xl:grid-cols-5">
        {[
          { l: "Confirmed sales today", v: fmt(s.salesToday), d: "Settled bills only" },
          { l: "Tables seated", v: `${seated} / ${s.tables.length}`, d: `${s.tables.filter((t) => !t.sessionId && !t.needsCleaning).length} available` },
          { l: "Guests in house", v: String(guests), d: "Host and camera counts" },
          { l: "Open requests", v: String(open.length), d: `${open.filter((t) => t.state === "assigned").length} unacknowledged`, crit: open.some((t) => t.state === "assigned") },
          { l: "Avg time to acknowledge", v: `${avgAck}s`, d: "Target under 45s", ok: avgAck <= 45 },
        ].map((k, i) => (
          <div key={k.l} className={cn("min-w-0 border-line p-4 md:p-5", i > 0 && "border-l", i >= 2 && "max-sm:border-t", i === 2 && "max-sm:border-l-0", i >= 3 && "sm:max-xl:border-t", i === 3 && "sm:max-xl:border-l-0")}>
            <div className="truncate text-sm text-ink-3">{k.l}</div>
            <div className="tnum mt-1 text-2xl font-extrabold tracking-tight">{k.v}</div>
            <div className={cn("mt-0.5 truncate text-xs font-medium", k.crit ? "text-crit" : k.ok ? "text-ok" : "text-ink-3")}>{k.d}</div>
          </div>
        ))}
      </section>

      <div className="mt-5 grid gap-5 xl:grid-cols-[minmax(0,1fr)_380px]">
        <div className="grid min-w-0 gap-5 lg:grid-cols-2 xl:grid-cols-1 2xl:grid-cols-2">
          <Card className="min-w-0 p-5">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-md font-bold">Needs attention</h2>
              <Badge tone={open.some((t) => t.state === "assigned") ? "crit" : "ok"}>{open.filter((t) => t.state === "assigned").length} waiting</Badge>
            </div>
            {open.length === 0 ? <Empty text="Nothing needs you. New guest requests, kitchen delays and camera alerts will appear here first." /> : (
              <ul className="-mx-2 divide-y divide-line">
                {open.map((t) => <AttentionRow key={t.id} t={t} now={s.now} onOpen={() => onOpenTable(t.tableId)} />)}
              </ul>
            )}
          </Card>
          <Card className="min-w-0 p-5">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-md font-bold">Activity</h2>
              <span className="text-xs text-ink-3">Newest first</span>
            </div>
            <ol className="relative space-y-4 before:absolute before:bottom-2 before:left-[11px] before:top-2 before:w-px before:bg-line">
              {s.events.slice(0, 9).map((e) => <EventRow key={e.id} e={e} now={s.now} />)}
            </ol>
          </Card>
        </div>

        <div className="grid min-w-0 content-start gap-5 md:grid-cols-2 xl:grid-cols-1">
          <Card className="p-5">
            <h2 className="mb-1 text-md font-bold">Kitchen load</h2>
            <p className="mb-4 text-sm text-ink-3">Items in progress against each station’s target time</p>
            <div className="space-y-3.5">
              {STATIONS.map((st) => {
                const its = s.items.filter((i) => i.station === st.id && (i.state === "received" || i.state === "preparing"));
                const qty = its.reduce((a, i) => a + i.qty, 0);
                const oldest = its.length ? Math.max(...its.map((i) => (s.now - i.firedAt) / 60000)) : 0;
                const ratio = Math.min(1.25, oldest / st.targetMin);
                const tone = ratio > 1 ? "bg-crit" : ratio > 0.7 ? "bg-warn" : "bg-ok";
                return (
                  <div key={st.id}>
                    <div className="mb-1.5 flex items-baseline justify-between gap-2 text-sm">
                      <span className="font-semibold">{st.name}</span>
                      <span className="tnum whitespace-nowrap text-ink-3">{qty} items · oldest <span className={cn("font-semibold", ratio > 1 ? "text-crit" : "text-ink-2")}>{Math.round(oldest)}m</span> / {st.targetMin}m</span>
                    </div>
                    <div className="relative h-2 rounded-full bg-surface-3">
                      <div className={cn("absolute inset-y-0 left-0 rounded-full transition-all", tone)} style={{ width: `${(ratio / 1.25) * 100}%` }} />
                      <div className="absolute -top-1 h-4 w-px bg-ink-3" style={{ left: `${100 / 1.25}%` }} title="Target" />
                    </div>
                  </div>
                );
              })}
            </div>
            {late.length > 0 && <p className="mt-4 flex items-center gap-2 rounded-lg bg-crit-soft px-3 py-2 text-sm font-medium text-crit"><Timer size={15} /> {late.length} ticket{late.length > 1 ? "s" : ""} over target</p>}
          </Card>
          <Card className="p-5">
            <h2 className="mb-4 text-md font-bold">Camera coverage</h2>
            <div className="grid grid-cols-6 gap-1.5">
              {s.tables.map((t) => (
                <button key={t.id} onClick={() => onOpenTable(t.id)} title={`${t.id}: ${t.camera === "live" ? "covered" : "camera stale"}`}
                  className={cn("tnum h-9 rounded-md text-2xs font-bold transition hover:ring-2 hover:ring-brand", t.camera === "live" ? "bg-ok-soft text-ok" : "bg-warn-soft text-warn ring-1 ring-warn/40 [background-image:repeating-linear-gradient(135deg,transparent_0_4px,hsl(var(--warn)/0.14)_4px_8px)]")}>
                  {t.id}
                </button>
              ))}
            </div>
            <p className="mt-3 flex items-start gap-2 text-sm text-ink-2"><Cctv size={16} className="mt-0.5 shrink-0 text-warn" /> 5 of 6 cameras live. Table 10 shows as unknown rather than empty until Garden camera 4 recovers.</p>
          </Card>
        </div>
      </div>
    </div>
  );
}

function AttentionRow({ t, now, onOpen }: { t: Task; now: number; onOpen: () => void }) {
  const Icon = TASK_ICON[t.type];
  const age = (now - t.createdAt) / 1000;
  const unacked = t.state === "assigned";
  const next = age < ESCALATION.remindAt ? ESCALATION.remindAt : age < ESCALATION.backupAt ? ESCALATION.backupAt : ESCALATION.captainAt;
  const stage = age < ESCALATION.remindAt ? "reminder" : age < ESCALATION.backupAt ? "backup" : "captain";
  const crit = unacked && (t.type === "gesture" || t.type === "assist" || t.type === "water" || t.escalation >= 2);
  return (
    <li>
      <button onClick={onOpen} className="flex w-full items-center gap-3 rounded-lg px-2 py-3 text-left transition hover:bg-surface-2">
        <span className={cn("grid h-10 w-10 shrink-0 place-items-center rounded-lg", crit ? "bg-crit-soft text-crit" : unacked ? "bg-warn-soft text-warn" : "bg-surface-3 text-ink-2")}><Icon size={19} /></span>
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-2 font-bold"><span className="tnum">Table {t.tableId.slice(1)}</span><span className="truncate font-semibold text-ink-2">· {taskLabel(t.type)}</span></span>
          <span className="block truncate text-sm text-ink-3">{sourceLabel(t)} · {firstName(t.assignee)} {unacked ? (t.escalation >= 2 ? "(escalated)" : "· not acknowledged") : "· acknowledged"}</span>
        </span>
        <span className="shrink-0 text-right">
          <span className={cn("tnum block text-[15px] font-bold", crit ? "text-crit" : "text-ink")}>{mmss(age)}</span>
          <span className="block text-2xs text-ink-3">{unacked && t.escalation < 3 ? `${stage} in ${mmss(next - age)}` : unacked ? "with captain" : "in progress"}</span>
        </span>
      </button>
    </li>
  );
}

function EventRow({ e, now }: { e: TimelineEvent; now: number }) {
  return (
    <li className="relative flex gap-3 pl-0">
      <span className={cn("relative z-10 mt-0.5 grid h-[23px] w-[23px] shrink-0 place-items-center rounded-full ring-4 ring-surface",
        e.level === "critical" ? "bg-crit text-ink-inverse" : e.level === "attention" ? "bg-warn-soft text-warn" : "bg-surface-3 text-ink-3")}>
        {e.level === "critical" ? <CircleAlert size={13} /> : <span className="h-1.5 w-1.5 rounded-full bg-current" />}
      </span>
      <div className="min-w-0">
        <p className="text-[13.5px] leading-snug">{e.text}</p>
        <p className="mt-0.5 text-xs text-ink-3">{e.source} · {ago((now - e.at) / 1000)}</p>
      </div>
    </li>
  );
}

function Empty({ text }: { text: string }) {
  return <div className="rounded-lg border border-dashed p-6 text-center text-sm text-ink-3">{text}</div>;
}

export function DemoControls() {
  const request = useStore((s) => s.request);
  const tables = useStore((s) => s.tables);
  const [msg, setMsg] = useState<string | null>(null);
  const seatedRahul = useMemo(() => tables.filter((t) => t.sessionId && t.primary === "rahul").map((t) => t.id), [tables]);
  const fire = () => {
    const target = seatedRahul.find((id) => request(id, "gesture", "camera", 0.82 + Math.random() * 0.12) === "created");
    setMsg(target ? `Camera detected a raised hand at ${target}` : "Every seated table already has an open request");
    window.setTimeout(() => setMsg(null), 3200);
  };
  return (
    <div className="flex items-center gap-3">
      {msg && <span role="status" className="hidden text-sm font-medium text-ink-2 sm:inline">{msg}</span>}
      <Button variant="secondary" size="sm" onClick={fire} icon={<Hand size={15} />}>Simulate raised hand</Button>
    </div>
  );
}
