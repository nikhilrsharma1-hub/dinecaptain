import { useEffect, useState } from "react";
import { Gift, LogOut, ShieldCheck, Trash2 } from "lucide-react";
import { fmt } from "@/lib/money";
import { Alert, Button, Field, Input, Spinner } from "@/ui";
import { api, ApiError, type Member, type MemberConfig } from "../api";
import { confirmAsk } from "../components/Confirm";
import { Monogram } from "../components/Monogram";
import { Notice, useBrand } from "../live/GuestApp";
import { toast } from "../toast";

const host = () => encodeURIComponent(window.location.host);

/** Optional membership: join with a name and number, confirmed by staff; then see visits and manage WhatsApp offers. */
export function RewardsPage() {
  const [cfg, setCfg] = useState<MemberConfig | null>(null);
  const [me, setMe] = useState<Member | null>(null);
  const [color, setColor] = useState<string | undefined>();
  const [error, setError] = useState<ApiError | null>(null);
  const load = async () => {
    try {
      const c = await api<MemberConfig>(`/public/members/config?host=${host()}`);
      setCfg(c);
      if (c.signed_in) setMe(await api<Member>(`/public/members/me?host=${host()}`));
    } catch (e) { setError(e instanceof ApiError ? e : null); }
  };
  useEffect(() => { void load(); void api<{ restaurant: { primary_color: string } }>(`/public/menu?host=${host()}`).then((m) => setColor(m.restaurant.primary_color)).catch(() => undefined); }, []);
  useBrand(color);
  useEffect(() => { if (cfg) document.title = `${cfg.restaurant} · Rewards`; }, [cfg]);

  if (error?.status === 404) return <Notice icon={<Gift size={30} aria-hidden />} title="No restaurant here" body="Check the address, or scan the restaurant's code again." />;
  if (!cfg) return <div className="grid min-h-dvh place-items-center text-brand" role="status" aria-label="Loading"><Spinner size={28} /></div>;
  if (!cfg.enabled && !me) return <Notice icon={<Gift size={30} aria-hidden />} title="Rewards aren't open yet" body={`${cfg.restaurant} hasn't started its rewards programme. You can still order as usual.`} />;
  return (
    <main className="min-h-dvh bg-surface-3">
      <div className="mx-auto min-h-dvh w-full max-w-[520px] bg-surface px-5 pb-10 pt-5 shadow-card">
        <header className="flex items-center gap-3">
          <Monogram name={cfg.restaurant} color={color} size={42} className="rounded-full" />
          <div><p className="font-display text-lg font-bold leading-tight">{cfg.restaurant}</p><p className="text-sm font-semibold text-ink-2">Rewards</p></div>
        </header>
        {me ? <Profile me={me} setMe={setMe} cfg={cfg} onSignedOut={() => { setMe(null); void load(); }} /> : <Join cfg={cfg} onJoined={() => void load()} />}
      </div>
    </main>
  );
}

function Join({ cfg, onJoined }: { cfg: MemberConfig; onJoined: () => void }) {
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [birthday, setBirthday] = useState("");
  const [marketing, setMarketing] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [challenge, setChallenge] = useState<{ id: string; code: string } | null>(null);
  const [expired, setExpired] = useState(false);

  useEffect(() => {
    if (!challenge) return;
    const t = window.setInterval(() => {
      void api<{ status: string }>(`/public/members/join/${challenge.id}?host=${host()}`).then((r) => {
        if (r.status === "verified") { window.clearInterval(t); toast("Welcome! You're a member."); onJoined(); }
        if (r.status === "expired") { window.clearInterval(t); setExpired(true); }
      }).catch(() => undefined);
    }, 3000);
    return () => window.clearInterval(t);
  }, [challenge, onJoined]);

  const start = async () => {
    const e: Record<string, string> = {};
    if (!name.trim()) e.name = "Enter your name.";
    if (phone.replace(/\D/g, "").length < 10) e.phone = "Enter your mobile number.";
    if (birthday && !/^(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$/.test(birthday)) e.birthday = "Use month and day, like 08-24.";
    setErrors(e);
    if (Object.keys(e).length) return;
    setBusy(true);
    try {
      const r = await api<{ challenge_id: string; code: string }>(`/public/members/join?host=${host()}`, { body: { name: name.trim(), phone, birthday: birthday || null, marketing } });
      setChallenge({ id: r.challenge_id, code: r.code }); setExpired(false);
    } catch (err) { setErrors(err instanceof ApiError ? (Object.keys(err.fields).length ? err.fields : { form: err.message }) : { form: "Couldn't start. Try again." }); }
    setBusy(false);
  };

  if (challenge) return (
    <section className="mt-6 text-center" aria-label="Show this code to staff">
      <ShieldCheck size={36} className="mx-auto text-brand" aria-hidden />
      <h1 className="mt-3 text-xl font-extrabold">Show this to a member of staff</h1>
      <p className="mt-1 text-sm text-ink-2">They'll check the number on your phone and type this code to confirm it's yours.</p>
      <p className="tnum mt-5 rounded-2xl bg-brand-soft py-5 text-5xl font-black tracking-[0.25em] text-brand-strong" aria-label={`Code ${challenge.code.split("").join(" ")}`}>{challenge.code}</p>
      <p className="mt-3 text-sm">{phone}</p>
      {expired ? <Alert className="mt-4" tone="warn" title="The code expired"><Button className="mt-2" size="sm" onClick={() => { setChallenge(null); }}>Start again</Button></Alert>
        : <p className="mt-4 flex items-center justify-center gap-2 text-sm text-ink-2" role="status"><Spinner size={14} /> Waiting for staff to confirm…</p>}
    </section>
  );

  return (
    <section className="mt-6" aria-label="Join rewards">
      <div className="rounded-2xl bg-brand-soft p-4">
        <h1 className="font-display text-xl font-bold leading-tight text-brand-strong">Join rewards</h1>
        <p className="mt-1 text-sm text-ink-2">{cfg.join_offer || "Get rewards and offers from us."} Joining is optional: you can always order without it.</p>
      </div>
      {errors.form && <Alert className="mt-4" title={errors.form} />}
      <div className="mt-5 grid gap-4">
        <Field label="Your name" name="name" error={errors.name}>{(p) => <Input {...p} autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        <Field label="Mobile number" name="phone" error={errors.phone}>{(p) => <Input {...p} type="tel" inputMode="tel" autoComplete="tel" value={phone} onChange={(e) => setPhone(e.target.value)} />}</Field>
        <Field label="Birthday" name="birthday" optional error={errors.birthday} hint="Month and day only, like 08-24. For a birthday treat.">
          {(p) => <Input {...p} inputMode="numeric" placeholder="MM-DD" value={birthday} onChange={(e) => setBirthday(e.target.value)} />}
        </Field>
        <label className="flex items-start gap-3 rounded-lg border p-3 text-sm">
          <input type="checkbox" className="mt-0.5 h-5 w-5 accent-[hsl(var(--brand))]" checked={marketing} onChange={(e) => setMarketing(e.target.checked)} />
          <span>{cfg.consent_wording}<span className="block text-xs text-ink-2">Optional, and separate from joining.</span></span>
        </label>
        <Button size="lg" disabled={busy} icon={busy ? <Spinner /> : undefined} onClick={() => void start()}>Join</Button>
        <p className="text-xs text-ink-2">We keep your name, number, birthday and the visits you add, for this restaurant only. You can delete them at any time from this page.</p>
      </div>
    </section>
  );
}

function Profile({ me, setMe, cfg, onSignedOut }: { me: Member; setMe: (m: Member) => void; cfg: MemberConfig; onSignedOut: () => void }) {
  const [busy, setBusy] = useState(false);
  const save = async (body: Partial<Member>) => {
    setBusy(true);
    try { setMe(await api<Member>(`/public/members/me?host=${host()}`, { method: "PATCH", body })); toast("Saved"); }
    catch (e) { toast(e instanceof ApiError ? e.message : "Couldn't save.", "crit"); }
    setBusy(false);
  };
  return (
    <section className="mt-6 grid gap-5" aria-label="Your rewards">
      <div className="rounded-2xl bg-brand-soft p-4">
        <p className="text-sm text-ink-2">Welcome back</p>
        <h1 className="font-display text-2xl font-bold text-brand-strong">{me.name}</h1>
        <p className="mt-1 text-sm"><b className="tnum">{me.visit_count}</b> {me.visit_count === 1 ? "visit" : "visits"} added{me.last_visit_at ? `, last on ${new Date(me.last_visit_at).toLocaleDateString("en-IN", { day: "numeric", month: "short" })}` : ""}</p>
        {cfg.join_offer && <p className="mt-2 text-sm">{cfg.join_offer}</p>}
      </div>
      <div>
        <h2 className="text-md font-bold">Your visits</h2>
        {me.visits.length === 0 ? <p className="mt-1 text-sm text-ink-2">At your table, tap “Add this visit to my rewards”. Takeaway orders are added by themselves.</p> : (
          <ul className="mt-2 divide-y text-sm">{me.visits.map((v) => <li key={v.id} className="flex justify-between py-2"><span>{new Date(v.opened_at).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })} · {v.kind === "takeaway" ? "Takeaway" : "Dine-in"}</span><span className="tnum">{v.paid_paise ? fmt(v.paid_paise) : ""}</span></li>)}</ul>
        )}
      </div>
      <label className="flex items-start gap-3 rounded-lg border p-3 text-sm">
        <input type="checkbox" className="mt-0.5 h-5 w-5 accent-[hsl(var(--brand))]" checked={me.marketing} disabled={busy} onChange={(e) => void save({ marketing: e.target.checked })} />
        <span>{cfg.consent_wording}</span>
      </label>
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" icon={<LogOut size={15} aria-hidden />} onClick={async () => { await api("/public/members/signout", { method: "POST" }).catch(() => undefined); onSignedOut(); }}>Sign out on this phone</Button>
        <Button variant="ghost" icon={<Trash2 size={15} aria-hidden />} onClick={async () => {
          if (!(await confirmAsk({ title: "Delete your details?", body: "Your name, number, birthday and preferences are deleted, and this restaurant can no longer contact you. This can't be undone.", cta: "Delete my details", danger: true }))) return;
          await api(`/public/members/me?host=${host()}`, { method: "DELETE" }); toast("Your details were deleted"); onSignedOut();
        }}>Delete my details</Button>
      </div>
    </section>
  );
}
