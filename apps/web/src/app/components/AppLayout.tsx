import { useEffect, useRef, useState, type ReactNode } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { AlertOctagon, Armchair, BarChart3, BookOpen, Building2, CalendarClock, Cctv, ChefHat, ChevronsUpDown, Contact, Gift, LayoutDashboard, ListChecks, LogOut, Menu as MenuIcon, Moon, QrCode, Radio, ReceiptText, Settings, ShoppingBag, Smartphone, Sparkles, Sun, TrendingUp, Users, Wallet, X } from "lucide-react";
import { cn } from "@/lib/cn";
import { BranchSwitcher } from "./Branches";
import { Avatar, Logo } from "@/ui";
import { ROLE_LABEL } from "../api";
import { useSession } from "../session";
import { useTheme } from "../theme";
import { Monogram } from "./Monogram";

type Item = { to: string; label: string; icon: typeof Radio; end?: boolean; managers?: boolean; leads?: boolean; desk?: boolean; floor?: boolean; kitchen?: boolean; stock?: boolean; takeaway?: boolean; reception?: boolean; feature?: string };
/** The menu in the order of a working day: service first, then what watches it, what it runs on, guests, and the books. */
const GROUPS: { label: string; items: Item[] }[] = [
  { label: "Today", items: [
    { to: "/app", label: "Command centre", icon: LayoutDashboard, end: true },
    { to: "/app/operator", label: "E-Operator", icon: Sparkles, leads: true },
    { to: "/app/live", label: "Live floor", icon: Radio, leads: true, feature: "tables" },
    { to: "/app/reception", label: "Reception", icon: CalendarClock, reception: true, feature: "reception" },
    { to: "/app/billing", label: "Billing", icon: Wallet, desk: true },
    { to: "/app/takeaway", label: "Takeaway", icon: ShoppingBag, takeaway: true, feature: "takeaway" },
    { to: "/staff", label: "Waiter app", icon: Smartphone, floor: true, feature: "tables" },
    { to: "/kds", label: "Kitchen display", icon: ChefHat, kitchen: true, feature: "kitchen" },
  ] },
  { label: "Cameras", items: [
    { to: "/app/cameras", label: "Cameras", icon: Cctv, leads: true, feature: "cameras" },
    { to: "/app/incidents", label: "Incidents", icon: AlertOctagon },
  ] },
  { label: "Restaurant", items: [
    { to: "/app/setup", label: "Setup", icon: ListChecks, managers: true },
    { to: "/app/menu", label: "Menu", icon: BookOpen },
    { to: "/app/floor", label: "Floor plan", icon: Armchair, managers: true, feature: "tables" },
    { to: "/app/qr", label: "QR codes", icon: QrCode, managers: true, feature: "tables" },
    { to: "/app/inventory", label: "Inventory", icon: ReceiptText, stock: true, feature: "inventory" },
    { to: "/app/staff", label: "Staff", icon: Users, managers: true },
  ] },
  { label: "Guests", items: [
    { to: "/app/customers", label: "Customers", icon: Contact, managers: true, feature: "loyalty" },
    { to: "/app/offers", label: "Offers", icon: Gift, managers: true, feature: "loyalty" },
    { to: "/app/growth", label: "Growth", icon: TrendingUp, managers: true, feature: "loyalty" },
  ] },
  { label: "Manage", items: [
    { to: "/app/reports", label: "Reports", icon: BarChart3, managers: true },
    { to: "/app/settings", label: "Settings", icon: Settings },
  ] },
];
export function AppLayout() {
  const me = useSession((s) => s.me)!;
  const [open, setOpen] = useState(false);
  const loc = useLocation();
  useEffect(() => setOpen(false), [loc.pathname]);
  const role = me.active?.role;
  const isManager = role === "owner" || role === "manager";
  const isLead = isManager || role === "captain";

  const can = (n: Item) => (!n.feature || me.active?.features?.[n.feature] !== false) && (!n.managers || isManager) && (!n.leads || isLead) && (!n.desk || isLead || role === "cashier") && (!n.floor || isLead || role === "waiter") && (!n.kitchen || isLead || role === "chef") && (!n.stock || isManager || role === "chef") && (!n.takeaway || isLead || ["waiter", "cashier", "chef"].includes(role ?? "")) && (!n.reception || isLead || ["waiter", "cashier"].includes(role ?? ""));
  const nav = (
    <nav aria-label="Workspace" className="flex flex-col px-3 pb-4">
      {GROUPS.map((g) => ({ ...g, items: g.items.filter(can) })).filter((g) => g.items.length > 0).map((g) => (
        <div key={g.label} role="group" aria-label={g.label}>
          <p aria-hidden className="px-3 pb-1.5 pt-4 text-2xs font-semibold uppercase tracking-[0.08em] text-ink-3">{g.label}</p>
          <div className="flex flex-col gap-0.5">
            {g.items.map(({ to, label, icon: Icon, end }) => (
              <NavLink key={to} to={to} end={end}
                className={({ isActive }) => cn("group flex h-9 items-center gap-3 rounded px-3 text-[13.5px] transition-colors",
                  isActive ? "bg-ink/10 font-semibold text-ink shadow-[inset_3px_0_0_hsl(var(--accent))]" : "font-medium text-ink-2 hover:bg-ink/5 hover:text-ink")}>
                {({ isActive }) => <><Icon size={17} className={isActive ? "" : "text-ink-3 group-hover:text-ink-2"} aria-hidden />{label}</>}
              </NavLink>
            ))}
          </div>
        </div>
      ))}
    </nav>
  );

  return (
    <div className="flex min-h-dvh bg-canvas">
      {/* The menu is dark ink in both themes: its subtree reads the dark tokens. */}
      <aside data-theme="dark" className="sticky top-0 hidden h-dvh w-[248px] shrink-0 flex-col bg-side text-ink lg:flex">
        <div className="px-5 pb-3 pt-5"><Logo size={26} /></div>
        <div className="px-3"><WorkspaceSwitcher /></div>
        <div className="flex-1 overflow-y-auto">{nav}</div>
      </aside>

      {open && (
        <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <button aria-label="Close menu" className="absolute inset-0 bg-ink/40 animate-fade-in" onClick={() => setOpen(false)} />
          <div data-theme="dark" className="absolute inset-y-0 left-0 flex w-[280px] max-w-[85vw] flex-col overflow-y-auto bg-side text-ink animate-fade-in">
            <div className="flex items-center justify-between p-3">
              <div className="min-w-0 flex-1"><WorkspaceSwitcher /></div>
              <button aria-label="Close menu" className="ml-2 grid h-9 w-9 place-items-center rounded-md hover:bg-ink/10" onClick={() => setOpen(false)}><X size={20} /></button>
            </div>
            {nav}
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b bg-surface px-4 md:px-6">
          <button aria-label="Open menu" className="-ml-1 grid h-9 w-9 place-items-center rounded-md hover:bg-surface-3 lg:hidden" onClick={() => setOpen(true)}>
            <MenuIcon size={20} />
          </button>
          <span className="truncate text-sm font-bold lg:hidden">{me.active?.name}</span>
          <div className="ml-auto flex items-center gap-1"><BranchSwitcher /><ThemeButton /><UserMenu /></div>
        </header>
        <main id="main" className="min-w-0 flex-1"><Outlet /></main>
      </div>
    </div>
  );
}

function WorkspaceSwitcher() {
  const me = useSession((s) => s.me)!;
  const nav = useNavigate();
  const a = me.active!;
  const many = me.workspaces.length > 1;
  const body = (
    <>
      <Monogram name={a.name} color={a.primary_color} size={36} />
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-bold">{a.name}</span>
        <span className="block truncate text-xs text-ink-3">{ROLE_LABEL[a.role]}</span>
      </span>
      {many && <ChevronsUpDown size={16} className="text-ink-3" aria-hidden />}
    </>
  );
  return many ? (
    <button onClick={() => nav("/choose")} className="flex w-full items-center gap-3 rounded-lg border bg-ink/5 p-2 text-left hover:bg-ink/10" aria-label={`${a.name}. Switch restaurant`}>{body}</button>
  ) : (
    <div className="flex w-full items-center gap-3 rounded-lg border bg-ink/5 p-2">{body}</div>
  );
}

function ThemeButton() {
  const { theme, toggle } = useTheme();
  return (
    <button onClick={toggle} aria-label={theme === "dark" ? "Use light theme" : "Use dark theme"}
      className="grid h-9 w-9 place-items-center rounded-md text-ink-2 hover:bg-surface-3 hover:text-ink">
      {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
    </button>
  );
}

function UserMenu() {
  const { me, logout } = useSession();
  const nav = useNavigate();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !ref.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", close); };
  }, [open]);
  if (!me) return null;
  const name = me.user.full_name || me.user.email;
  return (
    <div ref={ref} className="relative">
      <button onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-haspopup="menu" aria-label="Account menu"
        className="flex items-center gap-2 rounded-full p-1 pr-1 hover:bg-surface-3 sm:pr-3">
        <Avatar name={name} size={30} />
        <span className="hidden max-w-[160px] truncate text-sm font-semibold sm:inline">{me.user.full_name.split(" ")[0] || "Account"}</span>
      </button>
      {open && (
        <div role="menu" className="absolute right-0 top-11 z-30 w-64 rounded-xl border bg-surface p-1.5 shadow-pop animate-fade-in">
          <div className="px-3 py-2.5">
            <p className="truncate text-sm font-bold">{name}</p>
            <p className="truncate text-xs text-ink-3">{me.user.email}</p>
          </div>
          <div className="my-1 h-px bg-line" />
          <MenuItem icon={<Settings size={16} />} onClick={() => { setOpen(false); nav("/app/settings"); }}>Account settings</MenuItem>
          {me.user.platform_admin && <MenuItem icon={<Building2 size={16} />} onClick={() => { setOpen(false); nav("/admin"); }}>All restaurants (admin)</MenuItem>}
          <MenuItem icon={<LogOut size={16} />} onClick={async () => { await logout(); nav("/login", { replace: true }); }}>Sign out</MenuItem>
        </div>
      )}
    </div>
  );
}

function MenuItem({ icon, children, onClick }: { icon: ReactNode; children: ReactNode; onClick: () => void }) {
  return (
    <button role="menuitem" onClick={onClick} className="flex h-10 w-full items-center gap-3 rounded-md px-3 text-sm font-semibold text-ink-2 hover:bg-surface-3 hover:text-ink">
      {icon}{children}
    </button>
  );
}
