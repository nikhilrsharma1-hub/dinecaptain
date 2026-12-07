import { useState } from "react";
import { useSearchParams } from "react-router";
import { Check, KeyRound, Mail, MoreHorizontal, UserPlus } from "lucide-react";
import { cn } from "@/lib/cn";
import { Alert, Avatar, Badge, Button, Field, Input, Segmented, Spinner } from "@/ui";
import { api, ROLE_HINT, ROLE_LABEL, type Invite, type Member, type Role } from "../api";
import { Dialog } from "../components/Dialog";
import { Loading, Page, Panel } from "../components/Page";
import { ShareLink } from "../components/ShareLink";
import { StepBanner } from "../components/StepBanner";
import { useSession } from "../session";
import { toast } from "../toast";
import { useApi } from "../useApi";
import { useForm } from "../useForm";
import { Shifts } from "./Shifts";

type InviteRole = Exclude<Role, "owner">;
const ROLES = Object.keys(ROLE_HINT) as InviteRole[];
const ago = (iso: string) => {
  const d = (Date.now() - new Date(iso).getTime()) / 1000;
  return d < 60 ? "just now" : d < 3600 ? `${Math.floor(d / 60)} min ago` : d < 86400 ? `${Math.floor(d / 3600)} h ago` : `${Math.floor(d / 86400)} d ago`;
};

export function Staff() {
  const me = useSession((s) => s.me)!;
  const staff = useApi<{ members: Member[]; invites: Invite[] }>("/staff");
  const [inviting, setInviting] = useState(false);
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "shifts" ? "shifts" : "team";

  return (
    <Page title="Staff" sub="Everyone who works in your restaurant, and what they can do."
      action={<div className="flex flex-wrap items-center gap-3">
        <Segmented label="Staff section" value={tab} onChange={(t) => setParams(t === "shifts" ? { tab: t } : {}, { replace: true })}
          options={[{ value: "team", label: "Team" }, { value: "shifts", label: "Shifts and sections" }]} />
        <Button size="lg" icon={<UserPlus size={18} aria-hidden />} onClick={() => setInviting(true)}>Invite staff</Button>
      </div>}>
      {staff.data && <StepBanner step="staff" allowSkip ready={staff.data.members.length + staff.data.invites.length >= 2}
        hint="Invite at least your managers and captains, set up shifts, then mark this step done." />}
      {!staff.data ? <Loading error={staff.error} /> : tab === "shifts" ? <Shifts members={staff.data.members} /> : (
        <div className="grid gap-5">
          <Panel title={`Team (${staff.data.members.length})`}>
            <ul className="-my-3 divide-y">
              {staff.data.members.map((m) => (
                <MemberRow key={m.user_id} m={m} self={m.user_id === me.user.id} viewerRole={me.active!.role}
                  onChanged={(d) => staff.setData(d)} />
              ))}
            </ul>
          </Panel>

          <Panel title={`Pending invites (${staff.data.invites.length})`} sub="Invites last 3 days. People join by opening their invite link.">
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
  const [reset, setReset] = useState<{ link: string; expires_in_hours: number; name: string } | null>(null);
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
  const resetLink = async () => {
    setBusy(true);
    try {
      setReset(await api(`/staff/${m.user_id}/reset-link`, { method: "POST" }));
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
              {m.status === "active" && (
                <button role="menuitem" onClick={() => void resetLink()}
                  className="flex h-9 w-full items-center gap-2 rounded-md px-3 text-sm font-semibold text-ink-2 hover:bg-surface-3 hover:text-ink">
                  <KeyRound size={15} aria-hidden /> Password reset link
                </button>
              )}
              <button role="menuitem" onClick={() => update({ status: m.status === "active" ? "disabled" : "active" })}
                className={cn("flex h-9 w-full items-center rounded-md px-3 text-sm font-semibold hover:bg-surface-3", m.status === "active" ? "text-crit" : "text-ok")}>
                {m.status === "active" ? "Deactivate access" : "Restore access"}
              </button>
            </div>
          )}
        </div>
      )}
      <Dialog open={!!reset} onClose={() => setReset(null)} title="Password reset link" footer={<Button data-autofocus onClick={() => setReset(null)}>Done</Button>}>
        {reset && (
          <div className="grid gap-4">
            <p className="text-ink-2">Give this link to <strong className="text-ink">{reset.name}</strong>. Opening it lets them choose a new password, and signs them out everywhere else. It works once, for {reset.expires_in_hours} hours.</p>
            <ShareLink link={reset.link} label="Password reset link" message="Your DineCaptain password reset link (works once):"
              note="Anyone with this link can set this person's password, so only send it to them. Closing this window doesn't cancel it; making a new link does." />
          </div>
        )}
      </Dialog>
    </li>
  );
}

function InviteDialog({ open, onClose, onInvited, canInviteManager }: { open: boolean; onClose: () => void; onInvited: (i: Invite) => void; canInviteManager: boolean }) {
  const f = useForm({ email: "", role: "waiter" as InviteRole });
  const [sent, setSent] = useState<{ email: string; link: string; emailed: boolean } | null>(null);
  const close = () => { setSent(null); f.set("email", ""); onClose(); };
  const onSubmit = f.submit(
    async (v) => {
      const inv = await api<Invite & { link: string; emailed: boolean }>("/staff/invites", { body: v });
      onInvited(inv);
      setSent({ email: inv.email, link: inv.link, emailed: inv.emailed });
    },
    (v) => ({ email: /^\S+@\S+\.\S+$/.test(v.email) ? undefined : "Enter a valid email address." }),
  );
  return (
    <Dialog open={open} onClose={close} title={sent ? (sent.emailed ? "Invite sent" : "Invite ready") : "Invite staff"}
      footer={sent ? (
        <><Button variant="secondary" onClick={() => { setSent(null); f.set("email", ""); }}>Invite another</Button><Button data-autofocus onClick={close}>Done</Button></>
      ) : (
        <><Button variant="secondary" onClick={close}>Cancel</Button><Button type="submit" form="invite-form" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>Send invite</Button></>
      )}>
      {sent ? (
        <div className="grid gap-4">
          {sent.emailed
            ? <Alert tone="ok" title={`We've emailed ${sent.email}`}>They can join by opening the link. It works for 3 days.</Alert>
            : <Alert tone="info" title={`Send this link to ${sent.email}`}>They join by opening it. It works for 3 days.</Alert>}
          <div>
            {sent.emailed && <p className="mb-2 text-sm font-semibold">Or share the link yourself</p>}
            <ShareLink link={sent.link} label="Invite link" message="Join our team on DineCaptain:" note="Anyone with this link can join as this role, so only send it to them." />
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
