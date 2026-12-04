import { useEffect, useState } from "react";
import { Link } from "react-router";
import { ArrowLeft, ArrowRight } from "lucide-react";
import { Alert, Button, Field, Input, PasswordInput, PasswordMeter, Select, Spinner, passwordScore } from "@/ui";
import { api, RESTAURANT_TYPES, type Me } from "../api";
import { AuthLayout } from "../components/AuthLayout";
import { useSession } from "../session";
import { useForm } from "../useForm";

const slugify = (s: string) =>
  s.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40).replace(/-+$/, "");

export function Signup() {
  const setMe = useSession((s) => s.set);
  const [step, setStep] = useState<1 | 2>(1);
  const [slugTouched, setSlugTouched] = useState(false);
  const f = useForm({ full_name: "", email: "", password: "", confirm_password: "", restaurant_name: "", slug: "", restaurant_type: "", accept_terms: false });
  const [domain, setDomain] = useState("dinecaptain.app");
  useEffect(() => { api<{ base_domain: string }>("/public/config").then((c) => setDomain(c.base_domain)).catch(() => undefined); }, []);
  const slug = slugTouched ? f.values.slug : slugify(f.values.restaurant_name);

  const next = f.submit(
    async () => setStep(2),
    (v) => ({
      full_name: v.full_name.trim().length >= 2 ? undefined : "Tell us your name.",
      email: /^\S+@\S+\.\S+$/.test(v.email) ? undefined : "Enter a valid email address.",
      password: passwordScore(v.password).score >= 3 ? undefined : passwordScore(v.password).label || "Choose a password.",
      confirm_password: v.confirm_password === v.password ? undefined : "The two passwords don't match.",
    }),
  );

  const create = f.submit(
    async (v) => {
      const me = await api<Me>("/auth/signup", {
        // An address the person typed is used as is; an auto-suggested one may get a number added if it is taken.
        body: { ...Object.fromEntries(Object.entries(v).filter(([k]) => k !== "confirm_password")), slug: slugTouched ? slug || null : null, restaurant_type: v.restaurant_type || null },
      }).catch((e) => {
        if (["full_name", "email", "password"].some((k) => k in (e.fields ?? {}))) setStep(1);
        throw e;
      });
      setMe(me, "/app/setup");
    },
    (v) => ({
      restaurant_name: v.restaurant_name.trim().length >= 2 ? undefined : "Enter your restaurant's name.",
      slug: !slug || /^[a-z0-9](?:[a-z0-9-]{1,38}[a-z0-9])$/.test(slug) ? undefined : "Use 3–40 lowercase letters, numbers or hyphens.",
      accept_terms: v.accept_terms ? undefined : "Please accept the terms to continue.",
    }),
  );

  return (
    <AuthLayout
      title={step === 1 ? "Create your restaurant" : "About your restaurant"}
      sub={step === 1 ? "Free to set up. You'll be the owner of this workspace." : "You can change all of this later in Settings."}
      footer={<>Already have an account? <Link to="/login" className="font-bold text-brand hover:underline">Sign in</Link></>}
    >
      <ol className="mb-7 flex items-center gap-3 text-sm font-semibold" aria-label="Sign-up progress">
        {["Your account", "Your restaurant"].map((l, i) => (
          <li key={l} className="flex flex-1 flex-col gap-2" aria-current={step === i + 1 ? "step" : undefined}>
            <span className={`h-1 rounded-full ${step >= i + 1 ? "bg-brand" : "bg-line"}`} />
            <span className={step >= i + 1 ? "text-ink" : "text-ink-3"}>{i + 1}. {l}</span>
          </li>
        ))}
      </ol>

      {step === 1 ? (
        <form onSubmit={next} noValidate className="grid gap-5">
          {f.formError && <Alert title={f.formError} />}
          <Field label="Your full name" name="full_name" error={f.errors.full_name}>
            {(p) => <Input {...p} autoComplete="name" autoFocus value={f.values.full_name} onChange={(e) => f.set("full_name", e.target.value)} />}
          </Field>
          <Field label="Work email" name="email" error={f.errors.email}>
            {(p) => <Input {...p} type="email" inputMode="email" autoComplete="email" value={f.values.email} onChange={(e) => f.set("email", e.target.value)} />}
          </Field>
          <Field label="Password" name="password" error={f.errors.password}>
            {(p) => (
              <div className="grid gap-2.5">
                <PasswordInput {...p} autoComplete="new-password" value={f.values.password} onChange={(e) => f.set("password", e.target.value)} />
                {!f.errors.password && <PasswordMeter value={f.values.password} />}
              </div>
            )}
          </Field>
          <Field label="Confirm password" name="confirm_password" error={f.errors.confirm_password}>
            {(p) => <PasswordInput {...p} autoComplete="new-password" value={f.values.confirm_password} onChange={(e) => f.set("confirm_password", e.target.value)} />}
          </Field>
          <Button type="submit" size="lg" block>Continue <ArrowRight size={18} aria-hidden /></Button>
        </form>
      ) : (
        <form onSubmit={create} noValidate className="grid gap-5">
          {f.formError && <Alert title={f.formError} />}
          <Field label="Restaurant name" name="restaurant_name" error={f.errors.restaurant_name} hint="As guests see it on menus and receipts.">
            {(p) => <Input {...p} autoFocus autoComplete="organization" value={f.values.restaurant_name} onChange={(e) => f.set("restaurant_name", e.target.value)} />}
          </Field>
          <Field label="Web address" name="slug" error={f.errors.slug}
            hint={<>Your team signs in at <span className="font-semibold text-ink-2 [overflow-wrap:anywhere]">{slug || "your-restaurant"}.{domain}</span></>}>
            {(p) => (
              <div className="flex items-stretch overflow-hidden rounded-md border border-line-strong focus-within:border-brand focus-within:ring-4 focus-within:ring-brand/15">
                <input {...p} spellCheck={false} autoCapitalize="none" value={slug}
                  onChange={(e) => { setSlugTouched(true); f.set("slug", e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, "")); }}
                  className="h-11 min-w-0 flex-1 bg-surface px-3.5 text-md outline-none sm:text-base" placeholder="your-restaurant" />
                <span className="hidden max-w-[50%] items-center truncate border-l bg-surface-2 px-3 text-sm text-ink-3 sm:flex">.{domain}</span>
              </div>
            )}
          </Field>
          <Field label="Type of restaurant" name="restaurant_type" optional>
            {(p) => (
              <Select {...p} value={f.values.restaurant_type} onChange={(e) => f.set("restaurant_type", e.target.value)}>
                <option value="">Choose one</option>
                {RESTAURANT_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
              </Select>
            )}
          </Field>
          <div className="grid gap-1.5">
            <label className="flex cursor-pointer items-start gap-3 text-base text-ink-2">
              <input id="f-accept_terms" type="checkbox" checked={f.values.accept_terms} onChange={(e) => f.set("accept_terms", e.target.checked)}
                aria-invalid={!!f.errors.accept_terms} className="mt-0.5 h-5 w-5 shrink-0 rounded accent-[hsl(var(--brand))]" />
              <span>I agree to the DineCaptain <a href="/terms" target="_blank" className="font-semibold text-brand underline">terms of service</a> and <a href="/privacy" target="_blank" className="font-semibold text-brand underline">privacy policy</a>.</span>
            </label>
            {f.errors.accept_terms && <p className="pl-8 text-sm font-medium text-crit">{f.errors.accept_terms}</p>}
          </div>
          <div className="flex gap-3">
            <Button type="button" variant="secondary" size="lg" onClick={() => setStep(1)} aria-label="Back"><ArrowLeft size={18} aria-hidden /></Button>
            <Button type="submit" size="lg" block disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>
              {f.busy ? "Creating your workspace" : "Create restaurant"}
            </Button>
          </div>
        </form>
      )}
    </AuthLayout>
  );
}
