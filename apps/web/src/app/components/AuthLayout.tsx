import type { ReactNode } from "react";
import { Link } from "react-router";
import { BellRing, ChefHat, ShieldCheck, Sparkles } from "lucide-react";
import { Logo } from "@/ui";

const POINTS = [
  { icon: BellRing, title: "Every table call answered", body: "Calls reach the right waiter in seconds, and escalate if nobody picks up." },
  { icon: ChefHat, title: "Kitchen and floor in sync", body: "Orders flow straight to the kitchen display with live timers." },
  { icon: Sparkles, title: "An operator that never sleeps", body: "E-Operator watches service and tells you what needs you, right now." },
  { icon: ShieldCheck, title: "Your data stays yours", body: "Each restaurant is sealed off from every other, down to the database." },
];

export function AuthLayout({ title, sub, children, footer, aside }: { title: ReactNode; sub?: ReactNode; children: ReactNode; footer?: ReactNode; aside?: ReactNode }) {
  return (
    <div className="grid min-h-dvh lg:grid-cols-[minmax(0,1fr)_minmax(460px,0.9fr)]" data-theme-scope>
      <div className="flex min-h-dvh flex-col px-5 py-6 sm:px-10 lg:px-16">
        <Link to="/" className="self-start rounded-md" aria-label="DineCaptain home"><Logo size={30} /></Link>
        <main className="mx-auto flex w-full max-w-[420px] flex-1 flex-col justify-center py-10">
          <h1 className="text-2xl font-extrabold tracking-tight sm:text-[32px] sm:leading-[38px]">{title}</h1>
          {sub && <p className="mt-2 text-md text-ink-2">{sub}</p>}
          <div className="mt-8">{children}</div>
          {footer && <div className="mt-8 text-center text-base text-ink-2">{footer}</div>}
        </main>
        <p className="text-center text-xs text-ink-3 lg:text-left">© {new Date().getFullYear()} DineCaptain · Made for Indian restaurants</p>
      </div>
      <aside className="relative hidden overflow-hidden bg-[hsl(237_52%_20%)] text-white lg:block" data-theme="dark" aria-label="About DineCaptain">
        <div aria-hidden className="absolute inset-0 opacity-[0.5]" style={{ background: "radial-gradient(1200px 600px at 110% -10%, hsl(237 60% 42%), transparent 60%), radial-gradient(800px 500px at -20% 110%, hsl(38 90% 45% / .35), transparent 60%)" }} />
        <svg aria-hidden className="absolute -right-24 top-24 h-[520px] w-[520px] text-white/[0.05]" viewBox="0 0 32 32" fill="none">
          <path d="M7 21.5h18" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
          <path d="M8.5 19.5a7.5 7.5 0 0 1 15 0" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
        </svg>
        <div className="relative flex h-full flex-col justify-center px-14 py-16 xl:px-20">
          {aside ?? (
            <>
              <p className="text-sm font-bold uppercase tracking-[0.14em] text-[hsl(40_95%_68%)]">The restaurant operating system</p>
              <h2 className="mt-4 max-w-[480px] font-display text-[40px] font-extrabold leading-[46px] tracking-tight">Run a calmer, faster floor from one place.</h2>
              <ul className="mt-12 grid max-w-[520px] gap-7">
                {POINTS.map(({ icon: Icon, title, body }) => (
                  <li key={title} className="flex gap-4">
                    <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-white/10 ring-1 ring-white/15"><Icon size={20} aria-hidden /></span>
                    <span>
                      <span className="block text-md font-bold">{title}</span>
                      <span className="mt-0.5 block text-base text-white/75">{body}</span>
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      </aside>
    </div>
  );
}
