import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { AlertTriangle, CheckCircle2, MessageCircle, Send, Star } from "lucide-react";
import { cn } from "@/lib/cn";
import { fmt } from "@/lib/money";
import { Alert, Badge, Button, Field, Input, Segmented, Select, Spinner } from "@/ui";
import { api, ApiError, type FeedbackData, type GrowthSummary, type MessagingData, type OffersData, type ReferralSettings, type Segment } from "../api";
import { Loading, Page, Panel } from "../components/Page";
import { useSession } from "../session";
import { toast } from "../toast";
import { useApi } from "../useApi";

type Tab = "overview" | "messages" | "feedback" | "referrals";

/** Customer & Growth: real numbers, WhatsApp messages, feedback and referrals. */
export function GrowthHubPage() {
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as Tab) || "overview";
  return (
    <Page title="Growth" sub="Members, messages, feedback and referrals. Everything counted from your own records."
      action={<Segmented label="Growth section" value={tab} onChange={(t) => setParams({ tab: t }, { replace: true })}
        options={[{ value: "overview", label: "Overview" }, { value: "messages", label: "Messages" }, { value: "feedback", label: "Feedback" }, { value: "referrals", label: "Referrals" }]} />}>
      {tab === "overview" && <Overview />}
      {tab === "messages" && <Messages />}
      {tab === "feedback" && <Feedback />}
      {tab === "referrals" && <Referrals />}
    </Page>
  );
}

function Stat({ label, value, sub }: { label: string; value: string | number; sub?: string }) {
  return (
    <div className="rounded-xl border bg-surface p-4">
      <p className="text-sm text-ink-2">{label}</p>
      <p className="tnum mt-1 text-2xl font-extrabold">{value}</p>
      {sub && <p className="mt-0.5 text-xs text-ink-2">{sub}</p>}
    </div>
  );
}

function Overview() {
  const r = useApi<GrowthSummary>("/growth/summary");
  const s = r.data;
  if (!s) return <Loading error={r.error} />;
  const sent = (s.messages_30.sent ?? 0) + (s.messages_30.delivered ?? 0) + (s.messages_30.read ?? 0);
  return (
    <div className="grid gap-5">
      <p className="text-sm text-ink-2">Last 30 days (since {new Date(s.since).toLocaleDateString("en-IN", { day: "numeric", month: "short" })}). Repeat figures count members only: guests who didn't join can't be told apart.</p>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Members" value={s.members.total} sub={`${s.members.new_30} joined in 30 days`} />
        <Stat label="Returning members" value={s.members.repeat} sub={`${s.identified_visits_30} member visits in 30 days`} />
        <Stat label="Sales from returning members" value={fmt(s.repeat_sales_paise_30)} sub="Paid bills, refunds taken off" />
        <Stat label="Rewards" value={`${s.rewards_30.redeemed} used`} sub={`${s.rewards_30.issued} issued in 30 days`} />
        <Stat label="Referrals" value={`${s.referrals_30.qualified} visits`} sub={`${s.referrals_30.joined} friends joined, not yet ordered`} />
        <Stat label="WhatsApp messages" value={sent} sub={`${s.messages_30.failed ?? 0} failed · ${s.opt_outs_30} opted out`} />
        <Stat label="Feedback" value={s.feedback_30.food ? `${s.feedback_30.food} / ${s.feedback_30.service}` : "—"} sub={`Food / service out of 5 · ${s.feedback_30.open} open complaints`} />
        <Stat label="Takeaway" value={s.takeaway.orders_30} sub={`${s.takeaway.ready} ready to collect now`} />
      </div>
    </div>
  );
}

const TRIGGER_LABEL: Record<string, string> = {
  welcome: "Welcome, when someone joins", pickup_ready: "Takeaway: order received and ready to collect", feedback: "Thank you and feedback after a visit",
  birthday: "Birthday greeting", reward_expiring: "Reward about to expire", inactive: "We miss you (not seen for 30 days)",
};
const STATUS_TONE = { queued: "warn", sent: "neutral", delivered: "ok", read: "ok", failed: "crit", opted_out: "neutral", skipped: "neutral" } as const;
const SEGMENTS: { value: Segment; label: string }[] = [
  { value: "all", label: "All members" }, { value: "repeat", label: "Repeat" }, { value: "inactive", label: "Not seen 30 days" }, { value: "birthday", label: "Birthday soon" }, { value: "frequent", label: "5+ visits" }, { value: "new", label: "New" },
];

function Messages() {
  const owner = useSession((s) => s.me)?.active?.role === "owner";
  const r = useApi<MessagingData>("/messaging");
  const [m, setM] = useState<MessagingData | null>(null);
  const [ch, setCh] = useState({ provider: "none" as MessagingData["channel"]["provider"], display_number: "", phone_number_id: "", access_token: "", app_secret: "" });
  const [camp, setCamp] = useState({ name: "", template_key: "inactive", segment: "inactive" as Segment, when: "" });
  const [reach, setReach] = useState<number | null>(null);
  const [testPhone, setTestPhone] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (r.data) { setM(r.data); setCh((c) => ({ ...c, provider: r.data!.channel.provider, display_number: r.data!.channel.display_number ?? "", phone_number_id: r.data!.channel.phone_number_id ?? "" })); } }, [r.data]);
  useEffect(() => { void api<{ reach: number }>(`/campaigns/preview?segment=${camp.segment}`).then((x) => setReach(x.reach)).catch(() => setReach(null)); }, [camp.segment]);
  if (!m) return <Loading error={r.error} />;
  const run = async (fn: () => Promise<MessagingData>, done: string) => {
    setBusy(true);
    const before = m;
    try { setM(await fn()); toast(done); } catch (e) { setM(before); toast(e instanceof ApiError ? (Object.values(e.fields)[0] ?? e.message) : "That didn't work.", "crit"); }
    setBusy(false);
  };
  const c = m.channel;
  return (
    <div className="grid gap-5">
      {m.queued > 0 && c.status !== "connected" && <Alert tone="warn" title={`${m.queued} message${m.queued === 1 ? " is" : "s are"} waiting`}>WhatsApp isn't connected. They stay queued and go out once it is.</Alert>}
      <Panel title="WhatsApp connection" sub="Messages go from your restaurant's own WhatsApp Business number. No SMS or email is ever sent to customers.">
        <div className="flex flex-wrap items-center gap-3">
          <MessageCircle size={18} aria-hidden />
          <span className="font-semibold">{c.provider === "meta" ? `WhatsApp Business ${c.display_number ?? ""}` : c.provider === "test" ? "Test mode: messages are recorded here, not sent" : "Not connected"}</span>
          <Badge tone={c.status === "connected" ? "ok" : "warn"} className="!text-ink">{c.status === "connected" ? "Connected" : "Not connected"}</Badge>
        </div>
        {owner ? (
          <div className="mt-4 grid gap-3 md:grid-cols-2">
            <Field label="Connection" name="provider">{(p) => <Select {...p} value={ch.provider} onChange={(e) => setCh({ ...ch, provider: e.target.value as typeof ch.provider })}>
              <option value="none">Not connected</option><option value="test">Test mode (records, doesn't send)</option><option value="meta">WhatsApp Business Platform (Meta)</option></Select>}</Field>
            {ch.provider === "meta" && (<>
              <Field label="WhatsApp number shown to customers" name="display">{(p) => <Input {...p} value={ch.display_number} onChange={(e) => setCh({ ...ch, display_number: e.target.value })} />}</Field>
              <Field label="Phone number ID (from Meta)" name="pnid">{(p) => <Input {...p} inputMode="numeric" value={ch.phone_number_id} onChange={(e) => setCh({ ...ch, phone_number_id: e.target.value })} />}</Field>
              <Field label="Access token" name="token" hint={c.has_token ? "Saved. Leave empty to keep it." : "A permanent system-user token."}>{(p) => <Input {...p} type="password" autoComplete="off" value={ch.access_token} onChange={(e) => setCh({ ...ch, access_token: e.target.value })} />}</Field>
              <Field label="App secret" name="secret" hint="Used to check that status updates really come from Meta.">{(p) => <Input {...p} type="password" autoComplete="off" value={ch.app_secret} onChange={(e) => setCh({ ...ch, app_secret: e.target.value })} />}</Field>
            </>)}
            <div className="flex items-end md:col-span-2"><Button disabled={busy} onClick={() => void run(() => api("/messaging/channel", { method: "PUT", body: { ...ch, access_token: ch.access_token || null, app_secret: ch.app_secret || null, phone_number_id: ch.phone_number_id || null, display_number: ch.display_number || null } }), "Connection saved")}>Save connection</Button></div>
            {c.provider === "meta" && c.verify_token && <p className="text-xs text-ink-2 md:col-span-2">In Meta's app settings, set the webhook to <code className="font-mono">{c.webhook_url}</code> with verify token <code className="font-mono">{c.verify_token}</code>, and subscribe to messages.</p>}
            {c.status === "connected" && <div className="flex flex-wrap items-end gap-2 md:col-span-2">
              <Field label="Send a test to" name="testphone">{(p) => <Input {...p} type="tel" value={testPhone} onChange={(e) => setTestPhone(e.target.value)} />}</Field>
              <Button variant="secondary" icon={<Send size={15} aria-hidden />} disabled={busy || !testPhone} onClick={() => void run(() => api("/messaging/test", { body: { phone: testPhone } }), "Test message handled: see the log below")}>Send test</Button>
            </div>}
          </div>
        ) : <p className="mt-2 text-sm text-ink-2">Only the owner can change the connection.</p>}
      </Panel>

      <Panel title="Automatic messages" sub="Each sends at most once per occasion. Offers and greetings go only to members who said yes to WhatsApp offers, outside 9 pm to 9 am, at most 2 a week.">
        <ul className="divide-y">{m.automations.map((a) => (
          <li key={a.trigger} className="flex flex-wrap items-center gap-3 py-2.5">
            <label className="flex min-w-0 flex-1 items-center gap-3 text-sm font-semibold"><input type="checkbox" className="h-5 w-5" checked={a.enabled} disabled={busy}
              onChange={(e) => {
                const on = e.target.checked;
                setM({ ...m, automations: m.automations.map((x) => (x.trigger === a.trigger ? { ...x, enabled: on } : x)) }); // show it at once
                void run(() => api(`/messaging/automations/${a.trigger}`, { method: "PUT", body: { enabled: on, offset_days: a.offset_days } }), on ? "Switched on" : "Switched off");
              }} />{TRIGGER_LABEL[a.trigger]}</label>
            {(a.trigger === "birthday" || a.trigger === "reward_expiring") && <span className="text-xs text-ink-2">{a.trigger === "birthday" ? `${a.offset_days} days before` : `${a.offset_days || 3} days before expiry`}</span>}
          </li>
        ))}</ul>
      </Panel>

      <Panel title="Templates" sub="WhatsApp only allows approved templates for messages you start. Create each one in Meta with the same name, then tick Approved here.">
        <ul className="grid gap-3">{m.templates.map((t) => <TemplateRow key={t.key} t={t} onSaved={setM} />)}</ul>
      </Panel>

      <Panel title="Campaigns" sub="An approved marketing template to a group of members who said yes. Checked again for consent when each message is sent.">
        <div className="grid gap-3 md:grid-cols-4">
          <Field label="Name" name="cname">{(p) => <Input {...p} value={camp.name} onChange={(e) => setCamp({ ...camp, name: e.target.value })} placeholder="Monsoon menu" />}</Field>
          <Field label="Template" name="ctpl">{(p) => <Select {...p} value={camp.template_key} onChange={(e) => setCamp({ ...camp, template_key: e.target.value })}>{m.templates.filter((t) => t.purpose === "marketing").map((t) => <option key={t.key} value={t.key}>{t.key.replace("_", " ")}</option>)}</Select>}</Field>
          <Field label="Who" name="cseg" hint={reach === null ? undefined : `Reaches ${reach} member${reach === 1 ? "" : "s"} with consent`}>{(p) => <Select {...p} value={camp.segment} onChange={(e) => setCamp({ ...camp, segment: e.target.value as Segment })}>{SEGMENTS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}</Select>}</Field>
          <Field label="When" name="cwhen" optional hint="Empty: now (quiet hours still apply).">{(p) => <Input {...p} type="datetime-local" value={camp.when} onChange={(e) => setCamp({ ...camp, when: e.target.value })} />}</Field>
        </div>
        <div className="mt-3"><Button disabled={busy || camp.name.trim().length < 2 || !reach} onClick={() => void run(() => api("/campaigns", { body: { name: camp.name.trim(), template_key: camp.template_key, segment: camp.segment, scheduled_at: camp.when ? new Date(camp.when).toISOString() : null } }), "Campaign scheduled")}>Schedule campaign</Button></div>
        {m.campaigns.length > 0 && <ul className="mt-4 divide-y text-sm">{m.campaigns.map((x) => (
          <li key={x.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <span><b>{x.name}</b> · {x.template_key.replace("_", " ")} · {SEGMENTS.find((s) => s.value === x.segment)?.label ?? x.segment}</span>
            <span className="flex items-center gap-2 text-ink-2">{x.status === "sent" ? `${x.sent} sent, ${x.delivered} delivered of ${x.audience_count}` : x.status === "scheduled" ? `Scheduled ${x.scheduled_at ? new Date(x.scheduled_at).toLocaleString("en-IN") : ""}` : x.status}
              {x.status === "scheduled" && <Button size="sm" variant="ghost" onClick={() => void run(() => api(`/campaigns/${x.id}/cancel`, { method: "POST" }), "Campaign cancelled")}>Cancel</Button>}</span>
          </li>
        ))}</ul>}
      </Panel>

      <Panel title="Message log" sub="The real status from WhatsApp. A message is only shown as sent once WhatsApp accepted it.">
        {m.deliveries.length === 0 ? <p className="text-sm text-ink-2">No messages yet.</p> : (
          <div className="overflow-x-auto"><table className="w-full text-left text-sm">
            <thead className="text-ink-2"><tr><th className="py-2 pr-3 font-semibold">When</th><th className="pr-3 font-semibold">To</th><th className="pr-3 font-semibold">Message</th><th className="pr-3 font-semibold">Status</th><th className="font-semibold">Note</th></tr></thead>
            <tbody className="divide-y">{m.deliveries.map((d) => (
              <tr key={d.id}><td className="py-2 pr-3 whitespace-nowrap">{new Date(d.created_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}</td>
                <td className="pr-3">{d.customer || "Guest"} ···{d.phone_end}</td><td className="pr-3">{d.template_key.replace("_", " ")}</td>
                <td className="pr-3"><Badge tone={STATUS_TONE[d.status]} className="!text-ink">{d.status.replace("_", " ")}</Badge></td><td className="text-ink-2">{d.error}</td></tr>
            ))}</tbody>
          </table></div>
        )}
      </Panel>
    </div>
  );
}

function TemplateRow({ t, onSaved }: { t: MessagingData["templates"][number]; onSaved: (m: MessagingData) => void }) {
  const [v, setV] = useState(t);
  const [busy, setBusy] = useState(false);
  useEffect(() => setV(t), [t]);
  const dirty = v.body !== t.body || v.provider_name !== t.provider_name || v.approved !== t.approved || v.language !== t.language;
  return (
    <li className="rounded-lg border p-3" aria-label={`Template ${t.key}`}>
      <div className="flex flex-wrap items-center gap-2"><b className="text-sm">{t.key.replace("_", " ")}</b><Badge tone="neutral" className="!text-ink">{t.purpose === "marketing" ? "Offer or greeting (needs consent)" : "Order update"}</Badge>
        {v.approved ? <span className="flex items-center gap-1 text-xs text-ok"><CheckCircle2 size={13} aria-hidden /> Approved</span> : <span className="flex items-center gap-1 text-xs text-warn"><AlertTriangle size={13} aria-hidden /> Not approved yet</span>}</div>
      <div className="mt-2 grid gap-2 md:grid-cols-[1fr_12rem_6rem]">
        <Field label="Text" name={`b-${t.key}`}>{(p) => <Input {...p} value={v.body} onChange={(e) => setV({ ...v, body: e.target.value })} />}</Field>
        <Field label="Name at WhatsApp" name={`n-${t.key}`}>{(p) => <Input {...p} className="font-mono !text-xs" value={v.provider_name} onChange={(e) => setV({ ...v, provider_name: e.target.value })} />}</Field>
        <Field label="Language" name={`l-${t.key}`}>{(p) => <Input {...p} value={v.language} onChange={(e) => setV({ ...v, language: e.target.value })} />}</Field>
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={v.approved} onChange={(e) => setV({ ...v, approved: e.target.checked })} /> Approved by WhatsApp</label>
        <Button size="sm" variant="secondary" disabled={!dirty || busy} onClick={async () => {
          setBusy(true);
          try { onSaved(await api<MessagingData>(`/messaging/templates/${t.key}`, { method: "PUT", body: { provider_name: v.provider_name, language: v.language, body: v.body, approved: v.approved } })); toast("Template saved"); }
          catch (e) { toast(e instanceof ApiError ? (Object.values(e.fields)[0] ?? e.message) : "Couldn't save.", "crit"); }
          setBusy(false);
        }}>Save</Button>
        <span className="text-xs text-ink-2">Fill-ins: {"{{name}}"}, {"{{restaurant}}"}, {"{{link}}"} and per message {"{{code}}"}, {"{{reward}}"}, {"{{date}}"}</span>
      </div>
    </li>
  );
}

function Stars({ n }: { n: number }) {
  return <span className="inline-flex" role="img" aria-label={`${n} out of 5`}>{[1, 2, 3, 4, 5].map((i) => <Star key={i} size={14} className={i <= n ? "fill-current text-brand" : "text-ink-3"} aria-hidden />)}</span>;
}

function Feedback() {
  const r = useApi<FeedbackData>("/feedback");
  const [d, setD] = useState<FeedbackData | null>(null);
  const [url, setUrl] = useState("");
  const [resolving, setResolving] = useState<Record<string, string>>({});
  useEffect(() => { if (r.data) { setD(r.data); setUrl(r.data.google_review_url ?? ""); } }, [r.data]);
  if (!d) return <Loading error={r.error} />;
  return (
    <div className="grid gap-5">
      <Panel title="Google review link" sub="Shown to every guest after they give feedback, the same way whatever they rated, and never rewarded.">
        <div className="flex flex-wrap items-end gap-2">
          <Field label="Your Google review link" name="gurl" className="min-w-72 flex-1">{(p) => <Input {...p} value={url} placeholder="https://g.page/r/…/review" onChange={(e) => setUrl(e.target.value)} />}</Field>
          <Button variant="secondary" onClick={async () => { try { setD(await api<FeedbackData>("/tenant/review-link", { method: "PUT", body: { google_review_url: url.trim() || null } })); toast("Saved"); } catch (e) { toast(e instanceof ApiError ? (Object.values(e.fields)[0] ?? "Use the full https:// link.") : "Couldn't save.", "crit"); } }}>Save</Button>
        </div>
      </Panel>
      <Panel title="Feedback" sub={`Last 30 days: food ${d.last_30.food ?? "—"}, service ${d.last_30.service ?? "—"} out of 5, from ${d.last_30.n} visits. ${d.last_30.open} complaints open.`}>
        {d.feedback.length === 0 ? <p className="text-sm text-ink-2">No feedback yet. Guests are asked after paying, on their phone.</p> : (
          <ul className="divide-y">{d.feedback.map((f) => (
            <li key={f.id} className={cn("py-3", f.complaint && !f.resolved_at && "rounded-md bg-crit-soft/40 px-3")}>
              <div className="flex flex-wrap items-center gap-3 text-sm"><b>{f.label}</b>{f.customer && <span>{f.customer}</span>}<span>Food <Stars n={f.food} /></span><span>Service <Stars n={f.service} /></span>
                <span className="text-ink-2">{new Date(f.created_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}</span>
                {f.complaint && (f.resolved_at ? <Badge tone="ok" className="!text-ink">Followed up</Badge> : <Badge tone="crit" className="!text-ink">Needs a follow-up</Badge>)}</div>
              {f.comment && <p className="mt-1 text-sm">“{f.comment}”</p>}
              {f.resolution && <p className="mt-1 text-xs text-ink-2">Follow-up: {f.resolution}</p>}
              {f.complaint && !f.resolved_at && <div className="mt-2 flex flex-wrap gap-2">
                <Input className="max-w-md" placeholder="What was done (called, apologised, next visit on us…)" value={resolving[f.id] ?? ""} onChange={(e) => setResolving({ ...resolving, [f.id]: e.target.value })} aria-label="Follow-up note" />
                <Button size="sm" disabled={(resolving[f.id] ?? "").trim().length < 2} onClick={async () => { setD(await api<FeedbackData>(`/feedback/${f.id}/resolve`, { body: { resolution: resolving[f.id].trim() } })); toast("Marked as followed up"); }}>Mark followed up</Button>
              </div>}
            </li>
          ))}</ul>
        )}
      </Panel>
    </div>
  );
}

function Referrals() {
  const r = useApi<ReferralSettings>("/tenant/referrals");
  const offers = useApi<OffersData>("/offers");
  const [s, setS] = useState<ReferralSettings | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (r.data) setS(r.data); }, [r.data]);
  if (!s || !offers.data) return <Loading error={r.error ?? offers.error} />;
  const usable = offers.data.offers.filter((o) => o.status === "active" || o.status === "paused");
  return (
    <Panel title="Referrals" sub="Members share a personal link. When a friend joins through it and pays for their first qualifying order, both get the offers you choose. Once only, never for referring yourself, withdrawn if that order is refunded.">
      <div className="grid gap-4 md:grid-cols-2">
        <label className="flex items-center gap-3 font-semibold md:col-span-2"><input type="checkbox" className="h-5 w-5" checked={s.referral_enabled} onChange={(e) => setS({ ...s, referral_enabled: e.target.checked })} /> Referrals are on</label>
        <Field label="The member who referred gets" name="rref">{(p) => <Select {...p} value={s.referral_referrer_offer ?? ""} onChange={(e) => setS({ ...s, referral_referrer_offer: e.target.value || null })}><option value="">Nothing</option>{usable.map((o) => <option key={o.id} value={o.id}>{o.title}</option>)}</Select>}</Field>
        <Field label="The friend gets" name="rfriend">{(p) => <Select {...p} value={s.referral_friend_offer ?? ""} onChange={(e) => setS({ ...s, referral_friend_offer: e.target.value || null })}><option value="">Nothing</option>{usable.map((o) => <option key={o.id} value={o.id}>{o.title}</option>)}</Select>}</Field>
        <Field label="Friend's first order at least (Rs)" name="rmin">{(p) => <Input {...p} inputMode="decimal" value={s.referral_min_order_paise / 100 || ""} onChange={(e) => setS({ ...s, referral_min_order_paise: Math.round(Number(e.target.value || 0) * 100) })} />}</Field>
      </div>
      {usable.length === 0 && <p className="mt-3 text-sm text-ink-2">Create the offers to give on the Offers page first.</p>}
      <div className="mt-4"><Button disabled={busy} icon={busy ? <Spinner /> : undefined} onClick={async () => {
        setBusy(true);
        try { setS(await api<ReferralSettings>("/tenant/referrals", { method: "PUT", body: { referral_enabled: s.referral_enabled, referral_referrer_offer: s.referral_referrer_offer, referral_friend_offer: s.referral_friend_offer, referral_min_order_paise: s.referral_min_order_paise } })); toast("Referrals saved"); }
        catch (e) { toast(e instanceof ApiError ? (Object.values(e.fields)[0] ?? e.message) : "Couldn't save.", "crit"); }
        setBusy(false);
      }}>Save referrals</Button></div>
    </Panel>
  );
}
