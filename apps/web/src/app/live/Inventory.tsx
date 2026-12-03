import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { ClipboardList, Pencil, Plus, Trash2, Truck, X } from "lucide-react";
import { cn } from "@/lib/cn";
import { fmt } from "@/lib/money";
import { Alert, Badge, Button, Field, Input, Segmented, Select, Spinner, type Tone } from "@/ui";
import { api, ApiError, type Ingredient, type InventoryData, type StockUnit, type Supplier } from "../api";
import { confirmAsk } from "../components/Confirm";
import { Dialog } from "../components/Dialog";
import { Loading, Page, Panel } from "../components/Page";
import { toast } from "../toast";
import { useApi } from "../useApi";
import { useForm } from "../useForm";

type Tab = "stock" | "recipes" | "history" | "suppliers";
type MoveKind = "purchase" | "wastage" | "count";

const STATE: Record<Ingredient["state"], { label: string; tone: Tone }> = {
  ok: { label: "In stock", tone: "ok" }, low: { label: "Running low", tone: "warn" }, out: { label: "Out", tone: "crit" }, recount: { label: "Needs a count", tone: "crit" },
};
const KIND: Record<string, string> = { purchase: "Delivery", usage: "Used by an order", return: "Order cancelled", wastage: "Waste", count: "Count" };
const BIG: Record<StockUnit, { unit: string; per: number } | null> = { g: { unit: "kg", per: 1000 }, ml: { unit: "L", per: 1000 }, pc: null };
const UNIT_NAME: Record<StockUnit, string> = { g: "By weight (g, kg)", ml: "By volume (ml, L)", pc: "By count (pieces)" };

/** Stock is kept in grams, millilitres and pieces. People read kilograms and litres. */
export function qty(q: number, unit: StockUnit): string {
  const big = BIG[unit];
  const n = (v: number) => String(Math.round(v * 1000) / 1000);
  if (!big) return `${n(q)} ${Math.abs(q) === 1 ? "piece" : "pieces"}`;
  return Math.abs(q) >= big.per ? `${n(q / big.per)} ${big.unit}` : `${n(q)} ${unit}`;
}

/** A number plus the unit it is typed in. Reports the amount in the base unit, or null when it isn't a number. */
function QtyInput({ id, unit, value, onChange, invalid, describedBy }: { id?: string; unit: StockUnit; value: string; onChange: (text: string, base: string | null) => void; invalid?: boolean; describedBy?: string }) {
  const big = BIG[unit];
  const [inBig, setInBig] = useState(false);
  const toBase = (t: string, bigUnit: boolean) => { const v = Number(t); return t.trim() === "" || !Number.isFinite(v) || v < 0 ? null : String(Math.round(v * (bigUnit && big ? big.per : 1) * 1000) / 1000); };
  return (
    <div className="flex gap-2">
      <Input id={id} inputMode="decimal" className="tnum min-w-0 flex-1" value={value} aria-invalid={invalid} aria-describedby={describedBy} onChange={(e) => onChange(e.target.value, toBase(e.target.value, inBig))} />
      {big ? (
        <Select aria-label="Unit" className="!w-24" value={inBig ? "big" : "base"} onChange={(e) => { const b = e.target.value === "big"; setInBig(b); onChange(value, toBase(value, b)); }}>
          <option value="base">{unit}</option><option value="big">{big.unit}</option>
        </Select>
      ) : <span className="grid h-11 place-items-center px-2 text-sm text-ink-2">pieces</span>}
    </div>
  );
}

/** Inventory: what is on the shelf, what each dish uses, and every change to stock. */
export function Inventory() {
  const r = useApi<InventoryData>("/inventory");
  const [data, setData] = useState<InventoryData | null>(null);
  useEffect(() => { if (r.data) setData(r.data); }, [r.data]);
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as Tab) || "stock";
  const [modal, setModal] = useState<null | { add: true } | { edit: Ingredient } | { move: Ingredient; kind: MoveKind } | { recipe: string } | { supplier: Supplier | null }>(null);
  if (!data) return <Page title="Inventory"><Loading error={r.error} /></Page>;

  const done = (d: InventoryData, msg?: string) => { setData(d); setModal(null); if (msg) toast(msg); };
  const call = async (path: string, method: string, msg: string) => {
    try { done(await api<InventoryData>(path, { method }), msg); } catch (e) { toast(e instanceof ApiError ? e.message : "That didn't work. Try again.", "crit"); }
  };
  const byId = new Map(data.ingredients.map((i) => [i.id, i]));
  const alerts = data.ingredients.filter((i) => i.state !== "ok");
  const off = data.dishes.filter((d) => d.stock_out);

  return (
    <Page title="Inventory" sub="What's on the shelf, what each dish uses, and every change."
      action={<Segmented label="Inventory section" value={tab} onChange={(t) => setParams(t === "stock" ? {} : { tab: t }, { replace: true })}
        options={[{ value: "stock", label: "Stock" }, { value: "recipes", label: "Recipes" }, { value: "history", label: "History" }, { value: "suppliers", label: "Suppliers" }]} />}>

      {tab === "stock" && (
        <>
          {off.length > 0 && <Alert className="mb-5" tone="warn" title={`Off the menu until restocked: ${off.map((d) => d.name).join(", ")}`}>Guests see these as sold out. They come back by themselves when a delivery or a count shows enough stock.</Alert>}
          <Panel title="Stock" sub={data.ingredients.length ? `${data.ingredients.length} tracked. ${alerts.length ? `${alerts.length} ${alerts.length === 1 ? "needs" : "need"} attention.` : "All in stock."}` : undefined} className="[&>div]:p-0"
            footer={data.can_manage ? <Button icon={<Plus size={18} aria-hidden />} onClick={() => setModal({ add: true })}>Add ingredient</Button> : undefined}>
            {data.ingredients.length === 0 ? (
              <div className="mx-auto max-w-md px-5 py-10 text-center">
                <span className="mx-auto grid h-14 w-14 place-items-center rounded-2xl bg-brand-soft text-brand"><ClipboardList size={26} aria-hidden /></span>
                <h2 className="mt-4 text-lg font-bold">Nothing tracked yet</h2>
                <p className="mt-1 text-md text-ink-2">Add the ingredients that run out on you, then tell each dish how much it uses. Orders take stock off by themselves, and a dish goes off the menu when it can't be made.</p>
              </div>
            ) : (
              <ul className="divide-y" aria-label="Ingredients">
                {data.ingredients.map((i) => (
                  <li key={i.id} aria-label={i.name} className="grid gap-x-4 gap-y-3 px-5 py-4 md:grid-cols-[minmax(0,1fr)_auto] md:items-center">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                        <h3 className="truncate text-md font-bold">{i.name}</h3>
                        <Badge tone={STATE[i.state].tone} className={STATE[i.state].tone === "ok" ? "!text-ink" : STATE[i.state].tone === "warn" ? "!text-ink" : ""}>{STATE[i.state].label}</Badge>
                      </div>
                      <p className="mt-1 text-sm text-ink-2">
                        <span className={cn("tnum text-lg font-extrabold tracking-tight", i.state === "ok" ? "text-ink" : i.state === "low" ? "text-ink" : "text-crit")}>{qty(i.on_hand, i.unit)}</span>
                        <span> on hand{i.reorder_at > 0 && ` · warns at ${qty(i.reorder_at, i.unit)}`}</span>
                      </p>
                      <p className="text-sm text-ink-2">Last 7 days: {qty(i.used_7d, i.unit)} used{i.wasted_7d > 0 && `, ${qty(i.wasted_7d, i.unit)} wasted`}{i.state === "recount" && ". More was used than the count showed, so the count was off."}</p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Button size="sm" variant="secondary" icon={<Truck size={15} aria-hidden />} onClick={() => setModal({ move: i, kind: "purchase" })} aria-label={`Delivery of ${i.name}`}>Delivery</Button>
                      <Button size="sm" variant="secondary" onClick={() => setModal({ move: i, kind: "wastage" })} aria-label={`Waste of ${i.name}`}>Waste</Button>
                      <Button size="sm" variant={i.state === "recount" ? "primary" : "secondary"} onClick={() => setModal({ move: i, kind: "count" })} aria-label={`Count ${i.name}`}>Count</Button>
                      {data.can_manage && <button aria-label={`Edit ${i.name}`} onClick={() => setModal({ edit: i })} className="grid h-9 w-9 place-items-center rounded-md text-ink-2 hover:bg-surface-3 hover:text-ink"><Pencil size={16} /></button>}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </>
      )}

      {tab === "recipes" && (
        <Panel title="What each dish uses" sub="For one serving. A dish with no recipe isn't tracked and never goes out of stock by itself." className="[&>div]:p-0">
          {data.dishes.length === 0 ? <p className="p-5 text-md text-ink-2">Add dishes in Menu first.</p> : (
            <ul className="divide-y" aria-label="Dishes">
              {data.dishes.map((d) => {
                const lines = (data.recipes[d.id] ?? []).filter((l) => byId.has(l.ingredient_id));
                return (
                  <li key={d.id} aria-label={d.name} className="flex flex-wrap items-center gap-3 px-5 py-3.5">
                    <div className="min-w-0 flex-1">
                      <p className="flex flex-wrap items-center gap-2 text-md font-bold">{d.name}{d.stock_out && <Badge tone="crit">Out of stock</Badge>}{!d.available && <Badge tone="neutral">Marked sold out</Badge>}</p>
                      <p className="text-sm text-ink-2">{d.category} · {lines.length ? lines.map((l) => `${qty(l.qty, byId.get(l.ingredient_id)!.unit)} ${byId.get(l.ingredient_id)!.name}`).join(", ") : "No recipe"}</p>
                    </div>
                    {data.can_manage && <Button size="sm" variant="secondary" disabled={data.ingredients.length === 0} onClick={() => setModal({ recipe: d.id })} aria-label={`Recipe for ${d.name}`}>{lines.length ? "Edit recipe" : "Add recipe"}</Button>}
                  </li>
                );
              })}
            </ul>
          )}
        </Panel>
      )}

      {tab === "history" && (
        <Panel title="Stock history" sub="The latest 80 changes, newest first. Nothing here can be edited: a wrong entry is corrected with a count." className="[&>div]:p-0">
          {data.movements.length === 0 ? <p className="p-5 text-md text-ink-2">No changes yet.</p> : (
            <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Stock history">
              <table className="w-full min-w-[640px] text-base">
                <thead className="text-left text-xs font-bold uppercase tracking-wide text-ink-2">
                  <tr><th className="px-5 py-3 font-bold">When</th><th className="py-3 font-bold">Ingredient</th><th className="py-3 font-bold">What</th><th className="py-3 text-right font-bold">Change</th><th className="px-5 py-3 text-right font-bold">Left after</th></tr>
                </thead>
                <tbody className="divide-y">
                  {data.movements.map((m) => (
                    <tr key={m.id} className="align-top">
                      <td className="tnum whitespace-nowrap px-5 py-2.5 text-sm text-ink-2">{new Date(m.created_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}</td>
                      <td className="py-2.5 font-semibold">{m.ingredient}</td>
                      <td className="py-2.5 pr-3 text-sm"><span className="font-semibold">{KIND[m.kind]}</span>
                        <span className="block text-ink-2">{[m.note, m.supplier && `from ${m.supplier}`, m.cost_paise != null && fmt(m.cost_paise), m.by_name && `by ${m.by_name}`].filter(Boolean).join(" · ")}</span></td>
                      <td className={cn("tnum whitespace-nowrap py-2.5 text-right font-semibold", m.delta < 0 ? "text-ink" : "text-ok")}>{m.delta > 0 ? "+" : m.delta < 0 ? "−" : ""}{qty(Math.abs(m.delta), m.unit)}</td>
                      <td className="tnum whitespace-nowrap px-5 py-2.5 text-right">{qty(m.balance_after, m.unit)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      )}

      {tab === "suppliers" && (
        <Panel title="Suppliers" sub="Who you buy from. Pick one when recording a delivery." className="[&>div]:p-0"
          footer={data.can_manage ? <Button icon={<Plus size={18} aria-hidden />} onClick={() => setModal({ supplier: null })}>Add supplier</Button> : undefined}>
          {data.suppliers.length === 0 ? <p className="p-5 text-md text-ink-2">No suppliers yet.</p> : (
            <ul className="divide-y" aria-label="Suppliers">
              {data.suppliers.map((s) => (
                <li key={s.id} className="flex items-center gap-3 px-5 py-3.5">
                  <div className="min-w-0 flex-1"><p className="truncate text-md font-bold">{s.name}</p><p className="truncate text-sm text-ink-2">{[s.phone, s.note].filter(Boolean).join(" · ") || "No details"}</p></div>
                  {data.can_manage && <>
                    <button aria-label={`Edit ${s.name}`} onClick={() => setModal({ supplier: s })} className="grid h-9 w-9 place-items-center rounded-md text-ink-2 hover:bg-surface-3 hover:text-ink"><Pencil size={16} /></button>
                    <button aria-label={`Remove ${s.name}`} className="grid h-9 w-9 place-items-center rounded-md text-ink-2 hover:bg-surface-3 hover:text-crit"
                      onClick={async () => { if (await confirmAsk({ title: `Remove ${s.name}?`, body: "Past deliveries keep their record.", cta: "Remove supplier", danger: true })) await call(`/inventory/suppliers/${s.id}`, "DELETE", "Supplier removed"); }}><Trash2 size={16} /></button>
                  </>}
                </li>
              ))}
            </ul>
          )}
        </Panel>
      )}

      {modal && "add" in modal && <IngredientDialog data={data} ingredient={null} onClose={() => setModal(null)} onSaved={(d) => done(d, "Ingredient added")} onRemove={() => undefined} />}
      {modal && "edit" in modal && <IngredientDialog data={data} ingredient={modal.edit} onClose={() => setModal(null)} onSaved={(d) => done(d, "Saved")}
        onRemove={async () => { if (await confirmAsk({ title: `Stop tracking ${modal.edit.name}?`, body: "It comes off every recipe, and dishes that were out of stock because of it go back on the menu. Its history is kept.", cta: "Stop tracking", danger: true })) await call(`/inventory/ingredients/${modal.edit.id}`, "DELETE", "No longer tracked"); }} />}
      {modal && "move" in modal && <MoveDialog data={data} ingredient={modal.move} kind={modal.kind} onClose={() => setModal(null)} onSaved={(d) => done(d, { purchase: "Delivery recorded", wastage: "Waste recorded", count: "Count saved" }[modal.kind])} />}
      {modal && "recipe" in modal && <RecipeDialog data={data} dishId={modal.recipe} onClose={() => setModal(null)} onSaved={(d) => done(d, "Recipe saved")} />}
      {modal && "supplier" in modal && <SupplierDialog supplier={modal.supplier} onClose={() => setModal(null)} onSaved={(d) => done(d, "Supplier saved")} />}
    </Page>
  );
}

type Saved = (d: InventoryData) => void;

function IngredientDialog({ data, ingredient, onClose, onSaved, onRemove }: { data: InventoryData; ingredient: Ingredient | null; onClose: () => void; onSaved: Saved; onRemove: () => void }) {
  const f = useForm({ name: ingredient?.name ?? "", unit: (ingredient?.unit ?? "g") as StockUnit, reorder: ingredient ? String(ingredient.reorder_at) : "", reorderBase: ingredient ? String(ingredient.reorder_at) : ("0" as string | null),
    opening: "", openingBase: "0" as string | null, auto: ingredient?.auto_sold_out ?? true, supplier_id: ingredient?.supplier_id ?? "" });
  const v = f.values;
  const submit = f.submit(async () => {
    const common = { name: v.name.trim(), reorder_at: v.reorderBase ?? "0", auto_sold_out: v.auto };
    onSaved(ingredient
      ? await api<InventoryData>(`/inventory/ingredients/${ingredient.id}`, { method: "PATCH", body: { ...common, ...(v.supplier_id ? { supplier_id: v.supplier_id } : { clear_supplier: true }) } })
      : await api<InventoryData>("/inventory/ingredients", { body: { ...common, unit: v.unit, opening: v.openingBase ?? "0", supplier_id: v.supplier_id || null } }));
  }, () => ({
    name: v.name.trim() ? undefined : "Give it a name the kitchen uses.",
    reorder: v.reorder.trim() && v.reorderBase === null ? "Enter a number." : undefined,
    opening: v.opening.trim() && v.openingBase === null ? "Enter a number." : undefined,
  }));
  return (
    <Dialog open onClose={onClose} title={ingredient ? `Edit ${ingredient.name}` : "Add an ingredient"} wide
      footer={<>{ingredient && <Button variant="secondary" className="mr-auto" icon={<Trash2 size={16} aria-hidden />} onClick={onRemove}>Stop tracking</Button>}
        <Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="ingredient-form" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>{ingredient ? "Save" : "Add ingredient"}</Button></>}>
      <form id="ingredient-form" onSubmit={submit} noValidate className="grid gap-4">
        {f.formError && !f.errors.name && <Alert title={f.formError} />}
        <Field label="Name" name="name" error={f.errors.name} hint="For example: Paneer, Basmati rice, Cooking oil.">
          {(p) => <Input {...p} data-autofocus maxLength={80} value={v.name} onChange={(e) => f.set("name", e.target.value)} />}
        </Field>
        {!ingredient && (
          <Field label="Measured" name="unit" hint="This can't be changed later.">
            {(p) => <Select {...p} value={v.unit} onChange={(e) => f.set("unit", e.target.value as StockUnit)}>{(Object.keys(UNIT_NAME) as StockUnit[]).map((u) => <option key={u} value={u}>{UNIT_NAME[u]}</option>)}</Select>}
          </Field>
        )}
        <div className="grid gap-4 md:grid-cols-2">
          {!ingredient && (
            <Field label="On the shelf now" optional name="opening" error={f.errors.opening}>
              {(p) => <QtyInput id={p.id} key={v.unit} unit={v.unit} value={v.opening} invalid={!!f.errors.opening} describedBy={p["aria-describedby"]} onChange={(t, b) => { f.set("opening", t); f.set("openingBase", t.trim() ? b : "0"); }} />}
            </Field>
          )}
          <Field label="Warn me when it drops to" optional name="reorder" error={f.errors.reorder}>
            {(p) => <QtyInput id={p.id} key={v.unit} unit={v.unit} value={v.reorder} invalid={!!f.errors.reorder} describedBy={p["aria-describedby"]} onChange={(t, b) => { f.set("reorder", t); f.set("reorderBase", t.trim() ? b : "0"); }} />}
          </Field>
        </div>
        {data.suppliers.length > 0 && (
          <Field label="Usual supplier" optional name="supplier_id">
            {(p) => <Select {...p} value={v.supplier_id} onChange={(e) => f.set("supplier_id", e.target.value)}><option value="">Not set</option>{data.suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</Select>}
          </Field>
        )}
        <label className="flex cursor-pointer items-start gap-3 rounded-lg border p-3 has-[:checked]:border-brand has-[:checked]:bg-brand-soft">
          <input type="checkbox" className="mt-0.5 h-5 w-5 accent-[hsl(var(--brand))]" checked={v.auto} onChange={(e) => f.set("auto", e.target.checked)} />
          <span><span className="block text-sm font-bold text-ink">Take dishes off the menu when this runs out</span><span className="block text-sm text-ink-2">A dish shows as sold out when there isn't enough for one serving, and comes back when there is.</span></span>
        </label>
      </form>
    </Dialog>
  );
}

function MoveDialog({ data, ingredient, kind, onClose, onSaved }: { data: InventoryData; ingredient: Ingredient; kind: MoveKind; onClose: () => void; onSaved: Saved }) {
  const f = useForm({ qty: "", base: null as string | null, note: "", supplier_id: ingredient.supplier_id ?? "", cost: "" });
  const v = f.values;
  const COPY = {
    purchase: { title: `Delivery of ${ingredient.name}`, label: "How much arrived?", cta: "Record delivery" },
    wastage: { title: `Waste of ${ingredient.name}`, label: "How much was lost?", cta: "Record waste" },
    count: { title: `Count ${ingredient.name}`, label: "How much is on the shelf right now?", cta: "Save count" },
  }[kind];
  const cost = v.cost.trim() === "" ? null : Math.round(Number(v.cost) * 100);
  const submit = f.submit(async () => {
    onSaved(await api<InventoryData>(`/inventory/ingredients/${ingredient.id}/movements`, { body: { kind, qty: v.base, note: v.note.trim(),
      ...(kind === "purchase" ? { supplier_id: v.supplier_id || null, cost_paise: cost } : {}) } }));
  }, () => ({
    qty: v.base === null || (kind !== "count" && Number(v.base) === 0) ? "Enter how much." : undefined,
    note: kind === "wastage" && v.note.trim().length < 2 ? "Say briefly what happened." : undefined,
    cost: cost !== null && (!Number.isFinite(cost) || cost < 0) ? "Enter an amount in rupees." : undefined,
  }));
  const after = v.base === null ? null : kind === "purchase" ? ingredient.on_hand + Number(v.base) : kind === "wastage" ? ingredient.on_hand - Number(v.base) : Number(v.base);
  return (
    <Dialog open onClose={onClose} title={COPY.title}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="move-form" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>{COPY.cta}</Button></>}>
      <form id="move-form" onSubmit={submit} noValidate className="grid gap-4">
        {f.formError && <Alert title={f.formError} />}
        <p className="text-md text-ink-2">The records say <b className="text-ink">{qty(ingredient.on_hand, ingredient.unit)}</b> on hand.{kind === "count" && " Counting replaces that figure with what you find."}</p>
        <Field label={COPY.label} name="qty" error={f.errors.qty}>
          {(p) => <QtyInput id={p.id} unit={ingredient.unit} value={v.qty} invalid={!!f.errors.qty} describedBy={p["aria-describedby"]} onChange={(t, b) => { f.set("qty", t); f.set("base", b); }} />}
        </Field>
        {kind === "purchase" && (
          <div className="grid gap-4 md:grid-cols-2">
            {data.suppliers.length > 0 && (
              <Field label="Supplier" optional name="supplier_id">
                {(p) => <Select {...p} value={v.supplier_id} onChange={(e) => f.set("supplier_id", e.target.value)}><option value="">Not set</option>{data.suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</Select>}
              </Field>
            )}
            <Field label="What it cost (₹)" optional name="cost" error={f.errors.cost}>
              {(p) => <Input {...p} inputMode="decimal" className="tnum" value={v.cost} onChange={(e) => f.set("cost", e.target.value)} />}
            </Field>
          </div>
        )}
        <Field label={kind === "wastage" ? "What happened?" : "Note"} optional={kind !== "wastage"} name="note" error={f.errors.note} hint={kind === "wastage" ? "For example: spoiled, dropped, burnt." : undefined}>
          {(p) => <Input {...p} maxLength={200} value={v.note} onChange={(e) => f.set("note", e.target.value)} />}
        </Field>
        {after !== null && <p className="rounded-lg bg-surface-2 px-4 py-3 text-md" aria-live="polite">After this: <b>{qty(after, ingredient.unit)}</b> on hand.</p>}
      </form>
    </Dialog>
  );
}

function RecipeDialog({ data, dishId, onClose, onSaved }: { data: InventoryData; dishId: string; onClose: () => void; onSaved: Saved }) {
  const dish = data.dishes.find((d) => d.id === dishId)!;
  const known = new Map(data.ingredients.map((i) => [i.id, i]));
  const [rows, setRows] = useState(() => (data.recipes[dishId] ?? []).filter((l) => known.has(l.ingredient_id)).map((l) => ({ ingredient_id: l.ingredient_id, text: String(l.qty), base: String(l.qty) as string | null })));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const unused = data.ingredients.filter((i) => !rows.some((r) => r.ingredient_id === i.id));
  const save = async () => {
    if (rows.some((r) => r.base === null || Number(r.base) <= 0)) { setError("Enter how much of each ingredient one serving uses."); return; }
    setBusy(true);
    try { onSaved(await api<InventoryData>(`/inventory/recipes/${dishId}`, { method: "PUT", body: { lines: rows.map((r) => ({ ingredient_id: r.ingredient_id, qty: r.base })) } })); } catch (e) {
      setError(e instanceof ApiError ? e.message : "That didn't save. Try again."); setBusy(false);
    }
  };
  return (
    <Dialog open onClose={onClose} title={`Recipe for ${dish.name}`} wide
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button disabled={busy} icon={busy ? <Spinner /> : undefined} onClick={() => void save()}>Save recipe</Button></>}>
      {error && <Alert className="mb-4" title={error} />}
      <p className="text-md text-ink-2">What one serving uses. Each order takes this much off the shelf.</p>
      {rows.length === 0 ? <p className="mt-4 rounded-lg bg-surface-2 px-4 py-3 text-md text-ink-2">No ingredients yet, so this dish isn't tracked.</p> : (
        <ul className="mt-4 grid gap-3" aria-label="Recipe">
          {rows.map((r, n) => {
            const ing = known.get(r.ingredient_id)!;
            return (
              <li key={r.ingredient_id} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-2 rounded-lg border p-3 sm:grid-cols-[minmax(0,1fr)_240px_auto]">
                <label htmlFor={`recipe-${n}`} className="truncate text-md font-bold">{ing.name}</label>
                <div className="col-span-2 row-start-2 sm:col-span-1 sm:row-start-auto"><QtyInput id={`recipe-${n}`} unit={ing.unit} value={r.text} onChange={(t, b) => { setError(null); setRows((rs) => rs.map((x, i) => (i === n ? { ...x, text: t, base: b } : x))); }} /></div>
                <button type="button" aria-label={`Take ${ing.name} off the recipe`} className="grid h-9 w-9 place-items-center rounded-md text-ink-2 hover:bg-surface-3 hover:text-crit" onClick={() => setRows((rs) => rs.filter((_, i) => i !== n))}><X size={16} /></button>
              </li>
            );
          })}
        </ul>
      )}
      {unused.length > 0 && (
        <div className="mt-4">
          <Field label="Add an ingredient" name="recipe-add">
            {(p) => <Select {...p} value="" onChange={(e) => { if (e.target.value) setRows((rs) => [...rs, { ingredient_id: e.target.value, text: "", base: null }]); }}>
              <option value="">Choose…</option>{unused.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}</Select>}
          </Field>
        </div>
      )}
    </Dialog>
  );
}

function SupplierDialog({ supplier, onClose, onSaved }: { supplier: Supplier | null; onClose: () => void; onSaved: Saved }) {
  const f = useForm({ name: supplier?.name ?? "", phone: supplier?.phone ?? "", note: supplier?.note ?? "" });
  const submit = f.submit(async (v) => {
    const body = { name: v.name.trim(), phone: v.phone.trim(), note: v.note.trim() };
    onSaved(supplier ? await api<InventoryData>(`/inventory/suppliers/${supplier.id}`, { method: "PATCH", body }) : await api<InventoryData>("/inventory/suppliers", { body }));
  }, (v) => ({ name: v.name.trim() ? undefined : "Enter the supplier's name." }));
  return (
    <Dialog open onClose={onClose} title={supplier ? `Edit ${supplier.name}` : "Add a supplier"}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="supplier-form" disabled={f.busy}>{supplier ? "Save" : "Add supplier"}</Button></>}>
      <form id="supplier-form" onSubmit={submit} noValidate className="grid gap-4">
        {f.formError && !f.errors.name && <Alert title={f.formError} />}
        <Field label="Name" name="name" error={f.errors.name}>{(p) => <Input {...p} data-autofocus maxLength={80} value={f.values.name} onChange={(e) => f.set("name", e.target.value)} />}</Field>
        <Field label="Phone" optional name="phone">{(p) => <Input {...p} inputMode="tel" maxLength={30} value={f.values.phone} onChange={(e) => f.set("phone", e.target.value)} />}</Field>
        <Field label="Note" optional name="note" hint="For example: delivers Tuesday and Friday.">{(p) => <Input {...p} maxLength={200} value={f.values.note} onChange={(e) => f.set("note", e.target.value)} />}</Field>
      </form>
    </Dialog>
  );
}
