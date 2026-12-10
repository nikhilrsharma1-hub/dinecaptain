/** DineCaptain mark: a cloche whose handle is a captain's star-point. Saffron is kept for this mark. */
export function Logo({ size = 28, withWord = true, className }: { size?: number; withWord?: boolean; className?: string }) {
  return (
    <span className={"inline-flex items-center gap-2 " + (className ?? "")}>
      <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden>
        <rect width="32" height="32" rx="9" fill="hsl(var(--accent))" />
        <path d="M7 21.5h18" stroke="hsl(var(--accent-ink))" strokeWidth="2.2" strokeLinecap="round" />
        <path d="M8.5 19.5a7.5 7.5 0 0 1 15 0" fill="none" stroke="hsl(var(--accent-ink))" strokeWidth="2.2" strokeLinecap="round" />
        <path d="M16 7.2l1.2 2.5 2.6.3-1.9 1.8.5 2.6-2.4-1.3-2.4 1.3.5-2.6-1.9-1.8 2.6-.3z" fill="hsl(var(--accent-ink))" />
      </svg>
      {withWord && <span className="text-[17px] font-extrabold tracking-tight">DineCaptain</span>}
    </span>
  );
}
