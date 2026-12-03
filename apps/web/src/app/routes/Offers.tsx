import { useEffect, useState } from "react";
import { Gift, Pause, Play, Plus, Square, Archive, Pencil, Star } from "lucide-react";
import { cn } from "@/lib/cn";
import { fmt } from "@/lib/money";
import { Alert, Badge, Button, Field, Input, Segmented, Select, Spinner } from "@/ui";
import { api, ApiError, type Audience, type LoyaltyData, type LoyaltyProgram, type Offer, type OfferInput, type OffersData, type RewardType } from "../api";
import { Dialog } from "../components/Dialog";
import { Loading, Page, Panel } from "../components/Page";
import { toast } from "../toast";
import { useApi } from "../useApi";

const REWARD_LABEL: Record<RewardType, string> = {
  free_item: "Free dish", fixed_amount: "Amount off", percent: "Percentage off", buy_x_get_y: "Buy X, get Y free", bonus_points: "Bonus points",
};
const AUDIENCE_LABEL: Record<Audience, string> = {
  all: "All members", new: "New members (on joining)", returning: "Returning members", inactive: "Not seen for 30 days", birthday: "Birthday this week",
};
const MODES = { both: "Dine-in and takeaway", dine_in: "Dine-in only", takeaway: "Takeaway only" } as const;
const STATUS_TONE = { draft: "neutral", active: "ok", paused: "warn", expired: "neutral", archived: "neutral" } as const;

const rupees = (p: number | null) => (p ? String(p / 100) : "");
const paise = (v: string) => (v.trim() === "" ? null : Math.round(Number(v) * 100));

const EMPTY: OfferInput = {
  title: "", description: "", reward_type: "free_item", item_id: null, qty: 1, amount_paise: null, percent_bps: null, max_discount_paise: null, buy_qty: null,
  bonus_points: null, audience: "all", modes: "both", min_order_paise: 0, starts_at: null, ends_at: null, claim_mode: "instant", valid_days: 30,
  per_customer_limit: 1, total_limit: null,
};

/** What a member will see. Built from the same fields that are saved, so the preview can't drift from the offer. */
export function rewardSummary(o: Pick<OfferInput, "reward_type" | "qty" | "amount_paise" | "percent_bps" | "max_discount_paise" | "buy_qty" | "bonus_points">, itemName: string | null) {
  switch (o.reward_type) {
    case "free_item": return `${o.qty > 1 ? `${o.qty} × ` : ""}${itemName ?? "a dish"} free`;
    case "fixed_amount": return `${fmt(o.amount_paise ?? 0)} off the bill`;
    case "percent": return `${(o.percent_bps ?? 0) / 100}% off the bill${o.max_discount_paise ? `, up to ${fmt(o.max_discount_paise)}` : ""}`;
    case "buy_x_get_y": return `Buy ${o.buy_qty ?? "?"} ${itemName ?? "dishes"}, get ${o.qty} free`;
    case "bonus_points": return `${o.bonus_points ?? 0} bonus points`;
  }
}

export function OffersPage() {
  const [tab, setTab] = useState<"offers" | "points">("offers");
  return (
    <Page title="Offers and points" sub="Rewards you choose to give your members. Applied on the bill, so tax is always right."
      action={<Segmented label="Section" value={tab} onChange={setTab} options={[{ value: "offers", label: "Offers" }, { value: "points", label: "Points" }]} />}>
      {tab === "offers" ? <OffersTab /> : <PointsTab />}
    </Page>
  );
}

function OffersTab() {
  const r = useApi<OffersData>("/offers");
  const [data, setData] = useState<OffersData | null>(null);
  const [editing, setEditing] = useState<Offer | "new" | null>(null);
  useEffect(() => { if (r.data) setData(r.data); }, [r.data]);
  if (!data) return <Loading error={r.error} />;
  const act = async (o: Offer, action: string) => {
    try { setData(await api<OffersData>(`/offers/${o.id}/${action}`, { method: "POST" })); toast(`“${o.title}” ${action === "publish" ? "is live" : action === "pause" ? "is paused" : action === "resume" ? "is live again" : action === "end" ? "has ended" : "was archived"}`); }
    catch (e) { toast(e instanceof ApiError ? e.message : "Didn't work.", "crit"); }
  };
  return (
    <div className="grid gap-5">
      <div><Button icon={<Plus size={16} aria-hidden />} onClick={() => setEditing("new")}>Create an offer</Button></div>
      {data.offers.length === 0 ? <Panel><p className="py-6 text-center text-sm text-ink-2">No offers yet. A good first one: a free starter on a new member's next visit.</p></Panel> : (
        <ul className="grid gap-3" aria-label="Offers">
          {data.offers.map((o) => (
            <li key={o.id} className="flex flex-wrap items-center gap-4 rounded-xl border bg-surface p-4" aria-label={o.title}>
              <Gift size={20} className="text-brand" aria-hidden />
              <div className="min-w-0 flex-1">
                <p className="font-bold">{o.title} <Badge tone={STATUS_TONE[o.status]} className="ml-1 !text-ink">{o.status === "active" && o.starts_at && new Date(o.starts_at) > new Date() ? "scheduled" : o.status}</Badge></p>
                <p className="text-sm text-ink-2">{rewardSummary(o, o.item_name)} · {AUDIENCE_LABEL[o.audience]} · {MODES[o.modes]}{o.min_order_paise ? ` · orders over ${fmt(o.min_order_paise)}` : ""}</p>
                <p className="text-xs text-ink-2">{o.issued} issued · {o.redeemed} used · {o.outstanding} still to use{o.version ? ` · version ${o.version}` : ""}</p>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {o.status !== "expired" && <Button size="sm" variant="ghost" icon={<Pencil size={14} aria-hidden />} onClick={() => setEditing(o)} aria-label={`Edit ${o.title}`}>Edit</Button>}
                {o.status === "draft" && <Button size="sm" icon={<Play size={14} aria-hidden />} onClick={() => void act(o, "publish")}>Publish</Button>}
                {o.status === "active" && <Button size="sm" variant="secondary" icon={<Pause size={14} aria-hidden />} onClick={() => void act(o, "pause")}>Pause</Button>}
                {o.status === "paused" && <Button size="sm" variant="secondary" icon={<Play size={14} aria-hidden />} onClick={() => void act(o, "resume")}>Resume</Button>}
                {(o.status === "active" || o.status === "paused") && <Button size="sm" variant="ghost" icon={<Square size={14} aria-hidden />} onClick={() => void act(o, "end")}>End</Button>}
                {["draft", "expired", "paused"].includes(o.status) && <Button size="sm" variant="ghost" icon={<Archive size={14} aria-hidden />} onClick={() => void act(o, "archive")} aria-label={`Archive ${o.title}`}>Archive</Button>}
              </div>
            </li>
          ))}
        </ul>
      )}
      <OfferBuilder data={data} offer={editing} onClose={() => setEditing(null)} onSaved={(d) => { setData(d); setEditing(null); }} />
    </div>
  );
}

function OfferBuilder({ data, offer, onClose, onSaved }: { data: OffersData; offer: Offer | "new" | null; onClose: () => void; onSaved: (d: OffersData) => void }) {
  const [step, setStep] = useState(1);
  const [v, setV] = useState<OfferInput>(EMPTY);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setStep(1); setErrors({});
    setV(offer && offer !== "new" ? Object.fromEntries(Object.keys(EMPTY).map((k) => [k, offer[k as keyof OfferInput]])) as unknown as OfferInput : EMPTY);
  }, [offer]);
  if (!offer) return null;
  const set = <K extends keyof OfferInput>(k: K, val: OfferInput[K]) => setV((x) => ({ ...x, [k]: val }));
  const item = data.menu.find((m) => m.id === v.item_id);
  const needsItem = v.reward_type === "free_item" || v.reward_type === "buy_x_get_y";
  const live = offer !== "new" && (offer.status === "active" || offer.status === "paused");
  const check1 = () => {
    const e: Record<string, string> = {};
    if (v.title.trim().length < 2) e.title = "Give the offer a short name.";
    if (needsItem && !v.item_id) e.item_id = "Choose the dish.";
    if (v.reward_type === "fixed_amount" && !v.amount_paise) e.amount_paise = "Enter the amount off.";
    if (v.reward_type === "percent" && !v.percent_bps) e.percent_bps = "Enter the percentage off.";
    if (v.reward_type === "buy_x_get_y" && !v.buy_qty) e.buy_qty = "How many do they buy?";
    if (v.reward_type === "bonus_points" && !v.bonus_points) e.bonus_points = "How many points?";
    setErrors(e);
    return Object.keys(e).length === 0;
  };
  const save = async (publish: boolean) => {
    setBusy(true); setErrors({});
    try {
      let d: OffersData & { created?: string };
      if (offer === "new") {
        d = await api(`/offers`, { body: v });
        if (publish && d.created) d = await api(`/offers/${d.created}/publish`, { method: "POST" });
      } else d = await api(`/offers/${offer.id}`, { method: "PUT", body: v });
      toast(publish ? "Offer published" : offer === "new" ? "Saved as a draft" : "Offer saved");
      onSaved(d);
    } catch (e) {
      if (e instanceof ApiError) { setErrors(Object.keys(e.fields).length ? e.fields : { form: e.message }); if (Object.keys(e.fields).some((f) => ["title", "item_id", "amount_paise", "percent_bps", "buy_qty", "bonus_points"].includes(f))) setStep(1); }
    }
    setBusy(false);
  };
  return (
    <Dialog open={!!offer} onClose={onClose} wide title={offer === "new" ? "Create an offer" : `Edit “${offer.title}”`}
      footer={<div className="flex w-full flex-wrap justify-between gap-2">
        <Button variant="ghost" disabled={step === 1} onClick={() => setStep(step - 1)}>Back</Button>
        {step < 3 ? <Button onClick={() => { if (step === 1 && !check1()) return; setStep(step + 1); }}>Next</Button> : (
          <div className="flex gap-2">
            {offer === "new" && <Button variant="secondary" disabled={busy} onClick={() => void save(false)}>Save draft</Button>}
            <Button disabled={busy} icon={busy ? <Spinner /> : undefined} onClick={() => void save(offer === "new")}>{offer === "new" ? "Publish offer" : "Save changes"}</Button>
          </div>
        )}
      </div>}>
      <ol className="mb-5 flex gap-2 text-xs font-semibold" aria-label="Steps">
        {["Reward", "Who and when", "Review"].map((s, i) => <li key={s} aria-current={step === i + 1 ? "step" : undefined} className={cn("rounded-full px-3 py-1", step === i + 1 ? "bg-brand text-brand-ink" : "bg-surface-3 text-ink-2")}>{i + 1}. {s}</li>)}
      </ol>
      {errors.form && <Alert className="mb-3" title={errors.form} />}
      {step === 1 && (
        <div className="grid gap-4">
          <Field label="Name of the offer" name="title" error={errors.title}>{(p) => <Input {...p} maxLength={80} placeholder="Free starter on your next visit" value={v.title} onChange={(e) => set("title", e.target.value)} />}</Field>
          <fieldset><legend className="mb-2 text-sm font-semibold">Reward</legend>
            <div className="grid gap-2 sm:grid-cols-3" role="radiogroup" aria-label="Reward">
              {(Object.keys(REWARD_LABEL) as RewardType[]).filter((t) => t !== "bonus_points" || data.loyalty_enabled).map((t) => (
                <button key={t} type="button" role="radio" aria-checked={v.reward_type === t} onClick={() => set("reward_type", t)}
                  className={cn("rounded-lg border p-3 text-left text-sm font-semibold", v.reward_type === t ? "border-brand bg-brand-soft" : "hover:bg-surface-2")}>{REWARD_LABEL[t]}</button>
              ))}
            </div>
          </fieldset>
          {needsItem && (
            <div className="grid gap-4 sm:grid-cols-3">
              {v.reward_type === "buy_x_get_y" && <Field label="They buy" name="buy_qty" error={errors.buy_qty}>{(p) => <Input {...p} type="number" min={1} max={10} value={v.buy_qty ?? ""} onChange={(e) => set("buy_qty", e.target.value ? Number(e.target.value) : null)} />}</Field>}
              <Field label="Dish" name="item_id" error={errors.item_id} className="sm:col-span-2">
                {(p) => <Select {...p} value={v.item_id ?? ""} onChange={(e) => set("item_id", e.target.value || null)}><option value="">Choose a dish</option>{data.menu.map((m) => <option key={m.id} value={m.id}>{m.name} ({fmt(m.price_paise)})</option>)}</Select>}
              </Field>
              <Field label={v.reward_type === "buy_x_get_y" ? "They get free" : "How many free"} name="qty">{(p) => <Input {...p} type="number" min={1} max={10} value={v.qty} onChange={(e) => set("qty", Math.max(1, Number(e.target.value) || 1))} />}</Field>
            </div>
          )}
          {v.reward_type === "fixed_amount" && <Field label="Amount off (Rs)" name="amount_paise" error={errors.amount_paise}>{(p) => <Input {...p} inputMode="decimal" value={rupees(v.amount_paise)} onChange={(e) => set("amount_paise", paise(e.target.value))} />}</Field>}
          {v.reward_type === "percent" && (
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Percentage off" name="percent_bps" error={errors.percent_bps}>{(p) => <Input {...p} inputMode="decimal" value={v.percent_bps ? v.percent_bps / 100 : ""} onChange={(e) => set("percent_bps", e.target.value ? Math.round(Number(e.target.value) * 100) : null)} />}</Field>
              <Field label="Most it can take off (Rs)" name="max_discount_paise" optional>{(p) => <Input {...p} inputMode="decimal" value={rupees(v.max_discount_paise)} onChange={(e) => set("max_discount_paise", paise(e.target.value))} />}</Field>
            </div>
          )}
          {v.reward_type === "bonus_points" && <Field label="Bonus points" name="bonus_points" error={errors.bonus_points}>{(p) => <Input {...p} type="number" min={1} value={v.bonus_points ?? ""} onChange={(e) => set("bonus_points", e.target.value ? Number(e.target.value) : null)} />}</Field>}
          <Field label="Details for guests" name="description" optional>{(p) => <Input {...p} maxLength={300} value={v.description} onChange={(e) => set("description", e.target.value)} />}</Field>
        </div>
      )}
      {step === 2 && (
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Who can get it" name="audience">{(p) => <Select {...p} value={v.audience} onChange={(e) => set("audience", e.target.value as Audience)}>{Object.entries(AUDIENCE_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select>}</Field>
          <Field label="Orders" name="modes">{(p) => <Select {...p} value={v.modes} onChange={(e) => set("modes", e.target.value as OfferInput["modes"])}>{Object.entries(MODES).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select>}</Field>
          <Field label="Minimum order (Rs)" name="min_order_paise" optional error={errors.min_order_paise}>{(p) => <Input {...p} inputMode="decimal" value={rupees(v.min_order_paise)} onChange={(e) => set("min_order_paise", paise(e.target.value) ?? 0)} />}</Field>
          <Field label="When it can be used" name="claim_mode">{(p) => <Select {...p} value={v.claim_mode} onChange={(e) => set("claim_mode", e.target.value as OfferInput["claim_mode"])}><option value="instant">Straight away</option><option value="next_visit">From the next visit</option></Select>}</Field>
          <Field label="Days to use it after getting it" name="valid_days">{(p) => <Input {...p} type="number" min={1} max={365} value={v.valid_days} onChange={(e) => set("valid_days", Math.max(1, Number(e.target.value) || 30))} />}</Field>
          <Field label="Times each member can get it" name="per_customer_limit">{(p) => <Input {...p} type="number" min={1} max={100} value={v.per_customer_limit} onChange={(e) => set("per_customer_limit", Math.max(1, Number(e.target.value) || 1))} />}</Field>
          <Field label="Most to give out in total" name="total_limit" optional hint="Leave empty for no limit.">{(p) => <Input {...p} type="number" min={1} value={v.total_limit ?? ""} onChange={(e) => set("total_limit", e.target.value ? Number(e.target.value) : null)} />}</Field>
          <Field label="Starts" name="starts_at" optional>{(p) => <Input {...p} type="date" value={v.starts_at?.slice(0, 10) ?? ""} onChange={(e) => set("starts_at", e.target.value ? new Date(`${e.target.value}T00:00`).toISOString() : null)} />}</Field>
          <Field label="Ends" name="ends_at" optional error={errors.ends_at}>{(p) => <Input {...p} type="date" value={v.ends_at?.slice(0, 10) ?? ""} onChange={(e) => set("ends_at", e.target.value ? new Date(`${e.target.value}T23:59`).toISOString() : null)} />}</Field>
        </div>
      )}
      {step === 3 && (
        <div className="grid gap-4 md:grid-cols-2">
          <div className="rounded-2xl border-2 border-brand/40 bg-brand-soft p-5" aria-label="How guests see it">
            <p className="text-xs font-bold uppercase tracking-wide text-brand-strong">Guest card preview</p>
            <p className="mt-2 font-display text-xl font-bold">{v.title || "Your offer"}</p>
            <p className="mt-1 font-semibold">{rewardSummary(v, item?.name ?? null)}</p>
            {v.description && <p className="mt-1 text-sm text-ink-2">{v.description}</p>}
            <p className="mt-3 text-xs text-ink-2">{v.claim_mode === "next_visit" ? "Use from your next visit" : "Use straight away"}, within {v.valid_days} days · {MODES[v.modes]}{v.min_order_paise ? ` · orders over ${fmt(v.min_order_paise)}` : ""}</p>
          </div>
          <dl className="grid grid-cols-[9rem_1fr] content-start gap-y-1.5 text-sm">
            <dt className="text-ink-2">Who</dt><dd>{AUDIENCE_LABEL[v.audience]}</dd>
            <dt className="text-ink-2">Each member</dt><dd>Up to {v.per_customer_limit}×</dd>
            <dt className="text-ink-2">In total</dt><dd>{v.total_limit ?? "No limit"}</dd>
            <dt className="text-ink-2">Combining</dt><dd>Doesn't combine with other discounts</dd>
            <dt className="text-ink-2">On the bill</dt><dd>{v.reward_type === "bonus_points" ? "Points are added when claimed" : "Taken off before tax"}</dd>
          </dl>
          {live && <Alert tone="info" className="md:col-span-2" title="This offer is live">Saving makes a new version. The {offer.outstanding} rewards members already hold keep the terms they got.</Alert>}
        </div>
      )}
    </Dialog>
  );
}

function PointsTab() {
  const r = useApi<LoyaltyData>("/loyalty");
  const offers = useApi<OffersData>("/offers");
  const [data, setData] = useState<LoyaltyData | null>(null);
  const [p, setP] = useState<LoyaltyProgram | null>(null);
  const [busy, setBusy] = useState(false);
  const [add, setAdd] = useState({ title: "", reward_type: "free_item" as "free_item" | "fixed_amount", item_id: "", amount: "", points_cost: "" });
  const [addErr, setAddErr] = useState<Record<string, string>>({});
  useEffect(() => { if (r.data) { setData(r.data); setP(r.data.program); } }, [r.data]);
  if (!data || !p) return <Loading error={r.error} />;
  const per = p.paise_per_point;
  const save = async (next: LoyaltyProgram) => {
    setBusy(true);
    try { const d = await api<LoyaltyData>("/loyalty", { method: "PUT", body: next }); setData(d); setP(d.program); toast("Points programme saved"); }
    catch (e) { toast(e instanceof ApiError ? e.message : "Couldn't save.", "crit"); }
    setBusy(false);
  };
  return (
    <div className="grid gap-5">
      <Panel title="Points programme" sub="Members earn points on paid bills. Refunds take them back. You decide how much to give.">
        <div className="grid gap-4 md:grid-cols-3">
          <label className="flex items-center gap-3 font-semibold md:col-span-3"><input type="checkbox" className="h-5 w-5" checked={p.enabled} onChange={(e) => setP({ ...p, enabled: e.target.checked })} /><Star size={16} aria-hidden /> Members earn points</label>
          <Field label="Earn on" name="earn_mode">{(fp) => <Select {...fp} value={p.earn_mode} onChange={(e) => setP({ ...p, earn_mode: e.target.value as LoyaltyProgram["earn_mode"] })}><option value="spend">What they spend</option><option value="visit">Each paid visit</option></Select>}</Field>
          {p.earn_mode === "spend"
            ? <Field label="Rupees for 1 point" name="per" hint="Counted before tax, after discounts.">{(fp) => <Input {...fp} type="number" min={1} value={per / 100} onChange={(e) => setP({ ...p, paise_per_point: Math.max(100, Math.round(Number(e.target.value) * 100) || 100) })} />}</Field>
            : <Field label="Points per visit" name="ppv">{(fp) => <Input {...fp} type="number" min={1} value={p.points_per_visit} onChange={(e) => setP({ ...p, points_per_visit: Math.max(1, Number(e.target.value) || 1) })} />}</Field>}
          <Field label="Points expire after" name="expiry" hint="Days without earning. Empty: never.">{(fp) => <Input {...fp} type="number" min={30} value={p.expiry_days ?? ""} onChange={(e) => setP({ ...p, expiry_days: e.target.value ? Number(e.target.value) : null })} />}</Field>
        </div>
        <p className="mt-3 rounded-md bg-surface-2 p-3 text-sm">Example: a {fmt(50000)} bill earns <b>{p.earn_mode === "spend" ? Math.floor(50000 / per) : p.points_per_visit} points</b>. {data.stats.members} members have earned {data.stats.given} points; {data.stats.used} used.</p>
        <div className="mt-4"><Button disabled={busy} onClick={() => void save(p)}>Save programme</Button></div>
      </Panel>
      <Panel title="What points buy" sub="Members swap points for these on their rewards page, then use them on a bill.">
        {data.rewards.length > 0 && (
          <ul className="mb-4 divide-y text-sm">{data.rewards.map((d) => (
            <li key={d.id} className="flex items-center justify-between gap-3 py-2">
              <span><b>{d.title}</b> · {d.reward_type === "free_item" ? `${d.qty > 1 ? `${d.qty} × ` : ""}${d.item_name} free` : `${fmt(d.amount_paise ?? 0)} off`}</span>
              <span className="flex items-center gap-3"><span className="tnum font-semibold">{d.points_cost} points</span>
                <label className="flex items-center gap-1.5 text-xs"><input type="checkbox" checked={d.active} onChange={async (e) => setData(await api<LoyaltyData>(`/loyalty/rewards/${d.id}`, { method: "PATCH", body: { active: e.target.checked } }))} /> Offered</label></span>
            </li>
          ))}</ul>
        )}
        <div className="grid gap-3 md:grid-cols-5">
          <Field label="Name" name="r_title" error={addErr.title}>{(fp) => <Input {...fp} value={add.title} onChange={(e) => setAdd({ ...add, title: e.target.value })} placeholder="Free dessert" />}</Field>
          <Field label="Reward" name="r_type">{(fp) => <Select {...fp} value={add.reward_type} onChange={(e) => setAdd({ ...add, reward_type: e.target.value as "free_item" | "fixed_amount" })}><option value="free_item">Free dish</option><option value="fixed_amount">Amount off</option></Select>}</Field>
          {add.reward_type === "free_item"
            ? <Field label="Dish" name="r_item" error={addErr.item_id}>{(fp) => <Select {...fp} value={add.item_id} onChange={(e) => setAdd({ ...add, item_id: e.target.value })}><option value="">Choose</option>{offers.data?.menu.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</Select>}</Field>
            : <Field label="Amount (Rs)" name="r_amount" error={addErr.amount_paise}>{(fp) => <Input {...fp} inputMode="decimal" value={add.amount} onChange={(e) => setAdd({ ...add, amount: e.target.value })} />}</Field>}
          <Field label="Points" name="r_points" error={addErr.points_cost}>{(fp) => <Input {...fp} type="number" min={1} value={add.points_cost} onChange={(e) => setAdd({ ...add, points_cost: e.target.value })} />}</Field>
          <div className="flex items-end"><Button variant="secondary" icon={<Plus size={15} aria-hidden />} onClick={async () => {
            setAddErr({});
            try {
              setData(await api<LoyaltyData>("/loyalty/rewards", { body: { title: add.title, reward_type: add.reward_type, item_id: add.item_id || null, amount_paise: paise(add.amount), points_cost: Number(add.points_cost) } }));
              setAdd({ title: "", reward_type: "free_item", item_id: "", amount: "", points_cost: "" }); toast("Reward added");
            } catch (e) { if (e instanceof ApiError) setAddErr(Object.keys(e.fields).length ? e.fields : { title: e.message }); }
          }}>Add</Button></div>
        </div>
      </Panel>
    </div>
  );
}
