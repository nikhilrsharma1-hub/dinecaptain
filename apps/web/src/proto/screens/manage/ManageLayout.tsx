import { useState, type ReactNode } from "react";
import {
  Sparkles, LayoutGrid, CalendarClock, ReceiptText, ChefHat, Users, Wallet, BookOpen, Cctv, Activity, ShieldAlert, BarChart3, Settings, Search, Bell, ChevronDown, Menu as MenuIcon, X, Boxes,
} from "lucide-react";
import { cn } from "@/lib/cn";
import { Avatar, Logo, Dot } from "@/ui";
import { RESTAURANT } from "../../data";
import { useStore } from "../../store";

export type ManageView = "eoperator" | "floor" | string;
const NAV: { id: string; label: string; icon: typeof Sparkles; phase?: number }[] = [
  { id: "eoperator", label: "E-Operator", icon: Sparkles },
  { id: "floor", label: "Live floor", icon: LayoutGrid },
  { id: "reception", label: "Reception", icon: CalendarClock, phase: 3 },
  { id: "orders", label: "Orders", icon: ReceiptText, phase: 3 },
  { id: "kitchen-m", label: "Kitchen", icon: ChefHat, phase: 3 },
  { id: "staff", label: "Staff", icon: Users, phase: 2 },
  { id: "billing", label: "Billing", icon: Wallet, phase: 4 },
  { id: "menu", label: "Menu", icon: BookOpen, phase: 2 },
  { id: "inventory", label: "Inventory", icon: Boxes, phase: 7 },
  { id: "vms", label: "Cameras", icon: Cctv, phase: 5 },
  { id: "nms", label: "Camera health", icon: Activity, phase: 5 },
  { id: "incidents", label: "Incidents", icon: ShieldAlert, phase: 5 },
  { id: "reports", label: "Reports", icon: BarChart3, phase: 4 },
  { id: "settings", label: "Settings", icon: Settings, phase: 1 },
];
export const navPhase = (id: string) => NAV.find((n) => n.id === id);

export function ManageLayout({ view, onView, children }: { view: ManageView; onView: (v: string) => void; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const attention = useStore((s) => s.tasks.filter((t) => t.state === "assigned").length);
  const nav = (
    <nav aria-label="Workspace" className="flex flex-col gap-0.5 p-3">
      {NAV.map((n) => {
        const Icon = n.icon;
        const active = view === n.id;
        return (
          <button
            key={n.id}
            onClick={() => { onView(n.id); setOpen(false); }}
            aria-current={active ? "page" : undefined}
            className={cn(
              "group flex h-10 items-center gap-3 rounded-md px-3 text-[13.5px] font-semibold transition",
              active ? "bg-brand text-brand-ink" : "text-ink-2 hover:bg-surface-3 hover:text-ink",
            )}
          >
            <Icon size={18} strokeWidth={2} className={active ? "" : "text-ink-3 group-hover:text-ink-2"} />
            <span className="flex-1 text-left">{n.label}</span>
            {n.id === "eoperator" && attention > 0 && (
              <span className={cn("tnum grid h-5 min-w-5 place-items-center rounded-full px-1.5 text-2xs font-bold", active ? "bg-white/20" : "bg-crit text-ink-inverse")}>{attention}</span>
            )}
            {n.phase && !active && <span className="text-2xs font-semibold">P{n.phase}</span>}
          </button>
        );
      })}
    </nav>
  );

  return (
    <div className="flex min-h-[calc(100dvh-57px)] bg-canvas">
      <aside className="sticky top-[57px] hidden h-[calc(100dvh-57px)] w-[232px] shrink-0 flex-col border-r bg-surface lg:flex">
        <div className="border-b px-4 py-3">
          <button className="flex w-full items-center gap-3 rounded-lg p-1.5 text-left hover:bg-surface-3">
            <span className="grid h-9 w-9 place-items-center rounded-lg bg-[#b4441f] font-display text-[15px] text-white">UT</span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm font-bold">{RESTAURANT.name}</span>
              <span className="block truncate text-xs text-ink-3">{RESTAURANT.outlet}</span>
            </span>
            <ChevronDown size={16} className="text-ink-3" />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto">{nav}</div>
        <div className="border-t p-4"><Logo size={22} /></div>
      </aside>

      {open && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <button aria-label="Close menu" className="absolute inset-0 bg-ink/40" onClick={() => setOpen(false)} />
          <div className="absolute inset-y-0 left-0 w-[264px] overflow-y-auto bg-surface shadow-pop animate-slide-up">
            <div className="flex items-center justify-between border-b p-4"><Logo size={24} /><button aria-label="Close menu" onClick={() => setOpen(false)}><X size={20} /></button></div>
            {nav}
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-[57px] z-20 flex h-14 items-center gap-3 border-b bg-surface/90 px-4 backdrop-blur md:px-6">
          <button aria-label="Open menu" className="-ml-1 grid h-9 w-9 place-items-center rounded-md hover:bg-surface-3 lg:hidden" onClick={() => setOpen(true)}><MenuIcon size={20} /></button>
          <label className="relative hidden max-w-[360px] flex-1 sm:block">
            <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink-3" />
            <input placeholder="Search tables, orders, staff" className="h-9 w-full rounded-md border bg-surface-2 pl-9 pr-3 text-sm outline-none placeholder:text-ink-3 focus:border-brand" />
          </label>
          <div className="ml-auto flex items-center gap-2">
            <span className="hidden items-center gap-2 rounded-full border px-3 py-1 text-xs font-semibold text-ink-2 md:inline-flex"><Dot tone="ok" /> Cloud connected</span>
            <button aria-label="Notifications" className="relative grid h-9 w-9 place-items-center rounded-md text-ink-2 hover:bg-surface-3">
              <Bell size={18} />
              {attention > 0 && <span className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-crit ring-2 ring-surface" />}
            </button>
            <span className="flex items-center gap-2 pl-1"><Avatar name="Meera Iyer" size={30} /><span className="hidden text-sm font-semibold xl:inline">Meera</span></span>
          </div>
        </header>
        <main className="min-w-0 flex-1">{children}</main>
      </div>
    </div>
  );
}

export function LaterPhase({ id }: { id: string }) {
  const n = navPhase(id)!;
  const Icon = n.icon;
  return (
    <div className="grid min-h-[60vh] place-items-center p-8">
      <div className="max-w-md text-center">
        <span className="mx-auto mb-5 grid h-16 w-16 place-items-center rounded-2xl bg-brand-soft text-brand"><Icon size={28} /></span>
        <h1 className="text-xl font-bold tracking-tight">{n.label} arrives in phase {n.phase}</h1>
        <p className="mt-2 text-ink-2">This prototype covers the five screens that set the look. {n.label} will reuse the same components and patterns once you approve them.</p>
      </div>
    </div>
  );
}
