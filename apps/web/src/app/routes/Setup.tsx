import { Link, useNavigate } from "react-router";
import { ArrowLeft, ArrowRight, Check } from "lucide-react";
import { cn } from "@/lib/cn";
import { Badge } from "@/ui";
import { api, type Onboarding, type Outlet, type Tenant } from "../api";
import { BrandEditor } from "../components/BrandEditor";
import { Loading, Page, Panel } from "../components/Page";
import { ProfileForm } from "../components/ProfileForm";
import { useSession } from "../session";
import { STEPS } from "../steps";
import { toast } from "../toast";
import { useApi } from "../useApi";

const stepLink = (step: string) => (step === "staff" ? "/app/staff" : `/app/setup/${step}`);

export function SetupIndex() {
  const ob = useApi<Onboarding>("/onboarding");
  if (!ob.data) return <Page title="Setup"><Loading error={ob.error} /></Page>;
  return (
    <Page title="Set up your restaurant" sub={`${ob.data.done} of ${ob.data.total} steps done. Do them in any order; you can come back any time.`} narrow>
      <ol className="grid gap-3">
        {ob.data.steps.map((s, i) => {
          const meta = STEPS[s.step];
          const Icon = meta.icon;
          const done = s.status === "done";
          const skipped = s.status === "skipped";
          const inner = (
            <>
              <span className={cn("grid h-11 w-11 shrink-0 place-items-center rounded-xl", done ? "bg-ok text-ink-inverse" : s.available ? "bg-brand-soft text-brand" : "bg-surface-3 text-ink-3")}>
                {done ? <Check size={20} strokeWidth={3} aria-hidden /> : <Icon size={20} aria-hidden />}
              </span>
              <span className="min-w-0 flex-1">
                <span className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-bold text-ink-3">{String(i + 1).padStart(2, "0")}</span>
                  <span className={cn("text-md font-bold", !s.available && "text-ink-2")}>{meta.label}</span>
                  {done && <Badge tone="ok">Done</Badge>}
                  {skipped && <Badge>Skipped</Badge>}
                  {!s.available && <Badge>Opens in phase {meta.phase}</Badge>}
                </span>
                <span className="mt-0.5 block text-sm text-ink-3">{meta.body}</span>
              </span>
              {s.available && <ArrowRight size={18} className="shrink-0 text-ink-3 transition group-hover:translate-x-0.5 group-hover:text-brand" aria-hidden />}
            </>
          );
          return (
            <li key={s.step}>
              {s.available ? (
                <Link to={stepLink(s.step)} className="group flex items-center gap-4 rounded-xl border bg-surface p-4 transition hover:border-brand hover:shadow-card">{inner}</Link>
              ) : (
                <div className="flex items-center gap-4 rounded-xl border border-dashed bg-surface-2 p-4">{inner}</div>
              )}
            </li>
          );
        })}
      </ol>
    </Page>
  );
}

function StepFrame({ step, children }: { step: string; children: React.ReactNode }) {
  const meta = STEPS[step];
  return (
    <Page narrow title={meta.label} sub={meta.body}
      action={<Link to="/app/setup" className="inline-flex items-center gap-1.5 text-sm font-bold text-brand hover:underline"><ArrowLeft size={16} aria-hidden /> All steps</Link>}>
      {children}
    </Page>
  );
}

async function completeAndGo(step: string, nav: (to: string) => void, refresh: () => Promise<unknown>) {
  const ob = await api<Onboarding>(`/onboarding/${step}`, { method: "PATCH", body: { status: "done" } });
  await refresh();
  const next = ob.steps.find((s) => s.available && s.status !== "done" && s.status !== "skipped");
  toast(`${STEPS[step].label} saved`);
  nav(next ? stepLink(next.step) : "/app");
}

export function SetupProfile() {
  const nav = useNavigate();
  const load = useSession((s) => s.load);
  const tenant = useApi<Tenant>("/tenant");
  const outlets = useApi<Outlet[]>("/outlets");
  return (
    <StepFrame step="profile">
      {tenant.data && outlets.data ? (
        <Panel><ProfileForm tenant={tenant.data} outlet={outlets.data[0]} submitLabel="Save and continue" onSaved={() => completeAndGo("profile", nav, load)} /></Panel>
      ) : <Loading error={tenant.error ?? outlets.error} />}
    </StepFrame>
  );
}

export function SetupBrand() {
  const nav = useNavigate();
  const load = useSession((s) => s.load);
  const tenant = useApi<Tenant>("/tenant");
  return (
    <StepFrame step="brand">
      {tenant.data ? (
        <Panel><BrandEditor tenant={tenant.data} submitLabel="Save and continue" onSaved={() => completeAndGo("brand", nav, load)} /></Panel>
      ) : <Loading error={tenant.error} />}
    </StepFrame>
  );
}

export { completeAndGo };
