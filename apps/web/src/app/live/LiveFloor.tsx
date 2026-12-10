import { useState } from "react";
import { BellRing, Check, ChefHat, Radio, Users, WifiOff } from "lucide-react";
import { cn } from "@/lib/cn";
import { fmt } from "@/lib/money";
import { mmss } from "@/lib/time";
import { Button, Segmented } from "@/ui";
import { api, ApiError, ROLE_LABEL, type Board, type BoardTable, type TableState } from "../api";
import { confirmAsk } from "../components/Confirm";
import { Loading, Page, Panel } from "../components/Page";
import { Chairs, NameDialog } from "../routes/Floor";
import { toast } from "../toast";
import { TASK_LABEL } from "./order";
import { useLive, useTick } from "./useLive";
import { CloseUnpaid, settled, STATE_LABEL, TASK_ICON, TableSheet } from "./WaiterApp";

const W = 1200, H = 800;
const SHAPE: Record<TableState, string> = {
  free: "fill-surface stroke-line-strong",
  seated: "fill-st-seat/10 stroke-st-seat",
  ordered: "fill-st-dine/10 stroke-st-dine",
  attention: "fill-crit-soft stroke-st-call",
  cleaning: "fill-st-reset/10 stroke-st-reset",
};
/** Legend swatches match the table outlines. The four state colours were checked together for colour-blind separation. */
const SWATCH: Record<TableState, string> = { free: "bg-line-strong", seated: "bg-st-seat", ordered: "bg-st-dine", attention: "bg-st-call", cleaning: "bg-st-reset" };
const LEVEL = ["Sent to waiter", "Reminder sent", "With backup", "With captain"];

/** The whole room at a glance for managers and captains: who's seated, who's waiting, what's stuck. */
export function LiveFloor() {
  const live = useLive<Board>("/ops/board", "/ops/events");
  useTick();
  const [section, setSection] = useState<string | null>(null);
  const [detail, setDetail] = useState<string | null>(null);
  const [cancel, setCancel] = useState<{ id: string; name: string } | null>(null);
  const [closing, setClosing] = useState<BoardTable | null>(null);
  const board = live.data;
  if (!board) return <Page title="Live floor"><Loading error={live.error} /></Page>;

  const act = async (path: string, body?: unknown, done?: string) => {
    try { live.accept(await api<Board>(path, { method: "POST", body })); if (done) toast(done); } catch (e) {
      toast(e instanceof ApiError ? e.message : "That didn't work. Try again.", "crit");
      void live.reload();
    }
  };
  const sec = board.sections.find((s) => s.id === section) ?? board.sections[0];
  const tables = board.tables.filter((t) => t.section_id === sec?.id);
  const table = board.tables.find((t) => t.id === detail) ?? null;
  const count = (s: TableState) => board.tables.filter((t) => t.state === s).length;
  const occupied = board.tables.filter((t) => t.session).length;
  const cooking = board.tables.flatMap((t) => t.session?.orders ?? []).flatMap((o) => o.items).filter((i) => i.status === "queued" || i.status === "preparing").reduce((a, i) => a + i.qty, 0);
  const waiting = board.tasks.filter((t) => t.status === "open");
  const STATS = [
    { label: "Tables occupied", value: `${occupied}/${board.tables.length}`, icon: Users },
    { label: "Waiting for staff", value: waiting.length, icon: BellRing, alert: waiting.length > 0 },
    { label: "Dishes in the kitchen", value: cooking, icon: ChefHat },
    { label: "Open bills", value: fmt(board.tables.reduce((a, t) => a + (t.session?.bill.total_paise ?? 0), 0)), icon: Radio },
  ];

  return (
    <Page title="Live floor" sub="Updates the moment something happens. Select a table for its orders."
      action={<p role="status" className={cn("flex items-center gap-1.5 text-sm font-semibold", live.online ? "text-ok" : "text-warn")}>
        {live.online ? <><span className="h-2 w-2 rounded-full bg-ok" aria-hidden /> Live</> : <><WifiOff size={14} aria-hidden /> Reconnecting</>}</p>}>
      <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {STATS.map(({ label, value, icon: Icon, alert }) => (
          <div key={label} className={cn("rounded-xl border bg-surface p-4", alert && "border-crit/60 bg-crit-soft")}>
            <dt className="flex items-center gap-2 text-sm font-semibold text-ink-2"><Icon size={16} aria-hidden />{label}</dt>
            <dd className="tnum mt-1 text-2xl font-extrabold tracking-tight">{value}</dd>
          </div>
        ))}
      </dl>

      <div className="mt-5 grid gap-5 xl:grid-cols-[minmax(0,1fr)_360px]">
        <section aria-label="Floor map" className="min-w-0">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            {board.sections.length > 1 ? <Segmented label="Section" value={sec?.id ?? ""} onChange={setSection} options={board.sections.map((s) => ({ value: s.id, label: s.name }))} /> : <h2 className="text-md font-bold">{sec?.name}</h2>}
            <ul className="flex flex-wrap gap-1.5" aria-label="Legend">
              {(Object.keys(STATE_LABEL) as TableState[]).map((s) => <li key={s} className="inline-flex items-center gap-1.5 text-sm text-ink-2"><span className={cn("h-2.5 w-2.5 rounded-sm", SWATCH[s])} aria-hidden />{STATE_LABEL[s]} · <span className="tnum font-semibold text-ink">{count(s)}</span></li>)}
            </ul>
          </div>
          {board.tables.length === 0 ? <Panel><p className="text-md text-ink-2">No tables yet. Add them in Floor plan and they appear here.</p></Panel> : (
            <div className="overflow-x-auto rounded-xl border bg-surface">
              <div className="min-w-[640px]">
                <svg viewBox={`0 0 ${W} ${H}`} className="block w-full select-none" role="group" aria-label={`Live floor of ${sec?.name}`}>
                  <defs><pattern id="live-dots" width="24" height="24" patternUnits="userSpaceOnUse"><circle cx="1.5" cy="1.5" r="1.5" className="fill-line-strong" /></pattern></defs>
                  <rect width={W} height={H} className="fill-surface-2" />
                  <rect width={W} height={H} fill="url(#live-dots)" />
                  {tables.map((t) => {
                    const cx = t.x + t.w / 2, cy = t.y + t.h / 2;
                    const hot = t.state === "attention";
                    return (
                      <g key={t.id} tabIndex={0} role="button" aria-label={`Table ${t.label}, ${STATE_LABEL[t.state]}${t.session ? `, ${fmt(t.session.bill.total_paise)}` : ""}${t.vision?.looks_empty ? ", camera sees it empty" : t.vision?.state === "occupied" && !t.session ? `, camera sees ${t.vision.guest_count} seated` : ""}`}
                        transform={`rotate(${t.rotation} ${cx} ${cy})`} className="cursor-pointer outline-none [&:focus-visible>.body]:stroke-[5]"
                        onClick={() => setDetail(t.id)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setDetail(t.id); } }}>
                        <Chairs t={t} />
                        {t.shape === "round"
                          ? <ellipse cx={cx} cy={cy} rx={t.w / 2} ry={t.h / 2} strokeWidth={hot ? 4 : 2} className={cn("body", SHAPE[t.state])} />
                          : <rect x={t.x} y={t.y} width={t.w} height={t.h} rx={14} strokeWidth={hot ? 4 : 2} className={cn("body", SHAPE[t.state])} />}
                        <g transform={`rotate(${-t.rotation} ${cx} ${cy})`} className="pointer-events-none">
                          <text x={cx} y={cy - 4} textAnchor="middle" className="fill-ink text-[22px] font-bold">{t.label}</text>
                          <text x={cx} y={cy + 20} textAnchor="middle" className="fill-ink text-[14px] font-semibold">{t.state === "attention" ? "Waiting" : STATE_LABEL[t.state]}</text>
                          {t.vision && t.vision.state !== "unknown" && (t.vision.looks_empty || (t.vision.state === "occupied" && !t.session)) && (
                            <g transform={`translate(${t.x + t.w - 6} ${t.y + 6})`}>
                              <circle r={13} className="fill-warn stroke-surface" strokeWidth={2} />
                              <text y={5} textAnchor="middle" className="fill-ink-inverse text-[14px] font-extrabold">{t.vision.looks_empty ? "?" : t.vision.guest_count}</text>
                            </g>
                          )}
                        </g>
                      </g>
                    );
                  })}
                </svg>
              </div>
            </div>
          )}
        </section>

        <Panel title="Open tasks" sub="Oldest first. Unanswered calls move up the chain on their own." className="self-start">
          {board.tasks.length === 0 ? (
            <p className="flex items-center gap-2 text-md text-ink-2"><Check size={18} className="text-ok" aria-hidden /> Nothing waiting.</p>
          ) : (
            <ul className="-my-2 divide-y">
              {board.tasks.map((t) => {
                const Icon = TASK_ICON[t.kind];
                const open = t.status === "open";
                return (
                  <li key={t.id} className="flex items-start gap-3 py-3">
                    <span className={cn("grid h-10 w-10 shrink-0 place-items-center rounded-xl", open && t.escalation_level >= 2 ? "bg-crit text-ink-inverse" : open ? "bg-warn-soft text-ink" : "bg-surface-3 text-ink-2")}><Icon size={18} aria-hidden /></span>
                    <div className="min-w-0 flex-1">
                      <p className="text-base font-bold">Table {t.table_label} · {TASK_LABEL[t.kind]}</p>
                      <p className="text-sm text-ink-2">{open ? LEVEL[t.escalation_level] : `${t.mine ? "You" : t.acked_by_name || "A teammate"} took it`} · <span className="tnum">{mmss(live.age(t.created_at))}</span></p>
                      {t.note && t.source === "guest" && <p className="text-sm text-ink">“{t.note}”</p>}
                    </div>
                    <div className="flex shrink-0 flex-col items-end gap-1.5">
                      {open ? <Button size="sm" variant="secondary" onClick={() => void act(`/ops/tasks/${t.id}/ack`)} aria-label={`Take: table ${t.table_label}, ${TASK_LABEL[t.kind]}`}>Take</Button>
                        : <Button size="sm" variant="secondary" onClick={() => void act(`/ops/tasks/${t.id}/done`, undefined, "Done")} aria-label={`Done: table ${t.table_label}, ${TASK_LABEL[t.kind]}`}>Done</Button>}
                      {(board.team?.length ?? 0) > 0 && (
                        <select aria-label={`Hand over: table ${t.table_label}, ${TASK_LABEL[t.kind]}`} value="" className="h-8 max-w-[150px] rounded border bg-surface px-1 text-xs"
                          onChange={(e) => { if (e.target.value) void act(`/ops/tasks/${t.id}/reassign`, { user_id: e.target.value }, "Handed over"); }}>
                          <option value="">Hand over to…</option>
                          {board.team!.map((m) => <option key={m.user_id} value={m.user_id}>{m.full_name || ROLE_LABEL[m.role]}{m.availability !== "on_duty" ? ` (${m.availability === "on_break" ? "on break" : "off"})` : ""}</option>)}
                        </select>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </Panel>
      </div>

      <TableSheet table={cancel ? null : table} lead canOrder onClose={() => setDetail(null)}
        onSeat={(id) => void act(`/ops/tables/${id}/seat`, undefined, "Table marked as seated")}
        onCancelItem={setCancel}
        onClose2={async (t: BoardTable) => {
          setDetail(null);
          if (!settled(t)) { setClosing(t); return; }
          if (!(await confirmAsk({ title: `Close table ${t.label}?`, body: "The guests' phones are signed out of this table and it goes to the reset list.", cta: "Close table" }))) return;
          await act(`/ops/sessions/${t.session!.id}/close`, undefined, `Table ${t.label} closed`);
        }} />
      {closing && <CloseUnpaid table={closing} onClose={() => setClosing(null)}
        onSubmit={async (reason) => { const t = closing; setClosing(null); await act(`/ops/sessions/${t.session!.id}/close`, { reason }, `Table ${t.label} closed`); }} />}
      <NameDialog open={!!cancel} title={`Cancel ${cancel?.name ?? ""}?`} label="Reason" placeholder="e.g. guest changed their mind" cta="Cancel dish"
        onClose={() => setCancel(null)}
        onSubmit={async (reason) => { const c = cancel!; setCancel(null); await act(`/ops/items/${c.id}/cancel`, { reason }, `${c.name} cancelled`); }} />
    </Page>
  );
}
