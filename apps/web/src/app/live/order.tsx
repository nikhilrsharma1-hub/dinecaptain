import { useEffect, useState } from "react";
import { Minus, Plus, X } from "lucide-react";
import { cn } from "@/lib/cn";
import { fmt } from "@/lib/money";
import { Button } from "@/ui";
import type { LiveMenu, LiveMenuItem, TaskKind } from "../api";
import { Dialog } from "../components/Dialog";
import { DietMark } from "../components/DietMark";

/** One line in a basket that hasn't been sent yet. */
export interface CartLine { key: string; item_id: string; qty: number; option_ids: string[]; note: string }

export const TASK_LABEL: Record<TaskKind, string> = {
  greet: "Guests seated, not greeted",
  call_waiter: "Call waiter", water: "Water", bill: "Bill requested", serve: "Food ready to serve", clean: "Reset table", other: "Guest request",
};
export const ITEM_STATUS = { queued: "Received", preparing: "Preparing", ready: "Ready", served: "Served", cancelled: "Cancelled" } as const;

export const findItem = (menu: LiveMenu | null, id: string) => menu?.categories.flatMap((c) => c.items).find((i) => i.id === id);
export const unitPrice = (item: LiveMenuItem, optionIds: string[]) =>
  item.price_paise + item.modifier_groups.flatMap((g) => g.options).filter((o) => optionIds.includes(o.id)).reduce((a, o) => a + o.price_delta_paise, 0);
export const optionNames = (item: LiveMenuItem, optionIds: string[]) =>
  item.modifier_groups.flatMap((g) => g.options).filter((o) => optionIds.includes(o.id)).map((o) => o.name);
export const cartTotal = (menu: LiveMenu | null, cart: CartLine[]) =>
  cart.reduce((a, l) => { const it = findItem(menu, l.item_id); return a + (it ? unitPrice(it, l.option_ids) * l.qty : 0); }, 0);
export const cartCount = (cart: CartLine[]) => cart.reduce((a, l) => a + l.qty, 0);
export const needsChoice = (item: LiveMenuItem) => item.modifier_groups.length > 0;

/** Add to a basket, merging with an identical line. */
export function addLine(cart: CartLine[], line: Omit<CartLine, "key">): CartLine[] {
  const same = cart.find((l) => l.item_id === line.item_id && l.note === line.note && l.option_ids.join() === line.option_ids.join());
  if (same) return cart.map((l) => (l === same ? { ...l, qty: Math.min(20, l.qty + line.qty) } : l));
  return [...cart, { ...line, key: `${line.item_id}-${Date.now()}-${cart.length}` }];
}
export const setQty = (cart: CartLine[], key: string, qty: number) =>
  qty <= 0 ? cart.filter((l) => l.key !== key) : cart.map((l) => (l.key === key ? { ...l, qty: Math.min(20, qty) } : l));

export function Stepper({ qty, onChange, solid, label }: { qty: number; onChange: (n: number) => void; solid?: boolean; label: string }) {
  return (
    <div role="group" aria-label={`Quantity of ${label}`} className={cn("flex h-10 items-center rounded-lg shadow-card", solid ? "bg-brand text-brand-ink" : "border bg-surface text-brand")}>
      <button type="button" aria-label={qty === 1 ? `Remove ${label}` : `One less ${label}`} onClick={() => onChange(qty - 1)} className="grid h-10 w-10 place-items-center">
        {qty === 1 ? <X size={15} aria-hidden /> : <Minus size={15} strokeWidth={3} aria-hidden />}
      </button>
      <span className="tnum min-w-5 text-center text-base font-extrabold" aria-live="polite">{qty}</span>
      <button type="button" aria-label={`One more ${label}`} onClick={() => onChange(qty + 1)} className="grid h-10 w-10 place-items-center"><Plus size={15} strokeWidth={3} aria-hidden /></button>
    </div>
  );
}

/** Pick options, quantity and a note for one dish. */
export function ItemSheet({ item, onClose, onAdd }: { item: LiveMenuItem | null; onClose: () => void; onAdd: (l: Omit<CartLine, "key">) => void }) {
  const [picked, setPicked] = useState<Record<string, string[]>>({});
  const [qty, setQ] = useState(1);
  const [note, setNote] = useState("");
  useEffect(() => { setPicked({}); setQ(1); setNote(""); }, [item?.id]);
  if (!item) return null;
  const chosen = Object.values(picked).flat();
  const missing = item.modifier_groups.find((g) => (picked[g.id]?.length ?? 0) < g.min_select);
  const toggle = (gid: string, oid: string, single: boolean, max: number, required: boolean) =>
    setPicked((p) => {
      const cur = p[gid] ?? [];
      if (single) return { ...p, [gid]: cur.includes(oid) && !required ? [] : [oid] };
      if (cur.includes(oid)) return { ...p, [gid]: cur.filter((x) => x !== oid) };
      return cur.length >= max ? p : { ...p, [gid]: [...cur, oid] };
    });
  return (
    <Dialog open onClose={onClose} title={item.name}
      footer={
        <div className="flex w-full items-center gap-3">
          <Stepper qty={qty} onChange={(n) => setQ(Math.max(1, Math.min(20, n)))} label={item.name} />
          <Button block size="lg" disabled={!!missing} onClick={() => onAdd({ item_id: item.id, qty, option_ids: chosen, note: note.trim() })}>
            {missing ? `Choose ${missing.name.toLowerCase()}` : `Add · ${fmt(unitPrice(item, chosen) * qty)}`}
          </Button>
        </div>
      }>
      <div className="flex items-center gap-2 text-sm text-ink-2"><DietMark diet={item.diet} /><span className="tnum font-semibold text-ink">{fmt(item.price_paise)}</span></div>
      {item.description && <p className="mt-2 text-md text-ink-2">{item.description}</p>}
      {item.allergens.length > 0 && <p className="mt-3 rounded-lg bg-warn-soft px-3 py-2 text-sm font-medium text-ink">Contains {item.allergens.join(", ")}.</p>}
      {item.modifier_groups.map((g) => {
        const single = g.max_select === 1;
        const count = picked[g.id]?.length ?? 0;
        return (
          <fieldset key={g.id} className="mt-5">
            <legend className="mb-2 flex w-full items-center justify-between gap-3 text-md font-bold">
              {g.name}
              <span className={cn("text-xs font-semibold", g.min_select > 0 ? "text-brand" : "text-ink-2")}>
                {g.min_select > 0 ? (single ? "Required" : `Choose ${g.min_select === g.max_select ? g.min_select : `${g.min_select} to ${g.max_select}`}`) : single ? "Optional" : `Up to ${g.max_select}`}
              </span>
            </legend>
            <div className="divide-y rounded-xl border">
              {g.options.map((o) => {
                const on = !!picked[g.id]?.includes(o.id);
                return (
                  <label key={o.id} className={cn("flex min-h-12 cursor-pointer items-center gap-3 px-3 py-2.5", !on && !single && count >= g.max_select && "text-ink-3")}>
                    <input type={single && g.min_select > 0 ? "radio" : "checkbox"} name={g.id} checked={on} onChange={() => toggle(g.id, o.id, single, g.max_select, g.min_select > 0)}
                      disabled={!on && !single && count >= g.max_select} className="h-5 w-5 accent-[hsl(var(--brand))]" />
                    <span className="flex-1 text-md font-medium">{o.name}</span>
                    {o.price_delta_paise > 0 && <span className="tnum text-sm text-ink-2">+{fmt(o.price_delta_paise)}</span>}
                  </label>
                );
              })}
            </div>
          </fieldset>
        );
      })}
      <label className="mt-5 block">
        <span className="mb-2 block text-md font-bold">Note for the kitchen <span className="text-sm font-medium text-ink-2">(optional)</span></span>
        <input value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} placeholder="e.g. less spicy, no onion"
          className="h-12 w-full rounded-xl border bg-surface px-3 text-md outline-none focus:border-brand" />
      </label>
    </Dialog>
  );
}
