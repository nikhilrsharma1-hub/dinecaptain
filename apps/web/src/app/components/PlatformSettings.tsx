import { useState } from "react";
import { Download, LogOut, Monitor, Smartphone } from "lucide-react";
import { Alert, Button, Input, Spinner } from "@/ui";
import { api, ApiError, type Tenant } from "../api";
import { confirmAsk } from "./Confirm";
import { Panel } from "./Page";
import { useSession } from "../session";
import { toast } from "../toast";
import { useApi } from "../useApi";

const FEATURE_LABEL: Record<string, { label: string; help: string }> = {
  tables: { label: "Tables and table QR codes", help: "Dine-in with table ordering, the live floor and table cards." },
  reception: { label: "Reception", help: "Bookings, the waiting list and online booking." },
  takeaway: { label: "Takeaway", help: "Order-ahead link and the pickup queue." },
  kitchen: { label: "Kitchen display", help: "Tickets by station, timers and kitchen printing." },
  cameras: { label: "Cameras", help: "Seated guests and raised hands from your CCTV." },
  loyalty: { label: "Customers and rewards", help: "Members, offers, points, referrals, feedback and WhatsApp." },
  inventory: { label: "Inventory", help: "Ingredients, recipes, stock and suppliers." },
  branches: { label: "Branches", help: "More than one location under one account." },
};

/** The owner switches parts of DineCaptain on or off; menus and screens follow. Defaults come from the restaurant type. */
export function Features({ tenant, onSaved }: { tenant: Tenant; onSaved: () => Promise<void> }) {
  const [f, setF] = useState(tenant.features ?? {});
  const [busy, setBusy] = useState(false);
  const owner = useSession((s) => s.me?.active?.role === "owner");
  return (
    <Panel title="What you use" sub="Switch off what your restaurant doesn't need; it disappears from menus and screens. You can switch it back on any time.">
      <ul className="grid gap-2 sm:grid-cols-2">
        {Object.entries(FEATURE_LABEL).map(([k, v]) => (
          <li key={k}><label className="flex cursor-pointer items-start gap-3 rounded-lg border p-3 has-[:checked]:border-brand has-[:disabled]:cursor-default">
            <input type="checkbox" className="mt-0.5 h-5 w-5" disabled={!owner} checked={f[k] !== false} onChange={(e) => setF({ ...f, [k]: e.target.checked })} />
            <span><b className="block text-sm">{v.label}</b><span className="text-sm text-ink-2">{v.help}</span></span>
          </label></li>
        ))}
      </ul>
      {owner && <div className="mt-4 flex justify-end"><Button disabled={busy} icon={busy ? <Spinner /> : undefined} onClick={async () => {
        setBusy(true);
        try { await api("/tenant/features", { method: "PUT", body: { features: f } }); await onSaved(); toast("Saved. Menus now show what you use."); }
        catch (e) { toast(e instanceof ApiError ? e.message : "Couldn't save.", "crit"); }
        setBusy(false);
      }}>Save</Button></div>}
    </Panel>
  );
}

/** Export everything, or close the restaurant (owner only). */
export function DataAndClosure({ tenant }: { tenant: Tenant }) {
  const owner = useSession((s) => s.me?.active?.role === "owner");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  if (!owner) return null;
  return (
    <Panel title="Your data">
      <p className="text-sm text-ink-2">Download everything your restaurant has recorded (menu, tables, orders, bills, customers, bookings, stock) as one file. Passwords, camera addresses and pictures are left out.</p>
      <a href="/api/v1/tenant/export" className="mt-3 inline-flex h-10 items-center gap-2 rounded-lg border px-4 text-sm font-semibold hover:bg-surface-3"><Download size={16} aria-hidden /> Export all data</a>
      <div className="mt-6 rounded-lg border border-crit/40 p-4">
        <h3 className="font-bold text-crit">Close this restaurant</h3>
        <p className="mt-1 text-sm text-ink-2">Everyone loses access at once and guest links stop working. Your data is kept for the retention period and then deleted. Export it first if you need a copy.</p>
        <label className="mt-3 block text-sm font-semibold" htmlFor="close-name">Type <b>{tenant.name}</b> to confirm</label>
        <Input id="close-name" className="mt-1 max-w-sm" value={name} onChange={(e) => setName(e.target.value)} />
        <Button className="mt-3" variant="secondary" disabled={busy || name.trim().toLowerCase() !== tenant.name.trim().toLowerCase()} onClick={async () => {
          if (!(await confirmAsk({ title: `Close ${tenant.name}?`, body: "This can't be undone from the app.", cta: "Close restaurant", danger: true }))) return;
          setBusy(true);
          try { await api("/tenant/close", { body: { confirm_name: name } }); window.location.href = "/login"; }
          catch (e) { toast(e instanceof ApiError ? e.message : "Couldn't close.", "crit"); setBusy(false); }
        }}>Close restaurant</Button>
      </div>
    </Panel>
  );
}

interface Device { id: string; user_agent: string | null; ip: string | null; created_at: string; last_seen_at: string; current: boolean }
const device = (ua: string | null) => {
  const s = ua ?? "";
  const os = /iPhone|iPad/.test(s) ? "iPhone or iPad" : /Android/.test(s) ? "Android" : /Mac OS/.test(s) ? "Mac" : /Windows/.test(s) ? "Windows" : /Linux/.test(s) ? "Linux" : "Unknown device";
  const br = /Edg\//.test(s) ? "Edge" : /Chrome\//.test(s) ? "Chrome" : /Firefox\//.test(s) ? "Firefox" : /Safari\//.test(s) ? "Safari" : "";
  return { name: br ? `${br} on ${os}` : os, phone: /iPhone|Android/.test(s) };
};

/** The devices signed in to this account; sign one out (e.g. a lost phone). */
export function Devices() {
  const r = useApi<{ sessions: Device[] }>("/auth/sessions");
  if (!r.data) return null;
  return (
    <Panel title="Signed-in devices" sub="Sign out a device you don't use any more, or a lost phone.">
      {r.data.sessions.length === 0 ? <Alert tone="info" title="Only this device" /> : (
        <ul className="-my-2 divide-y">
          {r.data.sessions.map((d) => {
            const dv = device(d.user_agent);
            const Icon = dv.phone ? Smartphone : Monitor;
            return (
              <li key={d.id} className="flex items-center gap-3 py-3">
                <Icon size={20} className="text-ink-2" aria-hidden />
                <div className="min-w-0 flex-1"><p className="font-semibold">{dv.name}{d.current && <span className="ml-2 text-xs font-semibold text-ok">this device</span>}</p>
                  <p className="text-sm text-ink-2">Last used {new Date(d.last_seen_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}{d.ip ? ` · ${d.ip}` : ""}</p></div>
                {!d.current && <Button size="sm" variant="secondary" icon={<LogOut size={14} aria-hidden />} onClick={async () => { await api(`/auth/sessions/${d.id}`, { method: "DELETE" }); await r.reload(); toast("Signed out that device"); }}>Sign out</Button>}
              </li>
            );
          })}
        </ul>
      )}
    </Panel>
  );
}
