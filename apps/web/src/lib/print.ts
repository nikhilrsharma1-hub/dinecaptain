/** Printing to receipt printers (58 or 80 mm thermal rolls, or A4) from the browser.
 *
 * A USB or network receipt printer installed on the device as a normal printer works with these. To print kitchen tickets
 * without the print dialog, open the kitchen screen in Chrome started with --kiosk-printing (see the help text in the app).
 */
import type { KdsTicket } from "@/app/api";

export type Paper = "58" | "80" | "a4";
const KEY = "dc:paper";

export function paper(): Paper {
  const v = localStorage.getItem(KEY);
  return v === "58" || v === "a4" ? v : "80";
}
export function setPaper(p: Paper) { localStorage.setItem(KEY, p); }

/** @page rules for the chosen paper: a roll is as long as the content. */
export function pageCss(p: Paper = paper()): string {
  if (p === "a4") return "@page { size: A4; margin: 12mm; }";
  return `@page { size: ${p}mm auto; margin: 2mm 3mm; } @media print { html, body { width: ${p === "58" ? 52 : 74}mm; } }`;
}

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

/** A kitchen order ticket as a self-contained page: big table name, quantities first, allergies boxed. */
export function ticketHtml(t: KdsTicket, station: string | null, p: Paper = paper()): string {
  const time = new Date(t.created_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
  const items = t.items.map((i) => `<tr><td class="q">${i.qty}</td><td><b>${esc(i.name)}</b>${
    i.modifiers.length ? `<div class="m">${esc(i.modifiers.map((m) => m.name).join(" · "))}</div>` : ""}${
    i.note ? `<div class="n">“${esc(i.note)}”</div>` : ""}</td></tr>`).join("");
  return `<!doctype html><html><head><meta charset="utf-8"><title>KOT ${t.number}</title><style>
${pageCss(p)}
* { box-sizing: border-box; } body { margin: 0; font: 13px/1.35 system-ui, sans-serif; color: #000; }
h1 { margin: 0; font-size: ${p === "58" ? 22 : 28}px; line-height: 1.1; } .row { display: flex; justify-content: space-between; gap: 8px; }
.meta { font-size: 11px; margin: 2px 0 6px; } table { width: 100%; border-collapse: collapse; } td { vertical-align: top; padding: 4px 0; border-top: 1px dashed #000; }
.q { width: 2.2em; font-size: 18px; font-weight: 800; } b { font-size: 15px; } .m { font-size: 12px; } .n { font-size: 12px; font-style: italic; }
.alert { border: 2px solid #000; padding: 4px 6px; margin: 6px 0; font-weight: 800; } .note { font-style: italic; margin: 4px 0; } .end { border-top: 1px dashed #000; margin-top: 4px; padding-top: 4px; font-size: 11px; text-align: center; }
</style></head><body>
<div class="row"><h1>${esc(t.table_label)}</h1><h1>#${t.number}</h1></div>
<div class="meta">${esc(station ?? "Kitchen")} · ${time} · ${t.source === "guest" ? "Guest phone" : "Waiter"}${t.takeaway && t.contact_name ? ` · ${esc(t.contact_name)}` : ""}</div>
${t.allergy_note ? `<div class="alert">ALLERGY: ${esc(t.allergy_note)}</div>` : ""}${t.note ? `<div class="note">“${esc(t.note)}”</div>` : ""}
<table>${items}</table><div class="end">${t.items.reduce((n, i) => n + i.qty, 0)} items</div>
</body></html>`;
}

/** Prints a self-contained page through a hidden frame, so the screen behind it is left alone. */
export function printHtml(html: string): Promise<void> {
  return new Promise((done) => {
    const frame = document.createElement("iframe");
    frame.setAttribute("aria-hidden", "true");
    frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;visibility:hidden";
    frame.srcdoc = html;
    frame.onload = () => {
      const w = frame.contentWindow!;
      const finish = () => { frame.remove(); done(); };
      w.addEventListener("afterprint", () => setTimeout(finish, 100));
      w.focus();
      w.print();
      setTimeout(finish, 60_000); // some browsers never send afterprint
    };
    document.body.appendChild(frame);
  });
}

/** Tickets already printed on this device for a station, so auto-print never repeats one after a reload. */
export function printedTickets(station: string | null): Set<string> {
  try { return new Set(JSON.parse(localStorage.getItem(`dc:printed:${station ?? "all"}`) ?? "[]") as string[]); } catch { return new Set(); }
}
export function rememberPrinted(station: string | null, ids: Set<string>) {
  localStorage.setItem(`dc:printed:${station ?? "all"}`, JSON.stringify([...ids].slice(-300)));
}
