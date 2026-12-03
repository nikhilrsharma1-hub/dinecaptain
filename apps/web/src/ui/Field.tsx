import { forwardRef, useId, useState, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes } from "react";
import { AlertCircle, CheckCircle2, Eye, EyeOff, Info, Loader2 } from "lucide-react";
import { cn } from "@/lib/cn";

const control =
  "h-11 w-full rounded-md border border-line-strong bg-surface px-3.5 text-md text-ink outline-none transition placeholder:text-ink-3 hover:border-ink-3 focus:border-brand focus:ring-4 focus:ring-brand/15 aria-[invalid=true]:border-crit aria-[invalid=true]:focus:ring-crit/15 disabled:bg-surface-3 disabled:text-ink-3 sm:text-base";

interface FieldProps {
  label: ReactNode;
  error?: string;
  hint?: ReactNode;
  optional?: boolean;
  children: (p: { id: string; "aria-invalid": boolean; "aria-describedby"?: string }) => ReactNode;
  className?: string;
  trailing?: ReactNode;
  /** Gives the control a stable id (f-<name>) so forms can focus the first invalid field. */
  name?: string;
}

export function Field({ label, error, hint, optional, children, className, trailing, name }: FieldProps) {
  const auto = useId();
  const id = name ? `f-${name}` : auto;
  const describedBy = error ? `${id}-err` : hint ? `${id}-hint` : undefined;
  return (
    <div className={cn("flex flex-col gap-1.5", className)}>
      <div className="flex items-baseline justify-between gap-2">
        <label htmlFor={id} className="text-sm font-semibold text-ink">
          {label}
          {optional && <span className="ml-1.5 font-normal text-ink-3">optional</span>}
        </label>
        {trailing}
      </div>
      {children({ id, "aria-invalid": !!error, "aria-describedby": describedBy })}
      {error ? (
        <p id={`${id}-err`} className="flex items-start gap-1.5 text-sm font-medium text-crit">
          <AlertCircle size={15} className="mt-[2px] shrink-0" aria-hidden />
          {error}
        </p>
      ) : hint ? (
        <p id={`${id}-hint`} className="text-sm text-ink-3">{hint}</p>
      ) : null}
    </div>
  );
}

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(function Input({ className, ...rest }, ref) {
  return <input ref={ref} className={cn(control, className)} {...rest} />;
});

export function Select({ className, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select className={cn(control, "appearance-none bg-[length:16px] bg-[right_12px_center] bg-no-repeat pr-10", className)}
      style={{ backgroundImage: "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23777' stroke-width='2'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E\")" }}
      {...rest}>
      {children}
    </select>
  );
}

export function PasswordInput(props: InputHTMLAttributes<HTMLInputElement>) {
  const [show, setShow] = useState(false);
  return (
    <div className="relative">
      <Input {...props} type={show ? "text" : "password"} className="pr-12" />
      <button
        type="button"
        onClick={() => setShow((s) => !s)}
        aria-label={show ? "Hide password" : "Show password"}
        aria-pressed={show}
        className="absolute right-1 top-1/2 grid h-9 w-10 -translate-y-1/2 place-items-center rounded-md text-ink-3 hover:bg-surface-3 hover:text-ink"
      >
        {show ? <EyeOff size={18} /> : <Eye size={18} />}
      </button>
    </div>
  );
}

/** Mirrors the API's rules (services/api/app/security.py) so people see problems before submitting. */
export function passwordScore(pw: string): { score: 0 | 1 | 2 | 3 | 4; label: string } {
  if (!pw) return { score: 0, label: "" };
  const classes = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((r) => r.test(pw)).length;
  if (pw.length < 10) return { score: 1, label: "Too short: use at least 10 characters" };
  if (new Set(pw).size < 5) return { score: 1, label: "Too repetitive" };
  if (pw.length < 16 && classes < 3) return { score: 2, label: "Add a number, symbol or capital letter" };
  if (pw.length >= 16 || classes === 4) return { score: 4, label: "Strong password" };
  return { score: 3, label: "Good password" };
}

export function PasswordMeter({ value }: { value: string }) {
  const { score, label } = passwordScore(value);
  if (!value) return <p className="text-sm text-ink-3">At least 10 characters, with a mix of letters, numbers or symbols.</p>;
  const tone = score <= 1 ? "bg-crit" : score === 2 ? "bg-warn" : "bg-ok";
  const text = score <= 1 ? "text-crit" : score === 2 ? "text-warn" : "text-ok";
  return (
    <div aria-live="polite">
      <div className="flex gap-1" aria-hidden>
        {[1, 2, 3, 4].map((i) => <span key={i} className={cn("h-1 flex-1 rounded-full transition-colors", i <= score ? tone : "bg-line")} />)}
      </div>
      <p className={cn("mt-1.5 text-sm font-medium", text)}>{label}</p>
    </div>
  );
}

export function Alert({ tone = "crit", title, children, className }: { tone?: "crit" | "ok" | "info" | "warn"; title?: ReactNode; children?: ReactNode; className?: string }) {
  const Icon = tone === "ok" ? CheckCircle2 : tone === "crit" || tone === "warn" ? AlertCircle : Info;
  const tones = { crit: "bg-crit-soft text-crit", ok: "bg-ok-soft text-ok", info: "bg-info-soft text-info", warn: "bg-warn-soft text-warn" };
  return (
    <div role={tone === "crit" ? "alert" : "status"} className={cn("flex gap-3 rounded-lg px-4 py-3", tones[tone], className)}>
      <Icon size={18} className="mt-[1px] shrink-0" aria-hidden />
      <div className="min-w-0 text-sm">
        {title && <p className={cn("font-bold", tone === "info" && "text-ink")}>{title}</p>}
        {children && <div className="text-ink-2 [&_a]:font-semibold [&_a]:text-ink [&_a]:underline">{children}</div>}
      </div>
    </div>
  );
}

export function Spinner({ size = 18, className }: { size?: number; className?: string }) {
  return <Loader2 size={size} className={cn("animate-spin", className)} aria-hidden />;
}
