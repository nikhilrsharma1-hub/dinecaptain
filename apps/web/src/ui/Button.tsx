import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import { cn } from "@/lib/cn";

type Variant = "primary" | "secondary" | "ghost" | "danger" | "success" | "accent";
type Size = "sm" | "md" | "lg" | "xl";

const variants: Record<Variant, string> = {
  primary: "bg-brand text-brand-ink hover:bg-brand-strong active:translate-y-px",
  secondary: "bg-surface text-ink border border-line-strong hover:bg-surface-3 active:translate-y-px",
  ghost: "text-ink-2 hover:bg-surface-3 hover:text-ink",
  danger: "bg-crit text-ink-inverse hover:brightness-95 active:translate-y-px",
  success: "bg-ok text-ink-inverse hover:brightness-95 active:translate-y-px",
  accent: "bg-accent text-accent-ink hover:brightness-95 active:translate-y-px",
};
const sizes: Record<Size, string> = {
  sm: "h-8 px-3 text-sm gap-1.5 rounded",
  md: "h-10 px-4 text-base gap-2 rounded-md",
  lg: "h-12 px-5 text-md gap-2 rounded-lg",
  xl: "h-14 px-6 text-lg gap-2.5 rounded-xl",
};

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
  icon?: ReactNode;
  block?: boolean;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "primary", size = "md", icon, block, className, children, ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      className={cn(
        "inline-flex select-none items-center justify-center whitespace-nowrap font-semibold transition-[background,filter,transform] disabled:pointer-events-none disabled:opacity-45",
        variants[variant],
        sizes[size],
        block && "w-full",
        className,
      )}
      {...rest}
    >
      {icon}
      {children}
    </button>
  );
});

export function IconButton({ label, className, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <button
      aria-label={label}
      title={label}
      className={cn("grid h-10 w-10 place-items-center rounded-md text-ink-2 transition hover:bg-surface-3 hover:text-ink", className)}
      {...rest}
    >
      {children}
    </button>
  );
}
