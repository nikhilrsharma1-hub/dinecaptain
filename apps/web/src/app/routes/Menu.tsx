import { useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { ArrowDown, ArrowUp, ChefHat, CloudUpload, FileSpreadsheet, Pencil, Plus, Trash2, UtensilsCrossed, X } from "lucide-react";
import { cn } from "@/lib/cn";
import { IMAGE_TYPES, prepareImage } from "@/lib/image";
import { fmt } from "@/lib/money";
import { Alert, Badge, Button, Field, Input, Segmented, Select, Spinner } from "@/ui";
import { ALLERGENS, api, ApiError, type Diet, type Menu as MenuData, type MenuCategory, type MenuItem, type ModifierGroup, type Station } from "../api";
import { confirmAsk } from "../components/Confirm";
import { Dialog } from "../components/Dialog";
import { DIET_LABEL, DietMark } from "../components/DietMark";
import { Loading, Page, Panel } from "../components/Page";
import { StepBanner } from "../components/StepBanner";
import { useSession } from "../session";
import { toast } from "../toast";
import { useApi } from "../useApi";
import { useForm } from "../useForm";
import { NameDialog } from "./Floor";

/** "320" or "320.50" → paise, without floating point. Returns null if it isn't a valid amount. */
export function toPaise(s: string): number | null {
  const m = /^\s*(\d{1,7})(?:\.(\d{1,2}))?\s*$/.exec(s.replace(/[₹,]/g, ""));
  return m ? Number(m[1]) * 100 + Number((m[2] ?? "").padEnd(2, "0")) : null;
}
const fromPaise = (p: number) => (p % 100 === 0 ? String(p / 100) : (p / 100).toFixed(2));
const ago = (iso: string) => new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

export function Menu() {
  const me = useSession((s) => s.me)!;
  const canEdit = me.active!.role === "owner" || me.active!.role === "manager";
  const menu = useApi<MenuData>("/menu");
  const stations = useApi<Station[]>("/stations");
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "stations" ? "stations" : "dishes";
  const [catId, setCatId] = useState<string | null>(null);
  const [dialog, setDialog] = useState<null | "category" | "rename" | "import" | { item: MenuItem | null }>(null);
  const [publishing, setPublishing] = useState(false);
  const data = menu.data;
  const cat = data?.categories.find((c) => c.id === catId) ?? data?.categories[0] ?? null;
  const total = data?.categories.reduce((n, c) => n + c.items.length, 0) ?? 0;
  const unrouted = data?.categories.flatMap((c) => c.items).filter((i) => !i.station_id).length ?? 0;

  if (!data || !stations.data) return <Page title="Menu"><Loading error={menu.error ?? stations.error} /></Page>;
  const apply = (d: MenuData) => menu.setData(d);

  const publish = async () => {
    setPublishing(true);
    try {
      apply(await api<MenuData>("/menu/publish", { method: "POST" }));
      toast("Menu published");
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "Couldn't publish.", "crit");
    } finally {
      setPublishing(false);
    }
  };
  const moveCat = async (i: number, d: -1 | 1) => {
    const ids = data.categories.map((c) => c.id);
    [ids[i], ids[i + d]] = [ids[i + d], ids[i]];
    apply(await api<MenuData>("/menu/categories/order", { method: "PUT", body: { ids } }));
  };

  return (
    <Page title="Menu" sub="Build your menu here. Guests only see it after you publish."
      action={canEdit ? <Segmented label="Menu section" value={tab} onChange={(t) => setParams(t === "stations" ? { tab: t } : {}, { replace: true })}
        options={[{ value: "dishes", label: "Dishes", count: total }, { value: "stations", label: "Kitchen stations", count: stations.data.length }]} /> : undefined}>
      {tab === "stations" && canEdit ? <Stations stations={stations.data} onChange={(s) => { stations.setData(s); void menu.reload(); }} unrouted={unrouted} /> : (
        <>
          {canEdit && <StepBanner step="menu" ready={!!data.published} hint="Add your dishes, then publish. Mark this step done once your menu is live." />}
          <div className={cn("mb-5 flex flex-col gap-3 rounded-xl border p-4 sm:flex-row sm:items-center", data.has_unpublished_changes && total > 0 ? "border-warn/40 bg-warn-soft" : "bg-surface")}>
            <span className={cn("grid h-10 w-10 shrink-0 place-items-center rounded-lg", data.published && !data.has_unpublished_changes ? "bg-ok-soft text-ok" : "bg-surface-3 text-ink-2")}><CloudUpload size={19} aria-hidden /></span>
            <div className="min-w-0 flex-1" aria-live="polite">
              <p className="font-bold">
                {total === 0 ? "No dishes yet" : !data.published ? "Not published yet" : data.has_unpublished_changes ? "You have unpublished changes" : "Your menu is live"}
              </p>
              <p className="text-sm text-ink-2">
                {data.published ? `Version ${data.published.version} with ${data.published.item_count} ${data.published.item_count === 1 ? "dish" : "dishes"} went live on ${ago(data.published.published_at)}.` : "Guests can't see your menu until you publish it."}
              </p>
            </div>
            {canEdit && <Button size="lg" disabled={publishing || total === 0 || !data.has_unpublished_changes} icon={publishing ? <Spinner /> : undefined} onClick={publish}>
              {data.published ? "Publish changes" : "Publish menu"}
            </Button>}
          </div>

          {data.categories.length === 0 ? (
            <div className="grid place-items-center rounded-xl border border-dashed bg-surface px-6 py-16 text-center">
              <span className="grid h-14 w-14 place-items-center rounded-2xl bg-brand-soft text-brand"><UtensilsCrossed size={26} aria-hidden /></span>
              <h2 className="mt-4 text-lg font-bold">Your menu is empty</h2>
              <p className="mt-1 max-w-[400px] text-ink-2">Start with a category like Starters or Mains, or bring your whole menu in from a spreadsheet.</p>
              {canEdit && <div className="mt-5 flex flex-wrap justify-center gap-3">
                <Button size="lg" icon={<Plus size={18} aria-hidden />} onClick={() => setDialog("category")}>Add a category</Button>
                <Button size="lg" variant="secondary" icon={<FileSpreadsheet size={18} aria-hidden />} onClick={() => setDialog("import")}>Import spreadsheet</Button>
              </div>}
            </div>
          ) : (
            <div className="grid gap-5 lg:grid-cols-[260px_minmax(0,1fr)]">
              <nav aria-label="Categories" className="lg:rounded-xl lg:border lg:bg-surface lg:p-2">
                <ul className="flex gap-2 overflow-x-auto scrollbar-none lg:flex-col lg:gap-0.5">
                  {data.categories.map((c, i) => {
                    const on = c.id === cat?.id;
                    return (
                      <li key={c.id} className="group flex shrink-0 items-center">
                        <button onClick={() => setCatId(c.id)} aria-current={on ? "true" : undefined}
                          className={cn("flex h-10 min-w-0 flex-1 items-center gap-2 whitespace-nowrap rounded-full border px-4 text-sm font-semibold transition lg:rounded-md lg:border-0 lg:px-3",
                            on ? "border-brand bg-brand text-brand-ink" : "bg-surface text-ink-2 hover:bg-surface-3 hover:text-ink")}>
                          <span className="truncate">{c.name}</span>
                          <span className={cn("tnum ml-auto rounded-full px-1.5 text-2xs", on ? "bg-white/20" : "bg-surface-3")}>{c.items.length}</span>
                        </button>
                        {canEdit && <span className="ml-1 hidden lg:flex">
                          <button aria-label={`Move ${c.name} up`} disabled={i === 0} onClick={() => moveCat(i, -1)} className="grid h-8 w-6 place-items-center rounded text-ink-3 hover:text-ink disabled:opacity-30"><ArrowUp size={14} /></button>
                          <button aria-label={`Move ${c.name} down`} disabled={i === data.categories.length - 1} onClick={() => moveCat(i, 1)} className="grid h-8 w-6 place-items-center rounded text-ink-3 hover:text-ink disabled:opacity-30"><ArrowDown size={14} /></button>
                        </span>}
                      </li>
                    );
                  })}
                </ul>
                {canEdit && <div className="mt-2 hidden gap-1 border-t pt-2 lg:grid">
                  <Button variant="ghost" className="justify-start" icon={<Plus size={16} aria-hidden />} onClick={() => setDialog("category")}>Add category</Button>
                  <Button variant="ghost" className="justify-start" icon={<FileSpreadsheet size={16} aria-hidden />} onClick={() => setDialog("import")}>Import spreadsheet</Button>
                </div>}
              </nav>

              {cat && (
                <section className="min-w-0 rounded-xl border bg-surface" aria-label={cat.name}>
                  <header className="flex flex-wrap items-center gap-2 border-b px-5 py-4">
                    <h2 className="mr-auto text-md font-bold">{cat.name}</h2>
                    {canEdit && <>
                      <span className="flex lg:hidden">
                        <Button variant="ghost" size="sm" icon={<Plus size={14} aria-hidden />} onClick={() => setDialog("category")}>Category</Button>
                        <Button variant="ghost" size="sm" icon={<FileSpreadsheet size={14} aria-hidden />} onClick={() => setDialog("import")}>Import</Button>
                      </span>
                      <Button variant="ghost" size="sm" icon={<Pencil size={14} aria-hidden />} onClick={() => setDialog("rename")}>Rename</Button>
                      <Button variant="ghost" size="sm" className="text-crit" icon={<Trash2 size={14} aria-hidden />} onClick={async () => {
                        if (!(await confirmAsk({ title: `Delete ${cat.name}?`, body: `This removes the category and its ${cat.items.length} ${cat.items.length === 1 ? "dish" : "dishes"} from your draft. The published menu changes when you next publish.`, cta: "Delete category", danger: true }))) return;
                        apply(await api<MenuData>(`/menu/categories/${cat.id}`, { method: "DELETE" }));
                        setCatId(null);
                      }}>Delete</Button>
                      <Button icon={<Plus size={16} aria-hidden />} onClick={() => setDialog({ item: null })}>Add dish</Button>
                    </>}
                  </header>
                  {cat.items.length === 0 ? (
                    <p className="px-5 py-10 text-center text-ink-3">No dishes in {cat.name} yet.</p>
                  ) : (
                    <ul className="divide-y">
                      {cat.items.map((it) => (
                        <ItemRow key={it.id} item={it} station={stations.data!.find((s) => s.id === it.station_id)?.name} canEdit={canEdit} canToggle={canEdit || me.active!.role === "chef"}
                          onEdit={() => setDialog({ item: it })} onChange={apply} />
                      ))}
                    </ul>
                  )}
                </section>
              )}
            </div>
          )}
        </>
      )}

      <NameDialog open={dialog === "category"} title="Add a category" label="Category name" placeholder="e.g. Starters, Mains, Breads" cta="Add category" onClose={() => setDialog(null)}
        onSubmit={async (name) => { const d = await api<MenuData>("/menu/categories", { body: { name } }); apply(d); setCatId(d.categories.find((c) => c.name === name)?.id ?? null); }} />
      {cat && <NameDialog open={dialog === "rename"} title="Rename category" label="Category name" initial={cat.name} cta="Save" onClose={() => setDialog(null)}
        onSubmit={async (name) => apply(await api<MenuData>(`/menu/categories/${cat.id}`, { method: "PATCH", body: { name } }))} />}
      {dialog && typeof dialog === "object" && cat && (
        <ItemDialog key={dialog.item?.id ?? "new"} item={dialog.item} categories={data.categories} defaultCategory={cat.id} stations={stations.data}
          onClose={() => setDialog(null)} onSaved={(d) => { apply(d); void stations.reload(); toast(dialog.item ? "Dish saved" : "Dish added"); }} />
      )}
      <ImportDialog open={dialog === "import"} onClose={() => setDialog(null)} onDone={apply} />
    </Page>
  );
}

function ItemRow({ item, station, canEdit, canToggle, onEdit, onChange }: { item: MenuItem; station?: string; canEdit: boolean; canToggle: boolean; onEdit: () => void; onChange: (d: MenuData) => void }) {
  const toggle = async () => onChange(await api<MenuData>(`/menu/items/${item.id}/availability`, { method: "PATCH", body: { available: !item.available } }));
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3.5">
      <div className="flex min-w-0 flex-1 basis-[240px] items-start gap-3">
        <span className="mt-1"><DietMark diet={item.diet} /></span>
        <div className="min-w-0">
          <p className={cn("font-semibold", !item.available && "text-ink-2 line-through decoration-ink-3")}>{item.name}</p>
          {item.description && <p className="truncate text-sm text-ink-3">{item.description}</p>}
          <p className="mt-1 flex flex-wrap gap-1.5">
            {!item.available && <Badge tone="crit">Sold out</Badge>}
            {station ? <Badge icon={<ChefHat size={12} aria-hidden />}>{station}</Badge> : canEdit && <Badge tone="warn">No station</Badge>}
            {item.modifier_groups.length > 0 && <Badge>{item.modifier_groups.length} {item.modifier_groups.length === 1 ? "option group" : "option groups"}</Badge>}
            {item.allergens.map((a) => <Badge key={a} tone="accent">{a}</Badge>)}
          </p>
        </div>
      </div>
      <span className="tnum w-20 text-right text-md font-bold">{fmt(item.price_paise)}</span>
      {canToggle ? (
        <button role="switch" aria-checked={item.available} aria-label={`${item.name} available`} onClick={toggle}
          className={cn("relative h-7 w-12 shrink-0 rounded-full transition-colors", item.available ? "bg-ok" : "bg-line-strong")}>
          <span className={cn("absolute top-1 h-5 w-5 rounded-full bg-white shadow transition-all", item.available ? "left-6" : "left-1")} />
        </button>
      ) : null}
      {canEdit && <Button variant="ghost" size="sm" aria-label={`Edit ${item.name}`} icon={<Pencil size={15} aria-hidden />} onClick={onEdit}>Edit</Button>}
    </li>
  );
}

type GroupDraft = { name: string; required: boolean; max: string; options: { name: string; price: string }[] };
const TAX = [{ v: 0, l: "0%" }, { v: 500, l: "5% GST" }, { v: 1200, l: "12% GST" }, { v: 1800, l: "18% GST" }, { v: 2800, l: "28% GST" }];

function ItemDialog({ item, categories, defaultCategory, stations, onClose, onSaved }: {
  item: MenuItem | null; categories: MenuCategory[]; defaultCategory: string; stations: Station[]; onClose: () => void; onSaved: (d: MenuData) => void;
}) {
  const f = useForm({
    name: item?.name ?? "", description: item?.description ?? "", price: item ? fromPaise(item.price_paise) : "", category_id: item?.category_id ?? defaultCategory,
    diet: (item?.diet ?? "veg") as Diet, tax_bps: String(item?.tax_bps ?? 500), station_id: item?.station_id ?? (stations.length === 1 ? stations[0].id : ""),
    prep_minutes: String(item?.prep_minutes ?? 15), allergens: item?.allergens ?? ([] as string[]), name_hi: item?.name_hi ?? "",
  });
  const [photo, setPhoto] = useState(item?.photo_url ?? null);
  const [photoBusy, setPhotoBusy] = useState(false);
  const [groups, setGroups] = useState<GroupDraft[]>(() => (item?.modifier_groups ?? []).map((g: ModifierGroup) => ({
    name: g.name, required: g.min_select > 0, max: String(g.max_select), options: g.options.map((o) => ({ name: o.name, price: o.price_delta_paise ? fromPaise(o.price_delta_paise) : "" })),
  })));
  const [groupError, setGroupError] = useState<string | null>(null);
  const setGroup = (i: number, patch: Partial<GroupDraft>) => setGroups((gs) => gs.map((g, n) => (n === i ? { ...g, ...patch } : g)));

  const submit = f.submit(async (v) => {
    const modifier_groups = [];
    for (const g of groups) {
      const options = g.options.filter((o) => o.name.trim()).map((o) => ({ name: o.name.trim(), price_delta_paise: o.price.trim() ? toPaise(o.price) : 0 }));
      if (!g.name.trim() || options.length === 0) { setGroupError("Give every option group a name and at least one option."); return; }
      if (options.some((o) => o.price_delta_paise === null)) { setGroupError("Extra prices must be amounts like 20 or 20.50."); return; }
      const max = clampInt(g.max, 1, options.length);
      modifier_groups.push({ name: g.name.trim(), min_select: g.required ? 1 : 0, max_select: max, options });
    }
    setGroupError(null);
    const body = {
      category_id: v.category_id, name: v.name.trim(), description: v.description.trim(), price_paise: toPaise(v.price), diet: v.diet, tax_bps: Number(v.tax_bps),
      station_id: v.station_id || null, prep_minutes: Number(v.prep_minutes), allergens: v.allergens, available: item?.available ?? true, modifier_groups,
      name_hi: v.name_hi.trim(),
    };
    onSaved(item ? await api<MenuData>(`/menu/items/${item.id}`, { method: "PUT", body }) : await api<MenuData>("/menu/items", { body }));
    onClose();
  }, (v) => ({
    name: v.name.trim() ? undefined : "Name the dish.",
    price: toPaise(v.price) !== null ? undefined : "Enter a price like 320 or 320.50.",
    prep_minutes: Number.isInteger(Number(v.prep_minutes)) && +v.prep_minutes >= 1 && +v.prep_minutes <= 180 ? undefined : "1 to 180 minutes.",
  }));

  return (
    <Dialog open onClose={onClose} title={item ? "Edit dish" : "Add a dish"} wide
      footer={<>
        {item && <Button variant="ghost" className="mr-auto text-crit" icon={<Trash2 size={16} aria-hidden />} onClick={async () => {
          onSaved(await api<MenuData>(`/menu/items/${item.id}`, { method: "DELETE" }));
          onClose();
        }}>Delete</Button>}
        <Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button type="submit" form="item-form" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>{item ? "Save dish" : "Add dish"}</Button>
      </>}>
      <form id="item-form" onSubmit={submit} noValidate className="grid gap-5">
        {f.formError && <Alert title={f.formError} />}
        <div className="grid gap-5 sm:grid-cols-[minmax(0,1fr)_140px]">
          <Field label="Dish name" name="name" error={f.errors.name}>
            {(p) => <Input {...p} maxLength={80} value={f.values.name} onChange={(e) => f.set("name", e.target.value)} />}
          </Field>
          <Field label="Price (₹)" name="price" error={f.errors.price}>
            {(p) => <Input {...p} inputMode="decimal" value={f.values.price} onChange={(e) => f.set("price", e.target.value)} className="tnum" />}
          </Field>
        </div>
        <Field label="Description" name="description" optional>
          {(p) => <Input {...p} maxLength={300} value={f.values.description} onChange={(e) => f.set("description", e.target.value)} />}
        </Field>
        <Field label="Name in Hindi" name="name_hi" optional hint="Shown to guests who switch the menu to हिंदी.">
          {(p) => <Input {...p} maxLength={80} lang="hi" value={f.values.name_hi} onChange={(e) => f.set("name_hi", e.target.value)} />}
        </Field>
        {item && (
          <div className="flex flex-wrap items-center gap-3">
            {photo ? <img src={photo} alt="" className="h-16 w-16 rounded-lg border object-cover" /> : <span className="grid h-16 w-16 place-items-center rounded-lg border bg-surface-2 text-xs text-ink-3">No photo</span>}
            <label className={cn("inline-flex h-10 cursor-pointer items-center gap-2 rounded-lg border px-4 text-sm font-semibold hover:bg-surface-3", photoBusy && "pointer-events-none opacity-60")}>
              {photoBusy ? <Spinner /> : null}{photo ? "Change photo" : "Add photo"}
              <input type="file" accept={IMAGE_TYPES.join(",")} className="sr-only" onChange={async (e) => {
                const file = e.target.files?.[0]; e.target.value = "";
                if (!file) return;
                setPhotoBusy(true);
                try { const d = await api<MenuData>(`/menu/items/${item.id}/photo`, { method: "PUT", body: await prepareImage(file) }); onSaved(d); setPhoto(d.categories.flatMap((c) => c.items).find((x) => x.id === item.id)?.photo_url ?? null); }
                catch { toast("That photo couldn't be used. Try a smaller PNG or JPEG.", "crit"); }
                setPhotoBusy(false);
              }} />
            </label>
            {photo && <Button type="button" variant="ghost" onClick={async () => { const d = await api<MenuData>(`/menu/items/${item.id}/photo`, { method: "DELETE" }); onSaved(d); setPhoto(null); }}>Remove photo</Button>}
            <span className="text-xs text-ink-2">Photos show on the guest menu at once.</span>
          </div>
        )}
        <fieldset>
          <legend className="mb-1.5 text-sm font-semibold">Food type</legend>
          <div className="grid grid-cols-3 gap-2">
            {(["veg", "egg", "nonveg"] as Diet[]).map((d) => (
              <label key={d} className={cn("flex cursor-pointer items-center justify-center gap-2 rounded-lg border-2 px-2 py-2.5 text-sm font-semibold transition", f.values.diet === d ? "border-brand bg-brand-soft" : "border-line text-ink-2")}>
                <input type="radio" name="diet" className="sr-only" checked={f.values.diet === d} onChange={() => f.set("diet", d)} />
                <DietMark diet={d} />{d === "veg" ? "Veg" : d === "egg" ? "Egg" : "Non-veg"}<span className="sr-only">{DIET_LABEL[d]}</span>
              </label>
            ))}
          </div>
        </fieldset>
        <div className="grid gap-5 sm:grid-cols-2">
          <Field label="Category" name="category_id">
            {(p) => <Select {...p} value={f.values.category_id} onChange={(e) => f.set("category_id", e.target.value)}>{categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select>}
          </Field>
          <Field label="Tax" name="tax_bps">
            {(p) => <Select {...p} value={f.values.tax_bps} onChange={(e) => f.set("tax_bps", e.target.value)}>{TAX.map((t) => <option key={t.v} value={t.v}>{t.l}</option>)}</Select>}
          </Field>
          <Field label="Kitchen station" name="station_id" hint={stations.length === 0 ? "Add stations in the Kitchen stations tab." : "Where the order ticket goes."}>
            {(p) => <Select {...p} value={f.values.station_id} onChange={(e) => f.set("station_id", e.target.value)} disabled={stations.length === 0}>
              <option value="">Not set</option>{stations.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </Select>}
          </Field>
          <Field label="Prep time (minutes)" name="prep_minutes" error={f.errors.prep_minutes} hint="The kitchen display counts down from this.">
            {(p) => <Input {...p} inputMode="numeric" value={f.values.prep_minutes} onChange={(e) => f.set("prep_minutes", e.target.value)} />}
          </Field>
        </div>
        <fieldset>
          <legend className="mb-1.5 text-sm font-semibold">Declared allergens <span className="font-normal text-ink-3">optional</span></legend>
          <div className="flex flex-wrap gap-2">
            {ALLERGENS.map((a) => {
              const on = f.values.allergens.includes(a);
              return (
                <button key={a} type="button" aria-pressed={on} onClick={() => f.set("allergens", on ? f.values.allergens.filter((x) => x !== a) : [...f.values.allergens, a])}
                  className={cn("h-8 rounded-full border px-3 text-sm font-semibold capitalize transition", on ? "border-accent bg-accent-soft text-accent-text" : "text-ink-2 hover:border-line-strong")}>{a}</button>
              );
            })}
          </div>
        </fieldset>

        <fieldset className="border-t pt-5">
          <legend className="sr-only">Options and add-ons</legend>
          <div className="flex items-center justify-between gap-3">
            <div><p className="text-sm font-semibold">Options and add-ons</p><p className="text-sm text-ink-3">Like spice level, size, or extra toppings.</p></div>
            <Button type="button" variant="secondary" size="sm" icon={<Plus size={14} aria-hidden />} onClick={() => setGroups((g) => [...g, { name: "", required: false, max: "1", options: [{ name: "", price: "" }, { name: "", price: "" }] }])}>Add group</Button>
          </div>
          {groupError && <p className="mt-3 text-sm font-medium text-crit" role="alert">{groupError}</p>}
          <div className="mt-3 grid gap-3">
            {groups.map((g, gi) => (
              <div key={gi} className="rounded-lg border bg-surface-2 p-3">
                <div className="flex gap-2">
                  <Input aria-label={`Group ${gi + 1} name`} placeholder="Group name, e.g. Spice level" value={g.name} onChange={(e) => setGroup(gi, { name: e.target.value })} />
                  <button type="button" aria-label={`Remove group ${gi + 1}`} onClick={() => setGroups((gs) => gs.filter((_, n) => n !== gi))} className="grid h-11 w-10 shrink-0 place-items-center rounded-md text-ink-3 hover:bg-surface-3 hover:text-crit"><Trash2 size={16} /></button>
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
                  <label className="flex items-center gap-2 font-medium"><input type="checkbox" checked={g.required} onChange={(e) => setGroup(gi, { required: e.target.checked })} className="h-4 w-4 accent-[hsl(var(--brand))]" />Guest must choose</label>
                  <label className="flex items-center gap-2 font-medium">Can pick up to
                    <input aria-label={`Group ${gi + 1} maximum choices`} inputMode="numeric" value={g.max} onChange={(e) => setGroup(gi, { max: e.target.value })} className="tnum h-8 w-12 rounded border border-line-strong bg-surface text-center" />
                  </label>
                </div>
                <ul className="mt-3 grid gap-2">
                  {g.options.map((o, oi) => (
                    <li key={oi} className="flex gap-2">
                      <div className="min-w-0 flex-1"><Input aria-label={`Group ${gi + 1} option ${oi + 1}`} placeholder="Option" value={o.name} onChange={(e) => setGroup(gi, { options: g.options.map((x, n) => (n === oi ? { ...x, name: e.target.value } : x)) })} /></div>
                      <div className="w-24 shrink-0"><Input aria-label={`Group ${gi + 1} option ${oi + 1} extra price`} placeholder="+ ₹" inputMode="decimal" value={o.price} onChange={(e) => setGroup(gi, { options: g.options.map((x, n) => (n === oi ? { ...x, price: e.target.value } : x)) })} className="tnum" /></div>
                      <button type="button" aria-label={`Remove option ${oi + 1}`} disabled={g.options.length === 1} onClick={() => setGroup(gi, { options: g.options.filter((_, n) => n !== oi) })} className="grid h-11 w-9 shrink-0 place-items-center rounded-md text-ink-3 hover:bg-surface-3 disabled:opacity-30"><X size={15} /></button>
                    </li>
                  ))}
                </ul>
                <Button type="button" variant="ghost" size="sm" className="mt-1" icon={<Plus size={14} aria-hidden />} onClick={() => setGroup(gi, { options: [...g.options, { name: "", price: "" }] })}>Option</Button>
              </div>
            ))}
          </div>
        </fieldset>
      </form>
    </Dialog>
  );
}
const clampInt = (s: string, lo: number, hi: number) => Math.max(lo, Math.min(hi, Number.parseInt(s, 10) || lo));

function Stations({ stations, onChange, unrouted }: { stations: Station[]; onChange: (s: Station[]) => void; unrouted: number }) {
  const f = useForm({ name: "" });
  const add = f.submit(async (v) => { onChange(await api<Station[]>("/stations", { body: { name: v.name.trim() } })); f.set("name", ""); },
    (v) => ({ name: v.name.trim() ? undefined : "Name the station." }));
  const quick = ["Main kitchen", "Tandoor", "Beverages", "Desserts"].filter((q) => !stations.some((s) => s.name.toLowerCase() === q.toLowerCase()));
  return (
    <>
      <StepBanner step="kitchen" ready={stations.length > 0} hint="Add the stations in your kitchen, then set each dish's station in the Dishes tab." />
      <Panel title="Kitchen stations" sub="Each station gets its own display. Every dish goes to exactly one station.">
        {unrouted > 0 && stations.length > 0 && <Alert tone="warn" className="mb-4" title={`${unrouted} ${unrouted === 1 ? "dish has" : "dishes have"} no station yet`}>Open each dish in the Dishes tab and choose where it's made.</Alert>}
        {stations.length > 0 && (
          <ul className="mb-5 divide-y rounded-lg border">
            {stations.map((s) => (
              <li key={s.id} className="flex items-center gap-3 px-4 py-3">
                <span className="grid h-9 w-9 place-items-center rounded-lg bg-brand-soft text-brand"><ChefHat size={17} aria-hidden /></span>
                <span className="min-w-0 flex-1"><span className="block font-semibold">{s.name}</span><span className="block text-sm text-ink-3">{s.items} {s.items === 1 ? "dish" : "dishes"}</span></span>
                <Button variant="ghost" size="sm" className="text-crit" aria-label={`Remove ${s.name}`} icon={<Trash2 size={15} aria-hidden />} onClick={async () => {
                  if (s.items > 0 && !(await confirmAsk({ title: `Remove ${s.name}?`, body: `${s.items} ${s.items === 1 ? "dish is" : "dishes are"} routed here. They will need a new station.`, cta: "Remove station", danger: true }))) return;
                  onChange(await api<Station[]>(`/stations/${s.id}`, { method: "DELETE" }));
                }}>Remove</Button>
              </li>
            ))}
          </ul>
        )}
        <form onSubmit={add} noValidate className="flex flex-col gap-3 sm:flex-row sm:items-start">
          <Field label="New station" name="name" error={f.errors.name ?? f.formError ?? undefined} className="flex-1">
            {(p) => <Input {...p} maxLength={40} placeholder="e.g. Tandoor" value={f.values.name} onChange={(e) => f.set("name", e.target.value)} />}
          </Field>
          <Button type="submit" size="lg" className="sm:mt-[26px]" disabled={f.busy} icon={<Plus size={18} aria-hidden />}>Add station</Button>
        </form>
        {quick.length > 0 && (
          <p className="mt-4 flex flex-wrap items-center gap-2 text-sm text-ink-3">Quick add:
            {quick.map((q) => <button key={q} onClick={async () => onChange(await api<Station[]>("/stations", { body: { name: q } }))} className="h-8 rounded-full border px-3 font-semibold text-ink-2 hover:border-brand hover:text-brand">{q}</button>)}
          </p>
        )}
      </Panel>
    </>
  );
}

interface Row { category: string; name: string; description: string; price_paise: number; diet: Diet }
/** Parse CSV or tab-separated text with a header row. Columns: Category, Name, Price, Type (optional), Description (optional). */
export function parseMenuSheet(text: string): { rows: Row[]; problems: string[] } {
  const lines = text.replace(/\r/g, "").split("\n").filter((l) => l.trim());
  const problems: string[] = [];
  if (lines.length < 2) return { rows: [], problems: ["Paste a header row and at least one dish."] };
  const sep = lines[0].includes("\t") ? "\t" : ",";
  const split = (l: string) => {
    const out: string[] = []; let cur = "", q = false;
    for (let i = 0; i < l.length; i++) {
      const ch = l[i];
      if (q) { if (ch === '"' && l[i + 1] === '"') { cur += '"'; i++; } else if (ch === '"') q = false; else cur += ch; }
      else if (ch === '"') q = true; else if (ch === sep) { out.push(cur); cur = ""; } else cur += ch;
    }
    out.push(cur);
    return out.map((c) => c.trim());
  };
  const head = split(lines[0]).map((h) => h.toLowerCase());
  const col = (...names: string[]) => head.findIndex((h) => names.some((n) => h.startsWith(n)));
  const ci = { category: col("category", "section"), name: col("name", "dish", "item"), price: col("price", "rate", "mrp"), type: col("type", "veg", "diet"), desc: col("desc") };
  if (ci.category < 0 || ci.name < 0 || ci.price < 0) return { rows: [], problems: ["The first row must have Category, Name and Price columns."] };
  const rows: Row[] = [];
  lines.slice(1).forEach((l, n) => {
    const c = split(l);
    const price = toPaise(c[ci.price] ?? "");
    if (!c[ci.category] || !c[ci.name]) return void problems.push(`Row ${n + 2}: missing category or name.`);
    if (price === null) return void problems.push(`Row ${n + 2} (${c[ci.name]}): "${c[ci.price] ?? ""}" isn't a price.`);
    const t = (ci.type >= 0 ? c[ci.type] : "").toLowerCase();
    const diet: Diet = /non|chicken|mutton|fish|meat/.test(t) ? "nonveg" : /egg/.test(t) ? "egg" : "veg";
    rows.push({ category: c[ci.category].slice(0, 60), name: c[ci.name].slice(0, 80), description: (ci.desc >= 0 ? c[ci.desc] ?? "" : "").slice(0, 300), price_paise: price, diet });
  });
  return { rows, problems };
}

const SAMPLE = "Category,Name,Price,Type,Description\nStarters,Paneer tikka,320,Veg,Char-grilled cottage cheese\nMains,Chicken chettinad,380,Non-veg,Pepper and roasted spices\nBreads,Butter naan,60,Veg,";

function ImportDialog({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: (d: MenuData) => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const parsed = useMemo(() => (text.trim() ? parseMenuSheet(text) : null), [text]);
  const close = () => { setText(""); setError(null); onClose(); };
  const run = async () => {
    if (!parsed?.rows.length) return;
    setBusy(true);
    try {
      const d = await api<MenuData & { imported: { added: number; skipped: number } }>("/menu/import", { body: { rows: parsed.rows.slice(0, 500) } });
      onDone(d);
      toast(`${d.imported.added} ${d.imported.added === 1 ? "dish" : "dishes"} added${d.imported.skipped ? `, ${d.imported.skipped} already there` : ""}`);
      close();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Import failed.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onClose={close} title="Import from a spreadsheet" wide
      footer={<><Button variant="secondary" onClick={close}>Cancel</Button><Button disabled={busy || !parsed?.rows.length} icon={busy ? <Spinner /> : undefined} onClick={run}>
        {parsed?.rows.length ? `Add ${parsed.rows.length} ${parsed.rows.length === 1 ? "dish" : "dishes"} to draft` : "Add to draft"}</Button></>}>
      <div className="grid gap-4">
        <p className="text-sm text-ink-2">Copy rows from Excel or Google Sheets and paste them here, or choose a .csv file. The first row must be headings: <strong className="text-ink">Category, Name, Price</strong>, and optionally Type and Description. Dishes land in your draft; nothing is published.</p>
        {error && <Alert title={error} />}
        <div>
          <label htmlFor="sheet" className="mb-1.5 block text-sm font-semibold">Menu rows</label>
          <textarea id="sheet" value={text} onChange={(e) => setText(e.target.value)} rows={7} spellCheck={false} placeholder={SAMPLE}
            className="w-full rounded-md border border-line-strong bg-surface p-3 font-mono text-xs leading-5 outline-none placeholder:text-ink-3 focus:border-brand focus:ring-4 focus:ring-brand/15" />
          <div className="mt-2 flex flex-wrap gap-2">
            <input ref={file} type="file" accept=".csv,.tsv,.txt,text/csv" className="sr-only" aria-label="Choose a CSV file" onChange={async (e) => { const fl = e.target.files?.[0]; if (fl) setText(await fl.text()); e.target.value = ""; }} />
            <Button type="button" variant="secondary" size="sm" icon={<FileSpreadsheet size={14} aria-hidden />} onClick={() => file.current?.click()}>Choose a .csv file</Button>
            <Button type="button" variant="ghost" size="sm" onClick={() => setText(SAMPLE)}>Use the example</Button>
          </div>
        </div>
        {parsed && (
          <div aria-live="polite">
            {parsed.problems.length > 0 && <Alert tone="warn" title={`${parsed.problems.length} ${parsed.problems.length === 1 ? "row needs" : "rows need"} fixing and will be skipped`}><ul className="mt-1 list-disc pl-4">{parsed.problems.slice(0, 5).map((p) => <li key={p}>{p}</li>)}</ul></Alert>}
            {parsed.rows.length > 0 && (
              <div className="mt-3 max-h-56 overflow-auto rounded-lg border">
                <table className="w-full text-left text-sm">
                  <thead className="sticky top-0 bg-surface-2 text-xs text-ink-3"><tr><th className="px-3 py-2 font-semibold">Category</th><th className="px-3 py-2 font-semibold">Dish</th><th className="px-3 py-2 text-right font-semibold">Price</th></tr></thead>
                  <tbody className="divide-y">{parsed.rows.slice(0, 100).map((r, i) => (
                    <tr key={i}><td className="px-3 py-1.5 text-ink-2">{r.category}</td><td className="px-3 py-1.5"><span className="flex items-center gap-2"><DietMark diet={r.diet} size={13} />{r.name}</span></td><td className="tnum px-3 py-1.5 text-right font-semibold">{fmt(r.price_paise)}</td></tr>
                  ))}</tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </div>
    </Dialog>
  );
}
