import { CheckCircle2 } from "lucide-react";
import { Button } from "@/ui";
import { api, ApiError, type Onboarding } from "../api";
import { STEPS } from "../steps";
import { toast } from "../toast";
import { useApi } from "../useApi";

/** Shown on the page where a setup step is done, until that step is marked done or skipped. */
export function StepBanner({ step, ready, hint, allowSkip }: { step: string; ready: boolean; hint: string; allowSkip?: boolean }) {
  const ob = useApi<Onboarding>("/onboarding");
  const s = ob.data?.steps.find((x) => x.step === step);
  if (!s || s.status === "done" || s.status === "skipped") return null;
  const mark = async (status: "done" | "skipped") => {
    try {
      ob.setData(await api<Onboarding>(`/onboarding/${step}`, { method: "PATCH", body: { status } }));
      toast(status === "done" ? `${STEPS[step].label}: step done` : "Skipped for now");
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "Couldn't update the step.", "crit");
    }
  };
  return (
    <div className="mb-5 flex flex-col gap-3 rounded-xl border border-brand/30 bg-brand-soft p-4 sm:flex-row sm:items-center">
      <p className="flex-1 text-sm text-ink-2"><strong className="text-ink">Setup step: {STEPS[step].label.toLowerCase()}.</strong> {hint}</p>
      <div className="flex gap-2">
        {allowSkip && <Button variant="ghost" size="sm" onClick={() => mark("skipped")}>Skip for now</Button>}
        <Button size="sm" disabled={!ready} icon={<CheckCircle2 size={15} aria-hidden />} onClick={() => mark("done")}>Mark step done</Button>
      </div>
    </div>
  );
}
