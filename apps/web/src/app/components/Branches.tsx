import { useState } from "react";
import { Copy, GitBranchPlus, Store } from "lucide-react";
import { Alert, Button, Field, Input, Select, Spinner } from "@/ui";
import { api, ApiError, type Outlet } from "../api";
import { Dialog } from "./Dialog";
import { Panel } from "./Page";
import { useSession } from "../session";
import { toast } from "../toast";
import { useForm } from "../useForm";

/** Owners add branches and copy a menu into a new one. Each branch has its own floor, menu, kitchen and bills;
 *  customers, loyalty and offers are shared. */
export function Branches({ outlets, onChange }: { outlets: Outlet[]; onChange: () => Promise<void> }) {
  const { me, load } = useSession();
  const [adding, setAdding] = useState(false);
  const [copyTo, setCopyTo] = useState<Outlet | null>(null);
  return (
    <Panel title="Branches" sub="Each branch has its own floor, menu, kitchen and bills. Customers, loyalty and offers are shared across branches."
      footer={<Button variant="secondary" icon={<GitBranchPlus size={16} aria-hidden />} onClick={() => setAdding(true)}>Add a branch</Button>}>
      <ul className="-my-2 divide-y" aria-label="Branches">
        {outlets.map((o, n) => (
          <li key={o.id} className="flex flex-wrap items-center gap-3 py-3">
            <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-surface-3"><Store size={18} aria-hidden /></span>
            <div className="min-w-0 flex-1">
              <p className="font-bold">{o.name}{n === 0 && <span className="ml-2 text-xs font-semibold text-ink-2">first branch</span>}{me?.active?.branch_id === o.id && <span className="ml-2 text-xs font-semibold text-ok">this device</span>}</p>
              {o.address && <p className="truncate text-sm text-ink-2">{o.address}</p>}
            </div>
            {outlets.length > 1 && <Button size="sm" variant="ghost" icon={<Copy size={14} aria-hidden />} onClick={() => setCopyTo(o)}>Copy a menu here</Button>}
          </li>
        ))}
      </ul>
      {adding && <AddBranch onClose={() => setAdding(false)} onDone={async () => { setAdding(false); await Promise.all([onChange(), load()]); toast("Branch added. Choose it at the top of the screen to set it up."); }} />}
      {copyTo && <CopyMenu to={copyTo} outlets={outlets} onClose={() => setCopyTo(null)} />}
    </Panel>
  );
}

function AddBranch({ onClose, onDone }: { onClose: () => void; onDone: () => Promise<void> }) {
  const f = useForm({ name: "", address: "" });
  const submit = f.submit(async (v) => { await api("/outlets", { body: { name: v.name.trim(), address: v.address.trim() || null } }); await onDone(); },
    (v) => ({ name: v.name.trim() ? undefined : "Name the branch, e.g. Koramangala." }));
  return (
    <Dialog open onClose={onClose} title="Add a branch"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="branch-form" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>Add branch</Button></>}>
      <form id="branch-form" onSubmit={submit} noValidate className="grid gap-4">
        {f.formError && <Alert title={f.formError} />}
        <Field label="Branch name" name="branch_name" error={f.errors.name}>{(p) => <Input {...p} data-autofocus maxLength={80} value={f.values.name} onChange={(e) => f.set("name", e.target.value)} />}</Field>
        <Field label="Address" name="branch_address" optional>{(p) => <Input {...p} maxLength={300} value={f.values.address} onChange={(e) => f.set("address", e.target.value)} />}</Field>
      </form>
    </Dialog>
  );
}

function CopyMenu({ to, outlets, onClose }: { to: Outlet; outlets: Outlet[]; onClose: () => void }) {
  const others = outlets.filter((o) => o.id !== to.id);
  const [from, setFrom] = useState(others[0]?.id ?? "");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog open onClose={onClose} title={`Copy a menu to ${to.name}`}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button disabled={busy || !from} icon={busy ? <Spinner /> : undefined} onClick={async () => {
        setBusy(true);
        try { const r = await api<{ items: number }>(`/outlets/${to.id}/copy-menu`, { body: { from_outlet_id: from } }); toast(`Copied ${r.items} dishes. Check prices and publish the menu in ${to.name}.`); onClose(); }
        catch (e) { toast(e instanceof ApiError ? e.message : "Couldn't copy the menu.", "crit"); }
        setBusy(false);
      }}>Copy menu</Button></>}>
      <p className="mb-4 text-sm text-ink-2">Copies kitchen stations, dishes, prices and options. Nothing is published until you publish the menu in {to.name}.</p>
      <Field label="Copy from" name="copy_from">{(p) => <Select {...p} value={from} onChange={(e) => setFrom(e.target.value)}>{others.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</Select>}</Field>
    </Dialog>
  );
}

/** Which branch this device works in. Shown only when the restaurant has more than one. */
export function BranchSwitcher() {
  const { me, set } = useSession();
  const branches = me?.active?.branches ?? [];
  if (branches.length < 2) return null;
  const managers = ["owner", "manager"].includes(me?.active?.role ?? "");
  return (
    <label className="flex items-center gap-2 text-sm">
      <Store size={16} className="text-ink-3" aria-hidden />
      <span className="sr-only">Branch</span>
      <select aria-label="Branch" value={me?.active?.branch_id ?? ""} className="h-9 max-w-[180px] rounded-lg border bg-surface px-2 text-sm font-semibold"
        onChange={async (e) => {
          try { set(await api("/auth/branch", { body: { outlet_id: e.target.value || null } })); window.location.reload(); }
          catch (err) { toast(err instanceof ApiError ? err.message : "Couldn't switch branch.", "crit"); }
        }}>
        {managers && <option value="">All branches</option>}
        {branches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
      </select>
    </label>
  );
}
