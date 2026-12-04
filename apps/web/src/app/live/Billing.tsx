import { useEffect, useRef, useState } from "react";
import { Banknote, Check, CreditCard, Printer, Smartphone, Wallet } from "lucide-react";
import { cn } from "@/lib/cn";
import { fmt, splitEqual } from "@/lib/money";
import { clock } from "@/lib/time";
import { Alert, Badge, Button, Field, Input, Segmented, type Tone } from "@/ui";
import { api, ApiError, type Bill, type BillRewards, type Desk, type PayMethod, type Payment, type TillShift } from "../api";
import { confirmAsk } from "../components/Confirm";
import { Dialog } from "../components/Dialog";
import { Loading, Page, Panel } from "../components/Page";
import { toast } from "../toast";
import { newKey, useLive } from "./useLive";

export const METHOD_LABEL: Record<PayMethod, string> = { cash: "Cash", upi: "UPI", card: "Card", online: "Online" };
const METHOD_ICON = { cash: Banknote, upi: Smartphone, card: CreditCard, online: Wallet };
const STATUS: Record<Bill["status"], { label: string; tone: Tone }> = {
  open: { label: "Dining", tone: "neutral" }, issued: { label: "Bill issued", tone: "warn" }, paid: { label: "Paid", tone: "ok" },
};
/** "123.50" → 12350 paise, or null when it isn't a valid amount. */
export const toPaise = (v: string) => (/^\d{1,7}(\.\d{1,2})?$/.test(v.trim()) ? Math.round(Number(v) * 100) : null);
const rupeesOf = (p: number) => (p / 100).toFixed(p % 100 ? 2 : 0);

type Modal = null | "pay" | "discount" | "void" | "open-shift" | "close-shift" | { refund: Payment };

/** The cashier's desk: every occupied table's bill, taking payment, and the till shift. */
export function Billing() {
  const live = useLive<Desk>("/billing", "/ops/events");
  const [picked, setPicked] = useState<string | null>(null);
  const [modal, setModal] = useState<Modal>(null);
  const [closed, setClosed] = useState<TillShift | null>(null);
  const billRef = useRef<HTMLDivElement>(null);
  // On a phone the bill sits below the table list, so bring it into view when a table is picked.
  useEffect(() => { if (picked && window.matchMedia("(max-width: 1279px)").matches) billRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }); }, [picked]);
  const desk = live.data;
  if (!desk) return <Page title="Billing"><Loading error={live.error} /></Page>;

  const row = desk.tables.find((t) => t.id === picked) ?? null;
  const send = async (path: string, init: { method?: string; body?: unknown }, done?: string) => {
    try {
      const d = await api<Desk>(path, init);
      live.accept(d);
      if (done) toast(done);
      return d;
    } catch (e) {
      if (e instanceof ApiError && e.status === 422) throw e;
      toast(e instanceof ApiError ? e.message : "That didn't work. Try again.", "crit");
      void live.reload();
      return null;
    }
  };
  const closeTable = async () => {
    if (!row) return;
    if (!(await confirmAsk({ title: `Close table ${row.label}?`, body: "The bill is paid. The table goes to the reset list and the guests' phones are signed out.", cta: "Close table" }))) return;
    try { await api(`/ops/sessions/${row.id}/close`, { method: "POST" }); toast(`Table ${row.label} closed`); setPicked(null); void live.reload(); } catch (e) {
      toast(e instanceof ApiError ? e.message : "That didn't work.", "crit");
    }
  };

  return (
    <Page title="Billing" sub="Issue bills, take payment and keep the till straight.">
      <div className="grid gap-5 xl:grid-cols-[340px_minmax(0,1fr)]">
        <div className="contents xl:grid xl:gap-5 xl:self-start">
          <Panel title="Occupied tables" className="[&>div]:p-0">
            {desk.tables.length === 0 ? <p className="p-5 text-md text-ink-2">No tables are occupied right now.</p> : (
              <ul className="divide-y" aria-label="Occupied tables">
                {desk.tables.map((t) => (
                  <li key={t.id}>
                    <button onClick={() => setPicked(t.id)} aria-pressed={picked === t.id}
                      className={cn("flex w-full items-center gap-3 px-5 py-3 text-left transition hover:bg-surface-2", picked === t.id && "bg-brand-soft")}>
                      <span className="grid h-11 min-w-11 place-items-center rounded-xl bg-surface-3 px-2 text-md font-extrabold">{t.label}</span>
                      <span className="min-w-0 flex-1">
                        <span className="tnum block text-md font-bold">{fmt(t.bill.status === "open" ? t.bill.total_paise : t.bill.balance_paise)}</span>
                        <span className="block text-sm text-ink-2">{t.bill.status === "open" ? "running total" : t.bill.status === "paid" ? "nothing left to pay" : "left to pay"}</span>
                      </span>
                      <Badge tone={STATUS[t.bill.status].tone} className={t.bill.status === "open" ? "" : "!text-ink"}>{STATUS[t.bill.status].label}</Badge>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
          <div className="order-3 xl:order-none"><ShiftPanel shift={desk.shift} can={desk.can.pay} onOpen={() => setModal("open-shift")} onClose={() => setModal("close-shift")} /></div>
        </div>

        {!row ? (
          <Panel className="order-2 self-start xl:order-none"><p className="py-10 text-center text-md text-ink-2">Select a table to see its bill.</p></Panel>
        ) : (
          <div ref={billRef} className="order-2 scroll-mt-20 self-start xl:order-none"><BillPanel label={row.label} bill={row.bill} can={desk.can}
            onIssue={() => void send(`/sessions/${row.id}/bill`, { method: "POST" }, "Bill issued")}
            onPay={() => setModal("pay")} onDiscount={() => setModal("discount")} onVoid={() => setModal("void")}
            onRefund={(p) => setModal({ refund: p })} onCloseTable={() => void closeTable()} />
            <DeskRewards sessionId={row.id} bill={row.bill} onChanged={() => void live.reload()} /></div>
        )}
      </div>

      {row?.bill.id && modal === "pay" && <PayDialog bill={row.bill} label={row.label} onClose={() => setModal(null)}
        onPay={async (body) => { const d = await send(`/bills/${row.bill.id}/payments`, { body }, "Payment recorded"); if (d) setModal(null); }} />}
      {row?.bill.id && modal === "discount" && <DiscountDialog bill={row.bill} onClose={() => setModal(null)}
        onSave={async (body) => { const d = await send(`/bills/${row.bill.id}/discount`, { method: "PUT", body }, "Discount saved"); if (d) setModal(null); }} />}
      {row?.bill.id && modal === "void" && <ReasonDialog title={`Cancel bill ${row.bill.invoice_number}?`} hint="The table can order again and a new bill gets a new number. This one stays on record." cta="Cancel bill"
        onClose={() => setModal(null)} onSubmit={async (reason) => { const d = await send(`/bills/${row.bill.id}/void`, { body: { reason } }, "Bill cancelled"); if (d) setModal(null); }} />}
      {modal && typeof modal === "object" && <RefundDialog payment={modal.refund} onClose={() => setModal(null)}
        onRefund={async (body) => { const d = await send(`/payments/${modal.refund.id}/refund`, { body }, "Refund recorded"); if (d) setModal(null); }} />}
      {modal === "open-shift" && <OpenShiftDialog onClose={() => setModal(null)} onOpen={async (paise) => { const d = await send("/cashier/shift/open", { body: { opening_cash_paise: paise } }, "Till shift opened"); if (d) setModal(null); }} />}
      {modal === "close-shift" && desk.shift && <CloseShiftDialog shift={desk.shift} onClose={() => setModal(null)}
        onDone={async (body) => { const d = await send("/cashier/shift/close", { body }); if (d) { setModal(null); setClosed(d.closed ?? null); } }} />}
      {closed && <ShiftClosedDialog closed={closed} onClose={() => setClosed(null)} />}
    </Page>
  );
}

/** The member linked to this visit, and their rewards for this bill. Rewards replace a manual discount, never add to it. */
function DeskRewards({ sessionId, bill, onChanged }: { sessionId: string; bill: Bill; onChanged: () => void }) {
  const [r, setR] = useState<BillRewards | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { void api<BillRewards>(`/sessions/${sessionId}/rewards`).then(setR).catch(() => setR(null)); }, [sessionId, bill.status, bill.reward_id, bill.discount_paise]);
  if (!r?.member) return null;
  const open = bill.status === "issued" && bill.paid_paise === 0 && bill.held_paise === 0;
  const run = async (fn: () => Promise<BillRewards>, done: string) => {
    setBusy(true);
    try { setR(await fn()); onChanged(); toast(done); } catch (e) { toast(e instanceof ApiError ? e.message : "That didn't work.", "crit"); }
    setBusy(false);
  };
  return (
    <Panel className="mt-4" title={`Member: ${r.member.name}`} sub={`${r.member.points} points`}>
      {r.rewards.length === 0 ? <p className="text-sm text-ink-2">No rewards to use.</p> : (
        <ul className="grid gap-2 text-sm">{r.rewards.map((w) => (
          <li key={w.id} className="flex items-center justify-between gap-3">
            <span><b>{w.title}</b> <span className="text-ink-2">· use by {new Date(w.valid_until).toLocaleDateString("en-IN", { day: "numeric", month: "short" })}</span></span>
            {w.status === "reserved"
              ? <Button size="sm" variant="ghost" disabled={busy || !open} onClick={() => void run(() => api<BillRewards>(`/bills/${bill.id}/reward`, { method: "DELETE" }), "Reward taken off")}>Take off</Button>
              : <Button size="sm" variant="secondary" disabled={busy || !open || !!bill.reward_id || (bill.discount_paise > 0)} onClick={() => void run(() => api<BillRewards>(`/bills/${bill.id}/reward`, { body: { reward_id: w.id } }), "Reward applied")}>Apply</Button>}
          </li>
        ))}</ul>
      )}
      {!open && bill.status !== "paid" && <p className="mt-2 text-xs text-ink-2">Issue the bill first. Rewards can't change once a payment is taken.</p>}
    </Panel>
  );
}

function BillPanel({ label, bill, can, onIssue, onPay, onDiscount, onVoid, onRefund, onCloseTable }: {
  label: string; bill: Bill; can: Desk["can"]; onIssue: () => void; onPay: () => void; onDiscount: () => void; onVoid: () => void; onRefund: (p: Payment) => void; onCloseTable: () => void;
}) {
  const untouched = bill.paid_paise === 0 && bill.held_paise === 0;
  return (
    <Panel title={label.startsWith("Takeaway") ? label : `Table ${label}`} sub={bill.invoice_number ? `Invoice ${bill.invoice_number} · issued ${clock(new Date(bill.issued_at!))}` : "Bill not issued yet. This is the running total."}
      footer={<>
        {bill.id && <a href={`/receipt/${bill.id}`} target="_blank" rel="noreferrer"><Button variant="secondary" icon={<Printer size={16} aria-hidden />}>Print</Button></a>}
        {bill.status === "issued" && can.approve && untouched && <Button variant="secondary" onClick={onVoid}>Cancel bill</Button>}
        {bill.status === "issued" && can.approve && untouched && !bill.reward_id && <Button variant="secondary" onClick={onDiscount}>{bill.discount_paise ? "Change discount" : "Discount"}</Button>}
        {bill.status === "open" && <Button size="lg" disabled={bill.lines.length === 0} onClick={onIssue}>Issue bill</Button>}
        {bill.status === "issued" && can.pay && <Button size="lg" onClick={onPay}>Take payment</Button>}
        {bill.status === "paid" && <Button size="lg" variant="success" icon={<Check size={18} aria-hidden />} onClick={onCloseTable}>Close table</Button>}
      </>}>
      {bill.lines.length === 0 ? <p className="text-md text-ink-2">Nothing has been ordered at this table yet.</p> : (
        <>
          <table className="w-full text-base">
            <thead className="text-left text-xs font-bold uppercase tracking-wide text-ink-2"><tr><th className="pb-2 font-bold">Dish</th><th className="pb-2 text-right font-bold">Qty</th><th className="pb-2 text-right font-bold">Amount</th></tr></thead>
            <tbody className="divide-y">
              {bill.lines.map((l, n) => (
                <tr key={n}><td className="py-2">{l.name}{l.modifiers.length > 0 && <span className="block text-sm text-ink-2">{l.modifiers.join(", ")}</span>}</td>
                  <td className="tnum py-2 text-right align-top">{l.qty}</td><td className="tnum py-2 text-right align-top">{fmt(l.amount_paise)}</td></tr>
              ))}
            </tbody>
          </table>
          <dl className="mt-3 space-y-1.5 border-t pt-3 text-base">
            <div className="flex justify-between text-ink-2"><dt>Subtotal</dt><dd className="tnum">{fmt(bill.subtotal_paise)}</dd></div>
            {bill.discount_paise > 0 && <div className="flex justify-between text-ink-2"><dt>Discount <span className="text-sm">({bill.discount_reason})</span></dt><dd className="tnum">−{fmt(bill.discount_paise)}</dd></div>}
            <div className="flex justify-between text-ink-2"><dt>Taxes</dt><dd className="tnum">{fmt(bill.tax_paise)}</dd></div>
            <div className="flex justify-between text-lg font-extrabold"><dt>Total</dt><dd className="tnum">{fmt(bill.total_paise)}</dd></div>
            {bill.status !== "open" && <div className="flex justify-between text-md font-bold"><dt>Left to pay</dt><dd className="tnum">{fmt(bill.balance_paise)}</dd></div>}
          </dl>
          {bill.payments.length > 0 && (
            <section className="mt-5" aria-label="Payments">
              <h3 className="mb-1 text-xs font-bold uppercase tracking-wide text-ink-2">Payments</h3>
              <ul className="divide-y">
                {bill.payments.map((p) => {
                  const Icon = METHOD_ICON[p.method];
                  const left = p.amount_paise - p.refunded_paise + p.tip_paise - p.tip_refunded_paise;
                  return (
                    <li key={p.id} className="flex items-center gap-3 py-2.5">
                      <Icon size={18} className="text-ink-2" aria-hidden />
                      <span className="min-w-0 flex-1">
                        <span className="block text-base font-semibold">{METHOD_LABEL[p.method]} · <span className="tnum">{fmt(p.amount_paise)}</span>{p.tip_paise > 0 && <span className="font-normal text-ink-2"> + tip {fmt(p.tip_paise)}</span>}</span>
                        <span className="block text-sm text-ink-2">{p.status === "pending" ? "Waiting for the guest to finish paying" : `${p.source === "guest" ? "Guest phone" : "At the desk"} · ${clock(new Date(p.confirmed_at ?? p.created_at))}`}{p.label && ` · ${p.label}`}
                          {p.refunded_paise + p.tip_refunded_paise > 0 && ` · refunded ${fmt(p.refunded_paise + p.tip_refunded_paise)}`}</span>
                      </span>
                      {p.status === "succeeded" && can.approve && left > 0 && <Button size="sm" variant="secondary" onClick={() => onRefund(p)} aria-label={`Refund ${METHOD_LABEL[p.method]} payment of ${fmt(p.amount_paise)}`}>Refund</Button>}
                    </li>
                  );
                })}
              </ul>
            </section>
          )}
        </>
      )}
    </Panel>
  );
}

function Money({ label, value, onChange, error, hint, autoFocus }: { label: string; value: string; onChange: (v: string) => void; error?: string; hint?: string; autoFocus?: boolean }) {
  return (
    <Field label={label} error={error} hint={hint}>
      {(p) => <Input {...p} inputMode="decimal" value={value} onChange={(e) => onChange(e.target.value)} {...(autoFocus ? { "data-autofocus": true } : {})} />}
    </Field>
  );
}

function PayDialog({ bill, label, onClose, onPay }: { bill: Bill; label: string; onClose: () => void; onPay: (b: { method: string; amount_paise: number; tip_paise: number; idempotency_key: string; label: string }) => Promise<void> }) {
  const left = bill.balance_paise - bill.held_paise;
  const [method, setMethod] = useState<"cash" | "upi" | "card">("cash");
  const [amount, setAmount] = useState(rupeesOf(left));
  const [tip, setTip] = useState("");
  const [given, setGiven] = useState("");
  const [parts, setParts] = useState(1);
  const [byItem, setByItem] = useState(false);
  const [picked, setPicked] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const key = useRef(newKey());
  // Pay for chosen dishes: each line's share of discount and tax is already in its gross amount.
  const pick = (i: number) => {
    const next = picked.includes(i) ? picked.filter((x) => x !== i) : [...picked, i];
    setPicked(next);
    setAmount(rupeesOf(Math.min(left, next.reduce((sum, n) => sum + bill.lines[n].gross_paise, 0))));
  };
  const itemLabel = picked.length ? `Dishes: ${picked.map((i) => bill.lines[i].name).join(", ")}`.slice(0, 60) : "";
  useEffect(() => { key.current = newKey(); }, [method, amount, tip]);
  const a = toPaise(amount), t = tip.trim() ? toPaise(tip) : 0, g = toPaise(given);
  const problem = a === null || a <= 0 ? "Enter the amount being paid." : a > left ? `Only ${fmt(left)} is left to pay.` : undefined;
  const change = method === "cash" && g !== null && a !== null && t !== null ? g - a - t : null;
  return (
    <Dialog open onClose={onClose} title={`Take payment · Table ${label}`}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button size="lg" disabled={busy || !!problem || t === null} onClick={async () => { setBusy(true); await onPay({ method, amount_paise: a!, tip_paise: t!, idempotency_key: key.current, label: byItem ? itemLabel : parts > 1 ? `Share of ${parts}` : "" }); setBusy(false); }}>
          {busy ? "Saving…" : `Record ${fmt((a ?? 0) + (t ?? 0))}`}</Button></>}>
      <div className="grid gap-4">
        <p className="text-md">Left to pay: <b className="tnum">{fmt(left)}</b>{bill.held_paise > 0 && <span className="text-ink-2"> ({fmt(bill.held_paise)} more is being paid on a guest's phone)</span>}</p>
        <Segmented label="Payment method" size="lg" value={method} onChange={setMethod} options={[{ value: "cash", label: "Cash" }, { value: "upi", label: "UPI" }, { value: "card", label: "Card" }]} />
        {method !== "cash" && <Alert tone="info" title="Confirm it on your terminal first">Record this only after your card machine or UPI app shows the payment as successful.</Alert>}
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="font-semibold text-ink-2">Split equally:</span>
          {[1, 2, 3, 4].map((n) => <button key={n} type="button" aria-pressed={!byItem && parts === n} onClick={() => { setByItem(false); setPicked([]); setParts(n); setAmount(rupeesOf(splitEqual(left, n)[0])); }}
            className={cn("h-9 rounded-full border px-3 font-semibold", !byItem && parts === n ? "border-brand bg-brand-soft text-brand-strong" : "text-ink")}>{n === 1 ? "Full amount" : `${n} people`}</button>)}
          <button type="button" aria-pressed={byItem} onClick={() => { setByItem(true); setPicked([]); setAmount(""); }}
            className={cn("h-9 rounded-full border px-3 font-semibold", byItem ? "border-brand bg-brand-soft text-brand-strong" : "text-ink")}>By dish</button>
        </div>
        {byItem && (
          <fieldset className="rounded-lg border p-3">
            <legend className="px-1 text-sm font-semibold">Which dishes is this person paying for?</legend>
            <ul className="max-h-48 divide-y overflow-y-auto">
              {bill.lines.map((l, i) => (
                <li key={i}><label className="flex cursor-pointer items-center gap-3 py-2 text-sm">
                  <input type="checkbox" className="h-5 w-5" checked={picked.includes(i)} onChange={() => pick(i)} />
                  <span className="flex-1">{l.qty} × {l.name}{l.modifiers.length ? <span className="text-ink-2"> ({l.modifiers.join(", ")})</span> : null}</span>
                  <span className="tnum font-semibold">{fmt(l.gross_paise)}</span>
                </label></li>
              ))}
            </ul>
            <p className="mt-2 text-xs text-ink-2">Amounts include each dish's share of tax and discount.</p>
          </fieldset>
        )}
        <Money label="Amount towards the bill (₹)" value={amount} onChange={setAmount} error={amount.trim() ? problem : undefined} autoFocus />
        <Money label="Tip (₹)" value={tip} onChange={setTip} error={t === null ? "Enter a valid amount." : undefined} hint="Optional. Kept separate from the bill." />
        {method === "cash" && <Money label="Cash handed over (₹)" value={given} onChange={setGiven} hint={change !== null && change >= 0 ? `Change to give back: ${fmt(change)}` : change !== null ? `That's ${fmt(-change)} short.` : "Optional. Works out the change."} />}
      </div>
    </Dialog>
  );
}

function DiscountDialog({ bill, onClose, onSave }: { bill: Bill; onClose: () => void; onSave: (b: { kind: string; value: number; reason: string }) => Promise<void> }) {
  const [kind, setKind] = useState<"percent" | "amount">("percent");
  const [value, setValue] = useState("");
  const [reason, setReason] = useState(bill.discount_reason);
  const [busy, setBusy] = useState(false);
  const n = toPaise(value || "0");
  const bad = n === null || (kind === "percent" && n > 10000) ? "Enter a valid number." : kind === "amount" && n > bill.subtotal_paise ? "That's more than the subtotal." : undefined;
  const needReason = !!n && reason.trim().length < 2;
  return (
    <Dialog open onClose={onClose} title="Discount"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button disabled={busy || !!bad || needReason} onClick={async () => { setBusy(true); await onSave({ kind, value: n!, reason: reason.trim() }); setBusy(false); }}>{n ? "Apply discount" : "Remove discount"}</Button></>}>
      <div className="grid gap-4">
        <Segmented label="Discount type" value={kind} onChange={setKind} options={[{ value: "percent", label: "Percent" }, { value: "amount", label: "Amount (₹)" }]} />
        <Money label={kind === "percent" ? "Percent off the subtotal" : "Amount off the subtotal (₹)"} value={value} onChange={setValue} error={bad} hint="Leave empty to remove the discount. Tax is worked out after the discount." autoFocus />
        <Field label="Reason" hint="Kept on the bill and in the audit log." error={needReason && reason ? "Say why this discount is given." : undefined}>
          {(p) => <Input {...p} value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} placeholder="e.g. regular guest, service recovery" />}
        </Field>
      </div>
    </Dialog>
  );
}

export function ReasonDialog({ title, hint, cta, onClose, onSubmit }: { title: string; hint: string; cta: string; onClose: () => void; onSubmit: (reason: string) => Promise<void> }) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open onClose={onClose} title={title}
      footer={<><Button variant="secondary" onClick={onClose}>Keep it</Button>
        <Button variant="danger" disabled={busy || reason.trim().length < 2} onClick={async () => { setBusy(true); await onSubmit(reason.trim()); setBusy(false); }}>{cta}</Button></>}>
      <p className="mb-4 text-md text-ink-2">{hint}</p>
      <Field label="Reason">{(p) => <Input {...p} data-autofocus value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />}</Field>
    </Dialog>
  );
}

function RefundDialog({ payment, onClose, onRefund }: { payment: Payment; onClose: () => void; onRefund: (b: { amount_paise: number; tip_paise: number; reason: string }) => Promise<void> }) {
  const maxA = payment.amount_paise - payment.refunded_paise, maxT = payment.tip_paise - payment.tip_refunded_paise;
  const [amount, setAmount] = useState(rupeesOf(maxA));
  const [tip, setTip] = useState(maxT ? rupeesOf(maxT) : "");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const a = toPaise(amount || "0"), t = toPaise(tip || "0");
  const badA = a === null ? "Enter a valid amount." : a > maxA ? `At most ${fmt(maxA)} can be refunded.` : undefined;
  const badT = t === null ? "Enter a valid amount." : t > maxT ? `At most ${fmt(maxT)} of the tip can be refunded.` : undefined;
  return (
    <Dialog open onClose={onClose} title={`Refund ${METHOD_LABEL[payment.method]} payment`}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button variant="danger" disabled={busy || !!badA || !!badT || (a ?? 0) + (t ?? 0) === 0 || reason.trim().length < 2} onClick={async () => { setBusy(true); await onRefund({ amount_paise: a!, tip_paise: t!, reason: reason.trim() }); setBusy(false); }}>Refund {fmt((a ?? 0) + (t ?? 0))}</Button></>}>
      <div className="grid gap-4">
        <Alert tone="warn" title="This records the refund">{payment.method === "cash" ? "Hand the cash back from the till." : "Return the money on the same terminal or app the guest paid with."}</Alert>
        <Money label="From the bill amount (₹)" value={amount} onChange={setAmount} error={badA} autoFocus />
        {maxT > 0 && <Money label="From the tip (₹)" value={tip} onChange={setTip} error={badT} />}
        <Field label="Reason" hint="Kept in the audit log.">{(p) => <Input {...p} value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />}</Field>
      </div>
    </Dialog>
  );
}

function ShiftPanel({ shift, can, onOpen, onClose }: { shift: TillShift | null; can: boolean; onOpen: () => void; onClose: () => void }) {
  if (!shift) return (
    <Panel title="Till shift" sub="Open a shift to track the cash drawer.">
      {can ? <Button variant="secondary" block onClick={onOpen}>Open till shift</Button> : <p className="text-md text-ink-2">No till shift is open.</p>}
    </Panel>
  );
  return (
    <Panel title="Till shift" sub={`Open since ${clock(new Date(shift.opened_at))}`} footer={can ? <Button variant="secondary" onClick={onClose}>Count and close</Button> : undefined}>
      <ShiftNumbers s={shift} />
    </Panel>
  );
}

function ShiftNumbers({ s }: { s: TillShift }) {
  const rows: [string, number][] = [["Cash", s.by_method.cash.amount_paise + s.by_method.cash.tip_paise], ["UPI", s.by_method.upi.amount_paise + s.by_method.upi.tip_paise],
    ["Card", s.by_method.card.amount_paise + s.by_method.card.tip_paise], ["Online", s.by_method.online.amount_paise + s.by_method.online.tip_paise]];
  return (
    <dl className="space-y-1.5 text-base">
      {rows.map(([l, v]) => <div key={l} className="flex justify-between"><dt className="text-ink-2">{l}</dt><dd className="tnum">{fmt(v)}</dd></div>)}
      <div className="flex justify-between border-t pt-1.5"><dt className="text-ink-2">Opening float</dt><dd className="tnum">{fmt(s.opening_cash_paise)}</dd></div>
      <div className="flex justify-between font-bold"><dt>Cash expected in drawer</dt><dd className="tnum">{fmt(s.expected_cash_paise)}</dd></div>
      {s.outstanding_paise > 0 && <div className="flex justify-between"><dt className="text-ink-2">Bills not yet paid</dt><dd className="tnum">{fmt(s.outstanding_paise)}</dd></div>}
      {s.discounts_paise > 0 && <div className="flex justify-between"><dt className="text-ink-2">Discounts given</dt><dd className="tnum">{fmt(s.discounts_paise)}</dd></div>}
      {s.refunds_paise > 0 && <div className="flex justify-between"><dt className="text-ink-2">Refunds</dt><dd className="tnum">{fmt(s.refunds_paise)}</dd></div>}
    </dl>
  );
}

function OpenShiftDialog({ onClose, onOpen }: { onClose: () => void; onOpen: (paise: number) => Promise<void> }) {
  const [v, setV] = useState("");
  const n = toPaise(v || "0");
  return (
    <Dialog open onClose={onClose} title="Open till shift" footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button disabled={n === null} onClick={() => void onOpen(n!)}>Open shift</Button></>}>
      <Money label="Cash in the drawer now (₹)" value={v} onChange={setV} error={n === null ? "Enter a valid amount." : undefined} hint="Your opening float. Leave empty for zero." autoFocus />
    </Dialog>
  );
}

function ShiftClosedDialog({ closed, onClose }: { closed: TillShift; onClose: () => void }) {
  const d = closed.difference_paise ?? 0;
  return (
    <Dialog open onClose={onClose} title="Shift closed" footer={<Button onClick={onClose}>Done</Button>}>
      <Alert tone={d === 0 ? "ok" : "warn"} title={d === 0 ? "The drawer matches." : d > 0 ? `The drawer is over by ${fmt(d)}.` : `The drawer is short by ${fmt(-d)}.`}>
        Counted {fmt(closed.counted_cash_paise ?? 0)}, expected {fmt(closed.expected_cash_paise)}. Saved with the shift report.
      </Alert>
      <div className="mt-4"><ShiftNumbers s={closed} /></div>
    </Dialog>
  );
}

function CloseShiftDialog({ shift, onClose, onDone }: { shift: TillShift; onClose: () => void; onDone: (b: { counted_cash_paise: number; note: string }) => Promise<void> }) {
  const [v, setV] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const n = toPaise(v);
  return (
    <Dialog open onClose={onClose} title="Count and close the till"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button disabled={busy || n === null} onClick={async () => { setBusy(true); await onDone({ counted_cash_paise: n!, note: note.trim() }); setBusy(false); }}>Close shift</Button></>}>
      <div className="grid gap-4">
        <ShiftNumbers s={shift} />
        <Money label="Cash counted in the drawer (₹)" value={v} onChange={setV} error={v && n === null ? "Enter a valid amount." : undefined} autoFocus />
        <Field label="Note" optional>{(p) => <Input {...p} value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} placeholder="Anything the owner should know" />}</Field>
      </div>
    </Dialog>
  );
}
