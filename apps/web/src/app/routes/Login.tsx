import { Link, useLocation } from "react-router";
import { ArrowRight } from "lucide-react";
import { Alert, Button, Field, Input, PasswordInput, Spinner } from "@/ui";
import { api, type Me } from "../api";
import { AuthLayout } from "../components/AuthLayout";
import { homeFor, useSession } from "../session";
import { useForm } from "../useForm";

export function Login() {
  const loc = useLocation();
  const setMe = useSession((s) => s.set);
  const notice = (loc.state as { notice?: string } | null)?.notice;
  const f = useForm({ email: "", password: "" });
  const from = new URLSearchParams(loc.search).get("next");

  const onSubmit = f.submit(
    async (v) => {
      const me = await api<Me>("/auth/login", { body: v });
      setMe(me, me.active && from && /^\/(app|staff|kds)(\/|$|\?)/.test(from) ? from : homeFor(me));
    },
    (v) => ({ email: v.email.includes("@") ? undefined : "Enter the email you signed up with.", password: v.password ? undefined : "Enter your password." }),
  );

  return (
    <AuthLayout
      title="Welcome back"
      sub="Sign in to run your restaurant."
      footer={<>New to DineCaptain? <Link to="/signup" className="font-bold text-brand hover:underline">Create your restaurant</Link></>}
    >
      <form onSubmit={onSubmit} noValidate className="grid gap-5">
        {notice && <Alert tone="ok" title={notice} />}
        {f.formError && <Alert title={f.formError} />}
        <Field label="Email" name="email" error={f.errors.email}>
          {(p) => <Input {...p} type="email" autoComplete="email" inputMode="email" autoFocus value={f.values.email} onChange={(e) => f.set("email", e.target.value)} />}
        </Field>
        <Field label="Password" name="password" error={f.errors.password}
          trailing={<Link to="/forgot-password" className="text-sm font-semibold text-brand hover:underline">Forgot password?</Link>}>
          {(p) => <PasswordInput {...p} autoComplete="current-password" value={f.values.password} onChange={(e) => f.set("password", e.target.value)} />}
        </Field>
        <Button type="submit" size="lg" block disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>
          {f.busy ? "Signing in" : <>Sign in <ArrowRight size={18} aria-hidden /></>}
        </Button>
      </form>
    </AuthLayout>
  );
}
