import type { Config } from "tailwindcss";

const c = (v: string) => `hsl(var(--${v}) / <alpha-value>)`;

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: ["class", '[data-theme="dark"]'],
  theme: {
    extend: {
      colors: {
        canvas: c("canvas"),
        surface: { DEFAULT: c("surface"), 2: c("surface-2"), 3: c("surface-3") },
        ink: { DEFAULT: c("ink"), 2: c("ink-2"), 3: c("ink-3"), inverse: c("ink-inverse") },
        line: { DEFAULT: c("line"), strong: c("line-strong") },
        brand: { DEFAULT: c("brand"), strong: c("brand-strong"), soft: c("brand-soft"), ink: c("brand-ink") },
        accent: { DEFAULT: c("accent"), soft: c("accent-soft"), ink: c("accent-ink"), text: c("accent-text") },
        ok: { DEFAULT: c("ok"), soft: c("ok-soft") },
        warn: { DEFAULT: c("warn"), soft: c("warn-soft") },
        crit: { DEFAULT: c("crit"), soft: c("crit-soft") },
        info: { DEFAULT: c("info"), soft: c("info-soft") },
        st: { seat: c("st-seat"), dine: c("st-dine"), call: c("st-call"), reset: c("st-reset") },
        side: c("side"),
        veg: c("veg"),
        nonveg: c("nonveg"),
      },
      fontFamily: {
        sans: ['"Plus Jakarta Sans Variable"', '"Noto Sans Devanagari Variable"', "system-ui", "sans-serif"],
        display: ["var(--font-display)", '"Plus Jakarta Sans Variable"', "serif"],
      },
      fontSize: {
        "2xs": ["11px", "14px"],
        xs: ["12px", "16px"],
        sm: ["13px", "18px"],
        base: ["14px", "20px"],
        md: ["16px", "24px"],
        lg: ["18px", "26px"],
        xl: ["22px", "28px"],
        "2xl": ["28px", "34px"],
        "3xl": ["36px", "40px"],
        "4xl": ["48px", "52px"],
      },
      borderRadius: { sm: "6px", DEFAULT: "8px", md: "8px", lg: "10px", xl: "12px", "2xl": "16px", "3xl": "24px" },
      boxShadow: {
        card: "0 1px 1px hsl(var(--ink) / 0.08)",
        pop: "0 12px 32px -8px hsl(var(--ink) / 0.18), 0 2px 6px hsl(var(--ink) / 0.08)",
        device: "0 0 0 1px hsl(var(--ink) / 0.08), 0 30px 60px -20px hsl(var(--ink) / 0.35)",
      },
      keyframes: {
        "pulse-ring": { "0%": { boxShadow: "0 0 0 0 hsl(var(--crit) / 0.45)" }, "100%": { boxShadow: "0 0 0 10px hsl(var(--crit) / 0)" } },
        "slide-up": { from: { transform: "translateY(12px)", opacity: "0" }, to: { transform: "none", opacity: "1" } },
        "fade-in": { from: { opacity: "0" }, to: { opacity: "1" } },
      },
      animation: {
        "pulse-ring": "pulse-ring 1.6s ease-out infinite",
        "slide-up": "slide-up 220ms cubic-bezier(.2,.8,.2,1)",
        "fade-in": "fade-in 160ms ease-out",
      },
    },
  },
  plugins: [],
} satisfies Config;
