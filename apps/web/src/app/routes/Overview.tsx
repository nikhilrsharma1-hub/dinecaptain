import { Link } from "react-router";
import { AlertTriangle, ArrowRight, Check, CircleAlert, Globe, Users, WifiOff } from "lucide-react";
import { cn } from "@/lib/cn";
import { clock } from "@/lib/time";
import { Button } from "@/ui";
import { type Briefing, type Level, type Onboarding, type Tenant, type Timeline } from "../api";
import { Loading, Page, Panel } from "../components/Page";
import { useLive } from "../live/useLive";
import { useSession } from "../session";
import { STEP_LINK, STEPS } from "../steps";
import { useApi } from "../useApi";

const greeting = () => { const h = new Date().getHours(); return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening"; };
/** State is never colour alone: each level has its own edge colour, icon and spoken label. */
const LEVEL: Record<Exclude<Level, "normal">, { icon: typeof CircleAlert; edge: string; ink: string; label: string }> = {
  critical: { icon: AlertTriangle, edge: "border-l-crit", ink: "text-crit", label: "Urgent" },
  attention: { icon: CircleAlert, edge: "border-l-warn", ink: "text-warn", label: "Needs attention" },
};
const DOT: Record<Level, string> = { critical: "bg-crit", attention: "bg-warn", normal: "bg-line-strong" };

/** What the records say about service right now, for the people who run the floor. */
function Service() {
  const tl = useApi<Timeline>("/operator/timeline");
  const live = useLive<Briefing>("/operator/briefing", "/ops/events", () => void tl.reload());
  const b = live.data;
  if (!b) return live.error ? <Loading error={live.error} /> : null;
  const flagged = b.lines.filter((l) => l.level !== "normal");
  const recent = tl.data?.events.slice(0, 6) ?? [];

  return (
    <>
      {/* The briefing is the one dark panel on the page: flat ink, in both themes. */}
      <section aria-label="Briefing" data-theme="dark" className="rounded-xl border bg-side px-5 py-5 text-ink md:px-6 md:py-6">
        <p role="status" className="flex items-center gap-2 text-2xs font-semibold uppercase tracking-[0.08em] text-ink-3">
          {live.online ? <><span className="h-2 w-2 rounded-full bg-ok" aria-hidden /> E-Operator · live</> : <><WifiOff size={13} aria-hidden /> E-Operator · reconnecting</>}
        </p>
        <h2 className="mt-2 max-w-[820px] text-lg font-semibold leading-7 md:text-xl md:leading-8">{b.headline}</h2>
        <p className="mt-1 text-sm text-ink-3">As of {clock(new Date(b.generated_at))}. Updates as things happen.</p>
        <Link to="/app/operator" className="mt-4 inline-flex items-center gap-1 text-sm font-semibold text-brand hover:underline">Open E-Operator <ArrowRight size={14} aria-hidden /></Link>
      </section>

      <div className="mt-5 grid gap-5 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        <Panel title="Needs attention now" sub="What a captain should act on first.">
          {flagged.length === 0 ? <p className="flex items-center gap-2 text-base text-ink-2"><Check size={16} className="text-ok" aria-hidden /> Nothing needs attention right now.</p> : (
            <ul className="grid gap-2">
              {flagged.map((l, n) => {
                const { icon: Icon, edge, ink, label } = LEVEL[l.level as "critical" | "attention"];
                return (
                  <li key={n} className={cn("flex items-start gap-3 rounded border border-l-[3px] bg-surface px-3.5 py-3", edge)}>
                    <Icon size={17} className={cn("mt-0.5 shrink-0", ink)} aria-hidden /><span className="sr-only">{label}:</span>
                    <div className="min-w-0 flex-1">
                      <p className="text-base font-semibold">{l.text}</p>
                      <p className="mt-0.5 text-sm text-ink-3">From: {l.source}</p>
                    </div>
                    {l.link && <Link to={l.link} aria-label={`Open ${l.source}`} className="inline-flex h-8 shrink-0 items-center rounded border border-line-strong px-3 text-sm font-semibold hover:bg-surface-3">Open</Link>}
                  </li>
                );
              })}
            </ul>
          )}
        </Panel>
        <Panel title="Happening now" sub="Newest first.">
          {!tl.data ? <Loading error={tl.error} /> : recent.length === 0 ? <p className="text-base text-ink-2">Nothing has happened yet.</p> : (
            <ol className="-my-1" aria-label="Recent events">
              {recent.map((e, n) => (
                <li key={n} className="flex gap-3 py-1.5">
                  <span className={cn("mt-2 h-2 w-2 shrink-0 rounded-full", DOT[e.level])} aria-hidden />
                  <span className="min-w-0 flex-1 text-sm"><span className="tnum block text-xs text-ink-3">{clock(new Date(e.at))}</span>{e.text}</span>
                </li>
              ))}
            </ol>
          )}
        </Panel>
      </div>
    </>
  );
}

export function Overview() {
  const me = useSession((s) => s.me)!;
  const role = me.active?.role;
  const isManager = role === "owner" || role === "manager";
  const isLead = isManager || role === "captain";
  const ob = useApi<Onboarding>("/onboarding");
  const tenant = useApi<Tenant>("/tenant");
  const staff = useApi<{ members: unknown[]; invites: unknown[] }>(isManager ? "/staff" : null);
  if (!ob.data || !tenant.data) return <Page title="Command centre"><Loading error={ob.error ?? tenant.error} /></Page>;
  const next = ob.data.steps.find((s) => s.available && s.status !== "done" && s.status !== "skipped");
  const pct = Math.round((ob.data.done / ob.data.total) * 100);
  const first = me.user.full_name.split(" ")[0];

  return (
    <Page title={`${greeting()}${first ? `, ${first}` : ""}`} sub={`Here's where ${tenant.data.name} stands.`}>
      {isLead && <Service />}

      <h2 className={cn("mb-3 text-xs font-semibold uppercase tracking-[0.06em] text-ink-3", isLead && "mt-8")}>Getting ready for service</h2>
      <div className="grid gap-5 lg:grid-cols-3">
        <Panel className="lg:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="min-w-0 flex-1">
              {next ? (
                <>
                  <h3 className="text-md font-semibold">Next: {STEPS[next.step].label}</h3>
                  <p className="mt-0.5 text-ink-2">{STEPS[next.step].body}</p>
                </>
              ) : (
                <>
                  <h3 className="text-md font-semibold">Everything available today is set up</h3>
                  <p className="mt-0.5 text-ink-2">Print your table QR codes from Floor plan, then watch orders arrive on the Live floor and take payment in Billing.</p>
                </>
              )}
            </div>
            {next && isManager && <Link to={STEP_LINK[next.step]}><Button>Continue setup <ArrowRight size={16} aria-hidden /></Button></Link>}
          </div>
          <div className="mt-4 flex items-center gap-3">
            <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-surface-3" role="img" aria-label={`${ob.data.done} of ${ob.data.total} steps done`}>
              <div className="h-full rounded-full bg-brand transition-all" style={{ width: `${pct}%` }} />
            </div>
            <span className="tnum text-sm font-semibold">{ob.data.done}/{ob.data.total} <span className="font-normal text-ink-3">steps done</span></span>
          </div>
          <ul className="mt-5 grid gap-x-6 gap-y-2.5 border-t pt-5 sm:grid-cols-2">
            {ob.data.steps.map((s) => {
              const meta = STEPS[s.step];
              const done = s.status === "done";
              return (
                <li key={s.step} className="flex items-center gap-3 text-sm">
                  <span className={`grid h-5 w-5 shrink-0 place-items-center rounded-full ${done ? "bg-ok text-ink-inverse" : s.available ? "border-2 border-brand" : "border border-dashed border-line-strong"}`}>
                    {done && <Check size={12} strokeWidth={3} aria-hidden />}
                  </span>
                  <span className={done ? "text-ink-3" : s.available ? "font-semibold" : "text-ink-3"}>{meta.label}</span>
                  {!s.available && <span className="ml-auto rounded-full bg-surface-3 px-2 py-0.5 text-2xs font-semibold text-ink-3">Soon</span>}
                  <span className="sr-only">{done ? "done" : s.available ? "to do" : "coming soon"}</span>
                </li>
              );
            })}
          </ul>
        </Panel>

        <div className="grid content-start gap-5">
          <Panel>
            <div className="flex items-center gap-3"><span className="grid h-9 w-9 place-items-center rounded bg-surface-3 text-ink-2"><Globe size={18} aria-hidden /></span><h3 className="font-semibold">Your address</h3></div>
            <p className="mt-3 rounded bg-surface-3 px-3 py-2 font-mono text-xs leading-5 [overflow-wrap:anywhere]">{tenant.data.domains.find((d) => d.kind === "default")?.hostname}</p>
            <p className="mt-2 text-sm text-ink-3">Staff sign in here. You can connect your own domain later.</p>
          </Panel>
          {isManager && staff.data && (
            <Panel>
              <div className="flex items-center gap-3"><span className="grid h-9 w-9 place-items-center rounded bg-surface-3 text-ink-2"><Users size={18} aria-hidden /></span><h3 className="font-semibold">Your team</h3></div>
              <p className="mt-3 text-ink-2"><strong className="tnum text-ink">{staff.data.members.length}</strong> {staff.data.members.length === 1 ? "member" : "members"}{staff.data.invites.length > 0 && <>, <strong className="tnum text-ink">{staff.data.invites.length}</strong> invited</>}</p>
              <Link to="/app/staff" className="mt-3 inline-flex items-center gap-1 text-sm font-semibold text-brand hover:underline">Manage staff <ArrowRight size={15} aria-hidden /></Link>
            </Panel>
          )}
        </div>
      </div>
    </Page>
  );
}
