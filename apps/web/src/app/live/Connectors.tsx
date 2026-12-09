import { useEffect, useState } from "react";
import { Cctv, Download, HardDrive, RefreshCw, Router, Search, Trash2 } from "lucide-react";
import { cn } from "@/lib/cn";
import { ago } from "@/lib/time";
import { Alert, Button, Field, Input, PasswordInput, Select, Spinner } from "@/ui";
import { api, ApiError, type CamerasData, type FoundDevice, type SiteConnector } from "../api";
import { confirmAsk } from "../components/Confirm";
import { Dialog } from "../components/Dialog";
import { Panel } from "../components/Page";
import { toast } from "../toast";
import { useForm } from "../useForm";

const BRAND: Record<FoundDevice["vendor"], string> = { hikvision: "Hikvision", dahua: "Dahua", generic: "Camera" };

/** Which download fits the computer this page is open on (the owner is often already at the restaurant's computer). */
function thisComputer(): string {
  const ua = navigator.userAgent;
  if (/Windows/i.test(ua)) return "windows";
  if (/Mac OS X|Macintosh/i.test(ua)) return "mac-arm64"; // browsers no longer say which chip; Apple chips are most Macs now
  if (/Linux/i.test(ua) && !/Android/i.test(ua)) return "linux-x64";
  return "windows";
}

/** EZVIZ is Hikvision's home brand: its cameras answer Hikvision's search with models starting CS-. */
function brandOf(d: FoundDevice) {
  if (d.vendor === "hikvision" && /^CS-/i.test(d.model)) return "EZVIZ ";
  if (/^CP-/i.test(d.model)) return "CP Plus ";
  return d.vendor === "generic" ? "" : `${BRAND[d.vendor]} `;
}

function deviceTitle(d: FoundDevice) {
  return d.model || d.name || (d.recorder ? "Recorder" : "Camera");
}

/** Site connectors: download one, it finds the cameras on the restaurant's network, add them with one login. */
export function Connectors({ data, age, onData, onAdd }: { data: CamerasData; age: (t: string) => number; onData: (d: CamerasData) => void; onAdd: () => void }) {
  const [reading, setReading] = useState<{ connector: SiteConnector; device: FoundDevice } | null>(null);
  const send = async (path: string, init: { method?: string; body?: unknown }, done?: string) => {
    try { const r = await api<CamerasData>(path, init); onData(r); if (done) toast(done); return r; } catch (e) {
      toast(e instanceof ApiError ? e.message : "That didn't work. Try again.", "crit");
      return null;
    }
  };
  const live = reading && data.connectors.find((x) => x.id === reading.connector.id);
  return (
    <Panel className="mt-5" title="Site connectors"
      sub="A small program for a computer at the restaurant. It finds the cameras on the restaurant's network and sends them to DineCaptain, outward only: no router changes, no AI on that computer."
      footer={data.can_manage ? <Button variant="secondary" icon={<Router size={16} aria-hidden />} onClick={onAdd}>Add connector</Button> : undefined}>
      {data.connectors.length === 0 ? (
        <div className="flex flex-col items-start gap-3 sm:flex-row sm:items-center">
          <p className="flex-1 text-md text-ink-2">No connector yet. Add one to find the restaurant's cameras automatically and add them in a few clicks.</p>
          {data.can_manage && <Button icon={<Search size={16} aria-hidden />} onClick={onAdd}>Find my cameras</Button>}
        </div>
      ) : (
        <ul className="-my-2 divide-y">
          {data.connectors.map((x) => (
            <li key={x.id} className="py-4" aria-label={`Connector ${x.name}`}>
              <div className="flex flex-wrap items-center gap-3">
                <span className={cn("grid h-10 w-10 shrink-0 place-items-center rounded-xl", x.online ? "bg-ok-soft text-ink" : "bg-surface-3 text-ink-2")}><Router size={18} aria-hidden /></span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-base font-bold">{x.name}</p>
                  <p className="text-sm text-ink-2">
                    {!x.paired ? "Not opened on the restaurant's computer yet" : x.online ? "Connected" : x.last_seen_at ? `Last heard from ${ago(age(x.last_seen_at))}` : "Never connected"}
                    {x.platform && ` · ${x.platform.split(" ")[0].replace("Darwin", "Mac")}`}{x.version && ` · version ${x.version}`} · {data.cameras.filter((c) => c.connector_id === x.id).length} cameras
                  </p>
                </div>
                {data.can_manage && x.paired && <Button size="sm" variant="secondary" icon={x.scanning ? <Spinner size={14} /> : <RefreshCw size={14} aria-hidden />} disabled={x.scanning}
                  onClick={() => void send(`/vision/connectors/${x.id}/scan`, { method: "POST" })}>{x.scanning ? "Searching…" : "Search again"}</Button>}
                {data.can_manage && <Button size="sm" variant="ghost" aria-label={`Remove ${x.name}`} icon={<Trash2 size={14} aria-hidden />} onClick={async () => {
                  if (await confirmAsk({ title: `Remove ${x.name}?`, body: "It stops at once and its cameras stop being sent. Remove or move those cameras afterwards. You can add a new connector any time.", cta: "Remove", danger: true }))
                    await send(`/vision/connectors/${x.id}`, { method: "DELETE" }, "Connector removed");
                }}>Remove</Button>}
              </div>
              {!x.paired ? <DownloadSteps connector={x} canManage={data.can_manage} /> : <FoundList connector={x} canManage={data.can_manage} onPick={(device) => setReading({ connector: x, device })} />}
            </li>
          ))}
        </ul>
      )}
      {reading && live && <ReadDialog connector={live} device={reading.device} data={data} onData={onData} onClose={() => setReading(null)} />}
    </Panel>
  );
}

function DownloadSteps({ connector, canManage }: { connector: SiteConnector; canManage: boolean }) {
  const [code, setCode] = useState<string | null>(null);
  const mine = thisComputer();
  const platforms = connector.downloads.platforms;
  useEffect(() => {
    if (!canManage) return;
    let gone = false;
    const get = () => api<{ code: string }>(`/vision/connectors/${connector.id}/pair-code`, { method: "POST" }).then((r) => { if (!gone) setCode(r.code); }).catch(() => undefined);
    void get();
    const t = window.setInterval(get, 5 * 60_000); // the code lasts 15 minutes; keep the one shown current
    return () => { gone = true; window.clearInterval(t); };
  }, [connector.id, canManage]);
  if (!canManage) return <p className="mt-3 text-sm text-ink-2">A manager can download it and open it on the restaurant's computer.</p>;
  const best = platforms.find((p) => p.id === mine)?.id ?? (mine.startsWith("mac") ? platforms.find((p) => p.id.startsWith("mac"))?.id : undefined);
  const ordered = [...platforms].sort((a, b) => Number(b.id === best) - Number(a.id === best));
  return (
    <div className="mt-4 rounded-lg border bg-surface-2 p-4">
      <ol className="grid gap-3 text-base">
        <li className="flex gap-3"><Step n={1} /><div className="min-w-0 flex-1">
          <p className="font-semibold">Download it on a computer at the restaurant that stays on</p>
          <p className="text-sm text-ink-2">It must be on the same Wi-Fi or cable network as the cameras or recorder. No installing: it sets itself up for this computer.</p>
          {platforms.length === 0 ? <Alert tone="warn" className="mt-3" title="The download isn't published on this installation yet." />
            : <div className="mt-3 flex flex-wrap gap-2">{ordered.map((p) => (
              <a key={p.id} href={`/api/v1/vision/connectors/${connector.id}/download/${p.id}`} download
                className={cn("inline-flex h-10 items-center gap-2 rounded-md px-4 text-base font-semibold", p.id === best ? "bg-brand text-brand-ink hover:bg-brand-strong" : "border border-line-strong bg-surface text-ink hover:bg-surface-3")}>
                <Download size={16} aria-hidden />Download for {p.label}{p.size ? <span className="font-normal opacity-80">({Math.round(p.size / 1_000_000)} MB)</span> : null}
              </a>))}</div>}
        </div></li>
        <li className="flex gap-3"><Step n={2} /><div className="min-w-0 flex-1">
          <p className="font-semibold">Open it</p>
          <p className="text-sm text-ink-2">It connects to this restaurant by itself. The first time, Windows may say "Windows protected your PC": choose <b>More info</b>, then <b>Run anyway</b>. On a Mac, open the downloaded zip, then right-click <b>DineCaptain Connector</b> and choose <b>Open</b>.</p>
          {code && <p className="mt-2 text-sm text-ink-2">If it asks for a code, type <b className="font-mono text-base tracking-widest text-ink" aria-label="Pairing code">{code}</b> (it works once, for 15 minutes).</p>}
        </div></li>
        <li className="flex gap-3"><Step n={3} /><div className="min-w-0 flex-1">
          <p className="font-semibold">Pick the cameras here</p>
          <p className="flex items-center gap-2 text-sm text-ink-2"><Spinner size={14} /> Waiting for it to connect. This page updates by itself.</p>
        </div></li>
      </ol>
    </div>
  );
}

function Step({ n }: { n: number }) {
  return <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-brand-soft text-sm font-bold text-brand" aria-hidden>{n}</span>;
}

function FoundList({ connector, canManage, onPick }: { connector: SiteConnector; canManage: boolean; onPick: (d: FoundDevice) => void }) {
  const devices = connector.found?.devices ?? [];
  if (!connector.found) return <p className="mt-3 flex items-center gap-2 text-sm text-ink-2"><Spinner size={14} /> Searching the restaurant's network for cameras…</p>;
  if (devices.length === 0)
    return <Alert tone="warn" className="mt-3" title="No cameras or recorders found on its network">Check that this computer is on the same Wi-Fi or cable network as the cameras, then press Search again.</Alert>;
  const recorders = devices.filter((d) => d.recorder);
  return (
    <div className="mt-4">
      <h3 className="text-sm font-bold">Found on the restaurant's network <span className="font-normal text-ink-2">({connector.found.networks.join(", ")})</span></h3>
      {recorders.length > 0 && <p className="mt-1 text-sm text-ink-2">If the cameras record to a recorder, add them from the recorder: one login brings in all of them.</p>}
      <ul className="mt-2 grid grid-cols-1 gap-2 md:grid-cols-2" aria-label={`Found by ${connector.name}`}>
        {devices.map((d) => {
          const read = connector.reads.find((r) => r.host === d.host);
          const added = read?.result?.cameras.filter((c) => c.added).length ?? 0;
          return (
            <li key={d.host} className="flex min-w-0 items-center gap-3 rounded-lg border bg-surface p-3" aria-label={`${deviceTitle(d)} at ${d.host}`}>
              <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-surface-3 text-ink-2">{d.recorder ? <HardDrive size={17} aria-hidden /> : <Cctv size={17} aria-hidden />}</span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-bold">{deviceTitle(d)}</p>
                <p className="truncate text-xs text-ink-2">{brandOf(d)}{d.recorder ? "recorder" : "camera"} · {d.host}{added > 0 && ` · ${added} added`}</p>
              </div>
              {canManage && <Button size="sm" variant={d.recorder ? "primary" : "secondary"} aria-label={`Add cameras from ${deviceTitle(d)} at ${d.host}`} onClick={() => onPick(d)}>Add</Button>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function ReadDialog({ connector, device, data, onData, onClose }: { connector: SiteConnector; device: FoundDevice; data: CamerasData; onData: (d: CamerasData) => void; onClose: () => void }) {
  const [jobId, setJobId] = useState<string | null>(null);
  const read = jobId ? connector.reads.find((r) => r.id === jobId) : undefined;
  const f = useForm({ username: "admin", password: "" });
  const [picked, setPicked] = useState<Record<number, { on: boolean; name: string }>>({});
  const [section, setSection] = useState("");
  const [adding, setAdding] = useState(false);
  const cams = read?.status === "done" ? read.result?.cameras ?? [] : [];
  // Set the ticks and names once per camera list: later live updates must not undo what the person chose.
  const ready = read?.status === "done" && read.result ? read.id : null;
  useEffect(() => {
    if (!ready || !read?.result) return;
    setPicked(Object.fromEntries(read.result.cameras.map((c) => [c.number, { on: c.online && !c.added, name: c.name || `Camera ${c.number}` }])));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready]);
  const waiting = !!jobId && (!read || read.status === "waiting" || read.status === "sent");
  const failed = read?.status === "failed" ? read.error : null;

  const ask = f.submit(async (v) => {
    const r = await api<CamerasData & { job_id: string }>(`/vision/connectors/${connector.id}/read`, { body: { host: device.host, username: v.username.trim(), password: v.password } });
    onData(r);
    setJobId(r.job_id);
    f.set("password", "");
  }, (v) => ({ username: v.username.trim() ? undefined : "Enter the username.", password: v.password ? undefined : "Enter the password." }));

  const chosen = cams.filter((c) => picked[c.number]?.on && !c.added);
  const add = async () => {
    if (!jobId || chosen.length === 0) return;
    setAdding(true);
    try {
      const r = await api<CamerasData & { added: number }>(`/vision/connectors/${connector.id}/add`, {
        body: { job_id: jobId, cameras: chosen.map((c) => ({ number: c.number, name: (picked[c.number].name || `Camera ${c.number}`).trim().slice(0, 60), section_id: section || null })) },
      });
      onData(r);
      toast(r.added === 1 ? "1 camera added" : `${r.added} cameras added`);
      onClose();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "Couldn't add the cameras. Try again.", "crit");
      if (e instanceof ApiError && e.code === "login_needed") setJobId(null);
    } finally { setAdding(false); }
  };

  const title = `${deviceTitle(device)} (${device.host})`;
  const showLogin = !jobId || !!failed;
  return (
    <Dialog open onClose={onClose} title={`Add cameras from ${title}`} wide
      footer={showLogin
        ? <><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="read-form" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>Find its cameras</Button></>
        : <><Button variant="secondary" onClick={onClose}>Cancel</Button><Button onClick={() => void add()} disabled={waiting || adding || chosen.length === 0} icon={adding ? <Spinner /> : undefined}>{chosen.length === 1 ? "Add 1 camera" : `Add ${chosen.length} cameras`}</Button></>}>
      {showLogin ? (
        <form id="read-form" onSubmit={ask} noValidate className="grid gap-4">
          {failed && <Alert title={failed} />}
          {f.formError && <Alert title={f.formError} />}
          <p className="text-base text-ink-2">Type the {device.recorder ? "recorder's" : "camera's"} login: the one used in its app or on its own web page. {connector.name} tries it once, so a wrong password can't lock the {device.recorder ? "recorder" : "camera"}.</p>
          {device.vendor === "hikvision" && !device.recorder && /^CS-/i.test(device.model) && <Alert tone="info" title="EZVIZ camera">Use the username <b>admin</b> and the camera's verification code (on the sticker under the camera) as the password.</Alert>}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Username" name="username" error={f.errors.username}>{(p) => <Input {...p} autoComplete="off" spellCheck={false} maxLength={64} value={f.values.username} onChange={(e) => f.set("username", e.target.value)} />}</Field>
            <Field label="Password" name="password" error={f.errors.password}>{(p) => <PasswordInput {...p} data-autofocus autoComplete="off" maxLength={128} value={f.values.password} onChange={(e) => f.set("password", e.target.value)} />}</Field>
          </div>
          <p className="text-sm text-ink-2">The login is kept encrypted inside the cameras you add, and only sent to {connector.name}.</p>
        </form>
      ) : waiting ? (
        <p className="flex items-center gap-3 py-6 text-base"><Spinner /> Asking {connector.name} to read the camera list…</p>
      ) : (
        <div className="grid gap-4">
          {read?.result && !read.result.rtsp_open && <Alert tone="warn" title="Its video port didn't answer">The cameras may not send pictures until RTSP is switched on in the device's network settings.</Alert>}
          <ul className="grid grid-cols-1 gap-2" aria-label="Cameras on this device">
            {cams.map((c) => (
              <li key={c.number} className={cn("flex min-w-0 items-center gap-3 rounded-lg border p-3", picked[c.number]?.on && !c.added && "border-brand bg-brand-soft")}>
                <input type="checkbox" className="h-5 w-5 accent-[hsl(var(--brand))]" aria-label={`Add camera ${c.number}`} disabled={c.added}
                  checked={c.added || !!picked[c.number]?.on} onChange={(e) => setPicked((p) => ({ ...p, [c.number]: { ...p[c.number], on: e.target.checked } }))} />
                <span className="w-8 shrink-0 text-sm text-ink-2 tnum">{c.number}</span>
                <Input aria-label={`Name for camera ${c.number}`} className="min-w-0 flex-1" maxLength={60} disabled={c.added} value={picked[c.number]?.name ?? c.name}
                  onChange={(e) => setPicked((p) => ({ ...p, [c.number]: { ...p[c.number], name: e.target.value } }))} />
                <span className={cn("flex shrink-0 items-center gap-1.5 text-sm", c.added ? "font-semibold text-ink" : "text-ink-2")}><span className={cn("h-2 w-2 rounded-full", c.added || c.online ? "bg-ok" : "bg-warn")} aria-hidden />{c.added ? "Added" : c.online ? "Online" : "No signal"}</span>
              </li>
            ))}
          </ul>
          <Field label="Section" optional name="section">{(p) => <Select {...p} value={section} onChange={(e) => setSection(e.target.value)}><option value="">Not set</option>{data.sections.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</Select>}</Field>
        </div>
      )}
    </Dialog>
  );
}
