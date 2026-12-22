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
          <h1 className="text-2xl font-bold tracking-tight sm:text-[30px] sm:leading-[36px]">{title}</h1>
          {sub && <p className="mt-2 text-md text-ink-3">{sub}</p>}
          <div className="mt-8">{children}</div>
          {footer && <div className="mt-8 text-center text-base text-ink-2">{footer}</div>}
        </main>
        <p className="text-center text-xs text-ink-3 lg:text-left">© {new Date().getFullYear()} DineCaptain · Made for Indian restaurants</p>
      </div>
      {/* The same flat ink panel as the workspace menu: no gradient, no watermark. */}
      <aside className="hidden bg-side text-ink lg:block" data-theme="dark" aria-label="About DineCaptain">
        <div className="relative flex h-full flex-col justify-center px-14 py-16 xl:px-20">
          {aside ?? (
            <>
              <p className="text-xs font-semibold uppercase tracking-[0.08em] text-accent">The restaurant operating system</p>
              <h2 className="mt-4 max-w-[480px] text-[34px] font-bold leading-[42px] tracking-tight">Run a calmer, faster floor from one place.</h2>
              <ul className="mt-12 grid max-w-[520px] gap-7">
                {POINTS.map(({ icon: Icon, title, body }) => (
                  <li key={title} className="flex gap-4">
                    <span className="grid h-11 w-11 shrink-0 place-items-center rounded-lg bg-ink/10"><Icon size={20} aria-hidden /></span>
                    <span>
                      <span className="block text-md font-semibold">{title}</span>
                      <span className="mt-0.5 block text-base text-ink-2">{body}</span>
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
