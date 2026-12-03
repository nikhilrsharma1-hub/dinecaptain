import type { Diet } from "../api";

const LABEL: Record<Diet, string> = { veg: "Vegetarian", egg: "Contains egg", nonveg: "Non-vegetarian" };

/** FSSAI-style mark: green dot (veg), amber dot (egg), brown triangle (non-veg). Shape differs as well as colour. */
export function DietMark({ diet, size = 16 }: { diet: Diet; size?: number }) {
  const color = diet === "veg" ? "hsl(var(--veg))" : diet === "egg" ? "hsl(var(--warn))" : "hsl(var(--nonveg))";
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" role="img" aria-label={LABEL[diet]} className="shrink-0">
      <rect x="1" y="1" width="14" height="14" rx="2.5" fill="none" stroke={color} strokeWidth="1.6" />
      {diet === "nonveg" ? <path d="M8 4.2 12 11H4z" fill={color} /> : <circle cx="8" cy="8" r="3.4" fill={color} />}
    </svg>
  );
}
export const DIET_LABEL = LABEL;
