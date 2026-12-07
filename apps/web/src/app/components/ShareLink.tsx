import { useState } from "react";
import { Check, Copy, MessageCircle } from "lucide-react";
import { Button } from "@/ui";
import { toast } from "../toast";

/** A one-time link shown once, to copy or send on WhatsApp from this phone. */
export function ShareLink({ link, label, message, note }: { link: string; label: string; message: string; note: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div>
      <div className="flex gap-2">
        <input readOnly value={link} aria-label={label} className="h-10 min-w-0 flex-1 rounded-md border bg-surface-2 px-3 font-mono text-xs text-ink-2" onClick={(e) => e.currentTarget.select()} />
        <Button variant="secondary" icon={copied ? <Check size={16} /> : <Copy size={16} />} onClick={async () => {
          try { await navigator.clipboard.writeText(link); setCopied(true); } catch { toast("Couldn't copy. Select the link and copy it.", "crit"); }
        }}>{copied ? "Copied" : "Copy"}</Button>
      </div>
      <a className="mt-2 inline-flex items-center gap-1.5 text-sm font-semibold text-brand underline" target="_blank" rel="noreferrer"
        href={`https://wa.me/?text=${encodeURIComponent(`${message}\n${link}`)}`}>
        <MessageCircle size={15} aria-hidden /> Send on WhatsApp
      </a>
      <p className="mt-2 text-xs text-ink-3">{note}</p>
    </div>
  );
}
