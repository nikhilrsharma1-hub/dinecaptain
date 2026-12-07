import { useState } from "react";
import { CalendarClock, CalendarPlus, ChevronLeft, ChevronRight, Hourglass, MessageCircle, UserPlus, Users } from "lucide-react";
import { cn } from "@/lib/cn";
import { Alert, Badge, Button, Field, Input, Select, Spinner } from "@/ui";
import { api, ApiError } from "../api";
import { Dialog } from "../components/Dialog";
import { Loading, Page, Panel } from "../components/Page";
import { toast } from "../toast";
import { useForm } from "../useForm";
import { useLive } from "../live/useLive";

export interface Reservation {
  id: string; kind: "booking" | "waitlist"; source?: "staff" | "online"; name: string; phone: string | null; party_size: number; starts_at: string | null;
  duration_minutes: number; quote_minutes: number | null; table_id: string | null; table_label: string | null; notes: string;
  status: "booked" | "waiting" | "notified" | "seated" | "cancelled" | "no_show"; created_at: string; notified_at: string | null;
  seated_at: string | null; waited_minutes?: number;
}
interface DeskTable { id: string; label: string; seats: number; section: string; occupied: boolean; needs_reset?: boolean; held_for: { id: string; name: string; party_size: number; starts_at: string } | null }
export interface ReceptionData {
  date: string; timezone: string; bookings: Reservation[]; waitlist: Reservation[]; tables: DeskTable[];
  counts: { bookings: number; covers: number; waiting: number; waiting_covers: number }; now: string; id?: string; online_booking?: boolean;
}

const STATUS: Record<Reservation["status"], { label: string; tone: "ok" | "warn" | "neutral" | "crit" | "info" }> = {
  booked: { label: "Booked", tone: "info" }, waiting: { label: "Waiting", tone: "warn" }, notified: { label: "Told table is ready", tone: "ok" },
  seated: { label: "Seated", tone: "ok" }, cancelled: { label: "Cancelled", tone: "neutral" }, no_show: { label: "No-show", tone: "crit" },
};
const time = (iso: string) => new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
const shift = (day: string, n: number) => { const d = new Date(`${day}T12:00:00`); d.setDate(d.getDate() + n); return d.toISOString().slice(0, 10); };
/** Today in the restaurant's own time zone (not the device's), so bookings near midnight land on the right day. */
let restaurantTz = "Asia/Kolkata";
const todayIso = () => new Intl.DateTimeFormat("en-CA", { timeZone: restaurantTz, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
/** wa.me link the host opens on their own phone: nothing is sent by DineCaptain. */
const whatsapp = (phone: string, text: string) => `https://wa.me/${phone.replace(/^\+/, "")}?text=${encodeURIComponent(text)}`;

/** The front desk: today's bookings, people waiting at the door, and which tables are free to seat them. */
export function Reception() {
  const [day, setDay] = useState(todayIso);
  const live = useLive<ReceptionData>(`/reception?date=${day}`, "/ops/events");
  const [dialog, setDialog] = useState<null | "booking" | "waitlist" | { seat: Reservation }>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const d = live.data;
  if (!d) return <Page title="Reception"><Loading error={live.error} /></Page>;
  restaurantTz = d.timezone || restaurantTz;

  const act = async (r: Reservation, init: { path?: string; method?: string; body: unknown }, done: string) => {
    setBusy(r.id);
    try { live.accept(await api<ReceptionData>(`/reception/${r.id}${init.path ?? ""}`, { method: init.method ?? "PATCH", body: init.body })); toast(done); }
    catch (e) { toast(e instanceof ApiError ? e.message : "That didn't work. Try again.", "crit"); }
    setBusy(null);
  };
  const isToday = day === todayIso();
  const open = d.bookings.filter((b) => b.status === "booked");
  const closed = d.bookings.filter((b) => b.status !== "booked");
  const free = d.tables.filter((t) => !t.occupied);

  return (
    <Page title="Reception" sub={`${d.counts.bookings} ${d.counts.bookings === 1 ? "booking" : "bookings"} (${d.counts.covers} ${d.counts.covers === 1 ? "guest" : "guests"})${isToday ? ` · ${d.counts.waiting} waiting` : ""}`}
      action={<div className="flex flex-wrap gap-2">
        <Button variant="secondary" icon={<UserPlus size={16} aria-hidden />} onClick={() => setDialog("waitlist")}>Add to waiting list</Button>
        <Button icon={<CalendarPlus size={16} aria-hidden />} onClick={() => setDialog("booking")}>New booking</Button>
      </div>}>
      <div className="mb-5 flex flex-wrap items-center gap-2">
        <Button variant="secondary" size="sm" aria-label="Previous day" onClick={() => setDay(shift(day, -1))}><ChevronLeft size={16} /></Button>
        <Input type="date" aria-label="Day" value={day} onChange={(e) => e.target.value && setDay(e.target.value)} className="!w-auto" />
        <Button variant="secondary" size="sm" aria-label="Next day" onClick={() => setDay(shift(day, 1))}><ChevronRight size={16} /></Button>
        {!isToday && <Button variant="ghost" size="sm" onClick={() => setDay(todayIso())}>Today</Button>}
        <label className="ml-auto flex items-center gap-2 text-sm font-semibold">
          <input type="checkbox" className="h-5 w-5" checked={!!d.online_booking} onChange={async (e) => {
            try { live.accept(await api<ReceptionData>("/reception/online", { method: "PUT", body: { enabled: e.target.checked } })); toast(e.target.checked ? "Guests can now book on your /reserve page" : "Online bookings are off"); }
            catch (err) { toast(err instanceof ApiError ? err.message : "Only owners and managers can change this.", "crit"); }
          }} />
          Take bookings online{d.online_booking && <a href="/reserve" target="_blank" rel="noreferrer" className="font-normal text-brand underline">/reserve</a>}
        </label>
      </div>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
        <Panel title={<span className="flex items-center gap-2"><CalendarClock size={18} aria-hidden /> Bookings</span>}>
          {open.length === 0 ? <p className="py-4 text-center text-ink-2">No bookings waiting {isToday ? "today" : "on this day"}.</p> : (
            <ul className="-my-2 divide-y" aria-label="Bookings">
              {open.map((b) => (
                <li key={b.id} className="flex flex-wrap items-center gap-3 py-3" aria-label={`${b.name}, ${b.party_size} guests at ${time(b.starts_at!)}`}>
                  <span className="tnum w-[4.5rem] shrink-0 text-lg font-extrabold">{time(b.starts_at!)}</span>
                  {/* At least room for a name; on a narrow column the buttons wrap underneath instead of hiding who it is. */}
                  <div className="min-w-[11rem] flex-1">
                    <p className="truncate font-bold">{b.name} <span className="font-semibold text-ink-2">· {b.party_size} guests</span>{b.source === "online" && <Badge tone="info" className="ml-2 !text-ink">Online</Badge>}</p>
                    <p className="truncate text-sm text-ink-2">{[b.table_label ? `Table ${b.table_label}` : "No table chosen", b.phone, b.notes].filter(Boolean).join(" · ")}</p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Button size="sm" disabled={busy === b.id} onClick={() => setDialog({ seat: b })}>Seat</Button>
                    <Button size="sm" variant="secondary" disabled={busy === b.id} onClick={() => void act(b, { body: { status: "no_show" } }, "Marked as no-show")}>No-show</Button>
                    <Button size="sm" variant="ghost" disabled={busy === b.id} onClick={() => { if (window.confirm(`Cancel the booking for ${b.name}?`)) void act(b, { body: { status: "cancelled" } }, "Booking cancelled"); }}>Cancel</Button>
                  </div>
                </li>
              ))}
            </ul>
          )}
          {closed.length > 0 && (
            <details className="mt-4 border-t pt-3 text-sm">
              <summary className="cursor-pointer font-semibold text-ink-2">Seated, cancelled and no-shows ({closed.length})</summary>
              <ul className="mt-2 divide-y">{closed.map((b) => <li key={b.id} className="flex justify-between gap-3 py-2"><span>{time(b.starts_at!)} · {b.name} ({b.party_size}){b.table_label ? ` · ${b.table_label}` : ""}</span><Badge tone={STATUS[b.status].tone} className="!text-ink">{STATUS[b.status].label}</Badge></li>)}</ul>
            </details>
          )}
        </Panel>

        <div className="grid content-start gap-5">
          {isToday && (
            <Panel title={<span className="flex items-center gap-2"><Hourglass size={18} aria-hidden /> Waiting list</span>}>
              {d.waitlist.length === 0 ? <p className="py-4 text-center text-ink-2">Nobody waiting.</p> : (
                <ol className="-my-2 divide-y" aria-label="Waiting list">
                  {d.waitlist.map((w, n) => (
                    <li key={w.id} className="py-3" aria-label={`${w.name}, ${w.party_size} guests`}>
                      <div className="flex items-start gap-3">
                        <span className="tnum grid h-8 w-8 shrink-0 place-items-center rounded-full bg-surface-3 text-sm font-extrabold">{n + 1}</span>
                        <div className="min-w-0 flex-1">
                          <p className="truncate font-bold">{w.name} <span className="font-semibold text-ink-2">· {w.party_size}</span></p>
                          <p className={cn("text-sm", w.quote_minutes != null && (w.waited_minutes ?? 0) > w.quote_minutes ? "font-semibold text-crit" : "text-ink-2")}>
                            Waiting {w.waited_minutes} min{w.quote_minutes != null ? ` of ${w.quote_minutes} quoted` : ""}{w.status === "notified" ? " · told table is ready" : ""}
                          </p>
                        </div>
                      </div>
                      <div className="mt-2 flex flex-wrap gap-2 pl-11">
                        <Button size="sm" disabled={busy === w.id} onClick={() => setDialog({ seat: w })}>Seat</Button>
                        {w.status === "waiting" && (w.phone
                          ? <a className="inline-flex h-8 items-center gap-1.5 rounded border px-3 text-sm font-semibold hover:bg-surface-3" target="_blank" rel="noreferrer"
                              href={whatsapp(w.phone, `Hi ${w.name}, your table is ready. Please come to the front desk.`)}
                              onClick={() => void act(w, { body: { status: "notified" } }, "Marked as told")}><MessageCircle size={14} aria-hidden /> Table ready (WhatsApp)</a>
                          : <Button size="sm" variant="secondary" disabled={busy === w.id} onClick={() => void act(w, { body: { status: "notified" } }, "Marked as told")}>Told table is ready</Button>)}
                        <Button size="sm" variant="ghost" disabled={busy === w.id} onClick={() => void act(w, { body: { status: "cancelled" } }, "Removed from the list")}>Left</Button>
                      </div>
                    </li>
                  ))}
                </ol>
              )}
            </Panel>
          )}
          <Panel title={<span className="flex items-center gap-2"><Users size={18} aria-hidden /> Tables</span>} sub={`${free.length} of ${d.tables.length} free now`}>
            <ul className="grid grid-cols-3 gap-2 sm:grid-cols-4" aria-label="Tables">
              {d.tables.map((t) => (
                <li key={t.id} className={cn("rounded-lg border p-2 text-center text-sm", t.occupied ? "bg-surface-3 text-ink-2" : t.held_for ? "border-dashed border-info" : "border-ok/60 bg-ok-soft/40")}
                  aria-label={`Table ${t.label}, ${t.occupied ? "occupied" : t.held_for ? `held for ${t.held_for.name}` : "free"}`}>
                  <p className="font-extrabold">{t.label}</p>
                  <p className="text-xs">{t.occupied ? "Occupied" : t.needs_reset ? "Being cleared" : t.held_for ? `${t.held_for.name} ${time(t.held_for.starts_at)}` : `Free · ${t.seats}`}</p>
                </li>
              ))}
            </ul>
          </Panel>
        </div>
      </div>

      {dialog === "booking" && <BookingDialog data={d} day={day} onClose={() => setDialog(null)} onSaved={(r) => { setDialog(null); setDay(r.date); live.accept(r); toast("Booking saved"); }} />}
      {dialog === "waitlist" && <WaitlistDialog onClose={() => setDialog(null)} onSaved={(r) => { setDialog(null); setDay(todayIso()); live.accept(r); toast("Added to the waiting list"); }} />}
      {dialog && typeof dialog === "object" && <SeatDialog r={dialog.seat} tables={d.tables} onClose={() => setDialog(null)}
        onSeat={async (tableId, ready) => { await act(dialog.seat, { path: "/seat", method: "POST", body: { table_id: tableId, table_ready: ready } }, `${dialog.seat.name} seated`); setDialog(null); }} />}
    </Page>
  );
}

function BookingDialog({ data, day, onClose, onSaved }: { data: ReceptionData; day: string; onClose: () => void; onSaved: (r: ReceptionData) => void }) {
  const f = useForm({ name: "", phone: "", party_size: "2", date: day, time: "20:00", duration: "90", table_id: "", notes: "" });
  const party = Number(f.values.party_size) || 1;
  const submit = f.submit(async (v) => {
    const starts = new Date(`${v.date}T${v.time}`);
    onSaved(await api<ReceptionData>("/reception/bookings", { body: {
      name: v.name.trim(), phone: v.phone.trim() || null, party_size: Number(v.party_size), starts_at: starts.toISOString(),
      duration_minutes: Number(v.duration), table_id: v.table_id || null, notes: v.notes.trim(),
    } }));
  }, (v) => ({
    name: v.name.trim() ? undefined : "Who is the booking for?",
    party_size: Number(v.party_size) >= 1 ? undefined : "How many guests?",
    time: v.time ? undefined : "Choose a time.",
  }));
  return (
    <Dialog open onClose={onClose} title="New booking" wide
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="booking-form" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>Save booking</Button></>}>
      <form id="booking-form" onSubmit={submit} noValidate className="grid gap-4 sm:grid-cols-2">
        {f.formError && <div className="sm:col-span-2"><Alert title={f.formError} /></div>}
        <Field label="Name" name="name" error={f.errors.name}>{(p) => <Input {...p} data-autofocus maxLength={80} value={f.values.name} onChange={(e) => f.set("name", e.target.value)} />}</Field>
        <Field label="Phone" name="phone" optional error={f.errors.phone} hint="For a WhatsApp reminder from your phone.">{(p) => <Input {...p} type="tel" inputMode="tel" value={f.values.phone} onChange={(e) => f.set("phone", e.target.value)} />}</Field>
        <Field label="Guests" name="party_size" error={f.errors.party_size}>{(p) => <Input {...p} type="number" min={1} max={60} value={f.values.party_size} onChange={(e) => f.set("party_size", e.target.value)} />}</Field>
        <Field label="Table" name="table_id" optional error={f.errors.table_id}>{(p) => (
          <Select {...p} value={f.values.table_id} onChange={(e) => f.set("table_id", e.target.value)}>
            <option value="">Choose when they arrive</option>
            {data.tables.map((t) => <option key={t.id} value={t.id}>{t.label} · {t.seats} seats{t.seats < party ? " (small)" : ""} · {t.section}</option>)}
          </Select>)}</Field>
        <Field label="Date" name="date">{(p) => <Input {...p} type="date" value={f.values.date} onChange={(e) => f.set("date", e.target.value)} />}</Field>
        <Field label="Time" name="time" error={f.errors.time ?? f.errors.starts_at}>{(p) => <Input {...p} type="time" value={f.values.time} onChange={(e) => f.set("time", e.target.value)} />}</Field>
        <Field label="Table held for" name="duration">{(p) => (
          <Select {...p} value={f.values.duration} onChange={(e) => f.set("duration", e.target.value)}>
            {[60, 90, 120, 150, 180].map((m) => <option key={m} value={m}>{m >= 120 ? `${m / 60} hours` : `${m} minutes`}</option>)}
          </Select>)}</Field>
        <Field label="Notes" name="notes" optional>{(p) => <Input {...p} maxLength={300} placeholder="Birthday, high chair, window seat…" value={f.values.notes} onChange={(e) => f.set("notes", e.target.value)} />}</Field>
      </form>
    </Dialog>
  );
}

function WaitlistDialog({ onClose, onSaved }: { onClose: () => void; onSaved: (r: ReceptionData) => void }) {
  const f = useForm({ name: "", phone: "", party_size: "2", quote_minutes: "15" });
  const submit = f.submit(async (v) => onSaved(await api<ReceptionData>("/reception/waitlist", { body: {
    name: v.name.trim(), phone: v.phone.trim() || null, party_size: Number(v.party_size), quote_minutes: v.quote_minutes === "" ? null : Number(v.quote_minutes),
  } })), (v) => ({ name: v.name.trim() ? undefined : "Who is waiting?", party_size: Number(v.party_size) >= 1 ? undefined : "How many guests?" }));
  return (
    <Dialog open onClose={onClose} title="Add to waiting list"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="waitlist-form" disabled={f.busy}>Add</Button></>}>
      <form id="waitlist-form" onSubmit={submit} noValidate className="grid gap-4">
        {f.formError && <Alert title={f.formError} />}
        <Field label="Name" name="name" error={f.errors.name}>{(p) => <Input {...p} data-autofocus maxLength={80} value={f.values.name} onChange={(e) => f.set("name", e.target.value)} />}</Field>
        <Field label="Phone" name="phone" optional error={f.errors.phone} hint="So you can WhatsApp them when the table is ready.">{(p) => <Input {...p} type="tel" inputMode="tel" value={f.values.phone} onChange={(e) => f.set("phone", e.target.value)} />}</Field>
        <div className="grid grid-cols-2 gap-4">
          <Field label="Guests" name="party_size" error={f.errors.party_size}>{(p) => <Input {...p} type="number" min={1} max={60} value={f.values.party_size} onChange={(e) => f.set("party_size", e.target.value)} />}</Field>
          <Field label="Wait quoted" name="quote_minutes">{(p) => (
            <Select {...p} value={f.values.quote_minutes} onChange={(e) => f.set("quote_minutes", e.target.value)}>
              <option value="">Not quoted</option>{[5, 10, 15, 20, 30, 45, 60].map((m) => <option key={m} value={m}>{m} minutes</option>)}
            </Select>)}</Field>
        </div>
      </form>
    </Dialog>
  );
}

function SeatDialog({ r, tables, onClose, onSeat }: { r: Reservation; tables: DeskTable[]; onClose: () => void; onSeat: (tableId: string, ready: boolean) => Promise<void> }) {
  const free = tables.filter((t) => !t.occupied);
  const [pick, setPick] = useState(r.table_id && free.some((t) => t.id === r.table_id) ? r.table_id : (free.find((t) => t.seats >= r.party_size)?.id ?? free[0]?.id ?? ""));
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);
  const dirty = !!tables.find((t) => t.id === pick)?.needs_reset;
  return (
    <Dialog open onClose={onClose} title={`Seat ${r.name} (${r.party_size})`}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button disabled={!pick || busy || (dirty && !ready)} onClick={async () => { setBusy(true); await onSeat(pick, dirty && ready); setBusy(false); }}>Seat at table</Button></>}>
      {free.length === 0 ? <Alert tone="warn" title="Every table is occupied">Close a table on the live floor first.</Alert> : (
        <fieldset>
          <legend className="mb-2 text-sm font-semibold">Free tables</legend>
          <div className="grid grid-cols-3 gap-2">
            {free.map((t) => (
              <label key={t.id} className={cn("cursor-pointer rounded-lg border p-2 text-center has-[:checked]:border-brand has-[:checked]:bg-brand-soft", t.seats < r.party_size && "opacity-70")}>
                <input type="radio" name="table" className="sr-only" checked={pick === t.id} onChange={() => setPick(t.id)} />
                <span className="block font-extrabold">{t.label}</span><span className="block text-xs text-ink-2">{t.seats} seats{t.needs_reset ? " · being cleared" : ""}{t.held_for && t.held_for.id !== r.id ? ` · held ${time(t.held_for.starts_at)}` : ""}</span>
              </label>
            ))}
          </div>
          {dirty && <label className="mt-3 flex items-start gap-2 text-sm"><input type="checkbox" className="mt-0.5 h-5 w-5" checked={ready} onChange={(e) => setReady(e.target.checked)} />This table is still marked for clearing. I've checked it is clean and ready.</label>}
        </fieldset>
      )}
    </Dialog>
  );
}
