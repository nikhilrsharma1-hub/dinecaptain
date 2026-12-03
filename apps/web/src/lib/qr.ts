import qrcode from "qrcode-generator";

/** A QR code as a grid of dark modules, made in the browser (nothing is sent anywhere). */
export interface QrMatrix { size: number; dark: (r: number, c: number) => boolean }

/** Medium error correction (15%): survives a scuffed table card or a small logo, and stays easy to scan. */
export function qrMatrix(text: string): QrMatrix {
  const q = qrcode(0, "M");
  q.addData(text, "Byte");
  q.make();
  return { size: q.getModuleCount(), dark: (r, c) => q.isDark(r, c) };
}

/** One SVG path for every dark module, with a 4-module quiet zone, in a viewBox of `size + 8` units. */
export function qrPath(m: QrMatrix): string {
  let d = "";
  for (let r = 0; r < m.size; r++) {
    let c = 0;
    while (c < m.size) {
      if (!m.dark(r, c)) { c++; continue; }
      const start = c;
      while (c < m.size && m.dark(r, c)) c++;
      d += `M${start + 4} ${r + 4}h${c - start}v1h-${c - start}z`;
    }
  }
  return d;
}

/** A standalone SVG file, for a printer or a designer. */
export function qrSvg(text: string, color = "#000000"): string {
  const m = qrMatrix(text);
  const n = m.size + 8;
  return `<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${n} ${n}" width="${n * 10}" height="${n * 10}" shape-rendering="crispEdges">` +
    `<rect width="${n}" height="${n}" fill="#ffffff"/><path fill="${color}" d="${qrPath(m)}"/></svg>`;
}

/** A PNG at print resolution (about 1200 px across), as a Blob. */
export async function qrPng(text: string, color = "#000000", px = 1200): Promise<Blob> {
  const m = qrMatrix(text);
  const n = m.size + 8;
  const cell = Math.max(1, Math.floor(px / n));
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = n * cell;
  const ctx = canvas.getContext("2d")!;
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = color;
  for (let r = 0; r < m.size; r++) for (let c = 0; c < m.size; c++) if (m.dark(r, c)) ctx.fillRect((c + 4) * cell, (r + 4) * cell, cell, cell);
  return new Promise((ok, fail) => canvas.toBlob((b) => (b ? ok(b) : fail(new Error("PNG failed"))), "image/png"));
}

export function download(name: string, data: Blob | string, type = "image/svg+xml") {
  const blob = typeof data === "string" ? new Blob([data], { type }) : data;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** A file-name-safe version of a label: "Table 5 (Patio)" -> "table-5-patio". */
export const fileSafe = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "code";

/** Dark enough on white to scan reliably? Scanners need strong contrast; pale brand colours fall back to black. */
export function scannableColor(hex: string): string {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) return "#000000";
  const v = parseInt(m[1], 16);
  const lin = (x: number) => { const s = x / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; };
  const L = 0.2126 * lin((v >> 16) & 255) + 0.7152 * lin((v >> 8) & 255) + 0.0722 * lin(v & 255);
  return (1.05 / (L + 0.05)) >= 7 ? `#${m[1]}` : "#000000";
}
