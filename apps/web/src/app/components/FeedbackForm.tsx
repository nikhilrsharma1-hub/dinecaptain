import { useState } from "react";
import { ExternalLink, Star } from "lucide-react";
import { cn } from "@/lib/cn";
import { Alert, Button } from "@/ui";
import { api, ApiError } from "../api";

/** Two ratings and an optional comment, sent privately to the restaurant. Afterwards, the same neutral review
 *  invitation for everyone (if the restaurant has a Google review link), whatever the rating. */
export function FeedbackForm({ path, title = "How was it?" }: { path: string; title?: string }) {
  const [food, setFood] = useState(0);
  const [service, setService] = useState(0);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<{ review_url: string | null } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  if (done) return (
    <section className="rounded-2xl bg-brand-soft p-4 text-center" aria-label="Feedback sent">
      <p className="font-bold">Thank you for telling us.</p>
      {done.review_url && <a href={done.review_url} target="_blank" rel="noreferrer" className="mt-2 inline-flex items-center gap-1.5 text-sm font-semibold text-brand underline">Review us on Google <ExternalLink size={13} aria-hidden /></a>}
    </section>
  );
  const row = (label: string, value: number, set: (n: number) => void) => (
    <div role="radiogroup" aria-label={label} className="flex items-center justify-between gap-3">
      <span className="text-sm font-semibold">{label}</span>
      <span className="flex min-w-0">{[1, 2, 3, 4, 5].map((n) => (
        <button key={n} type="button" role="radio" aria-checked={value === n} aria-label={`${n} of 5`} onClick={() => set(n)} className="grid h-10 w-10 min-w-0 shrink place-items-center">
          <Star size={24} className={cn(n <= value ? "fill-current text-brand" : "text-ink-3")} aria-hidden />
        </button>
      ))}</span>
    </div>
  );
  return (
    <section className="rounded-2xl border p-4" aria-label="Rate your visit">
      <p className="font-bold">{title}</p>
      <p className="text-xs text-ink-2">Only the restaurant sees this.</p>
      <div className="mt-3 grid gap-1">{row("Food", food, setFood)}{row("Service", service, setService)}</div>
      <label className="mt-2 block text-sm"><span className="sr-only">Comment</span>
        <textarea className="mt-1 w-full rounded-lg border bg-surface-2 p-2 text-sm" rows={2} maxLength={1000} placeholder="Anything we should know? (optional)" value={comment} onChange={(e) => setComment(e.target.value)} />
      </label>
      {problem && <Alert className="mt-2" tone="warn" title={problem} />}
      <Button className="mt-2" block disabled={busy || !food || !service} onClick={async () => {
        setBusy(true); setProblem(null);
        try { setDone(await api<{ review_url: string | null }>(path, { body: { food, service, comment: comment.trim() } })); }
        catch (e) { if (e instanceof ApiError && e.code === "already_given") setDone({ review_url: null }); else setProblem(e instanceof ApiError ? e.message : "Couldn't send. Try again."); }
        setBusy(false);
      }}>Send</Button>
    </section>
  );
}
