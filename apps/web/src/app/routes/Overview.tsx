import { Link } from "react-router";
import { ArrowRight, Check, Globe, Users } from "lucide-react";
import { Button } from "@/ui";
import { type Onboarding, type Tenant } from "../api";
import { Loading, Page, Panel } from "../components/Page";
import { useSession } from "../session";
import { STEPS } from "../steps";
import { useApi } from "../useApi";

const greeting = () => { const h = new Date().getHours(); return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening"; };

export function Overview() {
  const me = useSession((s) => s.me)!;
  const isManager = me.active?.role === "owner" || me.active?.role === "manager";
  const ob = useApi<Onboarding>("/onboarding");
  const tenant = useApi<Tenant>("/tenant");
  const staff = useApi<{ members: unknown[]; invites: unknown[] }>(isManager ? "/staff" : null);
  if (!ob.data || !tenant.data) return <Page title="Overview"><Loading error={ob.error ?? tenant.error} /></Page>;
  const next = ob.data.steps.find((s) => s.available && s.status !== "done" && s.status !== "skipped");
  const pct = Math.round((ob.data.done / ob.data.total) * 100);
  const first = me.user.full_name.split(" ")[0];

  return (
    <Page title={`${greeting()}${first ? `, ${first}` : ""}`} sub={`Here's where ${tenant.data.name} stands.`}>
      <div className="grid gap-5 lg:grid-cols-3">
        <Panel className="lg:col-span-2">
          <div className="flex flex-col gap-6 md:flex-row md:items-center">
            <div className="relative grid h-[112px] w-[112px] shrink-0 place-items-center">
              <svg viewBox="0 0 36 36" className="absolute inset-0 -rotate-90" aria-hidden>
                <circle cx="18" cy="18" r="15.5" fill="none" strokeWidth="3.2" className="stroke-line" />
                {pct > 0 && <circle cx="18" cy="18" r="15.5" fill="none" strokeWidth="3.2" strokeLinecap="round" className="stroke-brand transition-all"
                  strokeDasharray={`${(pct / 100) * 97.4} 97.4`} />}
              </svg>
              <span className="text-center"><span className="tnum block text-2xl font-extrabold">{ob.data.done}<span className="text-ink-3">/{ob.data.total}</span></span><span className="text-xs text-ink-3">steps done</span></span>
            </div>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-bold uppercase tracking-[0.12em] text-accent-text">Getting ready for service</p>
              {next ? (
                <>
                  <h2 className="mt-1.5 text-lg font-bold tracking-tight">Next: {STEPS[next.step].label}</h2>
                  <p className="mt-1 text-ink-2">{STEPS[next.step].body}</p>
                  {isManager && (
                    <Link to={next.step === "staff" ? "/app/staff" : `/app/setup/${next.step}`} className="mt-4 inline-block">
                      <Button size="lg">Continue setup <ArrowRight size={18} aria-hidden /></Button>
                    </Link>
                  )}
                </>
              ) : (
                <>
                  <h2 className="mt-1.5 text-lg font-bold tracking-tight">Everything available today is set up</h2>
                  <p className="mt-1 text-ink-2">Floors, menu and the live floor open in the next release. We'll walk you through each one.</p>
                </>
              )}
            </div>
          </div>
          <ul className="mt-6 grid gap-x-6 gap-y-2.5 border-t pt-5 sm:grid-cols-2">
            {ob.data.steps.map((s) => {
              const meta = STEPS[s.step];
              const done = s.status === "done";
              return (
                <li key={s.step} className="flex items-center gap-3 text-sm">
                  <span className={`grid h-6 w-6 shrink-0 place-items-center rounded-full ${done ? "bg-ok text-ink-inverse" : s.available ? "border-2 border-brand" : "border border-dashed border-line-strong"}`}>
                    {done && <Check size={14} strokeWidth={3} aria-hidden />}
                  </span>
                  <span className={done ? "text-ink-2 line-through decoration-ink-3/50" : s.available ? "font-semibold" : "text-ink-3"}>{meta.label}</span>
                  {!s.available && <span className="ml-auto rounded-full bg-surface-3 px-2 py-0.5 text-2xs font-semibold text-ink-3">Soon</span>}
                  <span className="sr-only">{done ? "done" : s.available ? "to do" : "coming soon"}</span>
                </li>
              );
            })}
          </ul>
        </Panel>

        <div className="grid content-start gap-5">
          <Panel>
            <div className="flex items-center gap-3"><span className="grid h-10 w-10 place-items-center rounded-lg bg-brand-soft text-brand"><Globe size={19} aria-hidden /></span><h2 className="font-bold">Your address</h2></div>
            <p className="mt-3 rounded-md bg-surface-2 px-3 py-2 font-mono text-xs leading-5 [overflow-wrap:anywhere]">{tenant.data.domains.find((d) => d.kind === "default")?.hostname}</p>
            <p className="mt-2 text-sm text-ink-3">Staff sign in here. You can connect your own domain later.</p>
          </Panel>
          {isManager && staff.data && (
            <Panel>
              <div className="flex items-center gap-3"><span className="grid h-10 w-10 place-items-center rounded-lg bg-accent-soft text-accent-text"><Users size={19} aria-hidden /></span><h2 className="font-bold">Your team</h2></div>
              <p className="mt-3 text-ink-2"><strong className="tnum text-ink">{staff.data.members.length}</strong> {staff.data.members.length === 1 ? "member" : "members"}{staff.data.invites.length > 0 && <>, <strong className="tnum text-ink">{staff.data.invites.length}</strong> invited</>}</p>
              <Link to="/app/staff" className="mt-3 inline-flex items-center gap-1 text-sm font-bold text-brand hover:underline">Manage staff <ArrowRight size={15} aria-hidden /></Link>
            </Panel>
          )}
        </div>
      </div>
    </Page>
  );
}
