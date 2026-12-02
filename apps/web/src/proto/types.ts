import type { Paise } from "@/lib/money";

export type Role = "manager" | "captain" | "waiter" | "chef" | "cashier" | "cleaner";
export interface Staff { id: string; name: string; role: Role; onDuty: boolean; lang: "en" | "hi" }

export type StationId = "main" | "tandoor" | "bev" | "dessert";
export interface Station { id: StationId; name: string; targetMin: number }

export interface Table {
  id: string; label: string; section: "hall" | "garden"; seats: number;
  x: number; y: number; w: number; h: number; round?: boolean;
  primary: string; backup: string;
  /** physical occupancy from camera (or host): independent of the dining session */
  occupancy: "occupied" | "vacant" | "uncertain";
  guestEstimate: number;
  camera: "live" | "stale" | "none";
  sessionId: string | null;
  reservation?: { name: string; at: string; party: number };
  needsCleaning: boolean;
}

export interface Session { id: string; tableId: string; startedAt: number; guests: number; billRequested: boolean; paid: boolean }

export interface ModGroup { id: string; name: string; required?: boolean; options: { id: string; name: string; price: Paise }[] }
export interface MenuItem {
  id: string; name: string; hi: string; desc: string; price: Paise; cat: string; veg: boolean; spice: 0 | 1 | 2 | 3;
  station: StationId; allergens: string[]; popular?: boolean; available: boolean; hue: number; mods?: string[];
}

export type ItemState = "received" | "preparing" | "ready" | "collected" | "served" | "cancelled";
export interface OrderItem {
  id: string; orderId: string; tableId: string; menuId: string; qty: number; mods: string[]; note?: string;
  station: StationId; state: ItemState; firedAt: number; readyAt?: number; allergy?: string; unit: Paise;
}
export interface Order { id: string; sessionId: string; tableId: string; source: "guest" | "waiter"; createdAt: number; seq: number }

export type TaskType = "gesture" | "assist" | "water" | "bill" | "pickup" | "cleaning" | "greeting";
export type TaskState = "assigned" | "acknowledged" | "completed";
export interface Task {
  id: string; tableId: string; type: TaskType; source: "camera" | "guest" | "kitchen" | "host" | "rule";
  confidence?: number; state: TaskState; assignee: string; createdAt: number; ackAt?: number; doneAt?: number;
  escalation: 0 | 1 | 2 | 3; note?: string; itemIds?: string[];
}

export type Level = "normal" | "attention" | "critical";
export interface TimelineEvent { id: string; at: number; level: Level; text: string; tableId?: string; source: string; staff?: string }
