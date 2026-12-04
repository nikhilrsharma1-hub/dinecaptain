import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { Download, ExternalLink, Printer, RefreshCcw, ShieldCheck, Store, Users } from "lucide-react";
import { cn } from "@/lib/cn";
import { download, fileSafe, qrMatrix, qrPath, qrPng, qrSvg, scannableColor } from "@/lib/qr";
import { Alert, Button, Select, Spinner } from "@/ui";
import { api, ApiError, type QrKit, type QrTable, type TableAccess } from "../api";
import { confirmAsk } from "../components/Confirm";
import { CopyValue } from "../components/DnsGuide";
import { Monogram } from "../components/Monogram";
import { Loading, Page, Panel } from "../components/Page";
import { toast } from "../toast";
import { useApi } from "../useApi";

/** A QR code drawn as one SVG path. Always on white: scanners need the contrast, whatever the theme. */
export function QrCode({ value, color = "#000000", size = 160, label }: { value: string; color?: string; size?: number; label: string }) {
  const m = useMemo(() => qrMatrix(value), [value]);
  const n = m.size + 8;
  return (
    <svg viewBox={`0 0 ${n} ${n}`} width={size} height={size} role="img" aria-label={label} shapeRendering="crispEdges" className="block bg-white" data-qr-url={value}>
      <rect width={n} height={n} fill="#ffffff" />
      <path d={qrPath(m)} fill={color} />
    </svg>
  );
}

type Kind = "table" | "menu";

/** The printed card: restaurant, what to do, the code, and the table name in big letters. Always light: it goes on paper. */
export function QrCard({ kit, kind, table, className }: { kit: QrKit; kind: Kind; table?: QrTable & { section: string }; className?: string }) {
  const brand = kit.restaurant.primary_color;
  const ink = scannableColor(brand);
  const url = kind === "table" ? table!.url : kit.menu_url;
  return (
    <article className={cn("flex flex-col items-center overflow-hidden rounded-xl border border-black/10 bg-white text-center text-black", className)}
      aria-label={kind === "table" ? `Card for table ${table!.label}` : "Restaurant menu card"} style={{ fontFamily: kit.restaurant.display_font }}>
      <header className="flex w-full items-center justify-center gap-2 px-4 py-3" style={{ background: brand }}>
        <Monogram name={kit.restaurant.name} color={brand} logo={kit.restaurant.logo_url} size={28} className="rounded-full ring-2 ring-white/70" />
        <span className="truncate text-base font-bold text-white [text-shadow:0_1px_1px_rgb(0_0_0/0.25)]">{kit.restaurant.name}</span>
      </header>
      <div className="flex flex-1 flex-col items-center px-5 pb-4 pt-4">
        <p className="text-xl font-extrabold leading-tight">{kind === "table" ? "Scan to order" : "Scan for our menu"}</p>
        <p className="mt-1 text-xs text-black/60">{kind === "table" ? "Order, call a waiter and pay from your phone. No app needed." : "Browse dishes and prices on your phone."}</p>
        <div className="mt-3 rounded-lg p-1" style={{ boxShadow: `0 0 0 3px ${brand}` }}>
          <QrCode value={url} color={ink} size={170} label={kind === "table" ? `QR code for table ${table!.label}` : "QR code for the menu"} />
        </div>
        {kind === "table"
          ? <p className="mt-3 text-[28px] font-extrabold leading-none" style={{ color: ink }}>Table {table!.label}</p>
          : <p className="mt-3 text-sm font-semibold">To order, scan the code on your table.</p>}
        {kind === "table" && <p className="mt-1 text-xs text-black/60">{table!.section}</p>}
      </div>
      <footer className="w-full border-t border-black/10 px-3 py-1.5 font-mono text-[10px] text-black/70 [overflow-wrap:anywhere]">{kit.host}</footer>
    </article>
  );
}

const downloads = (url: string, name: string, color: string) => ({
  png: async () => download(`${name}.png`, await qrPng(url, color)),
  svg: () => download(`${name}.svg`, qrSvg(url, color)),
});

export function QrKitPage() {
  const r = useApi<QrKit>("/qr-kit");
  const [kit, setKit] = useState<QrKit | null>(null);
  const [section, setSection] = useState("all");
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => { if (r.data) setKit(r.data); }, [r.data]);
  if (!kit) return <Page title="QR codes"><Loading error={r.error} /></Page>;

  const ink = scannableColor(kit.restaurant.primary_color);
  const tables = kit.sections.flatMap((s) => s.tables.map((t) => ({ ...t, section: s.name, sectionId: s.id })));
  const shown = section === "all" ? tables : tables.filter((t) => t.sectionId === section);
  const printUrl = (layout: "sheet" | "tent" | "menu") => `/app/qr/print?layout=${layout}${section !== "all" && layout !== "menu" ? `&section=${section}` : ""}`;

  const setAccess = async (a: TableAccess) => {
    setBusy("access");
    try { setKit(await api<QrKit>("/tenant/table-access", { method: "PATCH", body: { table_access: a } })); toast(a === "staff_opens" ? "Staff now open tables before guests can order" : "Guests can now start a visit by scanning"); }
    catch (e) { toast(e instanceof ApiError ? e.message : "That didn't work. Try again.", "crit"); }
    setBusy(null);
  };
  const replace = async (t: QrTable) => {
    if (!(await confirmAsk({ title: `Replace the code for table ${t.label}?`, body: "The printed code on that table stops working straight away. Print the new card and put it on the table.", cta: "Replace code", danger: true }))) return;
    setBusy(t.id);
    try { await api(`/tables/${t.id}/qr/rotate`, { method: "POST" }); await r.reload(); toast(`Table ${t.label} has a new code. Print its card.`); }
    catch (e) { toast(e instanceof ApiError ? e.message : "That didn't work. Try again.", "crit"); }
    setBusy(null);
  };

  return (
    <Page title="QR codes" sub="Print branded codes for your tables and your door. They use your DineCaptain address, so they keep working whatever else changes.">
      <div className="grid gap-5">
        <Panel title="Who can start a visit at a table?">
          <div className="grid gap-3 md:grid-cols-2" role="radiogroup" aria-label="Who can start a visit">
            {([
              ["staff_opens", ShieldCheck, "Staff open the table first", "Recommended. When guests sit down, a waiter opens the table in the app, then the code works. A photo of the code can't be used to order from outside."],
              ["guest_starts", Users, "Guests start by scanning", "Quickest. Scanning a free table starts a visit. Staff see it on the live floor. Fine for counters and cafés; anyone with a photo of the code could order to that table."],
            ] as const).map(([value, Icon, title, body]) => (
              <button key={value} role="radio" aria-checked={kit.table_access === value} disabled={busy === "access"} onClick={() => kit.table_access !== value && void setAccess(value)}
                className={cn("flex gap-3 rounded-lg border p-4 text-left transition", kit.table_access === value ? "border-brand bg-brand-soft" : "hover:bg-surface-2")}>
                <Icon size={20} className={kit.table_access === value ? "text-brand" : "text-ink-2"} aria-hidden />
                <span><span className="block font-bold">{title}</span><span className="mt-1 block text-sm text-ink-2">{body}</span></span>
              </button>
            ))}
          </div>
        </Panel>

        <Panel title="Table codes" sub="One per table. Print on card, or send the files to a printer.">
          {tables.length === 0 ? (
            <Alert tone="info" title="No tables yet">Add tables on the <Link className="font-semibold underline" to="/app/floor">floor plan</Link>, then come back to print their codes.</Alert>
          ) : (<>
            <div className="flex flex-wrap items-end gap-3">
              {kit.sections.length > 1 && (
                <label className="grid gap-1.5 text-sm font-semibold">Section
                  <Select value={section} onChange={(e) => setSection(e.target.value)}>
                    <option value="all">All sections ({tables.length} tables)</option>
                    {kit.sections.map((s) => <option key={s.id} value={s.id}>{s.name} ({s.tables.length})</option>)}
                  </Select>
                </label>
              )}
              <a href={printUrl("sheet")} target="_blank" rel="noreferrer" className="inline-flex h-10 items-center gap-2 rounded-md bg-brand px-4 text-sm font-semibold text-brand-ink hover:opacity-95">
                <Printer size={16} aria-hidden /> Print cards (4 per A4)</a>
              <a href={printUrl("tent")} target="_blank" rel="noreferrer" className="inline-flex h-10 items-center gap-2 rounded-md border px-4 text-sm font-semibold hover:bg-surface-2">
                <Printer size={16} aria-hidden /> Print tent cards (fold in half)</a>
            </div>
            <p className="mt-2 text-xs text-ink-2">In the print window, choose “Save as PDF” to send the file to a print shop.</p>
            <ul className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4" aria-label="Table cards">
              {shown.map((t) => {
                const d = downloads(t.url, `table-${fileSafe(t.label)}`, ink);
                return (
                  <li key={t.id} className="grid gap-2">
                    <QrCard kit={kit} kind="table" table={t} />
                    <div className="flex flex-wrap gap-1.5">
                      <Button size="sm" variant="secondary" icon={<Download size={14} aria-hidden />} onClick={() => void d.png()} aria-label={`Download PNG for table ${t.label}`}>PNG</Button>
                      <Button size="sm" variant="secondary" icon={<Download size={14} aria-hidden />} onClick={d.svg} aria-label={`Download SVG for table ${t.label}`}>SVG</Button>
                      <Button size="sm" variant="ghost" disabled={busy === t.id} icon={busy === t.id ? <Spinner size={14} /> : <RefreshCcw size={14} aria-hidden />} onClick={() => void replace(t)} aria-label={`Replace the code for table ${t.label}`}>Replace</Button>
                    </div>
                  </li>
                );
              })}
            </ul>
          </>)}
        </Panel>

        <Panel title="Restaurant code" sub="For the door, the counter, flyers or your social media. It opens your menu to browse; ordering still needs a table's code.">
          <div className="grid items-start gap-5 md:grid-cols-[260px_minmax(0,1fr)]">
            <QrCard kit={kit} kind="menu" />
            <div className="grid gap-3">
              <div><p className="text-sm font-semibold">Menu link</p><CopyValue value={kit.menu_url} label="menu link" strong /></div>
              <div className="flex flex-wrap gap-2">
                <a href={printUrl("menu")} target="_blank" rel="noreferrer" className="inline-flex h-10 items-center gap-2 rounded-md border px-4 text-sm font-semibold hover:bg-surface-2"><Printer size={16} aria-hidden /> Print poster</a>
                <Button variant="secondary" icon={<Download size={15} aria-hidden />} onClick={() => void downloads(kit.menu_url, "menu", ink).png()}>PNG</Button>
                <Button variant="secondary" icon={<Download size={15} aria-hidden />} onClick={downloads(kit.menu_url, "menu", ink).svg}>SVG</Button>
                <a href={kit.menu_url} target="_blank" rel="noreferrer" className="inline-flex h-10 items-center gap-2 rounded-md px-3 text-sm font-semibold text-ink-2 hover:bg-surface-2"><ExternalLink size={15} aria-hidden /> Open menu</a>
              </div>
              <div className="grid gap-3 border-t pt-3">
                {[["Takeaway link", "order", "Customers order ahead and collect at the counter (switch takeaway on under Customers)."],
                  ["Rewards link", "rewards", "Guests join your rewards (switch rewards on under Customers)."]].map(([label, path, hint]) => {
                  const url = kit.menu_url.replace(/\/menu$/, `/${path}`);
                  return (
                    <div key={path}>
                      <p className="text-sm font-semibold">{label}</p>
                      <CopyValue value={url} label={label.toLowerCase()} strong />
                      <p className="text-xs text-ink-2">{hint}</p>
                      <div className="mt-1.5 flex gap-2">
                        <Button size="sm" variant="secondary" icon={<Download size={14} aria-hidden />} onClick={() => void downloads(url, path, ink).png()}>QR PNG</Button>
                        <Button size="sm" variant="secondary" icon={<Download size={14} aria-hidden />} onClick={downloads(url, path, ink).svg}>QR SVG</Button>
                      </div>
                    </div>
                  );
                })}
              </div>
              <p className="text-xs text-ink-2"><Store size={13} className="mr-1 inline" aria-hidden />Codes are made on this device. Your logo and colour come from <Link className="underline" to="/app/settings?tab=branding">Branding</Link>.</p>
            </div>
          </div>
        </Panel>
      </div>
    </Page>
  );
}

/** Print view, opened in its own tab: cards only, laid out for paper, then the browser's print dialog. */
export function QrPrintPage() {
  const [params] = useSearchParams();
  const layout = (params.get("layout") ?? "sheet") as "sheet" | "tent" | "menu";
  const section = params.get("section");
  const r = useApi<QrKit>("/qr-kit");
  const kit = r.data;
  useEffect(() => {
    document.documentElement.dataset.theme = "light";
    if (kit) { document.title = `${kit.restaurant.name} · QR codes`; const t = window.setTimeout(() => window.print(), 600); return () => window.clearTimeout(t); }
  }, [kit]);
  if (!kit) return <Loading error={r.error} />;
  const tables = kit.sections.filter((s) => !section || s.id === section).flatMap((s) => s.tables.map((t) => ({ ...t, section: s.name })));
  const page = layout === "sheet" ? "@page { size: A4 portrait; margin: 8mm; }" : layout === "tent" ? "@page { size: A4 portrait; margin: 0; }" : "@page { size: A4 portrait; margin: 12mm; }";
  return (
    <main className="min-h-dvh bg-surface-3 p-6 print:bg-white print:p-0">
      <style>{`${page} @media print { .qr-page { break-after: page; } .qr-page:last-child { break-after: auto; } }`}</style>
      <div className="mx-auto mb-4 flex max-w-[210mm] items-center justify-between gap-3 print:hidden">
        <p className="text-sm text-ink-2">{layout === "menu" ? "Restaurant poster" : `${tables.length} ${tables.length === 1 ? "card" : "cards"}`} · A4. Choose “Save as PDF” to send it to a print shop.</p>
        <Button icon={<Printer size={16} aria-hidden />} onClick={() => window.print()}>Print</Button>
      </div>
      {layout === "menu" && (
        <section className="qr-page mx-auto grid h-[270mm] max-w-[186mm] place-items-center bg-white">
          <QrCard kit={kit} kind="menu" className="w-[120mm] [&_svg]:!h-[90mm] [&_svg]:!w-[90mm]" />
        </section>
      )}
      {layout === "sheet" && chunk(tables, 4).map((group, i) => (
        <section key={i} className="qr-page mx-auto grid h-[281mm] max-w-[194mm] grid-cols-2 grid-rows-2 gap-[6mm] bg-white">
          {group.map((t) => <QrCard key={t.id} kit={kit} kind="table" table={t} className="h-full rounded-none border-dashed" />)}
        </section>
      ))}
      {layout === "tent" && tables.map((t) => (
        // A4 folded across the middle stands on the table: the top half is upside down so both faces read upright.
        <section key={t.id} className="qr-page mx-auto grid h-[297mm] max-w-[210mm] grid-rows-2 bg-white">
          <div className="grid rotate-180 place-items-center border-b border-dashed border-black/30"><QrCard kit={kit} kind="table" table={t} className="w-[105mm] border-0" /></div>
          <div className="grid place-items-center"><QrCard kit={kit} kind="table" table={t} className="w-[105mm] border-0" /></div>
        </section>
      ))}
    </main>
  );
}

function chunk<T>(xs: T[], n: number): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < xs.length; i += n) out.push(xs.slice(i, i + n));
  return out;
}
