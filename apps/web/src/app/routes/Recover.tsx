import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router";
import { KeyRound, MailCheck } from "lucide-react";
import { Alert, Button, Field, Input, PasswordInput, PasswordMeter, Spinner, passwordScore } from "@/ui";
import { api } from "../api";
import { AuthLayout } from "../components/AuthLayout";
import { useSession } from "../session";
import { useForm } from "../useForm";

/** Tokens arrive in the URL fragment (#token=...) so they never reach server logs or Referer headers. */
export const tokenFromHash = () => new URLSearchParams(window.location.hash.slice(1)).get("token") ?? "";

export function ForgotPassword() {
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [noEmail, setNoEmail] = useState<{ support: string | null } | null>(null);
  const f = useForm({ email: "" });
  const onSubmit = f.submit(
    async (v) => {
      const r = await api<{ email?: boolean; support?: string | null }>("/auth/forgot", { body: v });
      if (r.email === false) setNoEmail({ support: r.support ?? null });
      else setSentTo(v.email);
    },
    (v) => ({ email: /^\S+@\S+\.\S+$/.test(v.email) ? undefined : "Enter a valid email address." }),
  );
  if (noEmail)
    return (
      <AuthLayout title="Ask for a reset link" footer={<Link to="/login" className="font-bold text-brand hover:underline">Back to sign in</Link>}>
        <div className="flex gap-4 rounded-xl border bg-surface p-5">
          <span className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-brand-soft text-brand"><KeyRound size={22} aria-hidden /></span>
          <div className="text-md text-ink-2">
            <p>We don't send reset emails yet.</p>
            <p className="mt-2"><strong className="text-ink">Staff:</strong> ask your manager or the restaurant owner. They can make you a reset link from Staff in DineCaptain.</p>
            <p className="mt-2"><strong className="text-ink">Restaurant owners:</strong> contact DineCaptain support{noEmail.support ? <> (<strong className="text-ink">{noEmail.support}</strong>)</> : null}. We'll confirm it's you, then send you a link.</p>
          </div>
        </div>
      </AuthLayout>
    );
  if (sentTo)
    return (
      <AuthLayout title="Check your email" footer={<Link to="/login" className="font-bold text-brand hover:underline">Back to sign in</Link>}>
        <div className="flex gap-4 rounded-xl border bg-surface p-5">
          <span className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-ok-soft text-ok"><MailCheck size={22} aria-hidden /></span>
          <p className="text-md text-ink-2">
            If <strong className="text-ink">{sentTo}</strong> has a DineCaptain account, we've sent a link to reset the password. It works for 30 minutes.
          </p>
        </div>
        <p className="mt-5 text-sm text-ink-3">Nothing arrived? Check spam, or <button className="font-semibold text-brand underline" onClick={() => setSentTo(null)}>try another email</button>.</p>
      </AuthLayout>
    );
  return (
    <AuthLayout title="Reset your password" sub="Enter your email and we'll send you a link to choose a new password."
      footer={<>Remembered it? <Link to="/login" className="font-bold text-brand hover:underline">Sign in</Link></>}>
      <form onSubmit={onSubmit} noValidate className="grid gap-5">
        {f.formError && <Alert title={f.formError} />}
        <Field label="Email" name="email" error={f.errors.email}>
          {(p) => <Input {...p} type="email" autoComplete="email" autoFocus value={f.values.email} onChange={(e) => f.set("email", e.target.value)} />}
        </Field>
        <Button type="submit" size="lg" block disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>Send reset link</Button>
      </form>
    </AuthLayout>
  );
}

export function ResetPassword() {
  const nav = useNavigate();
  const [token] = useState(tokenFromHash);
  const f = useForm({ password: "", confirm: "" });
  useEffect(() => { if (token) history.replaceState(null, "", window.location.pathname); }, [token]);
  const onSubmit = f.submit(
    async (v) => {
      await api("/auth/reset", { body: { token, password: v.password } });
      // Whoever was signed in on this device (often the same person, whose sessions the reset just ended) is signed
      // out here too; otherwise sign-in would bounce back to an app whose session no longer works.
      if (useSession.getState().me) await useSession.getState().logout();
      nav("/login", { replace: true, state: { notice: "Password changed. Sign in with your new password." } });
    },
    (v) => ({
      password: passwordScore(v.password).score >= 3 ? undefined : passwordScore(v.password).label || "Choose a password.",
      confirm: v.confirm === v.password ? undefined : "The passwords don't match.",
    }),
  );
  if (!token)
    return (
      <AuthLayout title="This link isn't complete" footer={<Link to="/login" className="font-bold text-brand hover:underline">Back to sign in</Link>}>
        <Alert tone="warn" title="Open the link from your email again, or ask for a new one."><Link to="/forgot-password">Request a new reset link</Link></Alert>
      </AuthLayout>
    );
  return (
    <AuthLayout title="Choose a new password" sub="You'll be signed out on all other devices.">
      <form onSubmit={onSubmit} noValidate className="grid gap-5">
        {f.formError && (
          <Alert title={f.formError}>{f.formError.includes("expired") && <Link to="/forgot-password">Request a new reset link</Link>}</Alert>
        )}
        <Field label="New password" name="password" error={f.errors.password}>
          {(p) => (
            <div className="grid gap-2.5">
              <PasswordInput {...p} autoFocus autoComplete="new-password" value={f.values.password} onChange={(e) => f.set("password", e.target.value)} />
              {!f.errors.password && <PasswordMeter value={f.values.password} />}
            </div>
          )}
        </Field>
        <Field label="Confirm new password" name="confirm" error={f.errors.confirm}>
          {(p) => <PasswordInput {...p} autoComplete="new-password" value={f.values.confirm} onChange={(e) => f.set("confirm", e.target.value)} />}
        </Field>
        <Button type="submit" size="lg" block disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>Save new password</Button>
      </form>
    </AuthLayout>
  );
}
