import { useState } from "react";
import { fmt } from "@/lib/money";
import { mmss } from "@/lib/time";
import { Field, Input } from "@/ui";
import { type DailyReport, type PayMethod } from "../api";
import { Loading, Page, Panel } from "../components/Page";
import { useApi } from "../useApi";
import { METHOD_LABEL } from "./Billing";

const hourLabel = (h: number) => `${h % 12 || 12} ${h < 12 ? "am" : "pm"}`;
const METHODS: PayMethod[] = ["cash", "upi", "card", "online"];

/** One trading day, from recorded payments and confirmed orders only. */
export function Reports() {
  const [day, setDay] = useState("");
  const r = useApi<DailyReport>(`/reports/daily${day ? `?day=${day}` : ""}`);
  const d = r.data;
  const picker = (
    <div className="w-44">
      <Field label="Day">{(p) => <Input {...p} type="date" value={day || d?.day || ""} max={new Date().toISOString().slice(0, 10)} onChange={(e) => setDay(e.target.value)} />}</Field>
    </div>
  );
  if (!d) return <Page title="Daily report" action={picker}><Loading error={r.error} /></Page>;

  const title = new Date(`${d.day}T00:00:00`).toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" });
  const STATS = [
    { label: "Sales collected", value: fmt(d.sales_paise), sub: d.tips_paise ? `plus ${fmt(d.tips_paise)} in tips` : "tips not included" },
    { label: "Bills", value: d.bills, sub: d.bills ? `${fmt(d.average_bill_paise)} average` : "none issued" },
    { label: "Orders", value: d.orders, sub: `${d.visits} table ${d.visits === 1 ? "visit" : "visits"}` },
    { label: "Kitchen time", value: d.avg_prep_seconds === null ? "–" : mmss(d.avg_prep_seconds), sub: "average, order to ready" },
  ];
  const peak = Math.max(1, ...d.by_hour.map((h) => h.amount_paise));
  const quiet = d.sales_paise === 0 && d.orders === 0;

  return (
    <Page title="Daily report" sub={`${title} · times in ${d.timezone}`} action={picker}>
      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {STATS.map((s) => (
          <div key={s.label} className="rounded-xl border bg-surface p-4">
            <dt className="text-sm font-semibold text-ink-2">{s.label}</dt>
            <dd className="tnum mt-1 text-2xl font-extrabold tracking-tight">{s.value}</dd>
            <dd className="text-sm text-ink-2">{s.sub}</dd>
          </div>
        ))}
      </dl>
      {quiet && <p className="mt-5 rounded-xl border bg-surface p-5 text-md text-ink-2">Nothing was recorded on this day.</p>}

      <div className="mt-5 grid gap-5 lg:grid-cols-2">
        <Panel title="How guests paid" sub="Refunds are already taken off.">
          <table className="w-full text-base">
            <thead className="text-left text-xs font-bold uppercase tracking-wide text-ink-2">
              <tr><th className="pb-2 font-bold">Method</th><th className="pb-2 text-right font-bold">Payments</th><th className="pb-2 text-right font-bold">Sales</th><th className="pb-2 text-right font-bold">Tips</th></tr>
            </thead>
            <tbody className="divide-y">
              {METHODS.map((m) => (
                <tr key={m}><th scope="row" className="py-2 text-left font-semibold">{METHOD_LABEL[m]}</th><td className="tnum py-2 text-right">{d.by_method[m].count}</td>
                  <td className="tnum py-2 text-right">{fmt(d.by_method[m].amount_paise)}</td><td className="tnum py-2 text-right">{fmt(d.by_method[m].tip_paise)}</td></tr>
              ))}
            </tbody>
            <tfoot className="border-t-2 font-extrabold">
              <tr><th scope="row" className="pt-2 text-left">Total</th><td /><td className="tnum pt-2 text-right">{fmt(d.sales_paise)}</td><td className="tnum pt-2 text-right">{fmt(d.tips_paise)}</td></tr>
            </tfoot>
          </table>
          <dl className="mt-4 space-y-1.5 border-t pt-3 text-base">
            <div className="flex justify-between"><dt className="text-ink-2">Billed (issued bills)</dt><dd className="tnum">{fmt(d.billed_paise)}</dd></div>
            <div className="flex justify-between"><dt className="text-ink-2">Discounts given</dt><dd className="tnum">{fmt(d.discounts_paise)}</dd></div>
            <div className="flex justify-between"><dt className="text-ink-2">Refunds</dt><dd className="tnum">{fmt(d.refunds_paise)}</dd></div>
          </dl>
        </Panel>

        <Panel title="Sales by hour" sub="When payments were recorded.">
          {d.by_hour.length === 0 ? <p className="text-md text-ink-2">No payments recorded.</p> : (
            <table className="w-full text-base">
              <thead className="sr-only"><tr><th>Hour</th><th>Sales</th></tr></thead>
              <tbody>
                {d.by_hour.map((h) => (
                  <tr key={h.hour}>
                    <th scope="row" className="tnum w-16 py-1.5 text-left text-sm font-semibold text-ink-2">{hourLabel(h.hour)}</th>
                    <td className="py-1.5">
                      <span className="flex items-center gap-3">
                        <span className="h-5 rounded bg-brand" style={{ width: `${Math.max(2, (h.amount_paise / peak) * 78)}%` }} aria-hidden />
                        <span className="tnum text-sm font-semibold">{fmt(h.amount_paise)}</span>
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>

        <Panel title="Most ordered dishes">
          {d.top_dishes.length === 0 ? <p className="text-md text-ink-2">No orders.</p> : (
            <ol className="-my-2 divide-y">
              {d.top_dishes.map((t, n) => (
                <li key={t.name} className="flex items-center gap-3 py-2.5 text-base">
                  <span className="tnum grid h-7 w-7 place-items-center rounded-full bg-surface-3 text-sm font-bold">{n + 1}</span>
                  <span className="min-w-0 flex-1 truncate font-semibold">{t.name}</span>
                  <span className="tnum text-ink-2">{t.qty} sold</span>
                  <span className="tnum w-20 text-right">{fmt(t.amount)}</span>
                </li>
              ))}
            </ol>
          )}
        </Panel>

        <Panel title="Service" sub="Calls and requests from tables, not counting resets.">
          <dl className="space-y-1.5 text-base">
            <div className="flex justify-between"><dt className="text-ink-2">Requests handled by staff</dt><dd className="tnum">{d.tasks}</dd></div>
            <div className="flex justify-between"><dt className="text-ink-2">Average time to respond</dt><dd className="tnum">{d.avg_ack_seconds === null ? "–" : mmss(d.avg_ack_seconds)}</dd></div>
            <div className="flex justify-between"><dt className="text-ink-2">Went past 60 seconds unanswered</dt><dd className="tnum">{d.escalated}</dd></div>
          </dl>
        </Panel>
      </div>
    </Page>
  );
}
