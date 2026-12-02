/**
 * White-label theming. A restaurant picks one brand colour; we derive the
 * --brand* tokens from it and guarantee readable contrast. If the chosen colour
 * can't carry white text at WCAG AA (4.5:1) we darken it for filled controls and
 * keep the original only as a decorative tint, so no tenant can ship an illegible app.
 */
export type Rgb = [number, number, number];
export type Hsl = [number, number, number];

export const hexToRgb = (hex: string): Rgb => {
  const h = hex.replace("#", "");
  const n = parseInt(h.length === 3 ? h.split("").map((c) => c + c).join("") : h, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
};

const lin = (c: number) => {
  const s = c / 255;
  return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
};
export const luminance = ([r, g, b]: Rgb) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
export const contrast = (a: Rgb, b: Rgb) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

export const rgbToHsl = ([r, g, b]: Rgb): Hsl => {
  const [R, G, B] = [r / 255, g / 255, b / 255];
  const max = Math.max(R, G, B), min = Math.min(R, G, B);
  const l = (max + min) / 2;
  if (max === min) return [0, 0, l * 100];
  const d = max - min;
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  const h = max === R ? (G - B) / d + (G < B ? 6 : 0) : max === G ? (B - R) / d + 2 : (R - G) / d + 4;
  return [h * 60, s * 100, l * 100];
};

export const hslToRgb = ([h, s, l]: Hsl): Rgb => {
  const S = s / 100, L = l / 100;
  const k = (n: number) => (n + h / 30) % 12;
  const a = S * Math.min(L, 1 - L);
  const f = (n: number) => L - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
  return [Math.round(f(0) * 255), Math.round(f(8) * 255), Math.round(f(4) * 255)];
};

const WHITE: Rgb = [255, 255, 255];
const chan = ([h, s, l]: Hsl) => `${h.toFixed(1)} ${s.toFixed(1)}% ${l.toFixed(1)}%`;

export interface BrandTokens {
  vars: Record<string, string>;
  /** true when we had to darken the chosen colour to keep text readable */
  adjusted: boolean;
  /** contrast of white text on the final filled brand colour */
  ratio: number;
}

export function deriveBrand(hex: string): BrandTokens {
  const [h, s, l0] = rgbToHsl(hexToRgb(hex));
  let l = l0;
  while (contrast(hslToRgb([h, s, l]), WHITE) < 4.5 && l > 5) l -= 1;
  const ratio = contrast(hslToRgb([h, s, l]), WHITE);
  return {
    adjusted: Math.abs(l - l0) > 0.5,
    ratio,
    vars: {
      "--brand": chan([h, s, l]),
      "--brand-strong": chan([h, Math.min(100, s + 4), Math.max(4, l - 8)]),
      "--brand-soft": chan([h, Math.min(90, s * 0.9 + 10), 95]),
      "--brand-ink": "0 0% 100%",
    },
  };
}
