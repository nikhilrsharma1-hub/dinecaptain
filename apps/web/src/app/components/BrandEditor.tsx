import { useMemo, useState } from "react";
import { AlertTriangle, BellRing, Check, ImagePlus, Minus, Plus, Trash2 } from "lucide-react";
import { cn } from "@/lib/cn";
import { deriveBrand } from "@/lib/theme";
import { Button, Field, Input, Spinner } from "@/ui";
import { api, ApiError, type Tenant } from "../api";
import { Monogram } from "./Monogram";
import { toast } from "../toast";
import { useForm } from "../useForm";

const SWATCHES = ["#282c80", "#b4462b", "#0f6e5a", "#8a2a5c", "#1f5f99", "#7a4b12", "#2f3a2f", "#c2185b"];
const FONTS = [
  { value: "Plus Jakarta Sans", label: "Modern", sample: "font-sans" },
  { value: "Young Serif", label: "Classic", sample: "font-['Young_Serif']" },
] as const;

export function BrandEditor({ tenant, submitLabel, onSaved }: { tenant: Tenant; submitLabel: string; onSaved: () => Promise<void> | void }) {
  const f = useForm({
    primary_color: tenant.branding.primary_color,
    display_font: tenant.branding.display_font as (typeof FONTS)[number]["value"],
    receipt_header: tenant.branding.receipt_header ?? "",
  });
  const [hex, setHex] = useState(tenant.branding.primary_color);
  const brand = useMemo(() => deriveBrand(/^#[0-9a-f]{6}$/i.test(hex) ? hex : f.values.primary_color), [hex, f.values.primary_color]);
  const pick = (c: string) => { setHex(c); f.set("primary_color", c); };

  const onSubmit = f.submit(
    async (v) => {
      await api("/tenant/branding", { method: "PATCH", body: { ...v, receipt_header: v.receipt_header || null } });
      await onSaved();
    },
    () => ({ primary_color: /^#[0-9a-f]{6}$/i.test(hex) ? undefined : "Use a hex colour like #282c80." }),
  );

  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_340px]">
      <div className="grid content-start gap-7">
        <LogoPicker tenant={tenant} color={f.values.primary_color} onSaved={onSaved} />
        <fieldset>
          <legend className="text-sm font-semibold">Brand colour</legend>
          <p className="mt-1 text-sm text-ink-3">Used for buttons and highlights in your guest app. We keep text on it readable automatically.</p>
          <div className="mt-3 flex flex-wrap gap-2">
            {SWATCHES.map((c) => (
              <button key={c} type="button" onClick={() => pick(c)} aria-label={`Use colour ${c}`} aria-pressed={f.values.primary_color === c}
                className={cn("grid h-9 w-9 place-items-center rounded-full ring-offset-2 ring-offset-surface transition", f.values.primary_color === c ? "ring-2 ring-ink" : "hover:scale-105")}
                style={{ background: c }}>
                {f.values.primary_color === c && <Check size={18} className="text-white" strokeWidth={3} aria-hidden />}
              </button>
            ))}
            <label className="relative grid h-9 w-9 cursor-pointer place-items-center overflow-hidden rounded-full border-2 border-dashed border-line-strong text-ink-3 hover:text-ink" title="Pick any colour">
              <Plus size={18} aria-hidden />
              <input type="color" value={f.values.primary_color} onChange={(e) => pick(e.target.value)} className="absolute inset-0 cursor-pointer opacity-0" aria-label="Pick any colour" />
            </label>
          </div>
          <Field label="Hex code" name="primary_color" error={f.errors.primary_color} className="mt-4 max-w-[220px]">
            {(p) => <Input {...p} value={hex} spellCheck={false} onChange={(e) => { setHex(e.target.value); if (/^#[0-9a-f]{6}$/i.test(e.target.value)) f.set("primary_color", e.target.value.toLowerCase()); }} className="font-mono" />}
          </Field>
          {brand.adjusted && (
            <p className="mt-3 flex items-start gap-2 rounded-lg bg-warn-soft px-3 py-2.5 text-sm text-ink-2">
              <AlertTriangle size={16} className="mt-0.5 shrink-0 text-warn" aria-hidden />
              This colour is light, so we use a deeper shade of it for buttons to keep white text readable.
            </p>
          )}
        </fieldset>

        <fieldset>
          <legend className="text-sm font-semibold">Heading style</legend>
          <div className="mt-3 grid max-w-[440px] grid-cols-2 gap-3">
            {FONTS.map((o) => (
              <button key={o.value} type="button" onClick={() => f.set("display_font", o.value)} aria-pressed={f.values.display_font === o.value}
                className={cn("rounded-xl border-2 p-4 text-left transition", f.values.display_font === o.value ? "border-brand bg-brand-soft" : "border-line hover:border-line-strong")}>
                <span className={cn("block text-2xl", o.value === "Young Serif" ? "font-['Young_Serif']" : "font-sans font-extrabold")}>Aa</span>
                <span className="mt-1 block text-sm font-semibold">{o.label}</span>
                <span className="block text-xs text-ink-3">{o.value}</span>
              </button>
            ))}
          </div>
        </fieldset>

        <Field label="Receipt header" name="receipt_header" optional hint="A line printed at the top of every bill, e.g. your GSTIN or a welcome note.">
          {(p) => <Input {...p} maxLength={200} value={f.values.receipt_header} onChange={(e) => f.set("receipt_header", e.target.value)} />}
        </Field>
        <div>
          <Button type="submit" size="lg" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>{submitLabel}</Button>
        </div>
      </div>

      <GuestPreview name={tenant.name} vars={brand.vars} serif={f.values.display_font === "Young Serif"} />
    </form>
  );
}

const LOGO_TYPES = ["image/png", "image/jpeg", "image/webp"];

/** Shrinks a picture to at most 512 px on this device, so uploads are small and any odd file is re-drawn as a clean image. */
async function prepareLogo(file: File): Promise<{ type: string; data: string }> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, 512 / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  // PNG keeps a transparent background; photos become WebP, which is much smaller.
  const type = file.type === "image/png" ? "image/png" : "image/webp";
  for (const quality of [0.9, 0.75, 0.6]) {
    const blob: Blob | null = await new Promise((done) => canvas.toBlob(done, type, quality));
    if (blob && blob.size <= 250_000) {
      const bytes = new Uint8Array(await blob.arrayBuffer());
      let bin = "";
      for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
      return { type: blob.type || type, data: btoa(bin) };
    }
  }
  throw new Error("too_large");
}

function LogoPicker({ tenant, color, onSaved }: { tenant: Tenant; color: string; onSaved: () => Promise<void> | void }) {
  const [busy, setBusy] = useState(false);
  const logo = tenant.branding.logo_url;
  const upload = async (file: File | undefined) => {
    if (!file) return;
    if (!LOGO_TYPES.includes(file.type)) { toast("Choose a PNG, JPEG or WebP picture.", "crit"); return; }
    setBusy(true);
    try {
      await api("/tenant/branding/logo", { method: "PUT", body: await prepareLogo(file) });
      await onSaved();
      toast("Logo saved");
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "That picture couldn't be used. Try a smaller PNG or JPEG.", "crit");
    } finally { setBusy(false); }
  };
  return (
    <fieldset>
      <legend className="text-sm font-semibold">Logo</legend>
      <p className="mt-1 text-sm text-ink-3">Shown to guests, on printed table cards and on bills. A square picture works best.</p>
      <div className="mt-3 flex flex-wrap items-center gap-4">
        <Monogram name={tenant.name} color={color} logo={logo} size={64} className="rounded-xl border" />
        <label className={cn("inline-flex h-10 cursor-pointer items-center gap-2 rounded-lg border px-4 text-sm font-semibold hover:bg-surface-3 focus-within:ring-2 focus-within:ring-brand", busy && "pointer-events-none opacity-60")}>
          {busy ? <Spinner /> : <ImagePlus size={16} aria-hidden />}{logo ? "Change logo" : "Upload logo"}
          <input type="file" accept={LOGO_TYPES.join(",")} className="sr-only" disabled={busy} onChange={(e) => { void upload(e.target.files?.[0]); e.target.value = ""; }} />
        </label>
        {logo && <Button type="button" variant="secondary" icon={<Trash2 size={16} aria-hidden />} disabled={busy}
          onClick={async () => { setBusy(true); try { await api("/tenant/branding/logo", { method: "DELETE" }); await onSaved(); toast("Logo removed"); } finally { setBusy(false); } }}>Remove</Button>}
      </div>
    </fieldset>
  );
}

/** A small, faithful preview of the guest app's table screen in the chosen brand. Always light, like the real guest app. */
function GuestPreview({ name, vars, serif }: { name: string; vars: Record<string, string>; serif: boolean }) {
  return (
    <div className="lg:sticky lg:top-20 lg:self-start">
      <p className="mb-3 text-sm font-semibold text-ink-2">Guest app preview</p>
      <div data-theme="light" style={vars as React.CSSProperties} className="mx-auto w-[300px] overflow-hidden rounded-[32px] border-[6px] border-[hsl(238_30%_14%)] bg-canvas text-ink shadow-device outline outline-1 outline-line-strong">
        <div className="bg-brand px-5 pb-6 pt-7 text-brand-ink">
          <p className="text-xs font-semibold opacity-90">Table 12 · Indoor</p>
          <p className={cn("mt-1 text-[26px] leading-tight", serif ? "font-['Young_Serif']" : "font-extrabold tracking-tight")}>{name}</p>
        </div>
        <div className="-mt-3 rounded-t-2xl bg-canvas px-4 pt-4">
          <div className="flex items-center gap-3 rounded-xl border bg-surface p-3">
            <span className="grid h-10 w-10 place-items-center rounded-lg bg-brand-soft text-brand"><BellRing size={19} aria-hidden /></span>
            <span className="flex-1"><span className="block text-sm font-bold">Call a waiter</span><span className="block text-xs text-ink-3">Someone will be right over</span></span>
          </div>
          <p className={cn("mt-5 text-md", serif ? "font-['Young_Serif']" : "font-bold")}>Popular today</p>
          {[["Paneer tikka", "₹ 320"], ["Malabar parotta", "₹ 90"]].map(([d, p]) => (
            <div key={d} className="mt-2.5 flex items-center gap-3 rounded-xl border bg-surface p-3">
              <span className="grid h-4 w-4 place-items-center rounded-[3px] border-[1.5px] border-veg"><span className="h-1.5 w-1.5 rounded-full bg-veg" /></span>
              <span className="flex-1"><span className="block text-sm font-semibold">{d}</span><span className="tnum block text-xs text-ink-3">{p}</span></span>
              <span className="flex items-center gap-2 rounded-lg bg-brand px-1.5 py-1 text-brand-ink"><Minus size={13} aria-hidden /><span className="tnum text-xs font-bold">1</span><Plus size={13} aria-hidden /></span>
            </div>
          ))}
          <div className="mb-4 mt-5 flex h-11 items-center justify-center rounded-xl bg-brand text-sm font-bold text-brand-ink">View order · ₹ 410</div>
        </div>
      </div>
    </div>
  );
}
