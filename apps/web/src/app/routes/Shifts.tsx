import { useState } from "react";
import { Link } from "react-router";
import { CalendarClock, Clock, Pencil, Plus, Trash2 } from "lucide-react";
import { cn } from "@/lib/cn";
import { Alert, Button, Field, Input, Select, Spinner } from "@/ui";
import { api, ApiError, ROLE_LABEL, type Duty, type Floor, type Member, type Role, type Shift, type Shifts as ShiftsData } from "../api";
import { confirmAsk } from "../components/Confirm";
import { Dialog } from "../components/Dialog";
import { Loading } from "../components/Page";
import { toast } from "../toast";
import { useApi } from "../useApi";
import { useForm } from "../useForm";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const DUTIES: { duty: Duty; label: string; hint: string; roles: Role[] }[] = [
  { duty: "primary", label: "Waiter", hint: "Gets table calls first", roles: ["waiter", "captain"] },
  { duty: "backup", label: "Backup", hint: "Called if the waiter doesn't respond", roles: ["waiter", "captain"] },
  { duty: "captain", label: "Captain", hint: "Final escalation", roles: ["captain", "manager", "owner"] },
];
const t12 = (t: string) => { const [h, m] = t.split(":").map(Number); return `${h % 12 || 12}:${String(m).padStart(2, "0")} ${h < 12 ? "am" : "pm"}`; };
const dayText = (d: number[]) => (d.length === 7 ? "Every day" : d.join() === "0,1,2,3,4" ? "Weekdays" : d.join() === "5,6" ? "Weekends" : d.map((x) => DAYS[x]).join(", "));

export function Shifts({ members }: { members: Member[] }) {
  const shifts = useApi<ShiftsData>("/shifts");
  const floor = useApi<Floor>("/floor");
  const [editing, setEditing] = useState<Shift | "new" | null>(null);
  if (!shifts.data || !floor.data) return <Loading error={shifts.error ?? floor.error} />;
  const { data } = shifts;
  const active = members.filter((m) => m.status === "active");

  const assign = async (shift: Shift, section_id: string, duty: Duty, user_id: string) => {
    try {
      shifts.setData(await api<ShiftsData>(`/shifts/${shift.id}/assignments`, { method: "PUT", body: { assignments: [{ section_id, duty, user_id: user_id || null }] } }));
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "Couldn't save.", "crit");
    }
  };

  return (
    <div className="grid gap-5">
      {data.shifts.length === 0 ? (
        <div className="grid place-items-center rounded-xl border border-dashed bg-surface px-6 py-14 text-center">
          <span className="grid h-14 w-14 place-items-center rounded-2xl bg-brand-soft text-brand"><CalendarClock size={26} aria-hidden /></span>
          <h2 className="mt-4 text-lg font-bold">No shifts yet</h2>
          <p className="mt-1 max-w-[420px] text-ink-2">Shifts say who is covering which section, and when. Table calls are sent to the waiter on shift, then the backup, then the captain.</p>
          <Button size="lg" className="mt-5" icon={<Plus size={18} aria-hidden />} onClick={() => setEditing("new")}>Add a shift</Button>
        </div>
      ) : (
        <>
          {data.shifts.map((sh) => (
            <section key={sh.id} className="rounded-xl border bg-surface" aria-label={`${sh.name} shift`}>
              <header className="flex flex-wrap items-center gap-3 border-b px-5 py-4">
                <span className="grid h-10 w-10 place-items-center rounded-lg bg-brand-soft text-brand"><Clock size={19} aria-hidden /></span>
                <div className="mr-auto min-w-0">
                  <h2 className="text-md font-bold">{sh.name}</h2>
                  <p className="tnum text-sm text-ink-3">{t12(sh.start_time)} to {t12(sh.end_time)}{sh.end_time < sh.start_time && " (next day)"} · {dayText(sh.days)}</p>
                </div>
                <Button variant="ghost" size="sm" icon={<Pencil size={14} aria-hidden />} onClick={() => setEditing(sh)}>Edit</Button>
                <Button variant="ghost" size="sm" className="text-crit" icon={<Trash2 size={14} aria-hidden />} onClick={async () => {
                  if (!(await confirmAsk({ title: `Delete the ${sh.name} shift?`, body: "Its section assignments are removed too.", cta: "Delete shift", danger: true }))) return;
                  shifts.setData(await api<ShiftsData>(`/shifts/${sh.id}`, { method: "DELETE" }));
                }}>Delete</Button>
              </header>
              {floor.data!.sections.length === 0 ? (
                <p className="px-5 py-5 text-sm text-ink-2">Add sections in your <Link to="/app/floor" className="font-bold text-brand underline">floor plan</Link> to assign people to them.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[640px] text-left">
                    <thead>
                      <tr className="text-xs text-ink-3">
                        <th scope="col" className="px-5 py-3 font-semibold">Section</th>
                        {DUTIES.map((d) => <th key={d.duty} scope="col" className="px-2 py-3 font-semibold"><span className="block text-sm text-ink">{d.label}</span>{d.hint}</th>)}
                      </tr>
                    </thead>
                    <tbody className="divide-y border-t">
                      {floor.data!.sections.map((sec) => (
                        <tr key={sec.id}>
                          <th scope="row" className="px-5 py-3 font-semibold">{sec.name}</th>
                          {DUTIES.map((d) => {
                            const cur = data.assignments.find((a) => a.shift_id === sh.id && a.section_id === sec.id && a.duty === d.duty)?.user_id ?? "";
                            const pool = active.filter((m) => d.roles.includes(m.role));
                            return (
                              <td key={d.duty} className="px-2 py-2 last:pr-5">
                                <Select aria-label={`${d.label} for ${sec.name}, ${sh.name} shift`} value={cur} onChange={(e) => assign(sh, sec.id, d.duty, e.target.value)}
                                  className={cn("h-10", !cur && "text-ink-3")}>
                                  <option value="">{pool.length ? "Nobody" : `No ${d.duty === "captain" ? "captains" : "waiters"} yet`}</option>
                                  {pool.map((m) => <option key={m.user_id} value={m.user_id}>{m.full_name || m.email}{m.role !== (d.duty === "captain" ? "captain" : "waiter") ? ` (${ROLE_LABEL[m.role]})` : ""}</option>)}
                                </Select>
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          ))}
          <div><Button variant="secondary" size="lg" icon={<Plus size={18} aria-hidden />} onClick={() => setEditing("new")}>Add a shift</Button></div>
        </>
      )}
      {editing && <ShiftDialog key={editing === "new" ? "new" : editing.id} shift={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={(d) => { shifts.setData(d); toast("Shift saved"); }} />}
    </div>
  );
}

function ShiftDialog({ shift, onClose, onSaved }: { shift: Shift | null; onClose: () => void; onSaved: (d: ShiftsData) => void }) {
  const f = useForm({ name: shift?.name ?? "", start_time: shift?.start_time ?? "11:00", end_time: shift?.end_time ?? "16:00", days: shift?.days ?? [0, 1, 2, 3, 4, 5, 6] });
  const [dayError, setDayError] = useState(false);
  const submit = f.submit(async (v) => {
    if (!v.days.length) return setDayError(true);
    onSaved(shift ? await api<ShiftsData>(`/shifts/${shift.id}`, { method: "PUT", body: v }) : await api<ShiftsData>("/shifts", { body: v }));
    onClose();
  }, (v) => ({
    name: v.name.trim() ? undefined : "Name the shift, e.g. Lunch.",
    end_time: v.end_time !== v.start_time ? undefined : "End time must differ from the start time.",
  }));
  return (
    <Dialog open onClose={onClose} title={shift ? "Edit shift" : "Add a shift"}
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button><Button type="submit" form="shift-form" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>{shift ? "Save shift" : "Add shift"}</Button></>}>
      <form id="shift-form" onSubmit={submit} noValidate className="grid gap-5">
        {f.formError && <Alert title={f.formError} />}
        <Field label="Shift name" name="name" error={f.errors.name}>
          {(p) => <Input {...p} maxLength={40} placeholder="e.g. Lunch, Dinner" value={f.values.name} onChange={(e) => f.set("name", e.target.value)} />}
        </Field>
        <div className="grid grid-cols-2 gap-4">
          <Field label="Starts" name="start_time">{(p) => <Input {...p} type="time" value={f.values.start_time} onChange={(e) => f.set("start_time", e.target.value)} />}</Field>
          <Field label="Ends" name="end_time" error={f.errors.end_time} hint={f.values.end_time < f.values.start_time ? "Ends the next day." : undefined}>
            {(p) => <Input {...p} type="time" value={f.values.end_time} onChange={(e) => f.set("end_time", e.target.value)} />}
          </Field>
        </div>
        <fieldset>
          <legend className="mb-1.5 text-sm font-semibold">Days</legend>
          <div className="flex flex-wrap gap-2">
            {DAYS.map((d, i) => {
              const on = f.values.days.includes(i);
              return (
                <button key={d} type="button" aria-pressed={on} onClick={() => { setDayError(false); f.set("days", on ? f.values.days.filter((x) => x !== i) : [...f.values.days, i].sort()); }}
                  className={cn("h-10 w-12 rounded-lg border-2 text-sm font-semibold transition", on ? "border-brand bg-brand text-brand-ink" : "border-line text-ink-2 hover:border-line-strong")}>{d}</button>
              );
            })}
          </div>
          {dayError && <p className="mt-2 text-sm font-medium text-crit" role="alert">Choose at least one day.</p>}
        </fieldset>
      </form>
    </Dialog>
  );
}
