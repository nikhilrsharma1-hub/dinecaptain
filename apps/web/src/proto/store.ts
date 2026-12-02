import { create } from "zustand";
import { taxOn, type Paise } from "@/lib/money";
import { MENU, MOD_GROUPS, TABLES, firstName, menuItem } from "./data";
import type { ItemState, Order, OrderItem, Session, Table, Task, TaskType, TimelineEvent, Level } from "./types";

/**
 * Prototype store: an in-browser simulation of one lunch service so every screen
 * shares the same live state. In the real build this state lives in Postgres and
 * arrives over the WebSocket; the shapes here mirror the blueprint's data model
 * (independent table dimensions, item-level tickets, task state machine, escalation).
 */

export const ESCALATION = { remindAt: 30, backupAt: 60, captainAt: 120 }; // seconds, illustrative per blueprint
export const GST_BPS = 500; // 5% restaurant GST, configurable per outlet in the real build

let seq = 100;
const uid = (p: string) => `${p}${++seq}`;

export interface CartLine { menuId: string; qty: number; mods: string[]; note?: string }

interface State {
  now: number;
  tables: Table[];
  sessions: Session[];
  orders: Order[];
  items: OrderItem[];
  tasks: Task[];
  events: TimelineEvent[];
  salesToday: Paise;
  menuAvailability: Record<string, boolean>;
  tick: () => void;
  placeOrder: (tableId: string, lines: CartLine[], source: "guest" | "waiter") => void;
  request: (tableId: string, type: TaskType, source: Task["source"], confidence?: number) => "created" | "duplicate";
  ack: (taskId: string) => void;
  complete: (taskId: string) => void;
  advanceItem: (itemId: string) => void;
  bumpTicket: (orderId: string, station: string) => void;
  requestBill: (tableId: string) => void;
  settle: (tableId: string, method: "UPI" | "Card" | "Cash", tip: Paise) => void;
  reset: () => void;
}

const typeLabel: Record<TaskType, string> = {
  gesture: "Service gesture", assist: "Call waiter", water: "Water", bill: "Bill requested", pickup: "Food ready", cleaning: "Clear and reset", greeting: "Greet new guests",
};
export const taskLabel = (t: TaskType) => typeLabel[t];

export const unitPrice = (menuId: string, mods: string[]): Paise => {
  const item = menuItem(menuId);
  const extra = mods.reduce((sum, id) => {
    for (const g of Object.values(MOD_GROUPS)) { const o = g.options.find((x) => x.id === id); if (o) return sum + o.price; }
    return sum;
  }, 0);
  return item.price + extra;
};
export const modName = (id: string) => {
  for (const g of Object.values(MOD_GROUPS)) { const o = g.options.find((x) => x.id === id); if (o) return o.name; }
  return id;
};

function seed(): Omit<State, "tick" | "placeOrder" | "request" | "ack" | "complete" | "advanceItem" | "bumpTicket" | "requestBill" | "settle" | "reset"> {
  const now = Date.now();
  const ago = (s: number) => now - s * 1000;
  const tables = TABLES.map((t) => ({ ...t }));
  const T = (id: string) => tables.find((t) => t.id === id)!;
  const sessions: Session[] = [];
  const orders: Order[] = [];
  const items: OrderItem[] = [];
  const tasks: Task[] = [];
  let orderSeq = 40;

  const sit = (id: string, guests: number, startedS: number, est = guests) => {
    const s: Session = { id: `S-${id}`, tableId: id, startedAt: ago(startedS), guests, billRequested: false, paid: false };
    sessions.push(s);
    Object.assign(T(id), { occupancy: "occupied", guestEstimate: est, sessionId: s.id });
    return s;
  };
  const order = (tableId: string, firedS: number, lines: [string, number, ItemState, string[]?][], source: Order["source"] = "waiter") => {
    const o: Order = { id: `O-${++orderSeq}`, sessionId: `S-${tableId}`, tableId, source, createdAt: ago(firedS), seq: orderSeq };
    orders.push(o);
    for (const [menuId, qty, state, mods = []] of lines) {
      const mi = menuItem(menuId);
      items.push({ id: uid("I"), orderId: o.id, tableId, menuId, qty, mods, station: mi.station, state, firedAt: ago(firedS), unit: unitPrice(menuId, mods),
        readyAt: state === "ready" ? ago(Math.max(10, firedS - 600)) : undefined,
        allergy: menuId === "murgh-malai" && tableId === "T04" ? "Nut allergy" : undefined });
    }
    return o;
  };

  sit("T01", 4, 52 * 60);
  order("T01", 46 * 60, [["paneer-tikka", 1, "served"], ["butter-chicken", 1, "served"], ["dal-makhani", 1, "served"], ["naan", 4, "served", ["butter"]], ["lime-soda", 2, "served"]]);
  sit("T02", 2, 34 * 60);
  order("T02", 30 * 60, [["chicken-65", 1, "served"], ["masala-chaas", 2, "served"]]);
  tasks.push({ id: "K-1", tableId: "T02", type: "gesture", source: "camera", confidence: 0.86, state: "assigned", assignee: "rahul", createdAt: ago(18), escalation: 0 });
  sit("T04", 4, 24 * 60, 4);
  order("T04", 16 * 60, [["murgh-malai", 1, "preparing"], ["paneer-butter", 1, "preparing", ["medium"]], ["rogan-josh", 1, "received", ["hot"]], ["laccha", 4, "received"], ["jeera-rice", 1, "preparing"]]);
  sit("T05", 3, 31 * 60);
  order("T05", 21 * 60, [["hara-kebab", 1, "served"], ["veg-biryani", 1, "ready"], ["dal-makhani", 1, "ready", ["paneer"]], ["roti", 3, "ready"]]);
  tasks.push({ id: "K-2", tableId: "T05", type: "pickup", source: "kitchen", state: "acknowledged", assignee: "priya", createdAt: ago(75), ackAt: ago(50), escalation: 0, itemIds: items.filter((i) => i.tableId === "T05" && i.state === "ready").map((i) => i.id) });
  Object.assign(T("T06"), { needsCleaning: true, occupancy: "vacant" });
  tasks.push({ id: "K-3", tableId: "T06", type: "cleaning", source: "rule", state: "acknowledged", assignee: "sunita", createdAt: ago(240), ackAt: ago(200), escalation: 0 });
  sit("T07", 5, 3 * 60, 5);
  tasks.push({ id: "K-4", tableId: "T07", type: "greeting", source: "host", state: "completed", assignee: "rahul", createdAt: ago(170), ackAt: ago(160), doneAt: ago(100), escalation: 0 });
  const s8 = sit("T08", 2, 63 * 60);
  s8.billRequested = true;
  order("T08", 58 * 60, [["murgh-malai", 1, "served"], ["butter-chicken", 1, "served"], ["naan", 2, "served", ["garlic"]], ["gulab-jamun", 2, "served"], ["mango-lassi", 2, "served"]]);
  tasks.push({ id: "K-5", tableId: "T08", type: "bill", source: "guest", state: "acknowledged", assignee: "priya", createdAt: ago(140), ackAt: ago(120), escalation: 0 });
  T("T09").reservation = { name: "Mehta", at: "1:30 PM", party: 6 };
  Object.assign(T("T10"), { camera: "stale" });
  sit("T11", 2, 12 * 60);
  order("T11", 9 * 60, [["mango-lassi", 1, "ready"], ["lime-soda", 1, "ready"], ["paneer-tikka", 1, "preparing"]], "guest");
  tasks.push({ id: "K-6", tableId: "T11", type: "pickup", source: "kitchen", state: "assigned", assignee: "priya", createdAt: ago(8), escalation: 0, itemIds: items.filter((i) => i.tableId === "T11" && i.state === "ready").map((i) => i.id) });

  const ev = (s: number, level: Level, text: string, source: string, tableId?: string): TimelineEvent => ({ id: uid("E"), at: ago(s), level, text, source, tableId });
  const events: TimelineEvent[] = [
    ev(18, "critical", "Table 02 appears to need service (camera, 86% confidence). Task assigned to Rahul; awaiting acknowledgement.", "Camera 2 · Main hall", "T02"),
    ev(8, "attention", "Drinks ready for Table 11. Pickup task assigned to Priya.", "Kitchen · Beverages", "T11"),
    ev(75, "attention", "3 items ready for Table 05. Priya acknowledged pickup.", "Kitchen · Main", "T05"),
    ev(140, "normal", "Table 08 asked for the bill from the QR menu. Priya acknowledged.", "Guest QR", "T08"),
    ev(170, "normal", "Party of 5 seated at Table 07 by Vikram. Rahul greeted them.", "Reception", "T07"),
    ev(240, "normal", "Table 06 cleared after payment. Cleaning assigned to Sunita.", "Rule · Table turnover", "T06"),
    ev(600, "attention", "Garden camera 4 has sent no new frame for 9 minutes. Table 10 occupancy is unknown, not empty.", "Camera health", "T10"),
  ].sort((a, b) => b.at - a.at);

  return { now, tables, sessions, orders, items, tasks, events, salesToday: 2485000, menuAvailability: Object.fromEntries(MENU.map((i) => [i.id, i.available])) };
}

export const useStore = create<State>()((set, get) => {
  const log = (level: Level, text: string, source: string, tableId?: string) =>
    set((s) => ({ events: [{ id: uid("E"), at: Date.now(), level, text, source, tableId }, ...s.events].slice(0, 60) }));
  const tableOf = (id: string) => get().tables.find((t) => t.id === id)!;
  const label = (id: string) => `Table ${id.slice(1)}`;

  return {
    ...seed(),

    tick: () => {
      const now = Date.now();
      const changes: { id: string; patch: Partial<Task>; msg: [Level, string, string, string] }[] = [];
      for (const t of get().tasks) {
        if (t.state !== "assigned") continue;
        const age = (now - t.createdAt) / 1000;
        const tbl = tableOf(t.tableId);
        if (age >= ESCALATION.captainAt && t.escalation < 3)
          changes.push({ id: t.id, patch: { escalation: 3, assignee: "vikram" }, msg: ["critical", `${label(t.tableId)}: no one acknowledged "${taskLabel(t.type)}" in 2 minutes. Escalated to Captain Vikram.`, "E-Operator · Escalation", t.tableId] });
        else if (age >= ESCALATION.backupAt && age < ESCALATION.captainAt && t.escalation < 2)
          changes.push({ id: t.id, patch: { escalation: 2, assignee: tbl.backup }, msg: ["critical", `${label(t.tableId)}: ${firstName(tbl.primary)} hasn't acknowledged. Reassigned to backup ${firstName(tbl.backup)}.`, "E-Operator · Escalation", t.tableId] });
        else if (age >= ESCALATION.remindAt && age < ESCALATION.backupAt && t.escalation < 1)
          changes.push({ id: t.id, patch: { escalation: 1 }, msg: ["attention", `Reminder sent to ${firstName(t.assignee)} for ${label(t.tableId)} (${taskLabel(t.type).toLowerCase()}).`, "E-Operator · Escalation", t.tableId] });
      }
      set((s) => ({ now, tasks: changes.length ? s.tasks.map((t) => { const c = changes.find((x) => x.id === t.id); return c ? { ...t, ...c.patch } : t; }) : s.tasks }));
      changes.forEach((c) => log(...c.msg));
    },

    placeOrder: (tableId, lines, source) => {
      if (!lines.length) return;
      const tbl = tableOf(tableId);
      const o: Order = { id: uid("O-"), sessionId: tbl.sessionId ?? `S-${tableId}`, tableId, source, createdAt: Date.now(), seq: seq };
      const newItems: OrderItem[] = lines.map((l) => ({
        id: uid("I"), orderId: o.id, tableId, menuId: l.menuId, qty: l.qty, mods: l.mods, note: l.note,
        station: menuItem(l.menuId).station, state: "received", firedAt: Date.now(), unit: unitPrice(l.menuId, l.mods),
      }));
      set((s) => ({ orders: [...s.orders, o], items: [...s.items, ...newItems] }));
      const stations = [...new Set(newItems.map((i) => i.station))].length;
      const count = newItems.reduce((a, i) => a + i.qty, 0);
      log("normal", `${label(tableId)} placed an order from the ${source === "guest" ? "QR menu" : "waiter app"}: ${count} item${count > 1 ? "s" : ""}, routed to ${stations} kitchen station${stations > 1 ? "s" : ""}.`, source === "guest" ? "Guest QR" : "Waiter app", tableId);
    },

    request: (tableId, type, source, confidence) => {
      const open = get().tasks.find((t) => t.tableId === tableId && t.state !== "completed" && (t.type === type || (["gesture", "assist"].includes(t.type) && ["gesture", "assist"].includes(type))));
      if (open) return "duplicate";
      const tbl = tableOf(tableId);
      const task: Task = { id: uid("K-"), tableId, type, source, confidence, state: "assigned", assignee: type === "cleaning" ? "sunita" : tbl.primary, createdAt: Date.now(), escalation: 0 };
      set((s) => ({ tasks: [task, ...s.tasks] }));
      const who = firstName(task.assignee);
      if (type === "gesture") log("critical", `${label(tableId)} appears to need service (camera, ${Math.round((confidence ?? 0) * 100)}% confidence). Task assigned to ${who}; awaiting acknowledgement.`, "Camera · Main hall", tableId);
      else log("attention", `${label(tableId)} asked for ${type === "water" ? "water" : type === "bill" ? "the bill" : "a waiter"}. Task assigned to ${who}; awaiting acknowledgement.`, source === "guest" ? "Guest QR" : "Staff", tableId);
      return "created";
    },

    ack: (taskId) => {
      const t = get().tasks.find((x) => x.id === taskId);
      if (!t || t.state !== "assigned") return;
      set((s) => ({ tasks: s.tasks.map((x) => (x.id === taskId ? { ...x, state: "acknowledged", ackAt: Date.now() } : x)) }));
      const secs = Math.round((Date.now() - t.createdAt) / 1000);
      log("normal", `${firstName(t.assignee)} acknowledged ${label(t.tableId)} (${taskLabel(t.type).toLowerCase()}) after ${secs}s.`, "Waiter app", t.tableId);
    },

    complete: (taskId) => {
      const t = get().tasks.find((x) => x.id === taskId);
      if (!t || t.state === "completed") return;
      set((s) => ({
        tasks: s.tasks.map((x) => (x.id === taskId ? { ...x, state: "completed", doneAt: Date.now(), ackAt: x.ackAt ?? Date.now() } : x)),
        items: t.type === "pickup" ? s.items.map((i) => (t.itemIds?.includes(i.id) ? { ...i, state: "served" } : i)) : s.items,
        tables: t.type === "cleaning" ? s.tables.map((tb) => (tb.id === t.tableId ? { ...tb, needsCleaning: false } : tb)) : s.tables,
      }));
      const what = t.type === "pickup" ? "served the ready items" : t.type === "cleaning" ? "confirmed the table is reset and available" : "marked the request attended";
      log("normal", `${firstName(t.assignee)} ${what} at ${label(t.tableId)}.`, "Staff confirmation", t.tableId);
    },

    advanceItem: (itemId) => {
      const it = get().items.find((i) => i.id === itemId);
      if (!it) return;
      const next: Partial<Record<ItemState, ItemState>> = { received: "preparing", preparing: "ready" };
      const to = next[it.state];
      if (!to) return;
      set((s) => ({ items: s.items.map((i) => (i.id === itemId ? { ...i, state: to, readyAt: to === "ready" ? Date.now() : i.readyAt } : i)) }));
      if (to === "ready") {
        const tbl = tableOf(it.tableId);
        const open = get().tasks.find((t) => t.tableId === it.tableId && t.type === "pickup" && t.state !== "completed");
        if (open) set((s) => ({ tasks: s.tasks.map((t) => (t.id === open.id ? { ...t, itemIds: [...(t.itemIds ?? []), itemId] } : t)) }));
        else {
          const task: Task = { id: uid("K-"), tableId: it.tableId, type: "pickup", source: "kitchen", state: "assigned", assignee: tbl.primary, createdAt: Date.now(), escalation: 0, itemIds: [itemId] };
          set((s) => ({ tasks: [task, ...s.tasks] }));
        }
        log("attention", `${menuItem(it.menuId).name} ready for ${label(it.tableId)}. Pickup ${open ? "added to" : "assigned to"} ${firstName(open?.assignee ?? tbl.primary)}.`, `Kitchen · ${it.station === "tandoor" ? "Tandoor" : it.station === "bev" ? "Beverages" : it.station === "dessert" ? "Desserts" : "Main"}`, it.tableId);
      }
    },

    bumpTicket: (orderId, station) => {
      const its = get().items.filter((i) => i.orderId === orderId && i.station === station && (i.state === "received" || i.state === "preparing"));
      if (!its.length) return;
      const lowest = its.some((i) => i.state === "received") ? "received" : "preparing";
      its.filter((i) => i.state === lowest).forEach((i) => get().advanceItem(i.id));
    },

    requestBill: (tableId) => {
      set((s) => ({ sessions: s.sessions.map((x) => (x.tableId === tableId && !x.paid ? { ...x, billRequested: true } : x)) }));
      get().request(tableId, "bill", "guest");
    },

    settle: (tableId, method, tip) => {
      const total = billFor(get(), tableId).total;
      set((s) => ({
        sessions: s.sessions.map((x) => (x.tableId === tableId && !x.paid ? { ...x, paid: true } : x)),
        tasks: s.tasks.map((t) => (t.tableId === tableId && t.type === "bill" && t.state !== "completed" ? { ...t, state: "completed", doneAt: Date.now() } : t)),
        salesToday: s.salesToday + total,
      }));
      log("normal", `${label(tableId)} paid ${(total / 100).toLocaleString("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 })} by ${method}${tip ? ` with a voluntary tip` : ""}. Payment verified by provider. Guests still seated, so the table stays unavailable.`, "Payments", tableId);
    },

    reset: () => set(seed()),
  };
});

export function billFor(s: Pick<State, "items">, tableId: string) {
  const lines = s.items.filter((i) => i.tableId === tableId && i.state !== "cancelled");
  const subtotal = lines.reduce((a, i) => a + i.unit * i.qty, 0);
  const cgst = taxOn(subtotal, GST_BPS / 2);
  const sgst = taxOn(subtotal, GST_BPS / 2);
  return { lines, subtotal, cgst, sgst, total: subtotal + cgst + sgst };
}

export type TableStatus = { key: string; label: string; short: string; tone: "crit" | "ok" | "accent" | "brand" | "warn" | "info" | "neutral" | "reserved" };

/** The single most important thing about a table right now, plus secondary indicators. */
export function tableStatus(s: Pick<State, "tasks" | "items" | "sessions">, t: Table): { main: TableStatus; secondary: TableStatus[] } {
  const open = s.tasks.filter((k) => k.tableId === t.id && k.state !== "completed");
  const items = s.items.filter((i) => i.tableId === t.id);
  const session = s.sessions.find((x) => x.id === t.sessionId);
  const all: TableStatus[] = [];
  if (open.some((k) => k.type === "gesture" || k.type === "assist" || k.type === "water")) all.push({ key: "service", label: "Needs service", short: "Service", tone: "crit" });
  if (items.some((i) => i.state === "ready")) all.push({ key: "ready", label: "Food ready", short: "Ready", tone: "ok" });
  if (session?.paid) all.push({ key: "paid", label: "Paid, still seated", short: "Paid", tone: "neutral" });
  else if (session?.billRequested) all.push({ key: "bill", label: "Bill pending", short: "Bill", tone: "accent" });
  if (items.some((i) => i.state === "received" || i.state === "preparing")) all.push({ key: "prep", label: "Preparing", short: "Cooking", tone: "brand" });
  if (session && !items.length) all.push({ key: "order", label: "Awaiting order", short: "Order", tone: "warn" });
  if (session && items.length && items.every((i) => i.state === "served")) all.push({ key: "dining", label: "Dining", short: "Dining", tone: "brand" });
  if (t.needsCleaning) all.push({ key: "clean", label: "Cleaning", short: "Cleaning", tone: "info" });
  if (!session && !t.needsCleaning && t.reservation) all.push({ key: "res", label: `Reserved ${t.reservation.at}`, short: t.reservation.at.replace(" PM", ""), tone: "reserved" });
  if (!session && !t.needsCleaning && !t.reservation) all.push({ key: "free", label: "Available", short: "Free", tone: "neutral" });
  return { main: all[0], secondary: all.slice(1) };
}
