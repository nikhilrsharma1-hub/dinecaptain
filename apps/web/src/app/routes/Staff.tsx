import { useState } from "react";
import { Check, Copy, Mail, MoreHorizontal, UserPlus } from "lucide-react";
import { cn } from "@/lib/cn";
import { Alert, Avatar, Badge, Button, Field, Input, Spinner } from "@/ui";
import { api, ROLE_HINT, ROLE_LABEL, type Invite, type Member, type Onboarding, type Role } from "../api";
import { Dialog } from "../components/Dialog";
import { Loading, Page, Panel } from "../components/Page";
import { useSession } from "../session";
import { toast } from "../toast";
import { useApi } from "../useApi";
import { useForm } from "../useForm";

type InviteRole = Exclude<Role, "owner">;
const ROLES = Object.keys(ROLE_HINT) as InviteRole[];
const ago = (iso: string) => {
  const d = (Date.now() - new Date(iso).getTime()) / 1000;
  return d < 60 ? "just now" : d < 3600 ? `${Math.floor(d / 60)} min ago` : d < 86400 ? `${Math.floor(d / 3600)} h ago` : `${Math.floor(d / 86400)} d ago`;
};

export function Staff() {
  const me = useSession((s) => s.me)!;
  const staff = useApi<{ members: Member[]; invites: Invite[] }>("/staff");
  const ob = useApi<Onboarding>("/onboarding");
  const [inviting, setInviting] = useState(false);
  const staffStep = ob.data?.steps.find((s) => s.step === "staff");

  const markStep = async (status: "done" | "skipped") => {
    ob.setData(await api<Onboarding>("/onboarding/staff", { method: "PATCH", body: { status } }));
    toast(status === "done" ? "Team step marked done" : "Skipped for now");
  };

  return (
    <Page title="Staff" sub="Everyone who works in your restaurant, and what they can do."
      action={<Button size="lg" icon={<UserPlus size={18} aria-hidden />} onClick={() => setInviting(true)}>Invite staff</Button>}>
      {!staff.data ? <Loading error={staff.error} /> : (
        <div className="grid gap-5">
          {staffStep && staffStep.status !== "done" && staffStep.status !== "skipped" && (
            <div className="flex flex-col gap-3 rounded-xl border border-brand/30 bg-brand-soft p-4 sm:flex-row sm:items-center">
              <p className="flex-1 text-sm text-ink-2"><strong className="text-ink">Setup step: invite your team.</strong> Invite at least your managers and captains, then mark this step done.</p>
              <div className="flex gap-2">
                <Button variant="ghost" size="sm" onClick={() => markStep("skipped")}>Skip for now</Button>
                <Button size="sm" disabled={staff.data.members.length + staff.data.invites.length < 2} onClick={() => markStep("done")}>Mark done</Button>
              </div>
            </div>
          )}

          <Panel title={`Team (${staff.data.members.length})`}>
            <ul className="-my-3 divide-y">
              {staff.data.members.map((m) => (
                <MemberRow key={m.user_id} m={m} self={m.user_id === me.user.id} viewerRole={me.active!.role}
                  onChanged={(d) => staff.setData(d)} />
              ))}
            </ul>
          </Panel>

          <Panel title={`Pending invites (${staff.data.invites.length})`} sub="Invites last 3 days. People join by opening the link we email them.">
            {staff.data.invites.length === 0 ? (
              <div className="flex flex-col items-center py-6 text-center">
                <span className="grid h-12 w-12 place-items-center rounded-full bg-surface-3 text-ink-3"><Mail size={22} aria-hidden /></span>
                <p className="mt-3 font-semibold">No pending invites</p>
                <p className="mt-1 max-w-[340px] text-sm text-ink-3">Invite captains, waiters, chefs and cashiers so they can sign in on their phones.</p>
              </div>
            ) : (
              <ul className="-my-3 divide-y">
                {staff.data.invites.map((i) => (
                  <li key={i.id} className="flex flex-wrap items-center gap-3 py-3">
                    <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full border border-dashed border-line-strong text-ink-3"><Mail size={16} aria-hidden /></span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-semibold">{i.email}</span>
                      <span className="block text-sm text-ink-3">{ROLE_LABEL[i.role]} · sent {ago(i.created_at)}</span>
                    </span>
                    {i.expired ? <Badge tone="warn">Expired</Badge> : <Badge tone="info">Invited</Badge>}
                    <Button variant="ghost" size="sm" onClick={async () => {
                      await api(`/staff/invites/${i.id}`, { method: "DELETE" });
                      staff.setData((d) => d && { ...d, invites: d.invites.filter((x) => x.id !== i.id) });
                      toast("Invite cancelled");
                    }}>Cancel</Button>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      )}
      <InviteDialog open={inviting} onClose={() => setInviting(false)} canInviteManager={me.active?.role === "owner"}
        onInvited={(inv) => staff.setData((d) => d && { ...d, invites: [inv, ...d.invites.filter((x) => x.email !== inv.email)] })} />
    </Page>
  );
}

function MemberRow({ m, self, viewerRole, onChanged }: { m: Member; self: boolean; viewerRole: Role; onChanged: (d: { members: Member[]; invites: Invite[] }) => void }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const editable = !self && m.role !== "owner" && (viewerRole === "owner" || m.role !== "manager");
  const update = async (body: { role?: InviteRole; status?: "active" | "disabled" }) => {
    setBusy(true);
    try {
      onChanged(await api(`/staff/${m.user_id}`, { method: "PATCH", body }));
      toast(body.status === "disabled" ? `${m.full_name || m.email} can no longer sign in here` : body.status === "active" ? "Access restored" : "Role updated");
    } catch (e) {
      toast((e as Error).message, "crit");
    } finally {
      setBusy(false);
      setOpen(false);
    }
  };
  return (
    <li className={cn("flex flex-wrap items-center gap-3 py-3", m.status === "disabled" && "opacity-70")}>
      <Avatar name={m.full_name || m.email} size={36} />
      <span className="min-w-0 flex-1">
        <span className="block truncate font-semibold">{m.full_name || m.email}{self && <span className="ml-1.5 text-sm font-normal text-ink-3">(you)</span>}</span>
        <span className="block truncate text-sm text-ink-3">{m.email}</span>
      </span>
      {m.status === "disabled" ? <Badge tone="crit">Deactivated</Badge> : <Badge tone={m.role === "owner" ? "brand" : "neutral"}>{ROLE_LABEL[m.role]}</Badge>}
      {editable && (
        <div className="relative">
          <button aria-label={`Manage ${m.full_name || m.email}`} aria-expanded={open} onClick={() => setOpen((o) => !o)} disabled={busy}
            className="grid h-9 w-9 place-items-center rounded-md text-ink-2 hover:bg-surface-3">{busy ? <Spinner size={16} /> : <MoreHorizontal size={18} />}</button>
          {open && (
            <div className="absolute right-0 top-10 z-20 w-60 rounded-xl border bg-surface p-1.5 shadow-pop" role="menu">
              <p className="px-3 pb-1 pt-2 text-2xs font-bold uppercase tracking-[0.12em] text-ink-3">Role</p>
              {ROLES.filter((r) => viewerRole === "owner" || r !== "manager").map((r) => (
                <button key={r} role="menuitemradio" aria-checked={m.role === r} onClick={() => update({ role: r })}
                  className="flex h-9 w-full items-center justify-between rounded-md px-3 text-sm font-semibold text-ink-2 hover:bg-surface-3 hover:text-ink">
                  {ROLE_LABEL[r]}{m.role === r && <Check size={15} className="text-brand" aria-hidden />}
                </button>
              ))}
              <div className="my-1 h-px bg-line" />
              <button role="menuitem" onClick={() => update({ status: m.status === "active" ? "disabled" : "active" })}
                className={cn("flex h-9 w-full items-center rounded-md px-3 text-sm font-semibold hover:bg-surface-3", m.status === "active" ? "text-crit" : "text-ok")}>
                {m.status === "active" ? "Deactivate access" : "Restore access"}
              </button>
            </div>
          )}
        </div>
      )}
    </li>
  );
}

function InviteDialog({ open, onClose, onInvited, canInviteManager }: { open: boolean; onClose: () => void; onInvited: (i: Invite) => void; canInviteManager: boolean }) {
  const f = useForm({ email: "", role: "waiter" as InviteRole });
  const [sent, setSent] = useState<{ email: string; link: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const close = () => { setSent(null); setCopied(false); f.set("email", ""); onClose(); };
  const onSubmit = f.submit(
    async (v) => {
      const inv = await api<Invite & { link: string }>("/staff/invites", { body: v });
      onInvited(inv);
      setSent({ email: inv.email, link: inv.link });
    },
    (v) => ({ email: /^\S+@\S+\.\S+$/.test(v.email) ? undefined : "Enter a valid email address." }),
  );
  return (
    <Dialog open={open} onClose={close} title={sent ? "Invite sent" : "Invite staff"}
      footer={sent ? (
        <><Button variant="secondary" onClick={() => { setSent(null); setCopied(false); f.set("email", ""); }}>Invite another</Button><Button data-autofocus onClick={close}>Done</Button></>
      ) : (
        <><Button variant="secondary" onClick={close}>Cancel</Button><Button type="submit" form="invite-form" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>Send invite</Button></>
      )}>
      {sent ? (
        <div className="grid gap-4">
          <Alert tone="ok" title={`We've emailed ${sent.email}`}>They can join by opening the link. It works for 3 days.</Alert>
          <div>
            <p className="text-sm font-semibold">Or share the link yourself</p>
            <div className="mt-2 flex gap-2">
              <input readOnly value={sent.link} aria-label="Invite link" className="h-10 min-w-0 flex-1 rounded-md border bg-surface-2 px-3 font-mono text-xs text-ink-2" onClick={(e) => e.currentTarget.select()} />
              <Button variant="secondary" icon={copied ? <Check size={16} /> : <Copy size={16} />} onClick={async () => {
                try { await navigator.clipboard.writeText(sent.link); setCopied(true); } catch { toast("Couldn't copy. Select the link and copy it.", "crit"); }
              }}>{copied ? "Copied" : "Copy"}</Button>
            </div>
            <p className="mt-2 text-xs text-ink-3">Anyone with this link can join as this role, so only send it to them.</p>
          </div>
        </div>
      ) : (
        <form id="invite-form" onSubmit={onSubmit} noValidate className="grid gap-5">
          {f.formError && <Alert title={f.formError} />}
          <Field label="Email address" name="email" error={f.errors.email}>
            {(p) => <Input {...p} type="email" inputMode="email" autoComplete="off" value={f.values.email} onChange={(e) => f.set("email", e.target.value)} placeholder="name@example.com" />}
          </Field>
          <fieldset>
            <legend className="mb-2 text-sm font-semibold">Role</legend>
            <div className="grid gap-2">
              {ROLES.filter((r) => canInviteManager || r !== "manager").map((r) => (
                <label key={r} className={cn("flex cursor-pointer items-center gap-3 rounded-lg border p-3 transition", f.values.role === r ? "border-brand bg-brand-soft" : "hover:border-line-strong")}>
                  <input type="radio" name="role" value={r} checked={f.values.role === r} onChange={() => f.set("role", r)} className="h-4 w-4 accent-[hsl(var(--brand))]" />
                  <span><span className="block text-sm font-bold">{ROLE_LABEL[r]}</span><span className="block text-xs text-ink-3">{ROLE_HINT[r]}</span></span>
                </label>
              ))}
            </div>
          </fieldset>
        </form>
      )}
    </Dialog>
  );
}
