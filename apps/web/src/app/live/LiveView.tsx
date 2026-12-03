import { useEffect, useRef, useState } from "react";
import { Alert, Button, Spinner } from "@/ui";
import { api, ApiError, type Camera } from "../api";
import { Dialog } from "../components/Dialog";

interface LiveLink { hls_path: string; expires_in: number; relay_status: string }

/** Watch one relayed camera live. The link is good for ten minutes and every view is recorded in the audit log. */
export function LiveView({ camera, onClose }: { camera: Camera; onClose: () => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [round, setRound] = useState(0);

  useEffect(() => {
    let stop = () => {};
    let gone = false;
    setError(null);
    setPlaying(false);
    (async () => {
      let link: LiveLink;
      try {
        link = await api<LiveLink>(`/cameras/${camera.id}/live`);
      } catch (e) {
        setError(e instanceof ApiError ? e.message : "Couldn't start live view. Try again.");
        return;
      }
      const el = video.current;
      if (gone || !el) return;
      const onPlaying = () => setPlaying(true);
      el.addEventListener("playing", onPlaying);
      // hls.js first wherever the browser has Media Source Extensions. Some browsers now claim native HLS but fail
      // on MPEG-TS segments (Chrome 156 did); native playback is only the fallback, for iPhones without MSE.
      const { default: Hls } = await import("hls.js");
      if (gone) return;
      if (Hls.isSupported()) {
        // No worker: the page's security policy doesn't allow scripts from blob: addresses.
        const hls = new Hls({ enableWorker: false, lowLatencyMode: false, liveSyncDurationCount: 2 });
        hls.on(Hls.Events.ERROR, (_e, data) => {
          if (data.fatal) setError(data.response?.code === 404 ? "The camera isn't being relayed right now. Check the site connector at the restaurant." : "The live picture stopped. Try again.");
        });
        hls.loadSource(link.hls_path);
        hls.attachMedia(el);
        stop = () => { el.removeEventListener("playing", onPlaying); hls.destroy(); };
      } else if (el.canPlayType("application/vnd.apple.mpegurl")) {
        el.src = link.hls_path;
        stop = () => { el.removeEventListener("playing", onPlaying); el.removeAttribute("src"); el.load(); };
      } else {
        setError("This browser can't play live video. Try Chrome, Edge, Firefox or Safari.");
        return;
      }
      void el.play().catch(() => {});
      // The link expires; close the stream rather than leave a frozen picture.
      const t = window.setTimeout(() => { stop(); setError("Live view ends after ten minutes. Start it again to keep watching."); }, link.expires_in * 1000);
      const s = stop;
      stop = () => { window.clearTimeout(t); s(); };
    })();
    return () => { gone = true; stop(); };
  }, [camera.id, round]);

  return (
    <Dialog open onClose={onClose} title={`${camera.name}, live`} wide footer={<Button onClick={onClose}>Close</Button>}>
      <div className="relative aspect-video overflow-hidden rounded-lg bg-black">
        <video ref={video} className="h-full w-full" muted playsInline controls={playing} aria-label={`Live picture from ${camera.name}`} />
        {!playing && !error && <div className="absolute inset-0 grid place-items-center text-white"><span className="flex items-center gap-2 text-sm"><Spinner /> Connecting…</span></div>}
      </div>
      {error && <Alert className="mt-4" tone="warn" title={error}><Button className="mt-2" size="sm" variant="secondary" onClick={() => setRound((r) => r + 1)}>Try again</Button></Alert>}
      <p className="mt-3 text-sm text-ink-2">Only managers and captains can watch, and each view is recorded. The picture comes through the site connector at the restaurant, a few seconds behind.</p>
    </Dialog>
  );
}
