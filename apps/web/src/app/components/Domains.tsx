import { useEffect, useState } from "react";
import { Check, Copy, Globe, RefreshCw, Trash2 } from "lucide-react";
import { Alert, Badge, Button, Field, Input, Spinner } from "@/ui";
import { api, ApiError, type DomainsData } from "../api";
import { confirmAsk } from "./Confirm";
import { Loading, Panel } from "./Page";
import { toast } from "../toast";
import { useApi } from "../useApi";
import { useForm } from "../useForm";

function CopyValue({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <span className="flex items-start gap-2">
      <code className="min-w-0 flex-1 font-mono text-xs leading-5 [overflow-wrap:anywhere]">{value}</code>
      <button type="button" aria-label={`Copy ${label}`} className="grid h-7 w-7 shrink-0 place-items-center rounded-md text-ink-2 hover:bg-surface-3 hover:text-ink"
        onClick={() => { void navigator.clipboard?.writeText(value).then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000); }); }}>
        {copied ? <Check size={14} className="text-ok" aria-hidden /> : <Copy size={14} aria-hidden />}
      </button>
    </span>
  );
}

/** Web addresses: the included one, and the restaurant's own domains once DNS proves they own them. */
export function Domains() {
  const r = useApi<DomainsData>("/domains");
  const [data, setData] = useState<DomainsData | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => { if (r.data) setData(r.data); }, [r.data]);
  const f = useForm({ hostname: "" });
  if (!data) return <Panel title="Web addresses"><Loading error={r.error} /></Panel>;

  const add = f.submit(async (v) => {
    setData(await api<DomainsData>("/domains", { body: { hostname: v.hostname } }));
    f.set("hostname", "");
    toast("Domain added. Now add the two DNS records.");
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
  const custom = data.domains.filter((d) => d.kind === "custom");

  return (
    <Panel title="Web addresses" sub="Where your staff and guests reach you.">
      <ul className="grid gap-3" aria-label="Web addresses">
        {data.domains.map((d) => (
          <li key={d.id} className="rounded-lg border bg-surface-2 px-4 py-3" aria-label={d.hostname}>
            <div className="flex flex-wrap items-center gap-3">
              <Globe size={16} className="shrink-0 text-ink-2" aria-hidden />
              <span className="min-w-0 flex-1 break-all font-mono text-sm">{d.hostname}</span>
              {d.kind === "default" ? <Badge tone="neutral">Included</Badge> : d.status === "active" ? <Badge tone="ok" className="!text-ink">Live</Badge> : <Badge tone="warn" className="!text-ink">Waiting for DNS</Badge>}
              {d.kind === "custom" && data.can_manage && (
                <button type="button" aria-label={`Remove ${d.hostname}`} disabled={busy === d.id} className="grid h-9 w-9 place-items-center rounded-md text-ink-2 hover:bg-surface-3 hover:text-crit"
                  onClick={async () => {
                    if (await confirmAsk({ title: `Remove ${d.hostname}?`, body: d.status === "active" ? "The address stops working for staff and guests straight away. Printed QR codes keep working: they use your included address." : "The request is cancelled.", cta: "Remove domain", danger: true }))
                      await act(d.id, `/domains/${d.id}`, "DELETE");
                  }}><Trash2 size={16} aria-hidden /></button>
              )}
            </div>
            {d.records.length > 0 && (
              <div className="mt-3 border-t pt-3">
                <p className="text-sm text-ink-2">Add these two records where your domain is managed (GoDaddy, Cloudflare, Hostinger and so on), then check.</p>
                <div className="mt-3 grid gap-3">
                  {d.records.map((rec) => (
                    <dl key={rec.type} className="grid gap-x-4 gap-y-1 rounded-md bg-surface p-3 text-sm sm:grid-cols-[5rem_minmax(0,1fr)]">
                      <dt className="text-ink-2">Type</dt><dd className="font-bold">{rec.type} <span className="font-normal text-ink-2">· {rec.purpose}</span></dd>
                      <dt className="text-ink-2">Name</dt><dd><CopyValue value={rec.name} label={`${rec.type} name`} /></dd>
                      <dt className="text-ink-2">Value</dt><dd><CopyValue value={rec.value} label={`${rec.type} value`} /></dd>
                    </dl>
                  ))}
                </div>
                {d.check_detail && <Alert className="mt-3" tone="warn" title={d.check_detail} />}
                <Button className="mt-3" variant="secondary" disabled={busy === d.id} icon={busy === d.id ? <Spinner size={16} /> : <RefreshCw size={16} aria-hidden />}
                  onClick={() => void act(d.id, `/domains/${d.id}/verify`, "POST")}>Check DNS now</Button>
              </div>
            )}
            {d.kind === "custom" && d.status === "pending" && !data.can_manage && <p className="mt-2 text-sm text-ink-2">The owner is connecting this domain.</p>}
          </li>
        ))}
      </ul>

      {!data.enabled ? <p className="mt-4 text-sm text-ink-2">Your own domain (like order.yourrestaurant.in) can be connected once this installation is on its public address.</p>
        : !data.can_manage ? <p className="mt-4 text-sm text-ink-2">Only the owner can connect a domain.</p>
        : custom.length >= data.max_custom ? <p className="mt-4 text-sm text-ink-2">You can connect up to {data.max_custom} domains.</p> : (
          <form onSubmit={add} noValidate className="mt-5 grid gap-3 border-t pt-5">
            {f.formError && !f.errors.hostname && <Alert title={f.formError} />}
            <Field label="Use your own domain" name="hostname" error={f.errors.hostname} hint="A subdomain you control, like order.yourrestaurant.in. It goes live only after DNS shows it is yours, and HTTPS is set up for you.">
              {(p) => <Input {...p} className="font-mono !text-sm" autoComplete="off" autoCapitalize="none" spellCheck={false} placeholder="order.yourrestaurant.in" value={f.values.hostname} onChange={(e) => f.set("hostname", e.target.value)} />}
            </Field>
            <div><Button type="submit" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>Add domain</Button></div>
          </form>
        )}
    </Panel>
  );
}
