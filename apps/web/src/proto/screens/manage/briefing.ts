import { STATIONS, firstName, menuItem } from "../../data";
import { taskLabel, type useStore } from "../../store";

type S = ReturnType<typeof useStore.getState>;
const L = (id: string) => `Table ${id.slice(1)}`;
const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;

/**
 * Template-based briefing built only from structured records, as the blueprint requires:
 * it works with no language model, names its sources, and never claims what staff haven't confirmed.
 */
export function briefing(s: S) {
  const seated = s.tables.filter((t) => t.sessionId).length;
  const guests = s.sessions.filter((x) => !x.paid || s.tables.find((t) => t.id === x.tableId)?.sessionId).reduce((a, x) => a + x.guests, 0);
  const unacked = s.tasks.filter((t) => t.state === "assigned").sort((a, b) => a.createdAt - b.createdAt);
  const late = lateTickets(s);
  const stale = s.tables.filter((t) => t.camera === "stale");
  const parts: { text: string; tone: "normal" | "attention" | "critical"; tableId?: string }[] = [];
  parts.push({ text: `Lunch is ${seated >= 8 ? "busy" : "steady"}: ${seated} of ${s.tables.length} tables seated with ${guests} guests.`, tone: "normal" });
  if (unacked.length) {
    const o = unacked[0];
    const secs = Math.round((s.now - o.createdAt) / 1000);
    parts.push({ text: `${plural(unacked.length, "request")} not yet acknowledged; the oldest is ${L(o.tableId)} (${taskLabel(o.type).toLowerCase()}, ${secs}s, with ${firstName(o.assignee)}).`, tone: "critical", tableId: o.tableId });
  } else parts.push({ text: "Every guest request has been acknowledged.", tone: "normal" });
  if (late.length) parts.push({ text: `${L(late[0].tableId)} is ${late[0].overMin} min over target at ${late[0].station}.`, tone: "attention", tableId: late[0].tableId });
  if (stale.length) parts.push({ text: `Garden camera 4 is stale, so ${stale.map((t) => L(t.id)).join(", ")} ${stale.length === 1 ? "is" : "are"} not being watched.`, tone: "attention", tableId: stale[0].id });
  return parts;
}

export function lateTickets(s: S) {
  const out: { tableId: string; station: string; overMin: number; ageMin: number }[] = [];
  const groups = new Map<string, typeof s.items>();
  s.items.filter((i) => i.state === "received" || i.state === "preparing").forEach((i) => {
    const k = `${i.orderId}|${i.station}`;
    groups.set(k, [...(groups.get(k) ?? []), i]);
  });
  groups.forEach((items) => {
    const st = STATIONS.find((x) => x.id === items[0].station)!;
    const ageMin = (s.now - items[0].firedAt) / 60000;
    if (ageMin > st.targetMin) out.push({ tableId: items[0].tableId, station: st.name, overMin: Math.round(ageMin - st.targetMin), ageMin });
  });
  return out.sort((a, b) => b.overMin - a.overMin);
}

export const SUGGESTIONS = ["Which tables are waiting longest?", "How is the kitchen doing?", "Who is on the floor?", "What did we sell so far?"];

/** Deterministic answers from allowlisted read-only queries. An optional LLM would only rephrase these facts. */
export function ask(s: S, q: string): { answer: string; sources: string[] } {
  const k = q.toLowerCase();
  if (k.includes("kitchen")) {
    const queue = STATIONS.map((st) => {
      const n = s.items.filter((i) => i.station === st.id && (i.state === "received" || i.state === "preparing")).reduce((a, i) => a + i.qty, 0);
      return `${st.name} ${n}`;
    });
    const late = lateTickets(s);
    return { answer: `Items in progress by station: ${queue.join(", ")}. ${late.length ? `${plural(late.length, "ticket")} over target, worst is ${L(late[0].tableId)} at ${late[0].station} (+${late[0].overMin} min).` : "No tickets are over target."}`, sources: ["kitchen_tickets", "item_station_routes"] };
  }
  if (k.includes("floor") || k.includes("who")) {
    const w = ["rahul", "priya", "arjun"].map((id) => `${firstName(id)} (${s.tasks.filter((t) => t.assignee === id && t.state !== "completed").length} open)`);
    return { answer: `On duty now: ${w.join(", ")}, Captain Vikram and Sunita on cleaning. Rahul covers T01 to T04 and T07; Priya covers T05, T06, T08 and T11; Arjun covers the garden.`, sources: ["shifts", "table_assignments", "service_tasks"] };
  }
  if (k.includes("sell") || k.includes("sales")) {
    const counts = new Map<string, number>();
    s.items.forEach((i) => counts.set(i.menuId, (counts.get(i.menuId) ?? 0) + i.qty));
    const top = [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 3).map(([id, n]) => `${menuItem(id).name} (${n})`);
    return { answer: `Confirmed sales today are ${(s.salesToday / 100).toLocaleString("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 })} from settled bills. Most ordered this service: ${top.join(", ")}.`, sources: ["payments (verified)", "order_items"] };
  }
  const open = s.tasks.filter((t) => t.state !== "completed").sort((a, b) => a.createdAt - b.createdAt).slice(0, 3);
  if (!open.length) return { answer: "No table is waiting on staff right now.", sources: ["service_tasks"] };
  return { answer: open.map((t) => `${L(t.tableId)}: ${taskLabel(t.type).toLowerCase()} for ${Math.round((s.now - t.createdAt) / 1000)}s, ${t.state === "assigned" ? `not acknowledged by ${firstName(t.assignee)}` : `${firstName(t.assignee)} acknowledged`}`).join(". ") + ".", sources: ["service_tasks", "task_transitions"] };
}
