/** All money is integer paise (minor units). Never floats. */
export type Paise = number;

const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const inr2 = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: 2, maximumFractionDigits: 2 });

export const rupees = (r: number): Paise => Math.round(r * 100);
export const fmt = (p: Paise) => (p % 100 === 0 ? inr.format(p / 100) : inr2.format(p / 100));

/** GST at a rate in basis points, rounded half-up to the paisa. */
export const taxOn = (p: Paise, bps: number): Paise => Math.floor((p * bps + 5000) / 10000);

/** Split an amount into n parts that always sum back to the total; earlier parts take the extra paise. */
export const splitEqual = (total: Paise, n: number): Paise[] => {
  const base = Math.floor(total / n);
  const rem = total - base * n;
  return Array.from({ length: n }, (_, i) => base + (i < rem ? 1 : 0));
};
