import { useEffect, useState } from "react";
import { Link } from "react-router";
import { ArrowLeft, Building2 } from "lucide-react";
import { fmt } from "@/lib/money";
import { Badge, Button, Input } from "@/ui";
import { api, ApiError } from "../api";
import { Loading, Page, Panel } from "../components/Page";
import { toast } from "../toast";
import { useApi } from "../useApi";

interface AdminTenant {
  id: string; name: string; slug: string; status: "active" | "suspended" | "closed"; restaurant_type: string; created_at: string;
  owner_email: string | null; staff: number; tables: number; orders_7d: number; paid_7d_paise: number; last_order_at: string | null;
  host: string | null; custom_domains: number;
}
interface AdminData { tenants: AdminTenant[]; totals: { restaurants: number; active: number; ordering_7d: number; orders_7d: number; paid_7d_paise: number } }

const day = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "Never");

/** DineCaptain's own team: every restaurant, how much it is used, and suspend or reactivate. */
export function AdminPage() {
  const r = useApi<AdminData>("/admin/tenants");
  const [data, setData] = useState<AdminData | null>(null);
  const [q, setQ] = useState("");
  useEffect(() => { if (r.data) setData(r.data); }, [r.data]);
  useEffect(() => { document.title = "DineCaptain admin"; }, []);
  if (!data) return <Page title="Restaurants"><Loading error={r.error} /></Page>;
  const change = async (t: AdminTenant, status: "active" | "suspended") => {
    const reason = window.prompt(status === "suspended" ? `Why suspend ${t.name}? Their staff lose access at once.` : `Why reactivate ${t.name}?`);
    if (!reason || reason.trim().length < 3) return;
    try { setData(await api<AdminData>(`/admin/tenants/${t.id}/status`, { body: { status, reason: reason.trim() } })); toast(status === "suspended" ? "Suspended" : "Reactivated"); }
    catch (e) { toast(e instanceof ApiError ? e.message : "Didn't work.", "crit"); }
  };
  const shown = data.tenants.filter((t) => `${t.name} ${t.slug} ${t.owner_email ?? ""} ${t.host ?? ""}`.toLowerCase().includes(q.toLowerCase()));
  return (
    <Page title={<span className="flex items-center gap-2"><Building2 size={22} aria-hidden /> Restaurants</span>}
      sub={`${data.totals.restaurants} restaurants · ${data.totals.active} active · ${data.totals.ordering_7d} took orders in the last 7 days · ${data.totals.orders_7d} orders · ${fmt(data.totals.paid_7d_paise)} paid`}
      action={<Link to="/app" className="inline-flex h-10 items-center gap-2 rounded-lg border px-3 text-sm font-semibold hover:bg-surface-3"><ArrowLeft size={16} aria-hidden /> Back</Link>}>
      <Input aria-label="Search restaurants" placeholder="Search by name, address or owner email" value={q} onChange={(e) => setQ(e.target.value)} className="mb-4 max-w-md" />
      <Panel>
        <div className="-m-5 overflow-x-auto">
          <table className="w-full min-w-[860px] text-left text-sm">
            <thead className="border-b text-xs uppercase tracking-wide text-ink-2"><tr>
              <th className="px-4 py-3">Restaurant</th><th className="px-4 py-3">Owner</th><th className="px-4 py-3">Set up</th>
              <th className="px-4 py-3 text-right">Orders 7d</th><th className="px-4 py-3 text-right">Paid 7d</th><th className="px-4 py-3">Last order</th><th className="px-4 py-3">Status</th><th className="px-4 py-3" />
            </tr></thead>
            <tbody className="divide-y">
              {shown.map((t) => (
                <tr key={t.id}>
                  <td className="px-4 py-3"><p className="font-bold">{t.name}</p><p className="text-xs text-ink-2">{t.host ?? t.slug}{t.custom_domains ? ` · +${t.custom_domains} own domain` : ""} · joined {day(t.created_at)}</p></td>
                  <td className="px-4 py-3 text-ink-2">{t.owner_email ?? "—"}</td>
                  <td className="px-4 py-3 text-ink-2">{t.tables} tables · {t.staff} staff</td>
                  <td className="tnum px-4 py-3 text-right">{t.orders_7d}</td>
                  <td className="tnum px-4 py-3 text-right">{fmt(t.paid_7d_paise)}</td>
                  <td className="px-4 py-3 text-ink-2">{day(t.last_order_at)}</td>
                  <td className="px-4 py-3"><Badge tone={t.status === "active" ? "ok" : "crit"} className="!text-ink">{t.status}</Badge></td>
                  <td className="px-4 py-3 text-right">{t.status === "active"
                    ? <Button size="sm" variant="ghost" onClick={() => void change(t, "suspended")}>Suspend</Button>
                    : t.status === "suspended" ? <Button size="sm" variant="secondary" onClick={() => void change(t, "active")}>Reactivate</Button> : null}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {shown.length === 0 && <p className="p-6 text-center text-ink-2">No restaurants match.</p>}
        </div>
      </Panel>
    </Page>
  );
}
