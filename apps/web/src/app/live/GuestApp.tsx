import { useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "react-router";
import { BellRing, BookOpen, Check, ChefHat, CircleCheck, ClipboardList, DoorClosed, Droplets, Gift, Hand, MessageSquare, Plus, QrCode, Receipt, Search, WifiOff, X } from "lucide-react";
import { cn } from "@/lib/cn";
import { fmt, splitEqual } from "@/lib/money";
import { deriveBrand } from "@/lib/theme";
import { clock } from "@/lib/time";
import { Alert, Button, Spinner } from "@/ui";
import { api, ApiError, type BillRewards, type GuestState, type LiveMenu, type LiveMenuItem, type MemberConfig, type TaskKind } from "../api";
import { Dialog } from "../components/Dialog";
import { FeedbackForm } from "../components/FeedbackForm";
import { DietMark } from "../components/DietMark";
import { Monogram } from "../components/Monogram";
import { addLine, cartCount, cartTotal, findItem, ITEM_STATUS, ItemSheet, needsChoice, optionNames, setQty, Stepper, unitPrice, type CartLine } from "./order";
import { newKey, useLive } from "./useLive";

type Tab = "menu" | "orders" | "service" | "bill";
type Phase = "starting" | "ready" | "ended" | "unknown" | "offline" | "closed";
const REQUEST_LABEL: Partial<Record<TaskKind, string>> = { call_waiter: "Waiter", water: "Water", bill: "Bill", other: "Your request" };

/** Guests always see the restaurant's own colour and a light theme, whatever the staff device is set to. */
export function useBrand(hex: string | undefined) {
  useEffect(() => {
    const root = document.documentElement;
    const before = root.dataset.theme;
    root.dataset.theme = "light";
    const vars = hex ? deriveBrand(hex).vars : {};
    for (const [k, v] of Object.entries(vars)) root.style.setProperty(k, v);
    return () => {
      for (const k of Object.keys(vars)) root.style.removeProperty(k);
      if (before) root.dataset.theme = before;
    };
  }, [hex]);
}

export function GuestApp() {
  const { token = "" } = useParams();
  const [phase, setPhase] = useState<Phase>("starting");
  const [menu, setMenu] = useState<LiveMenu | null>(null);
  const [menuError, setMenuError] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>(() => (new URLSearchParams(window.location.search).get("tab") === "bill" ? "bill" : "menu"));
  const [cart, setCart] = useState<CartLine[]>(() => {
    try { return JSON.parse(sessionStorage.getItem(`dc-cart-${token}`) ?? "[]") as CartLine[]; } catch { return []; }
  });
  const [cartOpen, setCartOpen] = useState(false);
  const [justOrdered, setJustOrdered] = useState(false);

  const loadMenu = async () => {
    try { setMenu(await api<LiveMenu>("/guest/menu")); setMenuError(null); } catch (e) {
      if (e instanceof ApiError && e.code === "guest_session_ended") setPhase("ended");
      else setMenuError(e instanceof ApiError ? e.message : "Couldn't load the menu.");
    }
  };
  const live = useLive<GuestState>(phase === "ready" ? "/guest/state" : null, "/guest/events", (k) => { if (k === "menu" || k === "resync") void loadMenu(); });
  const { accept } = live;

  const start = async () => {
    setPhase("starting");
    try {
      accept(await api<GuestState>("/guest/session", { body: { qr_token: token } }));
      setPhase("ready");
      void loadMenu();
    } catch (e) {
      setPhase(e instanceof ApiError && e.status === 404 ? "unknown" : e instanceof ApiError && e.code === "table_not_open" ? "closed" : "offline");
    }
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void start(); }, [token]);
  useEffect(() => { if (live.error?.code === "guest_session_ended") setPhase("ended"); }, [live.error]);
  // Staff open tables on this restaurant: keep trying quietly so the menu appears as soon as they do.
  useEffect(() => {
    if (phase !== "closed") return;
    const t = window.setInterval(() => {
      void api<GuestState>("/guest/session", { body: { qr_token: token } }).then((s) => { accept(s); setPhase("ready"); void loadMenu(); }).catch(() => undefined);
    }, 6000);
    return () => window.clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, token]);
  useEffect(() => { try { sessionStorage.setItem(`dc-cart-${token}`, JSON.stringify(cart)); } catch { /* private mode */ } }, [cart, token]);
  // Drop basket lines for dishes that left the menu while the guest was choosing.
  useEffect(() => { if (menu) setCart((c) => (c.every((l) => findItem(menu, l.item_id)) ? c : c.filter((l) => findItem(menu, l.item_id)))); }, [menu]);

  const state = live.data;
  useBrand(state?.restaurant.primary_color);
  useEffect(() => { if (state) document.title = `${state.restaurant.name} · Table ${state.table.label}`; }, [state]);

  if (phase === "unknown") return <Notice icon={<QrCode size={30} aria-hidden />} title="This QR code isn't active" body="It may have been replaced. Please ask a member of staff for help." />;
  if (phase === "closed") return <Notice icon={<DoorClosed size={30} aria-hidden />} title="Your table isn't open yet" body="Please ask a member of staff to open your table. The menu will appear here as soon as they do." action={<Button size="lg" variant="secondary" onClick={() => void start()}>Check again</Button>} />;
  if (phase === "offline") return <Notice icon={<WifiOff size={30} aria-hidden />} title="Can't connect right now" body="Check your connection and try again." action={<Button size="lg" onClick={() => void start()}>Try again</Button>} />;
  if (phase === "ended") return <Notice icon={<CircleCheck size={30} aria-hidden />} title="Thank you for visiting" body="This table's visit has ended. If you've just sat down, start a new one." action={<Button size="lg" onClick={() => void start()}>Start a new visit</Button>} />;
  if (!state) return <div className="grid min-h-dvh place-items-center text-brand" role="status" aria-label="Loading"><Spinner size={28} /></div>;

  const count = cartCount(cart);
  const waiting = state.requests.length;
  const TABS = [["menu", "Menu", BookOpen, 0], ["orders", "My order", ClipboardList, 0], ["service", "Service", BellRing, waiting], ["bill", "Bill", Receipt, 0]] as const;

  return (
    <div className="min-h-dvh bg-surface-3">
      <div className="relative mx-auto flex min-h-dvh w-full max-w-[520px] flex-col bg-surface shadow-card">
        <header className="flex items-center gap-3 px-5 pb-3 pt-4">
          <Monogram name={state.restaurant.name} color={state.restaurant.primary_color} logo={state.restaurant.logo_url} size={42} className="rounded-full" />
          <div className="min-w-0">
            <p className="truncate font-display text-lg font-bold leading-tight">{state.restaurant.name}</p>
            <p className="text-sm font-semibold text-ink-2">Table {state.table.label} · {state.table.section}</p>
          </div>
          {!live.online && <span className="ml-auto flex items-center gap-1 text-xs font-semibold text-ink-2" role="status"><WifiOff size={13} aria-hidden /> Reconnecting</span>}
        </header>

        <main className="min-h-0 flex-1 pb-24">
          {tab === "menu" && <RewardsNudge linked={!!state.member_linked} onLinked={accept} />}
          {tab === "menu" && <MenuTab menu={menu} error={menuError} cart={cart} setCart={setCart} retry={() => void loadMenu()} />}
          {tab === "orders" && <OrdersTab state={state} fresh={justOrdered} onMenu={() => setTab("menu")} />}
          {tab === "service" && <ServiceTab state={state} accept={accept} onEnded={() => setPhase("ended")} />}
          {tab === "bill" && <BillTab state={state} accept={accept} />}
        </main>

        <div className="fixed inset-x-0 bottom-0 z-30 mx-auto w-full max-w-[520px]">
          {count > 0 && tab === "menu" && (
            <div className="px-3 pb-2">
              <button onClick={() => setCartOpen(true)} className="flex h-14 w-full animate-slide-up items-center justify-between rounded-2xl bg-brand px-4 text-brand-ink shadow-pop">
                <span className="flex items-center gap-2.5 text-md font-semibold"><span className="tnum grid h-7 min-w-7 place-items-center rounded-full bg-white/20 px-1.5 text-sm">{count}</span>View your order</span>
                <span className="tnum text-md font-bold">{fmt(cartTotal(menu, cart))}</span>
              </button>
            </div>
          )}
          <nav aria-label="Sections" className="safe-b grid grid-cols-4 border-t bg-surface pt-1.5">
            {TABS.map(([id, label, Icon, n]) => (
              <button key={id} onClick={() => { setTab(id); window.scrollTo(0, 0); }} aria-current={tab === id ? "page" : undefined}
                className={cn("relative flex min-h-12 flex-col items-center justify-center gap-0.5 text-xs font-semibold", tab === id ? "text-brand" : "text-ink-2")}>
                <Icon size={21} strokeWidth={tab === id ? 2.4 : 2} aria-hidden />{label}
                {n > 0 && <span className="absolute left-1/2 top-0.5 ml-2 h-2.5 w-2.5 rounded-full bg-brand" aria-label={`${n} waiting`} />}
              </button>
            ))}
          </nav>
        </div>

        <CartSheet open={cartOpen} onClose={() => setCartOpen(false)} menu={menu} cart={cart} setCart={setCart} reloadMenu={loadMenu}
          onEnded={() => setPhase("ended")}
          onPlaced={(s) => { accept(s); setCart([]); setCartOpen(false); setJustOrdered(true); setTab("orders"); window.scrollTo(0, 0); }} />
      </div>
    </div>
  );
}

/** Optional membership, never in the way: a small card that can be closed. Members add the visit with one tap. */
function RewardsNudge({ linked, onLinked }: { linked: boolean; onLinked: (s: GuestState) => void }) {
  const [cfg, setCfg] = useState<MemberConfig | null>(null);
  const [hidden, setHidden] = useState(() => { try { return sessionStorage.getItem("dc-rewards-hidden") === "1"; } catch { return false; } });
  const [busy, setBusy] = useState(false);
  useEffect(() => { void api<MemberConfig>(`/public/members/config?host=${encodeURIComponent(window.location.host)}`).then(setCfg).catch(() => undefined); }, []);
  if (!cfg || hidden || (!cfg.enabled && !cfg.signed_in)) return null;
  if (cfg.signed_in && linked) return <p className="mx-5 mb-3 flex items-center gap-2 rounded-xl bg-brand-soft px-4 py-2.5 text-sm font-semibold text-brand-strong"><Gift size={16} aria-hidden /> This visit is on your rewards.</p>;
  const hide = () => { setHidden(true); try { sessionStorage.setItem("dc-rewards-hidden", "1"); } catch { /* private mode */ } };
  return (
    <div className="mx-5 mb-3 flex items-center gap-3 rounded-xl border border-brand/30 px-4 py-3">
      <Gift size={20} className="shrink-0 text-brand" aria-hidden />
      <div className="min-w-0 flex-1 text-sm">
        {cfg.signed_in ? (<>
          <p className="font-semibold">You're a rewards member</p>
          <button className="font-semibold text-brand underline" disabled={busy} onClick={async () => {
            setBusy(true);
            try { onLinked(await api<GuestState>("/guest/member/link", { method: "POST" })); } catch (e) { if (e instanceof ApiError) setCfg({ ...cfg, signed_in: e.code !== "not_member" }); }
            setBusy(false);
          }}>Add this visit to my rewards</button>
        </>) : (<>
          <p className="font-semibold">{cfg.join_offer || "Join our rewards"}</p>
          <a className="font-semibold text-brand underline" href="/rewards">Join rewards</a><span className="text-ink-2"> · optional</span>
        </>)}
      </div>
      <button onClick={hide} aria-label="Hide rewards" className="grid h-9 w-9 shrink-0 place-items-center rounded-md text-ink-2 hover:bg-surface-3"><X size={16} aria-hidden /></button>
    </div>
  );
}

export function Notice({ icon, title, body, action }: { icon: React.ReactNode; title: string; body: string; action?: React.ReactNode }) {
  return (
    <main className="grid min-h-dvh place-items-center bg-surface p-6 text-center">
      <div className="max-w-xs">
        <span className="mx-auto grid h-16 w-16 place-items-center rounded-full bg-brand-soft text-brand">{icon}</span>
        <h1 className="mt-5 text-xl font-extrabold tracking-tight">{title}</h1>
        <p className="mt-2 text-md text-ink-2">{body}</p>
        {action && <div className="mt-6">{action}</div>}
      </div>
    </main>
  );
}

/** The menu. `browseOnly` (the restaurant's door code) shows dishes and prices without ordering. */
export function MenuTab({ menu, error, cart, setCart, retry, browseOnly = false, intro }: { menu: LiveMenu | null; error: string | null; cart: CartLine[]; setCart: React.Dispatch<React.SetStateAction<CartLine[]>>; retry: () => void; browseOnly?: boolean; intro?: { title: string; body: string } }) {
  const [query, setQuery] = useState("");
  const [vegOnly, setVegOnly] = useState(false);
  const [hindi, setHindi] = useState(() => { try { return localStorage.getItem("dc-guest-lang") === "hi"; } catch { return false; } });
  const hasHindi = (menu?.categories ?? []).some((c) => c.items.some((i) => i.name_hi));
  const title = (i: LiveMenuItem) => (hindi && i.name_hi ? i.name_hi : i.name);
  const [open, setOpen] = useState<LiveMenuItem | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const refs = useRef<Record<string, HTMLElement | null>>({});
  const q = query.trim().toLowerCase();
  const cats = useMemo(() => (menu?.categories ?? []).map((c) => ({
    ...c, items: c.items.filter((i) => (!vegOnly || i.diet === "veg") && (!q || `${i.name} ${i.name_hi ?? ""} ${i.description}`.toLowerCase().includes(q))),
  })).filter((c) => c.items.length), [menu, vegOnly, q]);

  if (error) return <div className="px-5 pt-4"><Alert title="The menu isn't available">{error}</Alert><Button className="mt-4" variant="secondary" onClick={retry}>Try again</Button></div>;
  if (!menu) return <div className="grid min-h-[40vh] place-items-center text-brand" role="status" aria-label="Loading menu"><Spinner size={26} /></div>;

  const qtyOf = (id: string) => cart.filter((l) => l.item_id === id).reduce((a, l) => a + l.qty, 0);
  const add = (it: LiveMenuItem) => (needsChoice(it) ? setOpen(it) : setCart((c) => addLine(c, { item_id: it.id, qty: 1, option_ids: [], note: "" })));
  const step = (it: LiveMenuItem, n: number) => {
    const lines = cart.filter((l) => l.item_id === it.id);
    const last = lines[lines.length - 1];
    if (n > qtyOf(it.id)) return add(it);
    if (last) setCart((c) => setQty(c, last.key, last.qty - 1));
  };

  return (
    <div>
      <div className="px-5">
        <div className="rounded-2xl bg-brand-soft p-4">
          {intro ? (<>
            <h1 className="font-display text-xl font-bold leading-tight text-brand-strong">{intro.title}</h1>
            <p className="mt-1 text-sm text-ink-2">{intro.body}</p>
          </>) : browseOnly ? (<>
            <h1 className="font-display text-xl font-bold leading-tight text-brand-strong">Our menu</h1>
            <p className="mt-1 text-sm text-ink-2">To order, scan the code on your table.</p>
          </>) : (<>
            <h1 className="font-display text-xl font-bold leading-tight text-brand-strong">Welcome. Order from your table.</h1>
            <p className="mt-1 text-sm text-ink-2">Your order goes straight to the kitchen. Tap Service if you need anything.</p>
          </>)}
        </div>
        <div className="mt-4 flex gap-2">
          <label className="relative flex-1">
            <span className="sr-only">Search dishes</span>
            <Search size={17} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-ink-2" aria-hidden />
            <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search dishes" className="h-12 w-full rounded-xl border bg-surface-2 pl-10 pr-3 text-md outline-none focus:border-brand" />
          </label>
          <button onClick={() => setVegOnly((v) => !v)} aria-pressed={vegOnly} className={cn("flex h-12 items-center gap-2 rounded-xl border px-3.5 text-sm font-semibold", vegOnly ? "border-brand bg-brand-soft text-brand-strong" : "text-ink")}>
            <DietMark diet="veg" /> Veg only
          </button>
          {hasHindi && <button onClick={() => { const v = !hindi; setHindi(v); try { localStorage.setItem("dc-guest-lang", v ? "hi" : "en"); } catch { /* ignore */ } }} aria-pressed={hindi}
            aria-label={hindi ? "Show the menu in English" : "मेन्यू हिंदी में दिखाएँ"} className={cn("flex h-12 items-center rounded-xl border px-3.5 text-sm font-semibold", hindi ? "border-brand bg-brand-soft text-brand-strong" : "text-ink")}>{hindi ? "English" : "हिंदी"}</button>}
        </div>
      </div>

      {cats.length > 1 && !q && (
        <div className="sticky top-0 z-20 mt-4 border-b bg-surface/95 backdrop-blur">
          <div className="flex gap-1 overflow-x-auto px-4 py-2 scrollbar-none" role="list" aria-label="Menu sections">
            {cats.map((c) => (
              <button role="listitem" key={c.id} onClick={() => { setActive(c.id); refs.current[c.id]?.scrollIntoView({ behavior: "smooth", block: "start" }); }}
                className={cn("h-10 shrink-0 rounded-full px-4 text-sm font-semibold transition", (active ?? cats[0].id) === c.id ? "bg-ink text-surface" : "text-ink-2 hover:bg-surface-3")}>{c.name}</button>
            ))}
          </div>
        </div>
      )}

      {cats.map((c) => (
        <section key={c.id} ref={(el) => { refs.current[c.id] = el; }} className="scroll-mt-16 px-5 pt-5" aria-label={c.name}>
          <h2 className="font-display text-lg font-bold">{c.name}</h2>
          <ul className="mt-1 divide-y">
            {c.items.map((it) => {
              const n = qtyOf(it.id);
              return (
                <li key={it.id} className="flex items-start gap-3 py-4">
                  <button onClick={() => it.available && !browseOnly && setOpen(it)} disabled={!it.available || browseOnly} className="min-w-0 flex-1 text-left disabled:cursor-default" aria-label={`${it.name}, ${fmt(it.price_paise)}${it.available ? (browseOnly ? "" : ", details") : ", sold out"}`}>
                    <span className="flex items-center gap-2"><DietMark diet={it.diet} />{!it.available && <span className="rounded-full bg-surface-3 px-2 py-0.5 text-xs font-bold text-ink-2">Sold out</span>}</span>
                    <span lang={hindi && it.name_hi ? "hi" : undefined} className={cn("mt-1 block text-md font-semibold leading-snug", !it.available && "text-ink-2 line-through")}>{title(it)}</span>
                    {hindi && it.name_hi && <span className="block text-xs text-ink-2">{it.name}</span>}
                    <span className="tnum mt-0.5 block text-md font-medium">{fmt(it.price_paise)}</span>
                    {it.description && <span className="mt-1 line-clamp-2 block text-sm text-ink-2">{it.description}</span>}
                    {it.allergens.length > 0 && <span className="mt-1 block text-xs text-ink-2">Contains: {it.allergens.join(", ")}</span>}
                  </button>
                  {it.photo_url && <img src={it.photo_url} alt="" loading="lazy" className={cn("h-20 w-20 shrink-0 rounded-xl object-cover", !it.available && "opacity-50 grayscale")} />}
                  {!browseOnly && <div className="shrink-0 pt-1">
                    {!it.available ? null : n > 0 ? <Stepper solid qty={n} onChange={(x) => step(it, x)} label={it.name} />
                      : <button onClick={() => add(it)} aria-label={`Add ${it.name}`} className="flex h-10 items-center gap-1 rounded-lg border border-brand/40 bg-surface px-4 text-sm font-extrabold text-brand shadow-card">ADD<Plus size={14} strokeWidth={3} aria-hidden /></button>}
                    {it.available && needsChoice(it) && <p className="mt-1 text-center text-2xs text-ink-2">Customisable</p>}
                  </div>}
                </li>
              );
            })}
          </ul>
        </section>
      ))}
      {cats.length === 0 && <p className="px-5 py-12 text-center text-md text-ink-2">{q ? `No dishes match “${query}”.` : "No dishes to show."}</p>}
      <p className="px-5 pt-8 text-center text-xs text-ink-2">Prices exclude tax. Taxes are added on the bill.</p>
      <ItemSheet item={open} onClose={() => setOpen(null)} onAdd={(l) => { setCart((c) => addLine(c, l)); setOpen(null); }} />
    </div>
  );
}

function CartSheet({ open, onClose, menu, cart, setCart, onPlaced, reloadMenu, onEnded }: {
  open: boolean; onClose: () => void; menu: LiveMenu | null; cart: CartLine[]; setCart: React.Dispatch<React.SetStateAction<CartLine[]>>;
  onPlaced: (s: GuestState) => void; reloadMenu: () => Promise<void>; onEnded: () => void;
}) {
  const [allergy, setAllergy] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // One key per basket: pressing the button twice, or retrying after a dropped connection, can't order twice.
  const key = useRef(newKey());
  const sig = JSON.stringify(cart);
  useEffect(() => { key.current = newKey(); setError(null); }, [sig]);
  useEffect(() => { if (open && cart.length === 0) onClose(); }, [open, cart.length, onClose]);
  const total = cartTotal(menu, cart);
  const place = async () => {
    setBusy(true); setError(null);
    try {
      const s = await api<GuestState>("/guest/orders", {
        body: { idempotency_key: key.current, allergy_note: allergy.trim(), items: cart.map((l) => ({ item_id: l.item_id, qty: l.qty, option_ids: l.option_ids, note: l.note })) },
      });
      setAllergy("");
      onPlaced(s);
    } catch (e) {
      const err = e instanceof ApiError ? e : new ApiError(0, "unknown", "Couldn't send your order. Please try again.");
      if (err.code === "guest_session_ended") { onClose(); onEnded(); return; }
      if (["item_unavailable", "menu_changed"].includes(err.code) || err.status === 422) await reloadMenu();
      setError(err.status === 422 ? "The menu has changed. Please check your order and try again." : err.message);
    } finally { setBusy(false); }
  };
  return (
    <Dialog open={open} onClose={onClose} title="Your order"
      footer={<div className="w-full"><Button block size="lg" disabled={busy || cart.length === 0} onClick={() => void place()}>{busy ? "Sending…" : `Place order · ${fmt(total)}`}</Button>
        <p className="mt-2 text-center text-xs text-ink-2">Goes straight to the kitchen. Taxes are added on the bill.</p></div>}>
      {error && <Alert className="mb-3" title="Not sent">{error}</Alert>}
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
                {l.note && <p className="text-sm italic text-ink-2">“{l.note}”</p>}
                {!it.available && <p className="text-sm font-semibold text-crit">Sold out. Remove to continue.</p>}
                <p className="tnum mt-1 text-sm font-semibold">{fmt(unitPrice(it, l.option_ids) * l.qty)}</p>
              </div>
              <Stepper qty={l.qty} onChange={(n) => setCart((c) => setQty(c, l.key, n))} label={it.name} />
            </li>
          );
        })}
      </ul>
      <label className="mt-4 block">
        <span className="mb-2 block text-md font-bold">Any allergies? <span className="text-sm font-medium text-ink-2">(optional)</span></span>
        <input value={allergy} maxLength={300} onChange={(e) => setAllergy(e.target.value)} placeholder="e.g. peanut allergy" className="h-12 w-full rounded-xl border bg-surface px-3 text-md outline-none focus:border-brand" />
        <span className="mt-1.5 block text-xs text-ink-2">Shown to the kitchen in red on your ticket.</span>
      </label>
    </Dialog>
  );
}

const STEPS = ["queued", "preparing", "ready", "served"] as const;
function OrdersTab({ state, fresh, onMenu }: { state: GuestState; fresh: boolean; onMenu: () => void }) {
  const orders = [...state.orders].reverse();
  return (
    <div className="px-5">
      <h1 className="font-display text-2xl font-bold">My order</h1>
      {fresh && orders.length > 0 && <p role="status" className="mt-3 flex items-center gap-2 rounded-xl bg-ok-soft px-3 py-2.5 text-sm font-semibold text-ink"><CircleCheck size={17} className="text-ok" aria-hidden /> Order received by the kitchen.</p>}
      {orders.length === 0 ? (
        <div className="mt-12 text-center">
          <span className="mx-auto grid h-16 w-16 place-items-center rounded-full bg-brand-soft text-brand"><ChefHat size={28} aria-hidden /></span>
          <p className="mt-4 text-md font-semibold">Nothing ordered yet</p>
          <p className="mt-1 text-sm text-ink-2">Dishes you order appear here with live progress from the kitchen.</p>
          <Button className="mt-5" variant="secondary" onClick={onMenu}>Browse the menu</Button>
        </div>
      ) : orders.map((o) => (
        <section key={o.id} className="mt-4 rounded-2xl border p-4" aria-label={`Order ${o.number}`}>
          <div className="mb-3 flex items-center justify-between text-sm"><h2 className="font-bold">Order #{o.number}</h2><span className="text-ink-2">{clock(new Date(o.created_at))}</span></div>
          <ul className="space-y-4">
            {o.items.map((i) => {
              const idx = STEPS.indexOf(i.status as (typeof STEPS)[number]);
              const cancelled = i.status === "cancelled";
              return (
                <li key={i.id}>
                  <div className="flex items-start justify-between gap-3">
                    <span className={cn("text-md font-semibold", cancelled && "text-ink-2 line-through")}>{i.qty} × {i.name}
                      {i.modifiers.length > 0 && <span className="block text-sm font-normal text-ink-2">{i.modifiers.map((m) => m.name).join(", ")}</span>}
                    </span>
                    <span className={cn("shrink-0 text-sm font-bold", cancelled ? "text-ink-2" : idx >= 2 ? "text-ok" : "text-brand")}>{ITEM_STATUS[i.status]}</span>
                  </div>
                  {!cancelled && <div className="mt-2 grid grid-cols-4 gap-1" aria-hidden>
                    {STEPS.map((x, j) => <span key={x} className={cn("h-1.5 rounded-full transition-colors duration-500", j <= idx ? (idx >= 2 ? "bg-ok" : "bg-brand") : "bg-surface-3")} />)}
                  </div>}
                </li>
              );
            })}
          </ul>
          {o.allergy_note && <p className="mt-3 rounded-lg bg-warn-soft px-3 py-2 text-sm text-ink">Allergy note sent: {o.allergy_note}</p>}
        </section>
      ))}
    </div>
  );
}

function useRequest(accept: (s: GuestState) => void, onEnded?: () => void) {
  const [flash, setFlash] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const send = async (kind: TaskKind, label: string, note = "", already = false) => {
    setBusy(true);
    try {
      accept(await api<GuestState>("/guest/requests", { body: { kind, note } }));
      setFlash(already ? `${label}: already with the team. No need to ask twice.` : `${label}: sent to the team.`);
    } catch (e) {
      if (e instanceof ApiError && e.code === "guest_session_ended") onEnded?.();
      setFlash(e instanceof ApiError ? e.message : "Couldn't send that. Please try again.");
    } finally { setBusy(false); window.setTimeout(() => setFlash(null), 4000); }
  };
  return { flash, busy, send };
}

function ServiceTab({ state, accept, onEnded }: { state: GuestState; accept: (s: GuestState) => void; onEnded: () => void }) {
  const { flash, busy, send } = useRequest(accept, onEnded);
  const [other, setOther] = useState(false);
  const [note, setNote] = useState("");
  const live = (k: TaskKind) => state.requests.some((r) => r.kind === k);
  const TILES = [["call_waiter", "Call waiter", Hand], ["water", "Water", Droplets], ["bill", "Ask for the bill", Receipt]] as const;
  return (
    <div className="px-5">
      <h1 className="font-display text-2xl font-bold">How can we help?</h1>
      <p className="mt-1 text-md text-ink-2">Requests go straight to the team's phones.</p>
      <div className="mt-5 grid grid-cols-2 gap-3">
        {TILES.map(([kind, label, Icon]) => (
          <button key={kind} disabled={busy} onClick={() => void send(kind, label, "", live(kind))}
            className={cn("flex h-28 flex-col justify-between rounded-2xl border p-4 text-left transition hover:border-brand active:scale-[0.98]", live(kind) && "border-brand bg-brand-soft")}>
            <span className="grid h-10 w-10 place-items-center rounded-xl bg-brand-soft text-brand"><Icon size={20} aria-hidden /></span>
            <span className="text-md font-semibold">{label}</span>
          </button>
        ))}
        <button disabled={busy} onClick={() => setOther(true)} className="flex h-28 flex-col justify-between rounded-2xl border p-4 text-left transition hover:border-brand active:scale-[0.98]">
          <span className="grid h-10 w-10 place-items-center rounded-xl bg-brand-soft text-brand"><MessageSquare size={20} aria-hidden /></span>
          <span className="text-md font-semibold">Something else</span>
        </button>
      </div>
      <p role="status" className={cn("mt-4 rounded-xl bg-ink px-4 py-3 text-sm font-medium text-surface", !flash && "hidden")}>{flash}</p>
      {state.requests.length > 0 && (
        <section className="mt-6" aria-label="Your requests">
          <h2 className="mb-2 text-sm font-bold text-ink-2">Your requests</h2>
          <ul className="space-y-2">
            {state.requests.map((r) => (
              <li key={r.kind} className="flex items-center gap-3 rounded-xl bg-surface-3 p-3">
                {r.status === "acked" ? <Check size={18} className="text-ok" aria-hidden /> : <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-brand" aria-hidden />}
                <span className="flex-1 text-sm font-semibold">{REQUEST_LABEL[r.kind]}</span>
                <span className="text-sm text-ink-2">{r.status === "acked" ? "Someone is on the way" : "Sent, waiting for staff"}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      <Dialog open={other} onClose={() => setOther(false)} title="What do you need?"
        footer={<Button block size="lg" disabled={note.trim().length < 2} onClick={() => { void send("other", "Your request", note.trim(), live("other")); setOther(false); setNote(""); }}>Send to the team</Button>}>
        <label className="block">
          <span className="sr-only">Your request</span>
          <input data-autofocus value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} placeholder="e.g. extra plates, a high chair" className="h-12 w-full rounded-xl border bg-surface px-3 text-md outline-none focus:border-brand" />
        </label>
      </Dialog>
    </div>
  );
}

const TIPS = [0, 5, 10];
/** The member's rewards for this bill: use one (once the bill is issued and before paying), or take it off. */
function UseReward({ issued, onChanged }: { issued: boolean; onChanged: () => void }) {
  const [r, setR] = useState<BillRewards | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => { void api<BillRewards>("/guest/rewards").then(setR).catch(() => undefined); }, [issued]);
  if (!r?.member || (r.rewards.length === 0 && !r.bill.reward_id)) return null;
  const run = async (fn: () => Promise<BillRewards>) => {
    setBusy(true); setProblem(null);
    try { setR(await fn()); onChanged(); } catch (e) { setProblem(e instanceof ApiError ? e.message : "That didn't work."); }
    setBusy(false);
  };
  return (
    <section className="mt-5 rounded-2xl border border-brand/30 p-4" aria-label="Use a reward">
      <p className="flex items-center gap-2 font-bold"><Gift size={17} className="text-brand" aria-hidden /> Use a reward</p>
      {!issued && !r.bill.reward_id && <p className="mt-1 text-sm text-ink-2">Get the final bill first, then choose a reward here.</p>}
      {problem && <Alert className="mt-2" tone="warn" title={problem} />}
      <ul className="mt-2 grid gap-2">
        {r.rewards.map((w) => (
          <li key={w.id} className="flex items-center justify-between gap-3">
            <span className="text-sm"><span className="block font-semibold">{w.title}</span><span className="text-xs text-ink-2">Use by {new Date(w.valid_until).toLocaleDateString("en-IN", { day: "numeric", month: "short" })}</span></span>
            {w.status === "reserved"
              ? <Button size="sm" variant="ghost" disabled={busy} onClick={() => void run(() => api<BillRewards>("/guest/rewards", { method: "DELETE" }))}>Take off</Button>
              : <Button size="sm" disabled={busy || !issued || !!r.bill.reward_id} onClick={() => void run(() => api<BillRewards>("/guest/rewards/apply", { body: { reward_id: w.id } }))} aria-label={`Use ${w.title}`}>Use</Button>}
          </li>
        ))}
      </ul>
    </section>
  );
}

function BillTab({ state, accept }: { state: GuestState; accept: (s: GuestState) => void }) {
  const { flash, busy, send } = useRequest(accept);
  const bill = state.bill;
  const [tipPct, setTipPct] = useState(0);
  const [people, setPeople] = useState(1);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const key = useRef(newKey());
  const asked = state.requests.find((r) => r.kind === "bill");

  const run = async (fn: () => Promise<void>) => {
    setWorking(true); setError(null);
    try { await fn(); } catch (e) { setError(e instanceof ApiError ? e.message : "That didn't work. Please try again."); } finally { setWorking(false); }
  };
  const getBill = () => run(async () => accept(await api<GuestState>("/guest/bill", { method: "POST" })));

  if (bill.lines.length === 0) return <div className="px-5"><h1 className="font-display text-2xl font-bold">Your bill</h1><p className="mt-8 text-center text-md text-ink-2">Your bill fills in as dishes are ordered.</p></div>;

  // Shares that always add up to what's left: earlier shares take the extra paise.
  const share = splitEqual(bill.balance_paise, people)[0] ?? 0;
  const tip = Math.round((share * tipPct) / 100);
  const pay = () => run(async () => {
    const r = await api<{ checkout_path: string }>("/guest/payments", {
      body: { amount_paise: share, tip_paise: tip, idempotency_key: key.current, label: people > 1 ? `Share of ${people}` : "" },
    });
    window.location.assign(r.checkout_path);
  });
  const paid = bill.status === "paid";

  return (
    <div className="px-5">
      <h1 className="font-display text-2xl font-bold">Your bill</h1>
      {paid && (
        <div className="mt-4 rounded-2xl bg-ok-soft p-4 text-center" role="status">
          <CircleCheck size={32} className="mx-auto text-ok" aria-hidden />
          <p className="mt-2 text-lg font-bold">Paid in full. Thank you!</p>
          <p className="text-sm text-ink-2">Invoice {bill.invoice_number}</p>
        </div>
      )}
      {paid && <div className="mt-4"><FeedbackForm path="/guest/feedback" /></div>}
      {bill.status === "issued" && <p className="mt-2 text-sm text-ink-2">Invoice {bill.invoice_number}</p>}
      <ul className="mt-4 space-y-2 text-md">
        {bill.lines.map((i, n) => <li key={n} className="flex justify-between gap-3"><span>{i.qty} × {i.name}</span><span className="tnum">{fmt(i.amount_paise)}</span></li>)}
      </ul>
      <dl className="mt-4 space-y-1.5 border-t pt-3 text-base text-ink-2">
        <div className="flex justify-between"><dt>Subtotal</dt><dd className="tnum">{fmt(bill.subtotal_paise)}</dd></div>
        {bill.discount_paise > 0 && <div className="flex justify-between"><dt>{bill.discount_reason.startsWith("Reward:") ? bill.discount_reason : "Discount"}</dt><dd className="tnum">−{fmt(bill.discount_paise)}</dd></div>}
        <div className="flex justify-between"><dt>Taxes</dt><dd className="tnum">{fmt(bill.tax_paise)}</dd></div>
        <div className="flex justify-between pt-1 text-lg font-extrabold text-ink"><dt>{bill.status === "open" ? "Total so far" : "Total"}</dt><dd className="tnum">{fmt(bill.total_paise)}</dd></div>
        {bill.paid_paise > 0 && !paid && <div className="flex justify-between"><dt>Paid so far</dt><dd className="tnum">{fmt(bill.paid_paise)}</dd></div>}
        {bill.paid_paise > 0 && !paid && <div className="flex justify-between text-md font-bold text-ink"><dt>Left to pay</dt><dd className="tnum">{fmt(bill.balance_paise)}</dd></div>}
      </dl>
      {error && <Alert className="mt-4" title="Not done">{error}</Alert>}
      {state.member_linked && bill.status !== "paid" && <UseReward issued={bill.status === "issued" && bill.paid_paise === 0 && bill.held_paise === 0} onChanged={() => void api<GuestState>("/guest/state").then(accept)} />}

      {bill.status === "open" && (
        <>
          <Button block size="xl" className="mt-6" disabled={working} onClick={() => void getBill()}>{working ? "One moment…" : bill.online ? "Finish and pay" : "Get the final bill"}</Button>
          <p className="mt-3 text-center text-sm text-ink-2">This closes your order. You can still ask staff to add more.</p>
        </>
      )}

      {bill.status === "issued" && bill.online && bill.balance_paise > 0 && (
        <>
          <fieldset className="mt-5">
            <legend className="mb-2 text-sm font-bold">Splitting the bill?</legend>
            <div className="flex items-center justify-between rounded-xl border p-2 pl-4">
              <span className="text-base">{people === 1 ? "One payment" : `${people} people · ${fmt(share)} each`}</span>
              <div role="group" aria-label="Number of people" className="flex h-10 items-center rounded-lg border text-brand">
                <button type="button" aria-label="Fewer people" disabled={people === 1} onClick={() => setPeople((n) => Math.max(1, n - 1))} className="grid h-10 w-10 place-items-center disabled:opacity-40">−</button>
                <span className="tnum min-w-5 text-center font-extrabold">{people}</span>
                <button type="button" aria-label="More people" onClick={() => setPeople((n) => Math.min(8, n + 1))} className="grid h-10 w-10 place-items-center">+</button>
              </div>
            </div>
            {people > 1 && <p className="mt-1.5 text-xs text-ink-2">Each person pays their share from their own phone. Shares always add up exactly.</p>}
          </fieldset>
          <fieldset className="mt-4">
            <legend className="mb-2 text-sm font-bold">Add a tip? It's optional and goes to the team.</legend>
            <div className="grid grid-cols-3 gap-2">
              {TIPS.map((p) => <button key={p} type="button" onClick={() => setTipPct(p)} aria-pressed={tipPct === p} className={cn("h-12 rounded-xl border text-md font-semibold", tipPct === p && "border-brand bg-brand-soft text-brand-strong")}>{p === 0 ? "No tip" : `${p}%`}</button>)}
            </div>
          </fieldset>
          <Button block size="xl" className="mt-6" disabled={working} onClick={() => void pay()}>{working ? "One moment…" : `Pay ${fmt(share + tip)}${people > 1 ? " (your share)" : ""}`}</Button>
          {bill.held_paise > 0 && <p className="mt-2 text-center text-sm text-ink-2" role="status">Someone at your table is paying {fmt(bill.held_paise)} right now.</p>}
        </>
      )}

      {bill.status !== "open" && !paid && (
        <>
          <Button block size="lg" variant="secondary" className="mt-3" disabled={busy || !!asked} onClick={() => void send("bill", "Bill")}>
            {asked ? (asked.status === "acked" ? "Someone is coming to your table" : "Staff have been asked") : "Pay at the table instead"}
          </Button>
          <p className="mt-2 text-center text-sm text-ink-2">Cash, card or UPI with a member of staff.</p>
        </>
      )}
      <p role="status" className={cn("mt-4 rounded-xl bg-ink px-4 py-3 text-sm font-medium text-surface", !flash && "hidden")}>{flash}</p>
    </div>
  );
}
