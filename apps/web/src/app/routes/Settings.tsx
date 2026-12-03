import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { LogOut } from "lucide-react";
import { Alert, Button, Field, Input, PasswordInput, PasswordMeter, Segmented, Select, Spinner, passwordScore } from "@/ui";
import { api, type Me, type Outlet, type Tenant } from "../api";
import { BrandEditor } from "../components/BrandEditor";
import { Loading, Page, Panel } from "../components/Page";
import { ProfileForm } from "../components/ProfileForm";
import { useSession } from "../session";
import { toast } from "../toast";
import { useApi } from "../useApi";
import { useForm } from "../useForm";

type Tab = "restaurant" | "branding" | "account";

export function Settings() {
  const me = useSession((s) => s.me)!;
  const isManager = me.active?.role === "owner" || me.active?.role === "manager";
  const [params, setParams] = useSearchParams();
  const tab = (isManager ? (params.get("tab") as Tab) || "restaurant" : "account") as Tab;
  return (
    <Page title="Settings" narrow
      action={isManager ? (
        <Segmented label="Settings section" value={tab} onChange={(t) => setParams({ tab: t }, { replace: true })}
          options={[{ value: "restaurant", label: "Restaurant" }, { value: "branding", label: "Branding" }, { value: "account", label: "Account" }]} />
      ) : undefined}>
      {tab === "restaurant" && <RestaurantTab />}
      {tab === "branding" && <BrandingTab />}
      {tab === "account" && <AccountTab />}
    </Page>
  );
}

function RestaurantTab() {
  const load = useSession((s) => s.load);
  const tenant = useApi<Tenant>("/tenant");
  const outlets = useApi<Outlet[]>("/outlets");
  if (!tenant.data || !outlets.data) return <Loading error={tenant.error ?? outlets.error} />;
  return (
    <div className="grid gap-5">
      <Panel title="Restaurant profile">
        <ProfileForm key={tenant.data.name} tenant={tenant.data} outlet={outlets.data[0]} submitLabel="Save changes"
          onSaved={async () => { await Promise.all([tenant.reload(), outlets.reload(), load()]); toast("Restaurant details saved"); }} />
      </Panel>
      <Panel title="Web addresses" sub="Where your staff and guests reach you.">
        <ul className="grid gap-2">
          {tenant.data.domains.map((d) => (
            <li key={d.hostname} className="flex flex-wrap items-center gap-3 rounded-lg bg-surface-2 px-4 py-3">
              <span className="min-w-0 flex-1 break-all font-mono text-sm">{d.hostname}</span>
              <span className="text-xs font-semibold text-ink-3">{d.kind === "default" ? "Included" : "Your domain"} · {d.status === "active" ? "Live" : d.status}</span>
            </li>
          ))}
        </ul>
        <p className="mt-3 text-sm text-ink-3">Connecting your own domain (like order.yourrestaurant.in) comes with the deployment phase.</p>
      </Panel>
    </div>
  );
}

function BrandingTab() {
  const load = useSession((s) => s.load);
  const tenant = useApi<Tenant>("/tenant");
  if (!tenant.data) return <Loading error={tenant.error} />;
  return (
    <Panel title="Brand and look" sub="How your restaurant appears to guests.">
      <BrandEditor tenant={tenant.data} submitLabel="Save branding" onSaved={async () => { await Promise.all([tenant.reload(), load()]); toast("Branding saved"); }} />
    </Panel>
  );
}

function AccountTab() {
  const { me, set } = useSession();
  const nav = useNavigate();
  const profile = useForm({ full_name: me!.user.full_name, language: me!.user.language });
  const pw = useForm({ current_password: "", new_password: "" });
  const [signingOut, setSigningOut] = useState(false);

  const saveProfile = profile.submit(async (v) => {
    set(await api<Me>("/auth/me", { method: "PATCH", body: v }));
    toast("Profile saved");
  }, (v) => ({ full_name: v.full_name.trim().length >= 2 ? undefined : "Enter your name." }));

  const savePw = pw.submit(async (v) => {
    await api("/auth/password", { body: v });
    pw.set("current_password", "");
    pw.set("new_password", "");
    toast("Password changed. Other devices were signed out.");
  }, (v) => ({
    current_password: v.current_password ? undefined : "Enter your current password.",
    new_password: passwordScore(v.new_password).score >= 3 ? undefined : passwordScore(v.new_password).label || "Choose a new password.",
  }));

  return (
    <div className="grid gap-5">
      <Panel title="Your profile">
        <form onSubmit={saveProfile} noValidate className="grid gap-5">
          {profile.formError && <Alert title={profile.formError} />}
          <div className="grid gap-5 md:grid-cols-2">
            <Field label="Full name" name="full_name" error={profile.errors.full_name}>
              {(p) => <Input {...p} autoComplete="name" value={profile.values.full_name} onChange={(e) => profile.set("full_name", e.target.value)} />}
            </Field>
            <Field label="Language" name="language" hint="Staff apps can show Hindi.">
              {(p) => (
                <Select {...p} value={profile.values.language} onChange={(e) => profile.set("language", e.target.value as "en" | "hi")}>
                  <option value="en">English</option><option value="hi">हिन्दी (Hindi)</option>
                </Select>
              )}
            </Field>
          </div>
          <Field label="Email">{(p) => <Input {...p} value={me!.user.email} disabled readOnly />}</Field>
          <div className="flex justify-end"><Button type="submit" disabled={profile.busy} icon={profile.busy ? <Spinner /> : undefined}>Save profile</Button></div>
        </form>
      </Panel>

      <Panel title="Password">
        <form onSubmit={savePw} noValidate className="grid gap-5">
          {pw.formError && <Alert title={pw.formError} />}
          <div className="grid gap-5 md:grid-cols-2">
            <Field label="Current password" name="current_password" error={pw.errors.current_password}>
              {(p) => <PasswordInput {...p} autoComplete="current-password" value={pw.values.current_password} onChange={(e) => pw.set("current_password", e.target.value)} />}
            </Field>
            <Field label="New password" name="new_password" error={pw.errors.new_password}>
              {(p) => (
                <div className="grid gap-2.5">
                  <PasswordInput {...p} autoComplete="new-password" value={pw.values.new_password} onChange={(e) => pw.set("new_password", e.target.value)} />
                  {!pw.errors.new_password && pw.values.new_password && <PasswordMeter value={pw.values.new_password} />}
                </div>
              )}
            </Field>
          </div>
          <div className="flex justify-end"><Button type="submit" disabled={pw.busy} icon={pw.busy ? <Spinner /> : undefined}>Change password</Button></div>
        </form>
      </Panel>

      <Panel title="Sessions" sub="Lost a phone, or signed in on a shared device? Sign out everywhere, including here.">
        <Button variant="secondary" icon={signingOut ? <Spinner /> : <LogOut size={16} />} disabled={signingOut} onClick={async () => {
          setSigningOut(true);
          await api("/auth/logout-all", { method: "POST" }).catch(() => undefined);
          set(null);
          nav("/login", { replace: true, state: { notice: "Signed out on all devices." } });
        }}>Sign out of all devices</Button>
      </Panel>
    </div>
  );
}
