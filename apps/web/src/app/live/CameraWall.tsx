import { useEffect, useState } from "react";
import { Link } from "react-router";
import { ArrowLeft, Cctv } from "lucide-react";
import { cn } from "@/lib/cn";
import { type CamerasData } from "../api";
import { Loading, Page } from "../components/Page";
import { useLive } from "./useLive";
import { STATUS } from "./Cameras";

/** Every camera at once: connector cameras refresh about every two seconds; others show their latest still. */
export function CameraWall() {
  const live = useLive<CamerasData>("/cameras", "/ops/events");
  const [tick, setTick] = useState(0);
  useEffect(() => { const t = window.setInterval(() => setTick((n) => n + 1), 2000); return () => window.clearInterval(t); }, []);
  const d = live.data;
  if (!d) return <Page title="Camera wall"><Loading error={live.error} /></Page>;
  return (
    <Page title="Camera wall" sub={`${d.cameras.length} cameras`} action={<Link to="/app/cameras" className="inline-flex h-10 items-center gap-2 rounded-lg border px-3 text-sm font-semibold hover:bg-surface-3"><ArrowLeft size={16} aria-hidden /> Cameras</Link>}>
      <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" aria-label="Camera wall">
        {d.cameras.map((c) => {
          const st = STATUS[c.status];
          const src = c.source_kind === "connector" ? `/api/v1/cameras/${c.id}/frame?t=${tick}` : c.has_snapshot ? `/api/v1/cameras/${c.id}/snapshot?v=${encodeURIComponent(c.snapshot_at ?? "")}` : null;
          return (
            <li key={c.id} className="overflow-hidden rounded-xl border bg-black" aria-label={c.name}>
              <div className="relative aspect-video">
                {src ? <img src={src} alt={`Picture from ${c.name}`} className="h-full w-full object-cover" onError={(e) => { (e.target as HTMLImageElement).style.visibility = "hidden"; }} onLoad={(e) => { (e.target as HTMLImageElement).style.visibility = "visible"; }} />
                  : <div className="grid h-full place-items-center text-sm text-white/70"><span className="flex items-center gap-2"><Cctv size={18} aria-hidden /> No picture</span></div>}
                <span className={cn("absolute left-2 top-2 rounded-full px-2 py-0.5 text-xs font-bold", st.tone === "ok" ? "bg-ok text-ink-inverse" : st.tone === "crit" ? "bg-crit text-ink-inverse" : "bg-surface text-ink")}>{c.name} · {st.label}</span>
              </div>
            </li>
          );
        })}
      </ul>
    </Page>
  );
}
