import { contrast, deriveBrand, hexToRgb, hslToRgb } from "./theme";
import { splitEqual, taxOn, rupees } from "./money";

const WHITE = [255, 255, 255] as const;
const toRgb = (chan: string) => {
  const [h, s, l] = chan.replace(/%/g, "").split(" ").map(Number);
  return hslToRgb([h, s, l]);
};

describe("deriveBrand", () => {
  it.each(["#f7d117", "#ffc0cb", "#0e9f6e", "#c8102e", "#23266b", "#ffffff"])(
    "keeps white text at AA contrast for %s",
    (hex) => {
      const t = deriveBrand(hex);
      expect(contrast(toRgb(t.vars["--brand"]), [...WHITE])).toBeGreaterThanOrEqual(4.5);
    },
  );
  it("leaves an already-dark colour unchanged", () => {
    expect(deriveBrand("#23266b").adjusted).toBe(false);
  });
  it("flags a light colour as adjusted", () => {
    expect(deriveBrand("#f7d117").adjusted).toBe(true);
  });
  it("parses short hex", () => expect(hexToRgb("#fff")).toEqual([255, 255, 255]));
});

describe("money", () => {
  it("splits so parts always sum to the total", () => {
    for (const [t, n] of [[100001, 3], [73000, 4], [1, 2], [99999, 7]]) {
      const parts = splitEqual(t, n);
      expect(parts.reduce((a, b) => a + b, 0)).toBe(t);
      expect(Math.max(...parts) - Math.min(...parts)).toBeLessThanOrEqual(1);
    }
  });
  it("rounds GST half-up to the paisa", () => {
    expect(taxOn(rupees(730), 500)).toBe(3650);
    expect(taxOn(1, 500)).toBe(0);
    expect(taxOn(10, 500)).toBe(1);
  });
});
