import { cn } from "@/lib/cn";
import { deriveBrand } from "@/lib/theme";

/** Restaurant monogram in its brand colour, darkened if needed so the white initials stay readable. */
export function Monogram({ name, color = "#282c80", size = 36, className, logo }: { name: string; color?: string; size?: number; className?: string; logo?: string | null }) {
  // The restaurant's own logo when it has one, on white so any logo stays visible on a coloured header.
  if (logo) return <img src={logo} alt="" aria-hidden width={size} height={size} className={cn("shrink-0 rounded-lg bg-white object-contain p-0.5", className)} style={{ width: size, height: size }} />;
  const initials = name.split(/\s+/).filter(Boolean).map((p) => p[0]).slice(0, 2).join("").toUpperCase();
  return (
    <span aria-hidden className={cn("grid shrink-0 place-items-center rounded-lg font-display font-bold text-white", className)}
      style={{ width: size, height: size, fontSize: size * 0.4, background: `hsl(${deriveBrand(color).vars["--brand"]})` }}>
      {initials}
    </span>
  );
}
