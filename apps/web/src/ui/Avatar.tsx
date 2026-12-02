import { cn } from "@/lib/cn";

const hues = [237, 200, 160, 28, 340, 270];
export function Avatar({ name, size = 32, className }: { name: string; size?: number; className?: string }) {
  const initials = name.split(" ").map((p) => p[0]).slice(0, 2).join("").toUpperCase();
  const hue = hues[[...name].reduce((a, c) => a + c.charCodeAt(0), 0) % hues.length];
  return (
    <span
      aria-hidden
      className={cn("inline-grid shrink-0 place-items-center rounded-full font-bold", className)}
      style={{ width: size, height: size, fontSize: size * 0.38, background: `hsl(${hue} 60% 92%)`, color: `hsl(${hue} 55% 28%)` }}
    >
      {initials}
    </span>
  );
}
