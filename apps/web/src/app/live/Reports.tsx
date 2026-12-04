import { useState } from "react";
import { fmt } from "@/lib/money";
import { mmss } from "@/lib/time";
import { Field, Input, Segmented } from "@/ui";
import { type DailyReport, type PayMethod } from "../api";
import { Loading, Page, Panel } from "../components/Page";
import { useApi } from "../useApi";
import { METHOD_LABEL } from "./Billing";

const hourLabel = (h: number) => `${h % 12 || 12} ${h < 12 ? "am" : "pm"}`;
const METHODS: PayMethod[] = ["cash", "upi", "card", "online"];

/** Daily view, or a period with turns, service speed, kitchen timing and branches side by side. */
export function Reports() {
  const [view, setView] = useState<"day" | "period">("day");
  const toggle = <Segmented label="Report" value={view} onChange={setView} options={[{ value: "day", label: "One day" }, { value: "period", label: "A period" }]} />;
  return view === "day" ? <DailyReport toggle={toggle} /> : <PeriodReport toggle={toggle} />;
}

/** One trading day, from recorded payments and confirmed orders only. */
function DailyReport({ toggle }: { toggle: React.ReactNode }) {
  const [day, setDay] = useState("");
  const r = useApi<DailyReport>(`/reports/daily${day ? `?day=${day}` : ""}`);
  const d = r.data;
  const picker = (
    <div className="flex flex-wrap items-end gap-3">{toggle}<div className="w-44">
      <Field label="Day">{(p) => <Input {...p} type="date" value={day || d?.day || ""} max={new Date().toISOString().slice(0, 10)} onChange={(e) => setDay(e.target.value)} />}</Field>
    </div></div>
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


interface PeriodData {
  start: string; end: string; timezone: string; days: number;
  sales: { bills: number; total_paise: number; average_bill_paise: number; discounts_paise: number; tax_paise: number; per_day: { day: string; bills: number; total_paise: number }[] };
  tables: { visits: number; takeaway: number; tables: number; turns_per_table_per_day: number | null; median_dining_secs: number | null };
  service: { kind: string; calls: number; median_response_secs: number | null; escalated: number }[];
  kitchen: { dishes: number; median_cook_secs: number | null; late: number; late_share: number | null; median_wait_to_serve_secs: number | null; cancelled: number };
  bookings: { bookings: number; no_shows: number; walkins: number; online: number };
  branches: { name: string; bills: number; total: number }[];
}
const iso = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const KIND: Record<string, string> = { call_waiter: "Waiter calls", water: "Water", bill: "Bill requests", serve: "Food to serve", greet: "Greeting new guests", other: "Other requests" };
const dur = (s: number | null) => (s === null ? "–" : s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min` : mmss(s));

function PeriodReport({ toggle }: { toggle: React.ReactNode }) {
  const [start, setStart] = useState(iso(new Date(Date.now() - 6 * 86400000)));
  const [end, setEnd] = useState(iso(new Date()));
  const r = useApi<PeriodData>(`/reports/range?start=${start}&end=${end}`);
  const d = r.data;
  const picker = (
    <div className="flex flex-wrap items-end gap-3">{toggle}
      <div className="w-40"><Field label="From">{(p) => <Input {...p} type="date" value={start} max={end} onChange={(e) => setStart(e.target.value)} />}</Field></div>
      <div className="w-40"><Field label="To">{(p) => <Input {...p} type="date" value={end} min={start} max={iso(new Date())} onChange={(e) => setEnd(e.target.value)} />}</Field></div>
    </div>
  );
  if (!d) return <Page title="Report" action={picker}><Loading error={r.error} /></Page>;
  const peak = Math.max(1, ...d.sales.per_day.map((x) => x.total_paise));
  const STATS = [
    { label: "Billed", value: fmt(d.sales.total_paise), sub: `${d.sales.bills} bills · ${fmt(d.sales.average_bill_paise)} average` },
    { label: "Table turns", value: d.tables.turns_per_table_per_day ?? "–", sub: `per table per day · ${d.tables.visits} visits (${d.tables.takeaway} takeaway)` },
    { label: "Time at the table", value: dur(d.tables.median_dining_secs), sub: "median, seated to closed" },
    { label: "Food late", value: d.kitchen.late_share === null ? "–" : `${Math.round(d.kitchen.late_share * 100)}%`, sub: `${d.kitchen.late} of ${d.kitchen.dishes} dishes past target` },
  ];
  return (
    <Page title="Report" sub={`${d.days} days · times in ${d.timezone}`} action={picker}>
      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {STATS.map((s) => <div key={s.label} className="rounded-xl border bg-surface p-4"><dt className="text-sm font-semibold text-ink-2">{s.label}</dt><dd className="tnum mt-1 text-2xl font-extrabold">{s.value}</dd><dd className="mt-0.5 text-xs text-ink-2">{s.sub}</dd></div>)}
      </dl>
      <div className="mt-5 grid gap-5 lg:grid-cols-2">
        <Panel title="Billed per day">
          {d.sales.per_day.length === 0 ? <p className="text-ink-2">No bills in this period.</p> : (
            <ul className="grid gap-1.5 text-sm">{d.sales.per_day.map((x) => (
              <li key={x.day} className="grid grid-cols-[6rem_1fr_6rem] items-center gap-2">
                <span className="text-ink-2">{new Date(`${x.day}T00:00:00`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" })}</span>
                <span className="h-3 rounded bg-brand" style={{ width: `${Math.max(2, (x.total_paise / peak) * 100)}%` }} aria-hidden />
                <span className="tnum text-right font-semibold">{fmt(x.total_paise)}</span>
              </li>))}</ul>
          )}
        </Panel>
        <Panel title="Service speed" sub="Median time from a call to someone taking it.">
          {d.service.length === 0 ? <p className="text-ink-2">No calls in this period.</p> : (
            <table className="w-full text-sm"><thead className="text-left text-xs text-ink-2"><tr><th className="py-1">Request</th><th className="text-right">Calls</th><th className="text-right">Response</th><th className="text-right">Reached captain</th></tr></thead>
              <tbody className="divide-y">{d.service.map((x) => <tr key={x.kind}><td className="py-1.5">{KIND[x.kind] ?? x.kind}</td><td className="tnum text-right">{x.calls}</td><td className="tnum text-right">{dur(x.median_response_secs)}</td><td className="tnum text-right">{x.escalated}</td></tr>)}</tbody></table>
          )}
        </Panel>
        <Panel title="Kitchen">
          <dl className="grid grid-cols-2 gap-3 text-sm">
            <div><dt className="text-ink-2">Dishes cooked</dt><dd className="tnum text-lg font-bold">{d.kitchen.dishes}</dd></div>
            <div><dt className="text-ink-2">Cooking time (median)</dt><dd className="tnum text-lg font-bold">{dur(d.kitchen.median_cook_secs)}</dd></div>
            <div><dt className="text-ink-2">Ready, waiting to be served</dt><dd className="tnum text-lg font-bold">{dur(d.kitchen.median_wait_to_serve_secs)}</dd></div>
            <div><dt className="text-ink-2">Cancelled dishes</dt><dd className="tnum text-lg font-bold">{d.kitchen.cancelled}</dd></div>
          </dl>
        </Panel>
        <Panel title="Bookings">
          <dl className="grid grid-cols-2 gap-3 text-sm">
            <div><dt className="text-ink-2">Bookings</dt><dd className="tnum text-lg font-bold">{d.bookings.bookings}</dd></div>
            <div><dt className="text-ink-2">Booked online</dt><dd className="tnum text-lg font-bold">{d.bookings.online}</dd></div>
            <div><dt className="text-ink-2">No-shows</dt><dd className="tnum text-lg font-bold">{d.bookings.no_shows}</dd></div>
            <div><dt className="text-ink-2">Walk-ins on the waiting list</dt><dd className="tnum text-lg font-bold">{d.bookings.walkins}</dd></div>
          </dl>
        </Panel>
        {d.branches.length > 0 && (
          <Panel title="Branches side by side">
            <table className="w-full text-sm"><thead className="text-left text-xs text-ink-2"><tr><th className="py-1">Branch</th><th className="text-right">Bills</th><th className="text-right">Billed</th></tr></thead>
              <tbody className="divide-y">{d.branches.map((b) => <tr key={b.name}><td className="py-1.5">{b.name}</td><td className="tnum text-right">{b.bills}</td><td className="tnum text-right">{fmt(b.total)}</td></tr>)}</tbody></table>
          </Panel>
        )}
      </div>
    </Page>
  );
}
