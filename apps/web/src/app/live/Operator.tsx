import { useState } from "react";
import { Link } from "react-router";
import { AlertTriangle, ArrowRight, CircleAlert, CircleCheck, Sparkles, WifiOff } from "lucide-react";
import { cn } from "@/lib/cn";
import { clock } from "@/lib/time";
import { Spinner } from "@/ui";
import { api, ApiError, type Briefing, type Level, type OperatorLine, type Timeline } from "../api";
import { Loading, Page, Panel } from "../components/Page";
import { useApi } from "../useApi";
import { useLive } from "./useLive";

const QUESTIONS = [
  { id: "attention", label: "What needs attention?" },
  { id: "waiting", label: "Who is waiting?" },
  { id: "kitchen", label: "How is the kitchen?" },
  { id: "sales", label: "How are sales today?" },
  { id: "team", label: "Who is handling what?" },
  { id: "bookings", label: "Who is booked today?" },
  { id: "duty", label: "Who is on duty?" },
  { id: "incidents", label: "Any open incidents?" },
] as const;
const LEVEL: Record<Level, { icon: typeof CircleAlert; cls: string; label: string }> = {
  critical: { icon: AlertTriangle, cls: "bg-crit text-ink-inverse", label: "Urgent" },
  attention: { icon: CircleAlert, cls: "bg-warn-soft text-ink", label: "Needs attention" },
  normal: { icon: CircleCheck, cls: "bg-surface-3 text-ink-2", label: "For your information" },
};
const DOT: Record<Level, string> = { critical: "bg-crit", attention: "bg-warn", normal: "bg-line-strong" };

function Lines({ lines }: { lines: OperatorLine[] }) {
  return (
    <ul className="-my-1 divide-y">
      {lines.map((l, n) => {
        const { icon: Icon, cls, label } = LEVEL[l.level];
        return (
          <li key={n} className="flex items-start gap-3 py-3">
            <span className={cn("mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-lg", cls)}><Icon size={16} aria-hidden /><span className="sr-only">{label}:</span></span>
            <div className="min-w-0 flex-1">
              <p className={cn("text-md", l.level !== "normal" && "font-semibold")}>{l.text}</p>
              <p className="mt-0.5 text-sm text-ink-2">From: {l.source}</p>
            </div>
            {l.link && <Link to={l.link} className="mt-1 inline-flex shrink-0 items-center gap-1 text-sm font-bold text-brand hover:underline" aria-label={`Open ${l.source}`}>Open <ArrowRight size={14} aria-hidden /></Link>}
          </li>
        );
      })}
    </ul>
  );
}

/** E-Operator: what the records say about service right now, in plain sentences. Read-only. */
export function Operator() {
  const tl = useApi<Timeline>("/operator/timeline");
  const live = useLive<Briefing>("/operator/briefing", "/ops/events", () => void tl.reload());
  const [asked, setAsked] = useState<{ id: string; lines: OperatorLine[] | null; error?: string } | null>(null);
  const b = live.data;
  if (!b) return <Page title="E-Operator"><Loading error={live.error} /></Page>;

  const ask = async (id: string) => {
    setAsked({ id, lines: null });
    try { setAsked({ id, lines: (await api<{ lines: OperatorLine[] }>("/operator/ask", { body: { question: id } })).lines }); } catch (e) {
      setAsked({ id, lines: [], error: e instanceof ApiError ? e.message : "Couldn't answer that just now." });
    }
  };
  const urgent = b.lines.some((l) => l.level !== "normal");

  return (
    <Page title="E-Operator" sub="A plain read of what guests and staff have recorded. It reports; it doesn't act on its own."
      action={<p role="status" className={cn("flex items-center gap-1.5 text-sm font-semibold", live.online ? "text-ok" : "text-warn")}>
        {live.online ? <><span className="h-2 w-2 rounded-full bg-ok" aria-hidden /> Live</> : <><WifiOff size={14} aria-hidden /> Reconnecting</>}</p>}>
      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_380px]">
        <div className="grid content-start gap-5">
          <section aria-label="Briefing" className="overflow-hidden rounded-xl border bg-surface">
            <header className={cn("flex items-start gap-3 px-5 py-5 md:px-6", urgent ? "bg-warn-soft" : "bg-brand-soft")}>
              <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-surface text-brand"><Sparkles size={20} aria-hidden /></span>
              <div>
                <h2 className="text-lg font-extrabold tracking-tight text-ink">{b.headline}</h2>
                <p className="text-sm text-ink">As of {clock(new Date(b.generated_at))}. Updates as things happen.</p>
              </div>
            </header>
            <div className="px-5 py-3 md:px-6"><Lines lines={b.lines} /></div>
          </section>

          <Panel title="Ask E-Operator" sub="Fixed questions, answered from today's records.">
            <div className="flex flex-wrap gap-2">
              {QUESTIONS.map((q) => (
                <button key={q.id} type="button" aria-pressed={asked?.id === q.id} onClick={() => void ask(q.id)}
                  className={cn("h-10 rounded-full border px-4 text-sm font-semibold transition", asked?.id === q.id ? "border-brand bg-brand-soft text-brand-strong" : "text-ink hover:bg-surface-3")}>{q.label}</button>
              ))}
            </div>
            <div className="mt-3" aria-live="polite">
              {asked && (asked.lines === null ? <p className="flex items-center gap-2 py-3 text-md text-ink-2"><Spinner size={16} /> Checking the records</p>
                : asked.error ? <p className="py-3 text-md text-crit">{asked.error}</p> : <Lines lines={asked.lines} />)}
            </div>
          </Panel>
        </div>

        <Panel title="Last 24 hours" sub="Newest first." className="self-start">
          {!tl.data ? <Loading error={tl.error} /> : tl.data.events.length === 0 ? <p className="text-md text-ink-2">Nothing has happened yet.</p> : (
            <ol className="relative -my-1 max-h-[640px] space-y-0 overflow-y-auto pr-1" tabIndex={0} aria-label="Timeline">
              {tl.data.events.map((e, n) => (
                <li key={n} className="flex gap-3 py-2">
                  <span className="tnum w-[4.5rem] shrink-0 pt-0.5 text-right text-sm text-ink-2">{clock(new Date(e.at))}</span>
                  <span className={cn("mt-2 h-2 w-2 shrink-0 rounded-full", DOT[e.level])} aria-hidden />
                  <span className={cn("min-w-0 flex-1 text-base", e.level === "critical" && "font-semibold")}>{e.text}</span>
                </li>
              ))}
            </ol>
          )}
        </Panel>
      </div>
    </Page>
  );
}
