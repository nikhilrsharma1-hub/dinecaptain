import { useEffect, useState } from "react";
import { useParams } from "react-router";
import { FlaskConical, ShieldCheck } from "lucide-react";
import { fmt } from "@/lib/money";
import { Alert, Button, Spinner } from "@/ui";
import { api, ApiError } from "../api";

interface Info { amount_paise: number; tip_paise: number; status: "pending" | "succeeded" | "failed"; return_path: string | null; restaurant: string; table_label: string; label: string }

/**
 * The built-in test gateway's hosted page. It stands where a real provider's page will be:
 * no card details exist here, and "paying" only sends our own server a signed test event.
 */
export function SandboxPay() {
  const { ref = "" } = useParams();
  const [info, setInfo] = useState<Info | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    document.documentElement.dataset.theme = "light";
    api<Info>(`/pay/sandbox/${ref}`).then(setInfo).catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't open this payment."));
  }, [ref]);
  const finish = async (outcome: "success" | "failure") => {
    setBusy(true);
    try {
      const r = await api<{ return_path: string | null }>(`/pay/sandbox/${ref}/complete`, { body: { outcome } });
      window.location.assign(r.return_path ?? "/");
    } catch (e) { setError(e instanceof ApiError ? e.message : "That didn't work."); setBusy(false); }
  };
  return (
    <main className="grid min-h-dvh place-items-center bg-surface-3 p-4">
      <div className="w-full max-w-[420px] overflow-hidden rounded-2xl border bg-surface shadow-card">
        <p className="flex items-center gap-2 bg-warn-soft px-5 py-3 text-sm font-bold text-ink"><FlaskConical size={16} aria-hidden /> Test mode. No real money moves.</p>
        <div className="p-6">
          {error ? <Alert title="Payment link problem">{error}</Alert> : !info ? <div className="grid h-40 place-items-center text-brand" role="status" aria-label="Loading"><Spinner size={26} /></div> : (
            <>
              <p className="text-sm font-semibold text-ink-2">{info.restaurant} · Table {info.table_label}</p>
              <h1 className="tnum mt-1 text-3xl font-extrabold tracking-tight">{fmt(info.amount_paise + info.tip_paise)}</h1>
              <p className="mt-1 text-sm text-ink-2">{info.label ? `${info.label}. ` : ""}Bill {fmt(info.amount_paise)}{info.tip_paise > 0 ? ` + tip ${fmt(info.tip_paise)}` : ""}</p>
              {info.status !== "pending" ? (
                <>
                  <Alert className="mt-5" tone={info.status === "succeeded" ? "ok" : "crit"} title={info.status === "succeeded" ? "This payment is complete" : "This payment didn't go through"} />
                  <a href={info.return_path ?? "/"} className="mt-4 block"><Button block size="lg" variant="secondary">Back to your table</Button></a>
                </>
              ) : (
                <div className="mt-6 grid gap-3">
                  <Button block size="xl" disabled={busy} onClick={() => void finish("success")}>{busy ? "Working…" : "Approve test payment"}</Button>
                  <Button block size="lg" variant="secondary" disabled={busy} onClick={() => void finish("failure")}>Decline test payment</Button>
                </div>
              )}
              <p className="mt-5 flex items-start gap-2 text-xs text-ink-2"><ShieldCheck size={14} className="mt-0.5 shrink-0" aria-hidden /> In production this step is the payment provider's own secure page. Card details never touch DineCaptain.</p>
            </>
          )}
        </div>
      </div>
    </main>
  );
}
