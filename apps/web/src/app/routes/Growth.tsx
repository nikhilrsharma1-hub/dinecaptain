import { useEffect, useState } from "react";
import { Link } from "react-router";
import { BadgeCheck, CheckCircle2, ChefHat, Download, PackageCheck, Search, ShoppingBag, UserCheck, XCircle } from "lucide-react";
import { cn } from "@/lib/cn";
import { fmt } from "@/lib/money";
import { clock } from "@/lib/time";
import { Alert, Badge, Button, Field, Input, Segmented, Spinner } from "@/ui";
import { api, ApiError, type CustomerDetail, type CustomersData, type GrowthSettings, type MemberRewards, type Segment, type TakeawayOrder, type TakeawayQueue } from "../api";
import { confirmAsk } from "../components/Confirm";
import { Dialog } from "../components/Dialog";
import { Loading, Page, Panel } from "../components/Page";
import { useLive } from "../live/useLive";
import { useSession } from "../session";
import { toast } from "../toast";
import { useApi } from "../useApi";

/** Staff confirm a guest's rewards number: check it on the guest's phone, then type the number and the code shown. */
export function ConfirmMember({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) { setPhone(""); setCode(""); setErrors({}); } }, [open]);
  const go = async () => {
    setBusy(true); setErrors({});
    try {
      const r = await api<{ name: string }>("/members/confirm", { body: { phone, code } });
      toast(`${r.name} is now a member`); onClose();
    } catch (e) { setErrors(e instanceof ApiError ? (Object.keys(e.fields).length ? e.fields : { form: e.message }) : { form: "Didn't work. Try again." }); }
    setBusy(false);
  };
  return (
    <Dialog open={open} onClose={onClose} title="Confirm a rewards member"
      footer={<Button block disabled={busy || code.length !== 6} icon={busy ? <Spinner /> : <BadgeCheck size={16} aria-hidden />} onClick={() => void go()}>Confirm</Button>}>
      <ol className="mb-4 list-decimal pl-5 text-sm text-ink-2">
        <li>Ask to see the number on their phone (for example in their WhatsApp profile) and check it matches.</li>
        <li>Type that number and the 6-digit code on their screen.</li>
      </ol>
      {errors.form && <Alert className="mb-3" title={errors.form} />}
      <div className="grid gap-4">
        <Field label="Their mobile number" name="phone" error={errors.phone}>{(p) => <Input {...p} type="tel" inputMode="tel" value={phone} onChange={(e) => setPhone(e.target.value)} />}</Field>
        <Field label="Code on their screen" name="code" error={errors.code}>
          {(p) => <Input {...p} inputMode="numeric" maxLength={6} className="tnum !text-lg tracking-[0.3em]" value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))} />}
        </Field>
      </div>
    </Dialog>
  );
}

const STATE_LABEL: Record<TakeawayOrder["pickup_state"], string> = { placed: "New", accepted: "Preparing", ready: "Ready", collected: "Collected", cancelled: "Cancelled" };

/** The takeaway counter: new orders to accept, ready orders to hand over against the pickup code. */
export function TakeawayQueuePage() {
  const me = useSession((s) => s.me)!;
  const live = useLive<TakeawayQueue>("/takeaway", "/ops/events");
  const [confirming, setConfirming] = useState(false);
  const [collect, setCollect] = useState<TakeawayOrder | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const q = live.data;
  if (!q) return <Page title="Takeaway"><Loading error={live.error} /></Page>;
  const act = async (id: string, path: string, body?: unknown) => {
    setBusy(id);
    try { live.accept(await api<TakeawayQueue>(`/takeaway/${id}/${path}`, { method: "POST", body })); }
    catch (e) { toast(e instanceof ApiError ? e.message : "Didn't work. Try again.", "crit"); }
    setBusy(null);
  };
  const active = q.orders.filter((o) => ["placed", "accepted", "ready"].includes(o.pickup_state));
  const done = q.orders.filter((o) => !["placed", "accepted", "ready"].includes(o.pickup_state));
  const lead = ["owner", "manager", "captain", "cashier"].includes(me.active?.role ?? "");
  return (
    <Page title="Takeaway" sub={q.enabled ? `Orders from your takeaway link. Ready in about ${q.lead_minutes} minutes.` : "Takeaway ordering is switched off."}
      action={<Button variant="secondary" icon={<UserCheck size={16} aria-hidden />} onClick={() => setConfirming(true)}>Confirm a member</Button>}>
      {!q.enabled && <Alert tone="info" className="mb-5" title="Takeaway is off">Switch it on under <Link className="underline" to="/app/customers">Customers → Settings</Link>, then share your takeaway link or QR code.</Alert>}
      {active.length === 0 ? <Panel><p className="py-6 text-center text-ink-2">No takeaway orders waiting.</p></Panel> : (
        <ul className="grid gap-4 md:grid-cols-2 xl:grid-cols-3" aria-label="Takeaway orders">
          {active.map((o) => (
            <li key={o.id} className={cn("rounded-xl border bg-surface p-4", o.pickup_state === "ready" && "border-ok ring-2 ring-ok/30")} aria-label={`Takeaway ${o.pickup_code}, ${o.contact_name}`}>
              <div className="flex items-start justify-between gap-3">
                <div><p className="text-xl font-black tracking-wide">#{o.pickup_code}</p><p className="font-semibold">{o.contact_name}</p><p className="text-sm text-ink-2">{o.contact_phone}</p></div>
                <div className="text-right"><Badge tone={o.pickup_state === "ready" ? "ok" : o.pickup_state === "placed" ? "warn" : "neutral"} className="!text-ink">{STATE_LABEL[o.pickup_state]}</Badge>
                  <p className="mt-1 text-sm">Pickup {clock(new Date(o.pickup_at))}</p></div>
              </div>
              <ul className="mt-3 border-t pt-2 text-sm">{o.items.map((i, n) => <li key={n}>{i.qty} × {i.name}{i.modifiers.length ? <span className="text-ink-2"> ({i.modifiers.map((m) => m.name).join(", ")})</span> : null}</li>)}</ul>
              <p className="mt-2 flex justify-between text-sm font-semibold"><span>{o.bill.status === "paid" ? "Paid" : "To pay"}</span><span className="tnum">{fmt(o.bill.total_paise)}</span></p>
              <div className="mt-3 flex flex-wrap gap-2">
                {o.pickup_state === "placed" && <Button size="sm" disabled={busy === o.id} icon={<ChefHat size={14} aria-hidden />} onClick={() => void act(o.id, "accept")}>Accept</Button>}
                {o.pickup_state !== "ready" && <Button size="sm" variant="secondary" disabled={busy === o.id} icon={<PackageCheck size={14} aria-hidden />} onClick={() => void act(o.id, "ready")}>Mark ready</Button>}
                {o.bill.status !== "paid" && <Link to="/app/billing" className="inline-flex h-8 items-center rounded border px-3 text-sm font-semibold hover:bg-surface-3">Take payment</Link>}
                <Button size="sm" variant={o.pickup_state === "ready" ? "primary" : "secondary"} disabled={busy === o.id} icon={<CheckCircle2 size={14} aria-hidden />} onClick={() => setCollect(o)}>Hand over</Button>
                {lead && <Button size="sm" variant="ghost" disabled={busy === o.id} icon={<XCircle size={14} aria-hidden />} onClick={async () => {
                  const reason = window.prompt(`Why is order #${o.pickup_code} cancelled?`);
                  if (reason && reason.trim().length >= 2) await act(o.id, "cancel", { reason: reason.trim() });
                }}>Cancel</Button>}
              </div>
            </li>
          ))}
        </ul>
      )}
      {done.length > 0 && (
        <Panel className="mt-6" title="Earlier today">
          <ul className="divide-y text-sm">{done.map((o) => <li key={o.id} className="flex justify-between py-2"><span>#{o.pickup_code} · {o.contact_name}</span><span className="text-ink-2">{STATE_LABEL[o.pickup_state]}{o.cancel_reason ? `: ${o.cancel_reason}` : ""}</span></li>)}</ul>
        </Panel>
      )}
      <ConfirmMember open={confirming} onClose={() => setConfirming(false)} />
      <HandOver order={collect} onClose={() => setCollect(null)} onDone={(qq) => { live.accept(qq); setCollect(null); toast("Handed over"); }} />
    </Page>
  );
}

function HandOver({ order, onClose, onDone }: { order: TakeawayOrder | null; onClose: () => void; onDone: (q: TakeawayQueue) => void }) {
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setCode(""); setError(null); }, [order]);
  if (!order) return null;
  return (
    <Dialog open={!!order} onClose={onClose} title={`Hand over to ${order.contact_name}`}
      footer={<Button block disabled={busy || code.length !== 4} onClick={async () => {
        setBusy(true); setError(null);
        try { onDone(await api<TakeawayQueue>(`/takeaway/${order.id}/collect`, { body: { code } })); }
        catch (e) { setError(e instanceof ApiError ? e.message : "Didn't work."); }
        setBusy(false);
      }}>Hand over</Button>}>
      <p className="mb-3 text-sm text-ink-2">Ask for their 4-digit pickup code. The bill must be paid first.</p>
      {error && <Alert className="mb-3" title={error} />}
      <Field label="Pickup code" name="code">{(p) => <Input {...p} inputMode="numeric" maxLength={4} className="tnum !text-lg tracking-[0.3em]" value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 4))} />}</Field>
    </Dialog>
  );
}

const SEGMENTS: { value: Segment; label: string }[] = [
  { value: "all", label: "All" }, { value: "new", label: "New" }, { value: "repeat", label: "Repeat" }, { value: "frequent", label: "5+ visits" },
  { value: "inactive", label: "Not seen 30 days" }, { value: "birthday", label: "Birthday soon" }, { value: "opted_in", label: "WhatsApp offers on" },
];

/** The restaurant's own customer list: people who chose to join. Plus the switches for rewards and takeaway. */
export function CustomersPage() {
  const me = useSession((s) => s.me)!;
  const [segment, setSegment] = useState<Segment>("all");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const r = useApi<CustomersData>(`/customers?segment=${segment}&q=${encodeURIComponent(query)}`);
  const [open, setOpen] = useState<string | null>(null);
  useEffect(() => { const t = window.setTimeout(() => setQuery(q.trim()), 300); return () => window.clearTimeout(t); }, [q]);
  const data = r.data;
  return (
    <Page title="Customers" sub="People who joined your rewards. Only what they told you, and only the visits they added.">
      <div className="grid gap-5">
        {data && <GrowthSwitches key="growth" settings={data.settings} onSaved={() => undefined} />}
        <Panel>
          <div className="flex flex-wrap items-center gap-3">
            <label className="relative min-w-56 flex-1">
              <span className="sr-only">Search customers</span>
              <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink-2" aria-hidden />
              <Input className="pl-9" placeholder="Search by name or number" value={q} onChange={(e) => setQ(e.target.value)} />
            </label>
            {data?.can_export && <a href="/api/v1/customers.csv" className="inline-flex h-10 items-center gap-2 rounded-md border px-3 text-sm font-semibold hover:bg-surface-2"><Download size={15} aria-hidden /> Export</a>}
          </div>
          <div className="mt-3 overflow-x-auto"><Segmented label="Customer group" size="sm" value={segment} onChange={setSegment}
            options={SEGMENTS.map((s) => ({ ...s, count: data?.counts[s.value] }))} /></div>
          {!data ? <Loading error={r.error} /> : data.customers.length === 0 ? <p className="py-8 text-center text-sm text-ink-2">{data.counts.all === 0 ? "No members yet. Switch rewards on above, then guests can join from their table or your rewards link." : "No one in this group."}</p> : (
            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-ink-2"><tr><th className="py-2 pr-3 font-semibold">Name</th><th className="pr-3 font-semibold">Mobile</th><th className="pr-3 text-right font-semibold">Visits</th><th className="pr-3 font-semibold">Last visit</th><th className="pr-3 text-right font-semibold">Spent</th><th className="font-semibold">Offers</th></tr></thead>
                <tbody className="divide-y">{data.customers.map((c) => (
                  <tr key={c.id}><td className="py-2 pr-3"><button className="font-semibold underline-offset-2 hover:underline" onClick={() => setOpen(c.id)}>{c.name}</button></td>
                    <td className="pr-3 tnum">{c.phone}</td><td className="pr-3 text-right tnum">{c.visit_count}</td>
                    <td className="pr-3">{c.last_visit_at ? new Date(c.last_visit_at).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "—"}</td>
                    <td className="pr-3 text-right tnum">{fmt(c.spend_paise)}</td><td>{c.marketing ? "Yes" : "No"}</td></tr>
                ))}</tbody>
              </table>
            </div>
          )}
        </Panel>
      </div>
      <CustomerSheet id={open} owner={me.active?.role === "owner"} onClose={() => setOpen(null)} onForgotten={() => { setOpen(null); void r.reload(); }} />
    </Page>
  );
}

function GrowthSwitches({ settings, onSaved }: { settings: GrowthSettings; onSaved: () => void }) {
  // Local copy, set once: a reload of the list mustn't overwrite what the owner is typing.
  const [s, setS] = useState(settings);
  const [saved, setSaved] = useState(settings);
  const [busy, setBusy] = useState(false);
  const save = async (patch: Partial<GrowthSettings>) => {
    const before = s;
    setS({ ...s, ...patch }); // show the change at once; put it back if the save fails
    setBusy(true);
    try { const next = await api<GrowthSettings>("/tenant/growth", { method: "PATCH", body: patch }); setSaved(next); setS((cur) => ({ ...cur, ...patch })); onSaved(); toast("Saved"); }
    catch (e) { setS(before); toast(e instanceof ApiError ? e.message : "Couldn't save.", "crit"); }
    setBusy(false);
  };
  return (
    <Panel title="Settings" sub="Guests can always order without joining. Your links and codes are on the QR codes page.">
      <div className="grid gap-5 md:grid-cols-2">
        <div className="grid gap-3">
          <label className="flex items-center gap-3 font-semibold"><input type="checkbox" className="h-5 w-5" checked={s.members_enabled} disabled={busy} onChange={(e) => void save({ members_enabled: e.target.checked })} /> Rewards: guests can join</label>
          <Field label="What members get" name="join_offer" hint="Shown on the join card, e.g. “A free starter on your next visit”.">
            {(p) => <Input {...p} maxLength={120} value={s.join_offer} onChange={(e) => setS({ ...s, join_offer: e.target.value })} onBlur={() => s.join_offer !== saved.join_offer && void save({ join_offer: s.join_offer })} />}
          </Field>
        </div>
        <div className="grid gap-3">
          <label className="flex items-center gap-3 font-semibold"><input type="checkbox" className="h-5 w-5" checked={s.takeaway_enabled} disabled={busy} onChange={(e) => void save({ takeaway_enabled: e.target.checked })} /><ShoppingBag size={16} aria-hidden /> Takeaway: order ahead online</label>
          <Field label="Minutes before the earliest pickup" name="lead">
            {(p) => <Input {...p} type="number" min={5} max={180} value={s.takeaway_lead_minutes} onChange={(e) => setS({ ...s, takeaway_lead_minutes: Number(e.target.value) })} onBlur={() => s.takeaway_lead_minutes !== saved.takeaway_lead_minutes && void save({ takeaway_lead_minutes: s.takeaway_lead_minutes })} />}
          </Field>
        </div>
      </div>
    </Panel>
  );
}

function CustomerSheet({ id, owner, onClose, onForgotten }: { id: string | null; owner: boolean; onClose: () => void; onForgotten: () => void }) {
  const r = useApi<CustomerDetail>(id ? `/customers/${id}` : null);
  const c = id ? r.data : null;
  return (
    <Dialog open={!!id} onClose={onClose} title={c?.name ?? "Customer"} wide>
      {!c ? <Loading error={r.error} /> : (
        <div className="grid gap-4 text-sm">
          <dl className="grid grid-cols-[8rem_1fr] gap-y-1.5">
            <dt className="text-ink-2">Mobile</dt><dd className="tnum">{c.phone}</dd>
            <dt className="text-ink-2">Birthday</dt><dd>{c.birthday ?? "—"}</dd>
            <dt className="text-ink-2">Anniversary</dt><dd>{c.anniversary ?? "—"}</dd>
            <dt className="text-ink-2">Joined</dt><dd>{new Date(c.created_at).toLocaleDateString("en-IN")}</dd>
            <dt className="text-ink-2">Visits</dt><dd className="tnum">{c.visit_count}</dd>
            <dt className="text-ink-2">WhatsApp offers</dt><dd>{c.marketing ? "Yes" : "No"}</dd>
          </dl>
          <CustomerPoints id={c.id} />
          <div><h3 className="font-bold">Visits</h3>
            <ul className="mt-1 divide-y">{c.visits.map((v) => <li key={v.id} className="flex justify-between py-1.5"><span>{new Date(v.opened_at).toLocaleDateString("en-IN")} · {v.kind === "takeaway" ? "Takeaway" : "Dine-in"}</span><span className="tnum">{v.paid_paise ? fmt(v.paid_paise) : ""}</span></li>)}</ul></div>
          <div><h3 className="font-bold">Consent history</h3>
            <ul className="mt-1 divide-y">{c.consents.map((k, i) => <li key={i} className="flex justify-between py-1.5"><span>{k.granted ? "Said yes" : "Said no"} ({k.version}, {k.source.replace("_", " ")})</span><span>{new Date(k.created_at).toLocaleString("en-IN")}</span></li>)}</ul></div>
          {owner && <div><Button variant="danger" size="sm" onClick={async () => {
            if (!(await confirmAsk({ title: `Delete ${c.name}'s details?`, body: "For a privacy request. Name, number, birthday and preferences are wiped; anonymous visit totals stay. This can't be undone.", cta: "Delete details", danger: true }))) return;
            await api(`/customers/${c.id}/forget`, { method: "POST" }); toast("Details deleted"); onForgotten();
          }}>Delete details (privacy request)</Button></div>}
        </div>
      )}
    </Dialog>
  );
}

/** Points balance, rewards held, and a manual correction (always with a reason, in the ledger and audit log). */
function CustomerPoints({ id }: { id: string }) {
  const r = useApi<MemberRewards>(`/customers/${id}/loyalty`);
  const [data, setData] = useState<MemberRewards | null>(null);
  const [pts, setPts] = useState("");
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  useEffect(() => { if (r.data) setData(r.data); }, [r.data]);
  if (!data) return null;
  return (
    <div>
      <h3 className="font-bold">Points and rewards</h3>
      <p className="mt-1"><b className="tnum">{data.points}</b> points{data.rewards.length ? ` · holds ${data.rewards.map((w) => w.title).join(", ")}` : ""}</p>
      <div className="mt-2 grid gap-2 sm:grid-cols-[8rem_1fr_auto]">
        <Field label="Add or take off" name="pts" error={errors.points}>{(p) => <Input {...p} type="number" value={pts} onChange={(e) => setPts(e.target.value)} placeholder="+50 or -20" />}</Field>
        <Field label="Reason" name="reason" error={errors.reason}>{(p) => <Input {...p} value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />}</Field>
        <div className="flex items-end"><Button size="sm" variant="secondary" onClick={async () => {
          setErrors({});
          try { setData(await api<MemberRewards>(`/customers/${id}/points`, { body: { points: Number(pts), reason } })); setPts(""); setReason(""); toast("Points adjusted"); }
          catch (e) { if (e instanceof ApiError) setErrors(Object.keys(e.fields).length ? e.fields : { points: e.message }); }
        }}>Adjust</Button></div>
      </div>
    </div>
  );
}
