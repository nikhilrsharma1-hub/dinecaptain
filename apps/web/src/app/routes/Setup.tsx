import { Link, useNavigate } from "react-router";
import { ArrowLeft, ArrowRight, Check } from "lucide-react";
import { cn } from "@/lib/cn";
import { useState } from "react";
import { Alert, Badge, Button, Field, Input, Spinner } from "@/ui";
import { api, type Onboarding, type Outlet, type Tenant } from "../api";
import { BrandEditor } from "../components/BrandEditor";
import { Loading, Page, Panel } from "../components/Page";
import { ProfileForm } from "../components/ProfileForm";
import { PushCard } from "../components/PushCard";
import { ServiceRules } from "../components/ServiceSettings";
import { useSession } from "../session";
import { STEP_LINK, STEPS } from "../steps";
import { toast } from "../toast";
import { useApi } from "../useApi";

const stepLink = (step: string) => STEP_LINK[step] ?? "/app/setup";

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


/** Billing and GST: the receipt header (GSTIN), and where tax rates and payment methods live. */
export function SetupBilling() {
  const nav = useNavigate();
  const load = useSession((s) => s.load);
  const tenant = useApi<Tenant>("/tenant");
  const [header, setHeader] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!tenant.data) return <StepFrame step="billing"><Loading error={tenant.error} /></StepFrame>;
  const value = header ?? tenant.data.branding.receipt_header ?? "";
  return (
    <StepFrame step="billing">
      <Panel>
        <div className="grid gap-5">
          <Field label="Receipt header" name="receipt_header" hint="Printed at the top of every bill. Include your GSTIN and FSSAI number if you have them.">
            {(p) => <Input {...p} maxLength={200} placeholder="GSTIN 29ABCDE1234F1Z5 · FSSAI 12345678901234" value={value} onChange={(e) => setHeader(e.target.value)} />}
          </Field>
          <Alert tone="info" title="How tax works here">Each dish carries its own GST rate (5% by default for restaurants), set when you add the dish in Menu. Bills show tax grouped by rate. Check the rates and invoice details with your accountant.</Alert>
          <Alert tone="info" title="Payments">Cash, UPI and card are taken at the counter and recorded on the Billing screen; guests can also split a bill by person or by dish. Online payment from the guest's phone needs a payment provider, which isn't connected yet.</Alert>
          <div className="flex justify-end"><Button size="lg" disabled={busy} icon={busy ? <Spinner /> : undefined} onClick={async () => {
            setBusy(true);
            try { await api("/tenant/branding", { method: "PATCH", body: { receipt_header: value.trim() || null } }); await completeAndGo("billing", nav, load); } finally { setBusy(false); }
          }}>Save and continue</Button></div>
        </div>
      </Panel>
    </StepFrame>
  );
}

/** E-Operator: how fast calls escalate and when the kitchen hears about late food, and notifications on this device. */
export function SetupOperator() {
  const nav = useNavigate();
  const load = useSession((s) => s.load);
  return (
    <StepFrame step="eoperator">
      <div className="grid gap-5">
        <ServiceRules />
        <PushCard />
        <Alert tone="info" title="What the E-Operator does">It watches orders, calls, the kitchen and payments, sends each task to the right person, reminds and escalates when nobody answers, and briefs you in plain language on the E-Operator screen. It never closes, bills or changes a table on its own.</Alert>
        <div className="flex justify-end"><Button size="lg" onClick={() => void completeAndGo("eoperator", nav, load)}>Continue</Button></div>
      </div>
    </StepFrame>
  );
}

interface Readiness { checks: { key: string; ok: boolean; label: string; fix: string; link: string; required: boolean }[]; ready: boolean }

/** Go live: a final check from real records, then open for service. */
export function SetupGoLive() {
  const nav = useNavigate();
  const load = useSession((s) => s.load);
  const r = useApi<Readiness>("/onboarding/readiness");
  if (!r.data) return <StepFrame step="golive"><Loading error={r.error} /></StepFrame>;
  return (
    <StepFrame step="golive">
      <Panel>
        <ul className="-my-2 divide-y" aria-label="Go-live checklist">
          {r.data.checks.map((c) => (
            <li key={c.key} className="flex items-start gap-3 py-3">
              <span className={cn("mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full", c.ok ? "bg-ok text-ink-inverse" : c.required ? "bg-crit-soft text-crit" : "bg-surface-3 text-ink-3")}>{c.ok ? <Check size={14} aria-hidden /> : "!"}</span>
              <div className="min-w-0 flex-1"><p className="font-semibold">{c.label}{!c.required && <span className="ml-2 text-xs font-normal text-ink-2">recommended</span>}</p>
                {!c.ok && <p className="text-sm text-ink-2">{c.fix} <Link to={c.link} className="font-semibold text-brand underline">Go there</Link></p>}</div>
            </li>
          ))}
        </ul>
        <div className="mt-5 flex items-center justify-end gap-3">
          {!r.data.ready && <span className="text-sm text-ink-2">Finish the items marked ! first.</span>}
          <Button size="lg" disabled={!r.data.ready} onClick={() => void completeAndGo("golive", nav, load)}>Open for service</Button>
        </div>
      </Panel>
    </StepFrame>
  );
}
