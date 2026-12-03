import { describe, expect, it } from "vitest";
import { fileSafe, qrMatrix, qrPath, qrSvg, scannableColor } from "./qr";

describe("qr", () => {
  it("makes a valid code with finder patterns in three corners", () => {
    const m = qrMatrix("https://spice-route.dinecaptain.com/t/abc123");
    expect(m.size).toBeGreaterThanOrEqual(21);
    expect((m.size - 17) % 4).toBe(0); // QR sizes are 21, 25, 29...
    for (const [r, c] of [[0, 0], [0, m.size - 7], [m.size - 7, 0]]) {
      expect(m.dark(r, c)).toBe(true); // outer ring of each finder pattern
      expect(m.dark(r + 1, c + 1)).toBe(false); // its light ring
      expect(m.dark(r + 3, c + 3)).toBe(true); // its centre
    }
  });

  it("draws one path inside a quiet zone", () => {
    const m = qrMatrix("hello");
    const d = qrPath(m);
    expect(d.startsWith("M4 4h7")).toBe(true); // top-left finder starts after the 4-module margin
    const svg = qrSvg("hello", "#123456");
    expect(svg).toContain(`viewBox="0 0 ${m.size + 8} ${m.size + 8}"`);
    expect(svg).toContain('fill="#123456"');
  });

  it("different addresses give different codes", () => {
    expect(qrPath(qrMatrix("https://a.example/t/1"))).not.toEqual(qrPath(qrMatrix("https://a.example/t/2")));
  });

  it("keeps only colours dark enough to scan", () => {
    expect(scannableColor("#1f2a6b")).toBe("#1f2a6b");
    expect(scannableColor("#f5c542")).toBe("#000000");
    expect(scannableColor("nonsense")).toBe("#000000");
  });

  it("makes safe file names", () => {
    expect(fileSafe("Table 5 (Patio)")).toBe("table-5-patio");
    expect(fileSafe("***")).toBe("code");
  });
});
