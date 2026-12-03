import { useEffect, useState } from "react";
import { Globe, MessageCircle, Pencil, RefreshCw, Share2, Trash2 } from "lucide-react";
import { Alert, Badge, Button, Field, Input, Spinner } from "@/ui";
import { api, ApiError, type DomainRow, type DomainsData } from "../api";
import { confirmAsk } from "./Confirm";
import { CheckList, CopyValue, ProviderSteps } from "./DnsGuide";
import { Loading, Panel } from "./Page";
import { toast } from "../toast";
import { useApi } from "../useApi";
import { useForm } from "../useForm";

const ago = (iso: string | null) => {
  if (!iso) return null;
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : `${Math.round(m / 60)} h ago`;
};

/** Web addresses: the included one (renamable without breaking printed codes) and the restaurant's own domains. */
export function Domains() {
  const r = useApi<DomainsData>("/domains");
  const [data, setData] = useState<DomainsData | null>(null);
  useEffect(() => { if (r.data) setData(r.data); }, [r.data]);
  // DNS is re-checked in the background; refresh quietly while something is waiting.
  const waiting = data?.domains.some((d) => d.kind === "custom" && d.status === "pending");
  useEffect(() => {
    if (!waiting) return;
    const t = window.setInterval(() => { void api<DomainsData>("/domains").then(setData).catch(() => undefined); }, 30000);
    return () => window.clearInterval(t);
  }, [waiting]);
  if (!data) return <Panel title="Web addresses"><Loading error={r.error} /></Panel>;
  return (
    <>
      <IncludedAddress data={data} setData={setData} />
      <OwnDomains data={data} setData={setData} />
    </>
  );
}

function IncludedAddress({ data, setData }: { data: DomainsData; setData: (d: DomainsData) => void }) {
  const [editing, setEditing] = useState(false);
  const current = data.domains.find((d) => d.kind === "default");
  const former = data.domains.filter((d) => d.kind === "former");
  const f = useForm({ slug: data.slug });
  const save = f.submit(async (v) => {
    const next = await api<DomainsData>("/tenant/address", { method: "PATCH", body: { slug: v.slug.trim().toLowerCase() } });
    setData(next);
    setEditing(false);
    toast(`Your address is now ${next.slug}.${next.base_domain}`);
  }, (v) => ({ slug: /^[a-z0-9](?:[a-z0-9-]{1,38}[a-z0-9])$/.test(v.slug.trim().toLowerCase()) ? undefined : "Use 3–40 lowercase letters, numbers or hyphens." }));

  return (
    <Panel title="Your DineCaptain address" sub="Included with every restaurant. Your printed QR codes use it, so they keep working whatever else changes.">
      {current && (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border bg-surface-2 px-4 py-3">
          <Globe size={16} className="shrink-0 text-ink-2" aria-hidden />
          <span className="min-w-0 flex-1"><CopyValue value={`https://${current.hostname}`} label="your address" strong /></span>
          <Badge tone="ok" className="!text-ink">Live</Badge>
          {data.can_manage && !editing && data.renames_left > 0 && (
            <Button variant="secondary" size="sm" icon={<Pencil size={14} aria-hidden />} onClick={() => { f.set("slug", data.slug); setEditing(true); }}>Change</Button>
          )}
        </div>
      )}
      {editing && (
        <form onSubmit={save} noValidate className="mt-4 grid gap-3 rounded-lg border p-4">
          {f.formError && !f.errors.slug && <Alert title={f.formError} />}
          <Field label="New address" name="slug" error={f.errors.slug}
            hint={`Your current address keeps working and sends guests here, so codes you've already printed don't break. You can change it ${data.renames_left} more ${data.renames_left === 1 ? "time" : "times"}.`}>
            {(p) => (
              <div className="flex items-center gap-1">
                <Input {...p} className="font-mono !text-sm" autoComplete="off" autoCapitalize="none" spellCheck={false} value={f.values.slug} onChange={(e) => f.set("slug", e.target.value)} />
                <span className="shrink-0 font-mono text-sm text-ink-2">.{data.base_domain}</span>
              </div>
            )}
          </Field>
          <div className="flex gap-2">
            <Button type="submit" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>Save address</Button>
            <Button type="button" variant="ghost" onClick={() => setEditing(false)}>Cancel</Button>
          </div>
        </form>
      )}
      {former.length > 0 && (
        <p className="mt-3 text-sm text-ink-2">Earlier {former.length === 1 ? "address" : "addresses"}, still sending guests here: {former.map((d) => <span key={d.id} className="font-mono">{d.hostname} </span>)}</p>
      )}
    </Panel>
  );
}

function OwnDomains({ data, setData }: { data: DomainsData; setData: (d: DomainsData) => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const f = useForm({ hostname: "" });
  const custom = data.domains.filter((d) => d.kind === "custom");

  const add = f.submit(async (v) => {
    setData(await api<DomainsData>("/domains", { body: { hostname: v.hostname } }));
    f.set("hostname", "");
    toast("Domain added. Now add the records below.");
  }, (v) => ({ hostname: v.hostname.trim() ? undefined : "Enter the address you want to use." }));

  const act = async (id: string, path: string, method: "POST" | "DELETE") => {
    setBusy(id);
    try {
      const next = await api<DomainsData>(path, { method });
      setData(next);
      const d = next.domains.find((x) => x.id === id);
      if (method === "DELETE") toast("Domain removed");
      else if (d?.status === "active") toast(`${d.hostname} is live`);
    } catch (e) { toast(e instanceof ApiError ? e.message : "That didn't work. Try again.", "crit"); }
    setBusy(null);
  };

  return (
    <Panel title="Your own domain" sub="Let guests and staff reach you at your own web address, like order.yourrestaurant.in. HTTPS is set up for you.">
      {custom.length > 0 && (
        <ul className="grid gap-3" aria-label="Your domains">
          {custom.map((d) => <DomainItem key={d.id} d={d} data={data} busy={busy === d.id} act={act} />)}
        </ul>
      )}

      {!data.enabled ? <p className="text-sm text-ink-2">Your own domain can be connected once this installation is on its public address.</p>
        : !data.can_manage ? <p className="mt-4 text-sm text-ink-2">Only the owner can connect a domain.</p>
        : custom.length >= data.max_custom ? <p className="mt-4 text-sm text-ink-2">You can connect up to {data.max_custom} domains.</p> : (
          <form onSubmit={add} noValidate className={custom.length ? "mt-5 grid gap-3 border-t pt-5" : "grid gap-3"}>
            {f.formError && !f.errors.hostname && <Alert title={f.formError} />}
            <Field label="Connect a domain" name="hostname" error={f.errors.hostname}
              hint={data.bare_domains
                ? "A subdomain (order.yourrestaurant.in) is easiest and leaves your existing website alone. A bare domain (yourrestaurant.in) works too, but it replaces whatever site is there now."
                : "Use a subdomain you control, like order.yourrestaurant.in. Your existing website stays as it is."}>
              {(p) => <Input {...p} className="font-mono !text-sm" autoComplete="off" autoCapitalize="none" spellCheck={false} placeholder="order.yourrestaurant.in" value={f.values.hostname} onChange={(e) => f.set("hostname", e.target.value)} />}
            </Field>
            <div><Button type="submit" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>Add domain</Button></div>
          </form>
        )}
    </Panel>
  );
}

function DomainItem({ d, data, busy, act }: { d: DomainRow; data: DomainsData; busy: boolean; act: (id: string, path: string, method: "POST" | "DELETE") => Promise<void> }) {
  const share = d.share_path ? `${window.location.origin}${d.share_path}` : null;
  const message = share ? `Hi, could you connect ${d.hostname} to our DineCaptain ordering app? The DNS records to add and a check button are here: ${share}` : "";
  return (
    <li className="rounded-lg border bg-surface-2 px-4 py-3" aria-label={d.hostname}>
      <div className="flex flex-wrap items-center gap-3">
        <Globe size={16} className="shrink-0 text-ink-2" aria-hidden />
        <span className="min-w-0 flex-1 break-all font-mono text-sm">{d.hostname}</span>
        {d.status === "active" ? <Badge tone="ok" className="!text-ink">Live</Badge> : <Badge tone="warn" className="!text-ink">Waiting for DNS</Badge>}
        {data.can_manage && (
          <button type="button" aria-label={`Remove ${d.hostname}`} disabled={busy} className="grid h-9 w-9 place-items-center rounded-md text-ink-2 hover:bg-surface-3 hover:text-crit"
            onClick={async () => {
              if (await confirmAsk({ title: `Remove ${d.hostname}?`, body: d.status === "active" ? "The address stops working for staff and guests straight away. Printed QR codes keep working: they use your DineCaptain address." : "The request is cancelled, and the link you shared stops working.", cta: "Remove domain", danger: true }))
                await act(d.id, `/domains/${d.id}`, "DELETE");
            }}><Trash2 size={16} aria-hidden /></button>
        )}
      </div>

      {d.status === "pending" && d.records.length > 0 && (
        <div className="mt-3 grid gap-4 border-t pt-3">
          <CheckList check={d.check} detail={d.check_detail} mode={d.mode} />
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="secondary" size="sm" disabled={busy} icon={busy ? <Spinner size={16} /> : <RefreshCw size={14} aria-hidden />}
              onClick={() => void act(d.id, `/domains/${d.id}/verify`, "POST")}>Check now</Button>
            <span className="text-xs text-ink-2">We also check by ourselves every few minutes{d.checked_at ? ` · last checked ${ago(d.checked_at)}` : ""}.</span>
          </div>

          {share && (
            <div className="rounded-md bg-surface p-3">
              <p className="text-sm font-semibold">Someone else manages your domain?</p>
              <p className="mt-0.5 text-sm text-ink-2">Send them this link. It shows only these records and a check button, with no access to your account.</p>
              <div className="mt-2 flex flex-wrap gap-2">
                <a className="inline-flex h-9 items-center gap-1.5 rounded-md border px-3 text-sm font-semibold hover:bg-surface-3" target="_blank" rel="noreferrer"
                  href={`https://wa.me/?text=${encodeURIComponent(message)}`}><MessageCircle size={15} aria-hidden /> Send on WhatsApp</a>
                <Button variant="secondary" size="sm" icon={<Share2 size={14} aria-hidden />}
                  onClick={() => { void navigator.clipboard?.writeText(share).then(() => toast("Link copied")); }}>Copy link</Button>
              </div>
            </div>
          )}

          <div>
            <h3 className="text-sm font-bold">Add these records</h3>
            <div className="mt-2"><ProviderSteps records={d.records} mode={d.mode} /></div>
          </div>
        </div>
      )}
      {d.status === "pending" && !data.can_manage && <p className="mt-2 text-sm text-ink-2">The owner is connecting this domain.</p>}
    </li>
  );
}
