import { useState } from "react";
import { Check, CircleDashed, Copy, TriangleAlert } from "lucide-react";
import { cn } from "@/lib/cn";
import { Alert, Select } from "@/ui";
import type { DomainCheck, DomainRecord } from "../api";

export function CopyValue({ value, label, strong }: { value: string; label: string; strong?: boolean }) {
  const [copied, setCopied] = useState(false);
  return (
    <span className="flex items-start gap-2">
      <code className={cn("min-w-0 flex-1 font-mono leading-5 [overflow-wrap:anywhere]", strong ? "text-sm font-bold" : "text-xs")}>{value}</code>
      <button type="button" aria-label={`Copy ${label}`} className="grid h-7 w-7 shrink-0 place-items-center rounded-md text-ink-2 hover:bg-surface-3 hover:text-ink"
        onClick={() => { void navigator.clipboard?.writeText(value).then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000); }); }}>
        {copied ? <Check size={14} className="text-ok" aria-hidden /> : <Copy size={14} aria-hidden />}
      </button>
    </span>
  );
}

/** The records to add, each with the short name most DNS panels want and the full name for the rest. */
export function RecordsList({ records }: { records: DomainRecord[] }) {
  return (
    <ol className="grid gap-3" aria-label="Records to add">
      {records.map((rec, i) => (
        <li key={`${rec.type}-${rec.value}`} className="rounded-md border bg-surface p-3 text-sm">
          <p className="font-bold">{i + 1}. Add a <span className="font-mono">{rec.type}</span> record <span className="font-normal text-ink-2">· {rec.purpose}</span></p>
          <dl className="mt-2 grid gap-x-4 gap-y-1.5 sm:grid-cols-[7rem_minmax(0,1fr)]">
            <dt className="text-ink-2">Type</dt><dd className="font-mono font-bold">{rec.type}</dd>
            <dt className="text-ink-2">Name / Host</dt>
            <dd>
              <CopyValue value={rec.host} label={`${rec.type} name`} strong />
              {rec.host !== rec.name && <span className="mt-0.5 block text-xs text-ink-2">If the panel asks for the full name: <span className="font-mono [overflow-wrap:anywhere]">{rec.name}</span></span>}
            </dd>
            <dt className="text-ink-2">{rec.type === "TXT" ? "Value" : "Points to"}</dt><dd><CopyValue value={rec.value} label={`${rec.type} value`} strong /></dd>
            <dt className="text-ink-2">TTL</dt><dd className="text-ink-2">Leave the default (or 1 hour)</dd>
          </dl>
        </li>
      ))}
    </ol>
  );
}

/** What the last DNS look-up found, in two lines, plus what to fix. */
export function CheckList({ check, detail, mode }: { check: DomainCheck | null; detail: string | null; mode: "cname" | "apex" }) {
  if (!check && !detail) return null;
  const line = (ok: boolean, wrong: boolean, text: string) => (
    <li className="flex items-center gap-2 text-sm">
      {ok ? <Check size={16} className="text-ok" aria-hidden /> : wrong ? <TriangleAlert size={16} className="text-warn" aria-hidden /> : <CircleDashed size={16} className="text-ink-2" aria-hidden />}
      <span className={ok ? "" : "text-ink-2"}>{text}</span><span className="sr-only">{ok ? "(done)" : wrong ? "(needs fixing)" : "(not found yet)"}</span>
    </li>
  );
  return (
    <div className="grid gap-2">
      {check && (
        <ul className="grid gap-1.5" aria-label="DNS check">
          {line(check.routing === "ok", check.routing === "wrong", mode === "apex" ? "A record: the domain points to DineCaptain" : "CNAME record: the name points to DineCaptain")}
          {line(check.ownership === "ok", false, "TXT record: proves the domain is yours")}
        </ul>
      )}
      {check?.hints.length ? <Alert tone="warn" title="What to fix"><ul className="mt-1 list-disc pl-5">{check.hints.map((h) => <li key={h}>{h}</li>)}</ul></Alert>
        : detail ? <p className="text-sm text-ink-2">{detail}</p> : null}
    </div>
  );
}

type Provider = "godaddy" | "hostinger" | "cloudflare" | "bigrock" | "namecheap" | "other";
const PROVIDERS: { id: Provider; name: string }[] = [
  { id: "godaddy", name: "GoDaddy" }, { id: "hostinger", name: "Hostinger" }, { id: "cloudflare", name: "Cloudflare" },
  { id: "bigrock", name: "BigRock" }, { id: "namecheap", name: "Namecheap" }, { id: "other", name: "Somewhere else" },
];

function steps(p: Provider): string[] {
  switch (p) {
    case "godaddy": return [
      "Sign in at godaddy.com and open My Products.",
      "Next to your domain, choose DNS (or Manage DNS).",
      "Choose Add New Record. Pick the Type, type the Name exactly as shown below (GoDaddy adds your domain by itself), and paste the value.",
      "Save, then add the next record the same way.",
    ];
    case "hostinger": return [
      "Sign in to hPanel and open Domains, then your domain.",
      "Open DNS / Nameservers, then DNS records.",
      "Pick the Type, type the Name as shown below, paste the value into Points to (or Content), and choose Add Record.",
      "Add the next record the same way. If an older record already uses the same name, delete it first.",
    ];
    case "cloudflare": return [
      "Sign in at dash.cloudflare.com and choose your domain.",
      "Open DNS, then Records, then Add record.",
      "Pick the Type, type the Name as shown below and paste the value.",
      "Important: set Proxy status to “DNS only” (grey cloud), not “Proxied” (orange). Then Save.",
    ];
    case "bigrock": return [
      "Sign in at bigrock.in and open Manage Orders, then List / Search Orders, and choose your domain.",
      "Open DNS Management and choose Manage DNS.",
      "Choose the tab for the record type (A, CNAME or TXT) and Add Record. Type the name as shown below and paste the value.",
      "Save, then add the next record.",
    ];
    case "namecheap": return [
      "Sign in at namecheap.com, open Domain List and choose Manage next to your domain.",
      "Open Advanced DNS and choose Add New Record.",
      "Pick the Type, type the Host as shown below and paste the value. Press the tick to save.",
      "Add the next record the same way.",
    ];
    default: return [
      "Sign in where your domain's DNS is managed and look for “DNS”, “DNS zone”, “DNS records” or “Manage DNS”.",
      "Add each record below. Most panels want only the short name (they add your domain for you).",
      "If a record with the same name already exists (for example a parking page), change or delete it.",
    ];
  }
}

/** Steps for the usual Indian and international DNS panels, around the records themselves. */
export function ProviderSteps({ records, mode }: { records: DomainRecord[]; mode: "cname" | "apex" }) {
  const [p, setP] = useState<Provider>("godaddy");
  return (
    <div className="grid gap-3">
      <label className="grid gap-1.5 text-sm font-semibold sm:max-w-xs">
        Where is the domain's DNS managed?
        <Select value={p} onChange={(e) => setP(e.target.value as Provider)}>{PROVIDERS.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</Select>
      </label>
      <ol className="grid list-decimal gap-1.5 pl-5 text-sm">{steps(p).map((s) => <li key={s}>{s}</li>)}</ol>
      <RecordsList records={records} />
      <ul className="grid list-disc gap-1 pl-5 text-xs text-ink-2">
        {mode === "apex" && <li>Delete any other A or AAAA record for @ (often a parking page), or visitors may land there instead.</li>}
        <li>Add the records where the domain's DNS is managed. If it uses another company's nameservers (for example Cloudflare), add them there, even if you bought the domain elsewhere.</li>
        <li>Changes usually show within minutes, sometimes up to an hour. DineCaptain checks by itself and switches on HTTPS when both records are right.</li>
      </ul>
    </div>
  );
}
