import { useEffect, useState } from "react";
import { useParams } from "react-router";
import { Printer } from "lucide-react";
import { fmt } from "@/lib/money";
import { pageCss, paper, setPaper, type Paper } from "@/lib/print";
import { Button } from "@/ui";
import { type Receipt as ReceiptData } from "../api";
import { Loading } from "../components/Page";
import { useApi } from "../useApi";
import { METHOD_LABEL } from "./Billing";

const when = (iso: string) => new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" });

/** A bill laid out for an 80 mm receipt printer or a plain A4 sheet. Always light: it is going on paper. */
export function Receipt() {
  const { billId = "" } = useParams();
  const r = useApi<ReceiptData>(`/bills/${billId}/receipt`);
  const [roll, setRoll] = useState<Paper>(paper);
  useEffect(() => {
    const root = document.documentElement, before = root.dataset.theme;
    root.dataset.theme = "light";
    return () => { if (before) root.dataset.theme = before; else delete root.dataset.theme; };
  }, []);
  if (!r.data) return <main className="grid min-h-dvh place-items-center bg-surface-3 p-6"><Loading error={r.error} /></main>;
  const { bill } = r.data;
  const paid = bill.payments.filter((p) => p.status === "succeeded");
  // GST is charged per line; the receipt shows it grouped by rate, the way a tax invoice does.
  const byRate = new Map<number, number>();
  for (const l of bill.lines) byRate.set(l.tax_bps, (byRate.get(l.tax_bps) ?? 0) + l.tax_paise);

  return (
    <main className="min-h-dvh bg-surface-3 p-4 print:bg-white print:p-0">
      <style>{pageCss(roll)}</style>
      <div className="mx-auto mb-4 flex w-full max-w-[380px] items-center justify-end gap-2 print:hidden">
        <label className="sr-only" htmlFor="bill-paper">Paper</label>
        <select id="bill-paper" value={roll} onChange={(e) => { const v = e.target.value as Paper; setRoll(v); setPaper(v); }} className="h-10 rounded-lg border bg-white px-2 text-sm">
          <option value="80">80 mm roll</option><option value="58">58 mm roll</option><option value="a4">A4 sheet</option>
        </select>
        <Button icon={<Printer size={16} aria-hidden />} onClick={() => window.print()}>Print</Button>
      </div>
      <article className="mx-auto w-full max-w-[380px] rounded-lg bg-white p-6 text-[13px] leading-5 text-black shadow-card print:max-w-none print:rounded-none print:p-0 print:shadow-none" aria-label={`Bill ${bill.invoice_number}`}>
        <header className="text-center">
          {r.data.logo_url && <img src={r.data.logo_url} alt="" aria-hidden className="mx-auto mb-1 h-14 w-auto max-w-[60%] object-contain grayscale" />}
          <h1 className="text-lg font-extrabold tracking-tight">{r.data.restaurant}</h1>
          {r.data.outlet !== r.data.restaurant && <p>{r.data.outlet}</p>}
          {r.data.address && <p className="whitespace-pre-line">{r.data.address}</p>}
          {r.data.receipt_header && <p className="mt-1 whitespace-pre-line">{r.data.receipt_header}</p>}
        </header>
        <dl className="mt-4 grid grid-cols-2 gap-y-0.5 border-y border-dashed border-black/50 py-2">
          <dt>Bill no.</dt><dd className="tnum text-right font-bold">{bill.invoice_number}</dd>
          <dt>{r.data.table_label.startsWith("Takeaway") ? "Order" : "Table"}</dt><dd className="text-right font-bold">{r.data.table_label}</dd>
          <dt>Date</dt><dd className="tnum text-right">{when(bill.issued_at!)}</dd>
        </dl>
        <table className="mt-2 w-full">
          <thead><tr className="text-left"><th className="py-1 font-bold">Item</th><th className="py-1 text-right font-bold">Qty</th><th className="py-1 text-right font-bold">Amount</th></tr></thead>
          <tbody>
            {bill.lines.map((l, n) => (
              <tr key={n} className="align-top">
                <td className="py-0.5 pr-2">{l.name}{l.modifiers.length > 0 && <span className="block text-[12px]">{l.modifiers.join(", ")}</span>}</td>
                <td className="tnum py-0.5 text-right">{l.qty}</td>
                <td className="tnum py-0.5 text-right">{fmt(l.amount_paise)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <dl className="mt-2 grid grid-cols-[1fr_auto] gap-y-0.5 border-t border-dashed border-black/50 pt-2">
          <dt>Subtotal</dt><dd className="tnum text-right">{fmt(bill.subtotal_paise)}</dd>
          {bill.discount_paise > 0 && <><dt>Discount</dt><dd className="tnum text-right">−{fmt(bill.discount_paise)}</dd></>}
          {[...byRate].filter(([, v]) => v > 0).sort(([a], [b]) => a - b).map(([bps, v]) => (
            <div key={bps} className="contents"><dt>GST {bps / 100}%</dt><dd className="tnum text-right">{fmt(v)}</dd></div>
          ))}
          <dt className="mt-1 border-t border-black pt-1 text-base font-extrabold">Total</dt>
          <dd className="tnum mt-1 border-t border-black pt-1 text-right text-base font-extrabold">{fmt(bill.total_paise)}</dd>
        </dl>
        {paid.length > 0 && (
          <dl className="mt-3 grid grid-cols-[1fr_auto] gap-y-0.5 border-t border-dashed border-black/50 pt-2">
            {paid.map((p) => (
              <div key={p.id} className="contents">
                <dt>Paid by {METHOD_LABEL[p.method].toLowerCase()}{p.tip_paise > 0 && ` (+ tip ${fmt(p.tip_paise)})`}</dt>
                <dd className="tnum text-right">{fmt(p.amount_paise - p.refunded_paise)}</dd>
              </div>
            ))}
            {bill.balance_paise > 0 && <><dt className="font-bold">Left to pay</dt><dd className="tnum text-right font-bold">{fmt(bill.balance_paise)}</dd></>}
          </dl>
        )}
        <p className="mt-4 text-center">{bill.status === "paid" ? "Paid in full. Thank you for visiting." : "Thank you for visiting."}</p>
      </article>
    </main>
  );
}
