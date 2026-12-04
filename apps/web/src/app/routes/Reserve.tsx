import { useEffect, useState } from "react";
import { CalendarCheck, CalendarX, Globe, RefreshCw } from "lucide-react";
import { Alert, Button, Field, Input, Select, Spinner } from "@/ui";
import { api, ApiError } from "../api";
import { Notice } from "../live/GuestApp";
import { useForm } from "../useForm";

interface Info { restaurant: string; enabled: boolean; branch: string; timezone: string; hours: Record<string, [string, string][]> | null; max_party: number; days_ahead: number }
const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const DAY_NAME: Record<string, string> = { mon: "Mon", tue: "Tue", wed: "Wed", thu: "Thu", fri: "Fri", sat: "Sat", sun: "Sun" };
const localIso = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);

/** Book a table on the restaurant's own address (/reserve). No account: name and phone; the restaurant calls back if needed. */
export function ReservePage() {
  const [info, setInfo] = useState<Info | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [done, setDone] = useState<{ starts_at: string; party_size: number } | null>(null);
  const load = () => { setError(null); api<Info>(`/public/booking?host=${encodeURIComponent(window.location.host)}`).then(setInfo).catch((e) => setError(e instanceof ApiError ? e : new ApiError(0, "offline", "Can't connect right now."))); };
  useEffect(load, []);
  useEffect(() => { if (info) document.title = `${info.restaurant} · Book a table`; }, [info]);
  const tomorrow = new Date(Date.now() + 86400000);
  const f = useForm({ name: "", phone: "", party: "2", date: localIso(tomorrow), time: "20:00", notes: "" });
  const submit = f.submit(async (v) => {
    const r = await api<{ starts_at: string; party_size: number }>("/public/bookings", { body: {
      host: window.location.host, name: v.name.trim(), phone: v.phone.trim(), party_size: Number(v.party), starts_at: new Date(`${v.date}T${v.time}`).toISOString(), notes: v.notes.trim(),
    } });
    setDone(r);
  }, (v) => ({ name: v.name.trim() ? undefined : "Your name, please.", phone: v.phone.replace(/\D/g, "").length >= 6 ? undefined : "Your phone number, so the restaurant can reach you." }));

  if (error?.status === 404) return <Notice icon={<Globe size={30} aria-hidden />} title="No restaurant here" body="Check the address and try again." />;
  if (error) return <Notice icon={<RefreshCw size={30} aria-hidden />} title="Can't load this page" body={error.message} action={<Button size="lg" onClick={load}>Try again</Button>} />;
  if (!info) return <div className="grid min-h-dvh place-items-center text-brand" role="status" aria-label="Loading"><Spinner size={28} /></div>;
  if (!info.enabled) return <Notice icon={<CalendarX size={30} aria-hidden />} title={`${info.restaurant} isn't taking bookings online`} body="Please call the restaurant to book a table." />;
  if (done) return <Notice icon={<CalendarCheck size={30} aria-hidden />} title="Booking received"
    body={`${info.restaurant} has your booking for ${done.party_size} on ${new Date(done.starts_at).toLocaleString("en-IN", { weekday: "long", day: "numeric", month: "long", hour: "numeric", minute: "2-digit" })}. They'll call you if anything changes.`} />;

  return (
    <div className="min-h-dvh bg-surface-3">
      <main className="mx-auto min-h-dvh w-full max-w-[520px] bg-surface px-5 pb-10 pt-6 shadow-card">
        <h1 className="font-display text-2xl font-bold">Book a table</h1>
        <p className="mt-1 text-ink-2">{info.restaurant}{info.branch !== info.restaurant ? ` · ${info.branch}` : ""}</p>
        {info.hours && (
          <ul className="mt-3 grid grid-cols-2 gap-x-4 text-sm text-ink-2" aria-label="Opening hours">
            {DAYS.map((d) => <li key={d}><b className="font-semibold text-ink">{DAY_NAME[d]}</b> {info.hours![d]?.length ? info.hours![d].map(([a, b]) => `${a}–${b}`).join(", ") : "Closed"}</li>)}
          </ul>
        )}
        <form onSubmit={submit} noValidate className="mt-6 grid gap-4">
          {f.formError && <Alert title={f.formError} />}
          <Field label="Your name" name="name" error={f.errors.name}>{(p) => <Input {...p} autoComplete="name" maxLength={80} value={f.values.name} onChange={(e) => f.set("name", e.target.value)} />}</Field>
          <Field label="Phone" name="phone" error={f.errors.phone}>{(p) => <Input {...p} type="tel" inputMode="tel" autoComplete="tel" value={f.values.phone} onChange={(e) => f.set("phone", e.target.value)} />}</Field>
          <div className="grid grid-cols-3 gap-3">
            <Field label="Guests" name="party">{(p) => <Select {...p} value={f.values.party} onChange={(e) => f.set("party", e.target.value)}>{Array.from({ length: info.max_party }, (_, i) => <option key={i + 1} value={i + 1}>{i + 1}</option>)}</Select>}</Field>
            <Field label="Date" name="date">{(p) => <Input {...p} type="date" min={localIso(new Date())} max={localIso(new Date(Date.now() + info.days_ahead * 86400000))} value={f.values.date} onChange={(e) => f.set("date", e.target.value)} />}</Field>
            <Field label="Time" name="time" error={f.errors.starts_at}>{(p) => <Input {...p} type="time" value={f.values.time} onChange={(e) => f.set("time", e.target.value)} />}</Field>
          </div>
          <Field label="Anything we should know?" name="notes" optional>{(p) => <Input {...p} maxLength={300} placeholder="Birthday, high chair, window seat…" value={f.values.notes} onChange={(e) => f.set("notes", e.target.value)} />}</Field>
          <Button type="submit" size="lg" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>Request booking</Button>
          <p className="text-xs text-ink-2">Your name and number go only to {info.restaurant}, to manage this booking.</p>
        </form>
      </main>
    </div>
  );
}
