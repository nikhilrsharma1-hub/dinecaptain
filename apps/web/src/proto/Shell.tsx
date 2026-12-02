import { useEffect, useState, type ReactNode } from "react";
import { Sparkles, LayoutGrid, Smartphone, BellRing, ChefHat, Workflow, Moon, Sun, RotateCcw, Check, Info } from "lucide-react";
import { cn } from "@/lib/cn";
import { deriveBrand } from "@/lib/theme";
import { Logo } from "@/ui";
import { Phone, Tablet } from "./Devices";
import { RESTAURANT } from "./data";
import { useStore } from "./store";
import { useSimulationClock } from "./useNow";
import { ManageLayout, LaterPhase } from "./screens/manage/ManageLayout";
import { EOperator } from "./screens/manage/EOperator";
import { LiveFloor } from "./screens/manage/LiveFloor";
import { GuestApp } from "./screens/guest/GuestApp";
import { WaiterApp } from "./screens/staff/WaiterApp";
import { KitchenDisplay } from "./screens/kitchen/KitchenDisplay";

const SURFACES = [
  { id: "eoperator", label: "E-Operator", icon: Sparkles },
  { id: "floor", label: "Live floor", icon: LayoutGrid },
  { id: "guest", label: "Guest app", icon: Smartphone },
  { id: "waiter", label: "Waiter app", icon: BellRing },
  { id: "kitchen", label: "Kitchen display", icon: ChefHat },
  { id: "flow", label: "Service flow", icon: Workflow },
] as const;

const readHash = () => (typeof window === "undefined" ? "eoperator" : window.location.hash.replace("#", "") || "eoperator");

export function Shell() {
  useSimulationClock();
  const [route, setRoute] = useState(readHash);
  const [theme, setTheme] = useState<"light" | "dark">(() => {
    try { return (localStorage.getItem("dc-theme") as "light" | "dark") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"); } catch { return "light"; }
  });
  const [selected, setSelected] = useState<string | null>(null);
  const [brand, setBrand] = useState(RESTAURANT.brand);
  const reset = useStore((s) => s.reset);

  useEffect(() => {
    const on = () => setRoute(readHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("dc-theme", theme); } catch { /* storage unavailable */ }
  }, [theme]);

  const go = (r: string) => { window.location.hash = r; setRoute(r); window.scrollTo({ top: 0 }); };
  const openTable = (id: string) => { setSelected(id); go("floor"); };
  const top = SURFACES.some((x) => x.id === route) ? route : ["reception", "orders", "kitchen-m", "staff", "billing", "menu", "inventory", "vms", "nms", "incidents", "reports", "settings"].includes(route) ? route : "eoperator";
  const isManage = !["guest", "waiter", "kitchen", "flow"].includes(top);

  return (
    <div className="min-h-full">
      <div className="sticky top-0 z-40 border-b bg-surface">
        <div className="flex h-14 items-center gap-3 px-3 md:px-4">
          <Logo size={28} withWord={false} className="sm:hidden" />
          <Logo size={28} className="hidden sm:inline-flex" />
          <span className="hidden rounded-full bg-accent-soft px-2.5 py-1 text-2xs font-bold text-accent-text md:inline">Design prototype · demo data</span>
          <nav aria-label="Prototype screens" className="mx-auto flex min-w-0 gap-1 overflow-x-auto scrollbar-none">
            {SURFACES.map((x) => {
              const active = x.id === top || (x.id === "eoperator" && isManage && top !== "floor");
              return (
                <button key={x.id} onClick={() => go(x.id)} aria-current={active ? "page" : undefined} aria-label={x.label}
                  className={cn("flex h-9 shrink-0 items-center gap-1.5 rounded-lg px-3 text-[13px] font-semibold transition", active ? "bg-ink text-surface" : "text-ink-2 hover:bg-surface-3 hover:text-ink", x.id === "flow" && "hidden 2xl:flex")}>
                  <x.icon size={16} /><span className={cn(!active && "max-md:hidden")}>{x.label}</span>
                </button>
              );
            })}
          </nav>
          <button onClick={() => setTheme(theme === "dark" ? "light" : "dark")} className="grid h-9 w-9 shrink-0 place-items-center rounded-lg text-ink-2 hover:bg-surface-3" aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}>{theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}</button>
          <button onClick={() => { reset(); setSelected(null); }} className="hidden h-9 shrink-0 items-center gap-1.5 rounded-lg px-2.5 text-[13px] font-semibold text-ink-2 hover:bg-surface-3 sm:flex" title="Restart the lunch service simulation"><RotateCcw size={15} /> Reset</button>
        </div>
      </div>

      {isManage ? (
        <ManageLayout view={top} onView={go}>
          {top === "eoperator" && <EOperator onOpenTable={openTable} />}
          {top === "floor" && <LiveFloor selected={selected} onSelect={setSelected} />}
          {top !== "eoperator" && top !== "floor" && <LaterPhase id={top} />}
        </ManageLayout>
      ) : top === "flow" ? (
        <FlowView />
      ) : (
        <Stage>
          {top === "guest" && (
            <>
              <Phone label="Guest app · Table 07 QR"><GuestApp brandHex={brand} /></Phone>
              <SidePanel title="Guest app" tips={["Add dishes (Paneer Tikka asks for spice level), then place the order.", "Open Kitchen display in another tab to see it arrive by station.", "Try Service → Call waiter twice: the second tap is recognised as a duplicate.", "Bill shows CGST and SGST separately; split shares always add up to the paisa."]}>
                <BrandPicker value={brand} onChange={setBrand} />
              </SidePanel>
            </>
          )}
          {top === "waiter" && (
            <>
              <Phone label="Waiter app · Rahul"><WaiterApp /></Phone>
              <SidePanel title="Waiter app" tips={["Table 02’s raised hand came from the camera. Acknowledge it before the 30s reminder.", "Leave a request unacknowledged for 60s and it moves to the backup waiter; 120s goes to the captain.", "Switch to हिंदी in the header: every label and task follows.", "New order → pick a table → review → send. Prices are rechecked by the server."]} />
            </>
          )}
          {top === "kitchen" && <Tablet label="Kitchen display · wall tablet, dark for heat and glare"><KitchenDisplay /></Tablet>}
        </Stage>
      )}
    </div>
  );
}

function Stage({ children }: { children: ReactNode }) {
  return <div className="flex min-h-[calc(100dvh-57px)] flex-col items-center justify-center gap-10 bg-canvas sm:px-6 sm:py-8 lg:flex-row lg:items-start lg:justify-center">{children}</div>;
}

function SidePanel({ title, tips, children }: { title: string; tips: string[]; children?: ReactNode }) {
  return (
    <aside className="hidden w-[340px] shrink-0 space-y-5 pt-6 sm:block">
      <div>
        <h1 className="text-2xl font-extrabold tracking-tight">{title}</h1>
        <p className="mt-1 text-ink-2">Shares one live lunch service with every other screen.</p>
      </div>
      <ol className="space-y-3">
        {tips.map((t, i) => (
          <li key={i} className="flex gap-3 text-[13.5px] leading-relaxed text-ink-2"><span className="tnum grid h-6 w-6 shrink-0 place-items-center rounded-full bg-brand-soft text-xs font-bold text-brand">{i + 1}</span>{t}</li>
        ))}
      </ol>
      {children}
    </aside>
  );
}

const SWATCHES = ["#b4441f", "#0f766e", "#7c2d92", "#f7d117", "#e11d48", "#1d4ed8"];
function BrandPicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const t = deriveBrand(value);
  return (
    <div className="rounded-2xl border bg-surface p-4">
      <h2 className="font-bold">White-label preview</h2>
      <p className="mt-1 text-sm text-ink-3">Pick the restaurant’s brand colour. Contrast is checked automatically.</p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {SWATCHES.map((c) => (
          <button key={c} onClick={() => onChange(c)} aria-label={`Brand ${c}`} className="grid h-9 w-9 place-items-center rounded-full ring-offset-2 ring-offset-surface transition hover:scale-105" style={{ background: c, boxShadow: value === c ? `0 0 0 2px hsl(var(--surface)), 0 0 0 4px ${c}` : undefined }}>
            {value === c && <Check size={16} color={c === "#f7d117" ? "#111" : "#fff"} />}
          </button>
        ))}
        <label className="relative grid h-9 w-9 cursor-pointer place-items-center overflow-hidden rounded-full border text-xs font-bold text-ink-2" title="Custom colour">
          +<input type="color" value={value} onChange={(e) => onChange(e.target.value)} className="absolute inset-0 cursor-pointer opacity-0" aria-label="Custom brand colour" />
        </label>
      </div>
      <p className={cn("mt-3 flex items-start gap-2 rounded-lg px-3 py-2 text-xs font-medium", t.adjusted ? "bg-warn-soft text-warn" : "bg-ok-soft text-ok")}>
        <Info size={14} className="mt-px shrink-0" />
        {t.adjusted ? `Too light for white text, so buttons use a deeper shade (${t.ratio.toFixed(1)}:1). The original stays for tints.` : `White text passes WCAG AA at ${t.ratio.toFixed(1)}:1.`}
      </p>
    </div>
  );
}

function FlowView() {
  return (
    <div className="bg-canvas px-6 py-8">
      <div className="mx-auto mb-6 max-w-[1600px]">
        <h1 className="text-2xl font-extrabold tracking-tight">One order, three screens</h1>
        <p className="mt-1 text-ink-2">Order on the guest phone, cook it on the kitchen display, and watch the pickup land on Rahul’s phone.</p>
      </div>
      <div className="mx-auto flex max-w-[1600px] items-start gap-6">
        <Phone label="Guest · Table 07"><GuestApp /></Phone>
        <div className="min-w-0 flex-1 self-stretch">
          <div className="h-[min(844px,calc(100dvh-150px))] min-h-[640px] overflow-hidden rounded-[28px] border-[10px] border-[#15162a] shadow-device"><KitchenDisplay compact /></div>
          <p className="mt-3 text-center text-sm font-semibold text-ink-3">Kitchen display</p>
        </div>
        <Phone label="Waiter · Rahul"><WaiterApp /></Phone>
      </div>
    </div>
  );
}
