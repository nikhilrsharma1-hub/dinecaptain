import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router";
import { Alert, Button, Field, Input, PasswordInput, PasswordMeter, Spinner, passwordScore } from "@/ui";
import { api, ApiError, ROLE_LABEL, type Me, type Role } from "../api";
import { AuthLayout } from "../components/AuthLayout";
import { homeFor, useSession } from "../session";
import { useForm } from "../useForm";
import { tokenFromHash } from "./Recover";

interface InviteInfo { tenant_name: string; email: string; role: Role; expires_at: string; has_account: boolean }

export function Join() {
  const nav = useNavigate();
  const setMe = useSession((s) => s.set);
  const [token] = useState(tokenFromHash);
  const [info, setInfo] = useState<InviteInfo | null>(null);
  const [problem, setProblem] = useState<string | null>(token ? null : "This invite link isn't complete. Open it from your email again.");
  const f = useForm({ full_name: "", password: "" });

  useEffect(() => {
    if (!token) return;
    api<InviteInfo>(`/invites/lookup?token=${encodeURIComponent(token)}`)
      .then(setInfo)
      .catch((e) => setProblem(e instanceof ApiError ? e.message : "Couldn't open this invite."));
  }, [token]);

  const onSubmit = f.submit(
    async (v) => {
      const me = await api<Me>("/invites/accept", { body: { token, password: v.password, full_name: info?.has_account ? null : v.full_name } });
      history.replaceState(null, "", window.location.pathname);
      setMe(me);
      nav(homeFor(me), { replace: true });
    },
    (v) => info?.has_account ? { password: v.password ? undefined : "Enter your password." } : {
      full_name: v.full_name.trim().length >= 2 ? undefined : "Tell us your name.",
      password: passwordScore(v.password).score >= 3 ? undefined : passwordScore(v.password).label || "Choose a password.",
    },
  );

  if (problem)
    return (
      <AuthLayout title="This invite can't be used" footer={<Link to="/login" className="font-bold text-brand hover:underline">Go to sign in</Link>}>
        <Alert tone="warn" title={problem} />
      </AuthLayout>
    );
  if (!info) return <AuthLayout title="Opening your invite"><Spinner size={28} className="text-brand" /></AuthLayout>;

  return (
    <AuthLayout
      title={<>Join <span className="text-brand">{info.tenant_name}</span></>}
      sub={<>You've been invited as <strong className="text-ink">{ROLE_LABEL[info.role]}</strong>. {info.has_account ? "Sign in to accept." : "Set up your account to accept."}</>}
    >
      <form onSubmit={onSubmit} noValidate className="grid gap-5">
        {f.formError && <Alert title={f.formError} />}
        <Field label="Email" hint="Invites are tied to the address they were sent to.">
          {(p) => <Input {...p} value={info.email} readOnly disabled />}
        </Field>
        {!info.has_account && (
          <Field label="Your full name" name="full_name" error={f.errors.full_name}>
            {(p) => <Input {...p} autoFocus autoComplete="name" value={f.values.full_name} onChange={(e) => f.set("full_name", e.target.value)} />}
          </Field>
        )}
        <Field label={info.has_account ? "Your password" : "Choose a password"} name="password" error={f.errors.password}
          trailing={info.has_account ? <Link to="/forgot-password" className="text-sm font-semibold text-brand hover:underline">Forgot?</Link> : undefined}>
          {(p) => (
            <div className="grid gap-2.5">
              <PasswordInput {...p} autoFocus={info.has_account} autoComplete={info.has_account ? "current-password" : "new-password"}
                value={f.values.password} onChange={(e) => f.set("password", e.target.value)} />
              {!info.has_account && !f.errors.password && <PasswordMeter value={f.values.password} />}
            </div>
          )}
        </Field>
        <Button type="submit" size="lg" block disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>Accept invite</Button>
      </form>
    </AuthLayout>
  );
}
