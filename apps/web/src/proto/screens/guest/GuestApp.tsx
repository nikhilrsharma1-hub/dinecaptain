import { useMemo, useRef, useState, type CSSProperties } from "react";
import { Search, Plus, Minus, Flame, BookOpen, ClipboardList, BellRing, Receipt, Droplets, Hand, Sparkles, Check, ChefHat, CircleCheck, Star, Smartphone, CreditCard, ShieldCheck, Languages, X } from "lucide-react";
import { cn } from "@/lib/cn";
import { fmt, splitEqual, type Paise } from "@/lib/money";
import { deriveBrand } from "@/lib/theme";
import { Button, Sheet } from "@/ui";
import { StatusBar } from "../../Devices";
import { CATEGORIES, MENU, MOD_GROUPS, RESTAURANT, firstName, menuItem } from "../../data";
import { billFor, modName, unitPrice, useStore, type CartLine } from "../../store";
import type { MenuItem } from "../../types";

const TABLE = "T07";
type Tab = "menu" | "orders" | "service" | "bill";

export function GuestApp({ brandHex = RESTAURANT.brand }: { brandHex?: string }) {
  const theme = useMemo(() => deriveBrand(brandHex), [brandHex]);
  const style = { ...theme.vars, "--font-display": '"Young Serif"' } as CSSProperties;
  const [tab, setTab] = useState<Tab>("menu");
  const [cart, setCart] = useState<CartLine[]>([]);
  const [cartOpen, setCartOpen] = useState(false);
  const [lang, setLang] = useState<"en" | "hi">("en");
  const count = cart.reduce((a, l) => a + l.qty, 0);
  const total = cart.reduce((a, l) => a + unitPrice(l.menuId, l.mods) * l.qty, 0);
  const placeOrder = useStore((s) => s.placeOrder);
  const [placed, setPlaced] = useState(false);

  return (
    <div style={style} data-theme="light" className="relative flex h-full flex-col bg-surface text-ink">
      <StatusBar />
      <div className="min-h-0 flex-1 overflow-y-auto scrollbar-none" id="guest-scroll">
        {tab === "menu" && <MenuTab cart={cart} setCart={setCart} lang={lang} setLang={setLang} />}
        {tab === "orders" && <OrdersTab placed={placed} />}
        {tab === "service" && <ServiceTab />}
        {tab === "bill" && <BillTab />}
      </div>

      {count > 0 && tab === "menu" && (
        <div className="absolute inset-x-3 bottom-[76px] z-30 animate-slide-up">
          <button onClick={() => setCartOpen(true)} className="flex h-14 w-full items-center justify-between rounded-2xl bg-brand px-4 text-brand-ink shadow-pop">
            <span className="flex items-center gap-2.5 font-semibold"><span className="tnum grid h-7 min-w-7 place-items-center rounded-full bg-white/20 px-1.5 text-sm">{count}</span>View your order</span>
            <span className="tnum text-[15px] font-bold">{fmt(total)}</span>
          </button>
        </div>
      )}

      <nav aria-label="Guest" className="safe-b z-30 grid shrink-0 grid-cols-4 border-t bg-surface pt-1.5">
        {([["menu", "Menu", BookOpen], ["orders", "My order", ClipboardList], ["service", "Service", BellRing], ["bill", "Bill", Receipt]] as const).map(([id, l, Icon]) => (
          <button key={id} onClick={() => setTab(id)} aria-current={tab === id ? "page" : undefined} className={cn("flex flex-col items-center gap-0.5 py-1 text-[11px] font-semibold", tab === id ? "text-brand" : "text-ink-3")}>
            <Icon size={21} strokeWidth={tab === id ? 2.4 : 2} />{l}
          </button>
        ))}
      </nav>

      <Sheet open={cartOpen} onClose={() => setCartOpen(false)} title="Your order"
        footer={<>
          <Button block size="lg" onClick={() => { placeOrder(TABLE, cart, "guest"); setCart([]); setCartOpen(false); setPlaced(true); setTab("orders"); }}>
            Place order · {fmt(total)}
          </Button>
          <p className="mt-2 text-center text-xs text-ink-3">Goes straight to the kitchen. Taxes are added on the bill.</p>
        </>}>
        <ul className="divide-y">
          {cart.map((l, idx) => {
            const it = menuItem(l.menuId);
            return (
              <li key={idx} className="flex items-start gap-3 py-3">
                <VegMark veg={it.veg} />
                <div className="min-w-0 flex-1">
                  <div className="font-semibold">{it.name}</div>
                  {l.mods.length > 0 && <div className="text-sm text-ink-3">{l.mods.map(modName).join(", ")}</div>}
                  {l.note && <div className="text-sm italic text-ink-3">“{l.note}”</div>}
                  <div className="tnum mt-1 text-sm font-semibold">{fmt(unitPrice(l.menuId, l.mods) * l.qty)}</div>
                </div>
                <Stepper qty={l.qty} onChange={(q) => setCart((c) => (q === 0 ? c.filter((_, i) => i !== idx) : c.map((x, i) => (i === idx ? { ...x, qty: q } : x))))} />
              </li>
            );
          })}
        </ul>
      </Sheet>
    </div>
  );
}

function Header({ lang, setLang }: { lang?: "en" | "hi"; setLang?: (l: "en" | "hi") => void }) {
  return (
    <header className="px-5 pb-3 pt-3">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <span className="grid h-10 w-10 place-items-center rounded-full bg-brand font-display text-[17px] text-brand-ink">UT</span>
          <div>
            <div className="font-display text-[19px] leading-tight">{RESTAURANT.name}</div>
            <div className="text-xs font-semibold text-ink-3">Table 07 · {RESTAURANT.outlet}</div>
          </div>
        </div>
        {setLang && (
          <button onClick={() => setLang(lang === "en" ? "hi" : "en")} className="flex h-9 items-center gap-1.5 rounded-full border px-3 text-sm font-semibold" aria-label="Change language">
            <Languages size={15} />{lang === "en" ? "हिं" : "EN"}
          </button>
        )}
      </div>
    </header>
  );
}

function MenuTab({ cart, setCart, lang, setLang }: { cart: CartLine[]; setCart: React.Dispatch<React.SetStateAction<CartLine[]>>; lang: "en" | "hi"; setLang: (l: "en" | "hi") => void }) {
  const [query, setQuery] = useState("");
  const [vegOnly, setVegOnly] = useState(false);
  const [active, setActive] = useState(CATEGORIES[0]);
  const [open, setOpen] = useState<MenuItem | null>(null);
  const refs = useRef<Record<string, HTMLElement | null>>({});
  const filtered = MENU.filter((i) => (!vegOnly || i.veg) && (!query || `${i.name} ${i.hi} ${i.desc}`.toLowerCase().includes(query.toLowerCase())));
  const qtyOf = (id: string) => cart.filter((l) => l.menuId === id).reduce((a, l) => a + l.qty, 0);
  const quickAdd = (it: MenuItem) => {
    if (it.mods?.some((m) => MOD_GROUPS[m].required)) return setOpen(it);
    setCart((c) => { const i = c.findIndex((l) => l.menuId === it.id && l.mods.length === 0); return i >= 0 ? c.map((l, j) => (j === i ? { ...l, qty: l.qty + 1 } : l)) : [...c, { menuId: it.id, qty: 1, mods: [] }]; });
  };
  const dec = (it: MenuItem) => setCart((c) => { const i = c.map((l) => l.menuId).lastIndexOf(it.id); if (i < 0) return c; return c[i].qty > 1 ? c.map((l, j) => (j === i ? { ...l, qty: l.qty - 1 } : l)) : c.filter((_, j) => j !== i); });
  const popular = MENU.filter((i) => i.popular && i.available);

  return (
    <div className="pb-40">
      <Header lang={lang} setLang={setLang} />
      <div className="px-5">
        <div className="rounded-2xl bg-brand-soft p-4">
          <p className="font-display text-[22px] leading-tight text-brand-strong">Namaste! Order from your table.</p>
          <p className="mt-1 text-sm text-ink-2">Your waiter today is <b>Rahul</b>. Tap Service if you need anything.</p>
        </div>
        <div className="mt-4 flex gap-2">
          <label className="relative flex-1">
            <Search size={17} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-ink-3" />
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search dishes" className="h-11 w-full rounded-xl border bg-surface-2 pl-10 pr-3 text-md outline-none focus:border-brand" />
          </label>
          <button onClick={() => setVegOnly((v) => !v)} aria-pressed={vegOnly} className={cn("flex h-11 items-center gap-2 rounded-xl border px-3 text-sm font-semibold", vegOnly && "border-veg bg-veg/10 text-veg")}>
            <VegMark veg /> Veg
          </button>
        </div>
      </div>

      {!query && (
        <section className="mt-5">
          <h2 className="px-5 font-display text-[18px]">Most ordered here</h2>
          <div className="mt-3 flex snap-x snap-mandatory scroll-px-5 gap-3 overflow-x-auto px-5 pb-1 scrollbar-none">
            {popular.map((it) => (
              <button key={it.id} onClick={() => setOpen(it)} className="w-[148px] shrink-0 snap-start text-left">
                <Dish it={it} className="h-[110px] w-full rounded-2xl" />
                <div className="mt-2 flex items-start gap-1.5"><VegMark veg={it.veg} className="mt-1" /><span className="text-sm font-semibold leading-snug">{lang === "hi" ? it.hi : it.name}</span></div>
                <div className="tnum mt-0.5 pl-5 text-sm text-ink-2">{fmt(it.price)}</div>
              </button>
            ))}
          </div>
        </section>
      )}

      <div className="sticky top-0 z-20 mt-5 border-b bg-surface/95 backdrop-blur">
        <div className="flex gap-1 overflow-x-auto px-4 py-2 scrollbar-none">
          {CATEGORIES.map((c) => (
            <button key={c} onClick={() => { setActive(c); refs.current[c]?.scrollIntoView({ behavior: "smooth", block: "start" }); }}
              className={cn("h-9 shrink-0 rounded-full px-4 text-sm font-semibold transition", active === c ? "bg-ink text-surface" : "text-ink-2 hover:bg-surface-3")}>{c}</button>
          ))}
        </div>
      </div>

      {CATEGORIES.map((c) => {
        const items = filtered.filter((i) => i.cat === c);
        if (!items.length) return null;
        return (
          <section key={c} ref={(el) => { refs.current[c] = el; }} className="scroll-mt-14 px-5 pt-5">
            <h2 className="font-display text-[20px]">{c}</h2>
            <ul className="mt-1 divide-y">
              {items.map((it) => {
                const q = qtyOf(it.id);
                return (
                  <li key={it.id} className={cn("flex gap-4 py-4", !it.available && "opacity-55")}>
                    <button onClick={() => it.available && setOpen(it)} className="min-w-0 flex-1 text-left" disabled={!it.available}>
                      <div className="flex items-center gap-2"><VegMark veg={it.veg} /><Spice n={it.spice} />{it.popular && <span className="text-2xs font-bold text-accent-text">★ Popular</span>}</div>
                      <div className="mt-1 text-[15.5px] font-semibold leading-snug">{lang === "hi" ? it.hi : it.name}</div>
                      <div className="tnum mt-0.5 text-[15px] font-medium">{fmt(it.price)}</div>
                      <p className="mt-1 line-clamp-2 text-sm text-ink-3">{it.desc}</p>
                      {it.allergens.length > 0 && <p className="mt-1 text-xs text-ink-3">Contains: {it.allergens.join(", ")}</p>}
                    </button>
                    <div className="relative w-[112px] shrink-0">
                      <Dish it={it} className="h-[104px] w-[112px] rounded-2xl" />
                      <div className="absolute -bottom-3 left-1/2 -translate-x-1/2">
                        {!it.available ? <span className="whitespace-nowrap rounded-lg border bg-surface px-3 py-1.5 text-xs font-bold text-ink-3 shadow-card">Sold out</span>
                          : q > 0 ? <Stepper qty={q} onChange={(n) => (n > q ? quickAdd(it) : dec(it))} solid />
                          : <button onClick={() => quickAdd(it)} className="flex h-9 items-center gap-1 rounded-lg border border-brand/30 bg-surface px-5 text-sm font-extrabold text-brand shadow-card">ADD<Plus size={14} strokeWidth={3} /></button>}
                      </div>
                    </div>
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
      {filtered.length === 0 && <p className="px-5 py-10 text-center text-ink-3">No dishes match “{query}”.</p>}
      <p className="px-5 pt-8 text-center text-2xs text-ink-3">Prices include no tax; 5% GST added on the bill. No service charge. FSSAI Lic. {RESTAURANT.fssai}</p>
      <ItemSheet item={open} onClose={() => setOpen(null)} onAdd={(l) => { setCart((c) => [...c, l]); setOpen(null); }} lang={lang} />
    </div>
  );
}

function ItemSheet({ item, onClose, onAdd, lang }: { item: MenuItem | null; onClose: () => void; onAdd: (l: CartLine) => void; lang: "en" | "hi" }) {
  const [mods, setMods] = useState<Record<string, string[]>>({});
  const [qty, setQty] = useState(1);
  const [note, setNote] = useState("");
  if (!item) return null;
  const groups = (item.mods ?? []).map((g) => MOD_GROUPS[g]);
  const flat = Object.values(mods).flat();
  const missing = groups.some((g) => g.required && !(mods[g.id]?.length));
  const close = () => { setMods({}); setQty(1); setNote(""); onClose(); };
  return (
    <Sheet open onClose={close} title={lang === "hi" ? item.hi : item.name}
      footer={<div className="flex items-center gap-3"><Stepper qty={qty} onChange={(q) => setQty(Math.max(1, q))} /><Button block size="lg" disabled={missing} onClick={() => { onAdd({ menuId: item.id, qty, mods: flat, note: note || undefined }); setMods({}); setQty(1); setNote(""); }}>{missing ? "Choose spice level" : `Add · ${fmt(unitPrice(item.id, flat) * qty)}`}</Button></div>}>
      <Dish it={item} className="h-40 w-full rounded-2xl" />
      <div className="mt-3 flex items-center gap-2"><VegMark veg={item.veg} /><Spice n={item.spice} /></div>
      <p className="mt-2 text-ink-2">{item.desc}</p>
      {item.allergens.length > 0 && <p className="mt-2 rounded-lg bg-warn-soft px-3 py-2 text-sm text-warn">Contains {item.allergens.join(", ").toLowerCase()}. Tell us about allergies in the note below.</p>}
      {groups.map((g) => (
        <fieldset key={g.id} className="mt-5">
          <legend className="mb-2 flex w-full items-center justify-between font-bold">{g.name}<span className={cn("text-xs font-semibold", g.required ? "text-brand" : "text-ink-3")}>{g.required ? "Required" : "Optional"}</span></legend>
          <div className="divide-y rounded-xl border">
            {g.options.map((o) => {
              const on = mods[g.id]?.includes(o.id);
              return (
                <label key={o.id} className="flex cursor-pointer items-center gap-3 px-3 py-3">
                  <input type={g.required ? "radio" : "checkbox"} name={g.id} checked={!!on} onChange={() => setMods((m) => ({ ...m, [g.id]: g.required ? [o.id] : on ? m[g.id].filter((x) => x !== o.id) : [...(m[g.id] ?? []), o.id] }))} className="h-5 w-5 accent-[hsl(var(--brand))]" />
                  <span className="flex-1 font-medium">{o.name}</span>
                  {o.price > 0 && <span className="tnum text-sm text-ink-2">+{fmt(o.price)}</span>}
                </label>
              );
            })}
          </div>
        </fieldset>
      ))}
      <label className="mt-5 block">
        <span className="mb-2 block font-bold">Note for the kitchen</span>
        <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. no onion, nut allergy" className="h-11 w-full rounded-xl border px-3 text-md outline-none focus:border-brand" />
      </label>
    </Sheet>
  );
}

const STEPS = [{ k: "received", l: "Received" }, { k: "preparing", l: "Preparing" }, { k: "ready", l: "Ready" }, { k: "served", l: "Served" }] as const;
function OrdersTab({ placed }: { placed: boolean }) {
  const s = useStore();
  const orders = s.orders.filter((o) => o.tableId === TABLE).sort((a, b) => b.createdAt - a.createdAt);
  return (
    <div className="pb-8">
      <Header />
      <div className="px-5">
        <h1 className="font-display text-[26px]">My order</h1>
        {placed && orders.length > 0 && <p className="mt-2 flex items-center gap-2 rounded-xl bg-ok-soft px-3 py-2.5 text-sm font-semibold text-ok"><CircleCheck size={17} /> Order received by the kitchen.</p>}
        {orders.length === 0 ? (
          <div className="mt-10 text-center">
            <span className="mx-auto grid h-16 w-16 place-items-center rounded-full bg-brand-soft text-brand"><ChefHat size={28} /></span>
            <p className="mt-4 font-semibold">Nothing ordered yet</p>
            <p className="mt-1 text-sm text-ink-3">Dishes you order appear here with live progress from the kitchen.</p>
          </div>
        ) : orders.map((o, n) => {
          const items = s.items.filter((i) => i.orderId === o.id);
          return (
            <section key={o.id} className="mt-5 rounded-2xl border p-4">
              <div className="mb-3 flex items-center justify-between text-sm"><span className="font-bold">Order {orders.length - n}</span><span className="text-ink-3">{new Date(o.createdAt).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}</span></div>
              <ul className="space-y-4">
                {items.map((i) => {
                  const idx = STEPS.findIndex((x) => x.k === (i.state === "collected" ? "ready" : i.state));
                  return (
                    <li key={i.id}>
                      <div className="flex items-center justify-between gap-2"><span className="font-semibold">{i.qty} × {menuItem(i.menuId).name}</span><span className={cn("text-sm font-bold", idx >= 2 ? "text-ok" : "text-brand")}>{STEPS[idx].l}</span></div>
                      <div className="mt-2 grid grid-cols-4 gap-1" aria-hidden>
                        {STEPS.map((x, j) => <span key={x.k} className={cn("h-1.5 rounded-full transition-colors duration-500", j <= idx ? (idx >= 2 ? "bg-ok" : "bg-brand") : "bg-surface-3")} />)}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          );
        })}
      </div>
    </div>
  );
}

function ServiceTab() {
  const s = useStore();
  const [flash, setFlash] = useState<string | null>(null);
  const open = s.tasks.filter((t) => t.tableId === TABLE && t.state !== "completed" && t.type !== "pickup");
  const send = (type: "assist" | "water", label: string) => {
    const r = s.request(TABLE, type, "guest");
    setFlash(r === "duplicate" ? `${label}: already on its way. No need to ask twice.` : `${label}: sent to Rahul.`);
    window.setTimeout(() => setFlash(null), 3500);
  };
  return (
    <div className="pb-8">
      <Header />
      <div className="px-5">
        <h1 className="font-display text-[26px]">How can we help?</h1>
        <p className="mt-1 text-ink-2">Requests go straight to Rahul’s phone.</p>
        <div className="mt-5 grid grid-cols-2 gap-3">
          {([["assist", "Call waiter", Hand], ["water", "Water", Droplets], ["assist", "Cutlery or tissues", Sparkles], ["assist", "Something else", BellRing]] as const).map(([type, label, Icon]) => (
            <button key={label} onClick={() => send(type, label)} className="flex h-[108px] flex-col justify-between rounded-2xl border p-4 text-left transition active:scale-[0.98] hover:border-brand">
              <span className="grid h-10 w-10 place-items-center rounded-xl bg-brand-soft text-brand"><Icon size={20} /></span>
              <span className="font-semibold">{label}</span>
            </button>
          ))}
        </div>
        {flash && <p role="status" className="mt-4 animate-fade-in rounded-xl bg-ink px-4 py-3 text-sm font-medium text-surface">{flash}</p>}
        {open.length > 0 && (
          <section className="mt-6">
            <h2 className="mb-2 text-sm font-bold text-ink-3">Your requests</h2>
            <ul className="space-y-2">
              {open.map((t) => (
                <li key={t.id} className="flex items-center gap-3 rounded-xl bg-surface-3 p-3">
                  {t.state === "acknowledged" ? <Check size={18} className="text-ok" /> : <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-brand" />}
                  <span className="flex-1 text-sm font-semibold">{t.type === "water" ? "Water" : t.type === "bill" ? "Bill" : "Waiter"}</span>
                  <span className="text-sm text-ink-2">{t.state === "acknowledged" ? `${firstName(t.assignee)} is on the way` : "Sent, waiting for staff"}</span>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}

const TIPS = [0, 5, 10];
function BillTab() {
  const s = useStore();
  const bill = billFor(s, TABLE);
  const session = s.sessions.find((x) => x.tableId === TABLE);
  const [tipPct, setTipPct] = useState(0);
  const [split, setSplit] = useState(1);
  const [paying, setPaying] = useState<null | "choose" | "processing">(null);
  const [rating, setRating] = useState(0);
  const tip: Paise = Math.round((bill.subtotal * tipPct) / 100);
  const grand = bill.total + tip;
  const parts = splitEqual(grand, split);

  if (session?.paid) return (
    <div className="pb-8"><Header />
      <div className="px-5 pt-6 text-center">
        <span className="mx-auto grid h-20 w-20 place-items-center rounded-full bg-ok-soft text-ok"><CircleCheck size={40} /></span>
        <h1 className="mt-4 font-display text-[26px]">Payment received</h1>
        <p className="mt-1 text-ink-2">Verified by the payment provider. Your receipt is ready. Thank you for dining with us!</p>
        <div className="mt-8 rounded-2xl border p-5">
          <p className="font-semibold">How was everything?</p>
          <div className="mt-3 flex justify-center gap-2">{[1, 2, 3, 4, 5].map((n) => <button key={n} aria-label={`${n} stars`} onClick={() => setRating(n)}><Star size={34} className={n <= rating ? "fill-accent text-accent" : "text-line-strong"} /></button>)}</div>
          {rating > 0 && <p className="mt-3 text-sm text-ok">Thanks! We’ve shared it with the team.</p>}
        </div>
      </div>
    </div>
  );

  return (
    <div className="pb-8">
      <Header />
      <div className="px-5">
        <h1 className="font-display text-[26px]">Your bill</h1>
        {bill.lines.length === 0 ? <p className="mt-6 text-center text-ink-3">Your bill fills in as dishes are ordered.</p> : (
          <>
            <ul className="mt-4 space-y-2 text-[15px]">
              {bill.lines.map((i) => <li key={i.id} className="flex justify-between gap-3"><span>{i.qty} × {menuItem(i.menuId).name}</span><span className="tnum">{fmt(i.unit * i.qty)}</span></li>)}
            </ul>
            <dl className="mt-4 space-y-1.5 border-t pt-3 text-sm text-ink-2">
              <div className="flex justify-between"><dt>Subtotal</dt><dd className="tnum">{fmt(bill.subtotal)}</dd></div>
              <div className="flex justify-between"><dt>CGST 2.5%</dt><dd className="tnum">{fmt(bill.cgst)}</dd></div>
              <div className="flex justify-between"><dt>SGST 2.5%</dt><dd className="tnum">{fmt(bill.sgst)}</dd></div>
              {tip > 0 && <div className="flex justify-between"><dt>Tip for staff (optional)</dt><dd className="tnum">{fmt(tip)}</dd></div>}
              <div className="flex justify-between pt-1 text-lg font-extrabold text-ink"><dt>Total</dt><dd className="tnum">{fmt(grand)}</dd></div>
            </dl>
            <fieldset className="mt-5">
              <legend className="mb-2 text-sm font-bold">Add a tip? It goes to the team.</legend>
              <div className="grid grid-cols-3 gap-2">{TIPS.map((p) => <button key={p} onClick={() => setTipPct(p)} aria-pressed={tipPct === p} className={cn("h-11 rounded-xl border font-semibold", tipPct === p && "border-brand bg-brand-soft text-brand")}>{p === 0 ? "No tip" : `${p}%`}</button>)}</div>
            </fieldset>
            <fieldset className="mt-4">
              <legend className="mb-2 text-sm font-bold">Split equally</legend>
              <div className="flex items-center justify-between rounded-xl border p-2 pl-4">
                <span className="text-sm">{split === 1 ? "One payment" : `${split} people · ${fmt(parts[0])} each`}</span>
                <Stepper qty={split} onChange={(n) => setSplit(Math.min(8, Math.max(1, n)))} />
              </div>
              {split > 1 && parts[0] !== parts[parts.length - 1] && <p className="mt-1.5 text-xs text-ink-3">Shares differ by one paisa so they add up exactly to {fmt(grand)}.</p>}
            </fieldset>
            <Button block size="xl" className="mt-6" onClick={() => setPaying("choose")}>Pay {fmt(split > 1 ? parts[0] : grand)}{split > 1 ? " (your share)" : ""}</Button>
            {!session?.billRequested && <button onClick={() => s.requestBill(TABLE)} className="mt-3 w-full text-center text-sm font-semibold text-brand">Or ask for the bill at the table</button>}
          </>
        )}
      </div>
      <Sheet open={paying !== null} onClose={() => setPaying(null)} title="Pay securely">
        {paying === "processing" ? (
          <div className="py-10 text-center"><span className="mx-auto block h-10 w-10 animate-spin rounded-full border-4 border-brand border-t-transparent" /><p className="mt-4 font-semibold">Waiting for confirmation from your bank…</p></div>
        ) : (
          <div className="space-y-2 pb-2">
            {([["UPI", "UPI apps", Smartphone], ["Card", "Credit or debit card", CreditCard]] as const).map(([m, l, Icon]) => (
              <button key={m} onClick={() => { setPaying("processing"); window.setTimeout(() => { s.settle(TABLE, m, tip); setPaying(null); }, 1400); }} className="flex w-full items-center gap-3 rounded-xl border p-4 text-left hover:border-brand">
                <Icon size={22} className="text-brand" /><span className="flex-1 font-semibold">{l}</span><span className="text-sm text-ink-3">{fmt(split > 1 ? parts[0] : grand)}</span>
              </button>
            ))}
            <p className="flex items-center gap-2 pt-2 text-xs text-ink-3"><ShieldCheck size={14} /> Handled by the payment provider’s hosted page. Card details never touch this app. (Simulated in this prototype.)</p>
          </div>
        )}
      </Sheet>
    </div>
  );
}

export function VegMark({ veg, className }: { veg: boolean; className?: string }) {
  return (
    <span role="img" aria-label={veg ? "Vegetarian" : "Non-vegetarian"} className={cn("inline-grid h-[14px] w-[14px] shrink-0 place-items-center rounded-[3px] border-[1.5px]", veg ? "border-veg" : "border-nonveg", className)}>
      {veg ? <span className="h-[6px] w-[6px] rounded-full bg-veg" /> : <span className="h-0 w-0 border-x-[4px] border-b-[7px] border-x-transparent border-b-nonveg" />}
    </span>
  );
}
function Spice({ n }: { n: number }) {
  if (!n) return null;
  return <span className="flex text-crit" aria-label={`Spice ${n} of 3`}>{Array.from({ length: n }, (_, i) => <Flame key={i} size={12} className="fill-current" />)}</span>;
}
export function Stepper({ qty, onChange, solid }: { qty: number; onChange: (n: number) => void; solid?: boolean }) {
  return (
    <div className={cn("flex h-9 items-center rounded-lg shadow-card", solid ? "bg-brand text-brand-ink" : "border bg-surface text-brand")}>
      <button aria-label="Decrease" onClick={() => onChange(qty - 1)} className="grid h-9 w-9 place-items-center">{qty === 1 && !solid ? <X size={15} /> : <Minus size={15} strokeWidth={3} />}</button>
      <span className="tnum min-w-5 text-center text-sm font-extrabold">{qty}</span>
      <button aria-label="Increase" onClick={() => onChange(qty + 1)} className="grid h-9 w-9 place-items-center"><Plus size={15} strokeWidth={3} /></button>
    </div>
  );
}

/** Illustrated dish placeholder (no stock photos in the prototype): a plate in the dish's colour, top-down. */
export function Dish({ it, className }: { it: MenuItem; className?: string }) {
  const h = it.hue;
  const bowl = it.cat === "Mains" || it.cat === "Desserts" || it.cat === "Rice";
  const drink = it.cat === "Drinks";
  return (
    <div className={cn("relative overflow-hidden", className)} style={{ background: `hsl(${h} 45% 90%)` }} aria-hidden>
      <svg viewBox="0 0 120 100" preserveAspectRatio="xMidYMid slice" className="absolute inset-0 h-full w-full">
        <defs><radialGradient id={`g-${it.id}`} cx="40%" cy="35%"><stop offset="0" stopColor={`hsl(${h} 70% 62%)`} /><stop offset="1" stopColor={`hsl(${h} 65% 40%)`} /></radialGradient></defs>
        <rect width="120" height="100" fill={`hsl(${h} 40% 88%)`} />
        <path d="M0 78 Q60 64 120 80 V100 H0Z" fill={`hsl(${h} 35% 82%)`} />
        {drink ? (
          <g><ellipse cx="60" cy="86" rx="20" ry="5" fill="#000" opacity=".08" /><path d="M44 26 h32 l-4 58 h-24z" fill="#fff" opacity=".85" /><path d="M46.5 40 h27 l-3 42 h-21z" fill={`url(#g-${it.id})`} /><ellipse cx="60" cy="26" rx="16" ry="3" fill="#fff" /><rect x="63" y="12" width="3" height="30" rx="1.5" fill={`hsl(${(h + 180) % 360} 50% 55%)`} transform="rotate(12 64 27)" /></g>
        ) : (
          <g><ellipse cx="60" cy="58" rx="44" ry="30" fill="#000" opacity=".07" /><ellipse cx="60" cy="54" rx="44" ry="30" fill="#fff" /><ellipse cx="60" cy="54" rx="36" ry="24" fill={bowl ? `hsl(${h} 30% 94%)` : "#f6f4f0"} />
            {bowl ? <ellipse cx="60" cy="54" rx="29" ry="18" fill={`url(#g-${it.id})`} /> : [[-14, -4], [4, -8], [16, 4], [-4, 8], [-18, 9]].map(([dx, dy], i) => <ellipse key={i} cx={60 + dx} cy={54 + dy} rx="10" ry="7" fill={`url(#g-${it.id})`} transform={`rotate(${i * 37} ${60 + dx} ${54 + dy})`} />)}
            {bowl && <path d="M48 50 q6 -4 12 0 t12 0" stroke="#fff" strokeOpacity=".55" strokeWidth="2" fill="none" />}
            <circle cx="72" cy="46" r="2.2" fill="hsl(120 45% 38%)" /><circle cx="50" cy="60" r="1.8" fill="hsl(120 45% 38%)" /></g>
        )}
      </svg>
    </div>
  );
}
