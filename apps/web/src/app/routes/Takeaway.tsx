import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { CheckCircle2, ChefHat, Clock, PackageCheck, ShoppingBag, XCircle } from "lucide-react";
import { cn } from "@/lib/cn";
import { fmt } from "@/lib/money";
import { clock } from "@/lib/time";
import { Alert, Button, Field, Input, Select, Spinner } from "@/ui";
import { api, ApiError, type PickupState, type TakeawayOrder, type TakeawayPage as TakeawayData } from "../api";
import { Dialog } from "../components/Dialog";
import { FeedbackForm } from "../components/FeedbackForm";
import { DietMark } from "../components/DietMark";
import { Monogram } from "../components/Monogram";
import { MenuTab, Notice, useBrand } from "../live/GuestApp";
import { cartCount, cartTotal, findItem, optionNames, setQty, Stepper, unitPrice, type CartLine } from "../live/order";
import { newKey } from "../live/useLive";

/** Pickup slots for today: "As soon as it's ready", then every 15 minutes from the earliest time for the next 6 hours. */
function slots(leadMinutes: number): { value: string; label: string }[] {
  const start = new Date(Date.now() + leadMinutes * 60000);
  const first = new Date(start);
  first.setMinutes(Math.ceil(first.getMinutes() / 15) * 15, 0, 0);
  const out: { value: string; label: string }[] = [{ value: "", label: `As soon as it's ready (about ${clock(start)})` }];
  for (let t = first; t.getTime() < Date.now() + 6 * 3600000 && t.getDate() === start.getDate(); t = new Date(t.getTime() + 15 * 60000)) {
    out.push({ value: t.toISOString(), label: clock(t) });
  }
  return out;
}

/** The restaurant's own takeaway link: browse, add dishes, give a name and number, pick a time, collect at the counter. */
export function TakeawayOrderPage() {
  const nav = useNavigate();
  const [data, setData] = useState<TakeawayData | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [cart, setCart] = useState<CartLine[]>(() => { try { return JSON.parse(sessionStorage.getItem("dc-takeaway-cart") ?? "[]") as CartLine[]; } catch { return []; } });
  const [open, setOpen] = useState(false);
  const load = () => { setError(null); api<TakeawayData>(`/public/takeaway?host=${encodeURIComponent(window.location.host)}`).then(setData).catch((e) => setError(e instanceof ApiError ? e : new ApiError(0, "offline", "Can't connect right now."))); };
  useEffect(load, []);
  useEffect(() => { try { sessionStorage.setItem("dc-takeaway-cart", JSON.stringify(cart)); } catch { /* private mode */ } }, [cart]);
  useBrand(data?.restaurant.primary_color);
  useEffect(() => { if (data) document.title = `${data.restaurant.name} · Takeaway`; }, [data]);

  if (error?.status === 404) return <Notice icon={<ShoppingBag size={30} aria-hidden />} title="No restaurant here" body="Check the address, or scan the restaurant's code again." />;
  if (error) return <Notice icon={<ShoppingBag size={30} aria-hidden />} title="Can't load the menu" body={error.message} action={<Button size="lg" onClick={load}>Try again</Button>} />;
  if (!data) return <div className="grid min-h-dvh place-items-center text-brand" role="status" aria-label="Loading"><Spinner size={28} /></div>;
  if (!data.enabled || !data.menu) return <Notice icon={<ShoppingBag size={30} aria-hidden />} title="Takeaway isn't open online" body={`${data.restaurant.name} isn't taking takeaway orders here right now. Please call or visit.`} />;
  const menu = data.menu;
  const count = cartCount(cart);
  return (
    <div className="min-h-dvh bg-surface-3">
      <div className="relative mx-auto min-h-dvh w-full max-w-[520px] bg-surface pb-28 shadow-card">
        <header className="flex items-center gap-3 px-5 pb-3 pt-4">
          <Monogram name={data.restaurant.name} color={data.restaurant.primary_color} size={42} className="rounded-full" />
          <div className="min-w-0"><p className="truncate font-display text-lg font-bold leading-tight">{data.restaurant.name}</p><p className="text-sm font-semibold text-ink-2">Takeaway · collect at the counter</p></div>
        </header>
        <MenuTab menu={menu} error={null} cart={cart} setCart={setCart} retry={load}
          intro={{ title: "Order ahead, collect when it's ready", body: `Ready in about ${data.lead_minutes} minutes. You pay when you collect. No delivery.` }} />
        {count > 0 && (
          <div className="fixed inset-x-0 bottom-0 z-30 mx-auto w-full max-w-[520px] px-3 pb-3">
            <button onClick={() => setOpen(true)} className="flex h-14 w-full items-center justify-between rounded-2xl bg-brand px-4 text-brand-ink shadow-pop">
              <span className="flex items-center gap-2.5 text-md font-semibold"><span className="tnum grid h-7 min-w-7 place-items-center rounded-full bg-white/20 px-1.5 text-sm">{count}</span>Review and order</span>
              <span className="tnum text-md font-bold">{fmt(cartTotal(menu, cart))}</span>
            </button>
          </div>
        )}
        <Checkout open={open} onClose={() => setOpen(false)} data={data} cart={cart} setCart={setCart} reload={load}
          onPlaced={(path) => { setCart([]); try { sessionStorage.removeItem("dc-takeaway-cart"); } catch { /* private mode */ } nav(path); }} />
      </div>
    </div>
  );
}

function Checkout({ open, onClose, data, cart, setCart, reload, onPlaced }: {
  open: boolean; onClose: () => void; data: TakeawayData; cart: CartLine[]; setCart: React.Dispatch<React.SetStateAction<CartLine[]>>; reload: () => void; onPlaced: (path: string) => void;
}) {
  const menu = data.menu!;
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [when, setWhen] = useState("");
  const [allergy, setAllergy] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const key = useRef(newKey());
  const sig = JSON.stringify(cart);
  useEffect(() => { key.current = newKey(); }, [sig]);
  const times = useMemo(() => slots(data.lead_minutes), [data.lead_minutes, open]); // eslint-disable-line react-hooks/exhaustive-deps
  const place = async () => {
    const e: Record<string, string> = {};
    if (!name.trim()) e.name = "Enter the name to call out at the counter.";
    if (phone.replace(/\D/g, "").length < 10) e.phone = "Enter your mobile number.";
    setErrors(e); setProblem(null);
    if (Object.keys(e).length) return;
    setBusy(true);
    try {
      const r = await api<{ status_path: string }>(`/public/takeaway/orders?host=${encodeURIComponent(window.location.host)}`, {
        body: { name: name.trim(), phone, pickup_at: when || null, allergy_note: allergy.trim(), idempotency_key: key.current,
          items: cart.map((l) => ({ item_id: l.item_id, qty: l.qty, option_ids: l.option_ids, note: l.note })) },
      });
      onPlaced(r.status_path);
    } catch (err) {
      const x = err instanceof ApiError ? err : new ApiError(0, "unknown", "Couldn't send your order. Please try again.");
      if (["item_unavailable", "menu_changed"].includes(x.code)) reload();
      setErrors(x.fields); setProblem(Object.keys(x.fields).length ? null : x.message);
    } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onClose={onClose} title="Your takeaway order"
      footer={<div className="w-full"><Button block size="lg" disabled={busy || !cart.length} onClick={() => void place()}>{busy ? "Sending…" : `Place order · ${fmt(cartTotal(menu, cart))}`}</Button>
        <p className="mt-2 text-center text-xs text-ink-2">Pay when you collect. Taxes are added on the bill.</p></div>}>
      {problem && <Alert className="mb-3" title="Not sent">{problem}</Alert>}
      <ul className="divide-y">
        {cart.map((l) => {
          const it = findItem(menu, l.item_id);
          if (!it) return null;
          const opts = optionNames(it, l.option_ids);
          return (
            <li key={l.key} className="flex items-start gap-3 py-3">
              <span className="pt-1"><DietMark diet={it.diet} /></span>
              <div className="min-w-0 flex-1">
                <p className={cn("text-md font-semibold", !it.available && "text-ink-2 line-through")}>{it.name}</p>
                {opts.length > 0 && <p className="text-sm text-ink-2">{opts.join(", ")}</p>}
                <p className="tnum mt-1 text-sm font-semibold">{fmt(unitPrice(it, l.option_ids) * l.qty)}</p>
              </div>
              <Stepper qty={l.qty} onChange={(n) => setCart((c) => setQty(c, l.key, n))} label={it.name} />
            </li>
          );
        })}
      </ul>
      <div className="mt-4 grid gap-4">
        <Field label="Name for the order" name="name" error={errors.name}>{(p) => <Input {...p} autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        <Field label="Mobile number" name="phone" error={errors.phone} hint="Only for this order: to reach you if something changes.">
          {(p) => <Input {...p} type="tel" inputMode="tel" autoComplete="tel" value={phone} onChange={(e) => setPhone(e.target.value)} />}
        </Field>
        <Field label="Pickup time" name="pickup_at" error={errors.pickup_at}>
          {(p) => <Select {...p} value={when} onChange={(e) => setWhen(e.target.value)}>{times.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}</Select>}
        </Field>
        <Field label="Allergies or notes for the kitchen" name="allergy_note" optional>{(p) => <Input {...p} value={allergy} maxLength={300} onChange={(e) => setAllergy(e.target.value)} />}</Field>
      </div>
    </Dialog>
  );
}

const STEPS: { state: PickupState; label: string; icon: typeof Clock }[] = [
  { state: "placed", label: "Order received", icon: Clock },
  { state: "accepted", label: "Being prepared", icon: ChefHat },
  { state: "ready", label: "Ready to collect", icon: PackageCheck },
  { state: "collected", label: "Collected", icon: CheckCircle2 },
];

/** The customer's link after ordering: pickup code, time, live progress, what they ordered and what to pay. */
export function PickupStatusPage() {
  const { token = "" } = useParams();
  const [o, setO] = useState<TakeawayOrder | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  useEffect(() => {
    let stop = false;
    const load = () => api<TakeawayOrder>(`/public/takeaway/status/${encodeURIComponent(token)}`).then((x) => !stop && setO(x)).catch((e) => !stop && setError(e instanceof ApiError ? e : null));
    void load();
    const t = window.setInterval(() => { void load(); }, 10000);
    return () => { stop = true; window.clearInterval(t); };
  }, [token]);
  useBrand(o?.restaurant?.primary_color);
  useEffect(() => { if (o?.restaurant) document.title = `${o.restaurant.name} · Your order`; }, [o]);
  if (error && !o) return <Notice icon={<XCircle size={30} aria-hidden />} title="Order not found" body={error.message} />;
  if (!o) return <div className="grid min-h-dvh place-items-center text-brand" role="status" aria-label="Loading"><Spinner size={28} /></div>;
  const at = STEPS.findIndex((s) => s.state === o.pickup_state);
  return (
    <main className="min-h-dvh bg-surface-3">
      <div className="mx-auto min-h-dvh w-full max-w-[520px] bg-surface px-5 pb-10 pt-5 shadow-card">
        <div className="flex items-center gap-3">
          {o.restaurant && <Monogram name={o.restaurant.name} color={o.restaurant.primary_color} size={42} className="rounded-full" />}
          <p className="font-display text-lg font-bold">{o.restaurant?.name}</p>
        </div>
        {o.pickup_state === "cancelled" ? (
          <Alert className="mt-5" title="This order was cancelled">{o.cancel_reason ?? "Please contact the restaurant."}</Alert>
        ) : (<>
          <section className="mt-5 rounded-2xl bg-brand-soft p-5 text-center" aria-label="Pickup code">
            <p className="text-sm font-semibold text-ink-2">Your pickup code</p>
            <p className="tnum mt-1 text-5xl font-black tracking-[0.2em] text-brand-strong">{o.pickup_code}</p>
            <p className="mt-2 text-sm">Say this at the counter. Pickup {o.pickup_state === "ready" ? "now" : `around ${clock(new Date(o.pickup_at))}`}, name <b>{o.contact_name}</b>.</p>
          </section>
          <ol className="mt-5 grid gap-2" aria-label="Order progress">
            {STEPS.map((s, i) => (
              <li key={s.state} className={cn("flex items-center gap-3 rounded-lg px-3 py-2.5", i === at ? "bg-brand text-brand-ink" : i < at ? "text-ink" : "text-ink-2")} aria-current={i === at ? "step" : undefined}>
                <s.icon size={18} aria-hidden /><span className="font-semibold">{s.label}</span>{i < at && <span className="sr-only">(done)</span>}
              </li>
            ))}
          </ol>
        </>)}
        <section className="mt-6" aria-label="What you ordered">
          <h2 className="text-md font-bold">Order{o.number ? ` #${o.number}` : ""}</h2>
          <ul className="mt-2 divide-y text-sm">{o.items.map((i, n) => <li key={n} className="flex justify-between py-2"><span>{i.qty} × {i.name}{i.modifiers.length ? <span className="text-ink-2"> ({i.modifiers.map((m) => m.name).join(", ")})</span> : null}</span><span className="tnum">{fmt(i.unit_price_paise * i.qty)}</span></li>)}</ul>
          <p className="mt-2 flex justify-between border-t pt-2 font-bold"><span>{o.bill.status === "paid" ? "Paid" : "To pay at the counter"}</span><span className="tnum">{fmt(o.bill.total_paise)}</span></p>
          {o.bill.status !== "paid" && <p className="text-xs text-ink-2">Includes tax. Pay by cash, card or UPI when you collect.</p>}
        </section>
        {o.pickup_state === "collected" && <div className="mt-6"><FeedbackForm path={`/public/takeaway/status/${encodeURIComponent(token)}/feedback`} title="How was your order?" /></div>}
        <p className="mt-6 text-center text-xs text-ink-2">Keep this page: it updates by itself.</p>
      </div>
    </main>
  );
}
