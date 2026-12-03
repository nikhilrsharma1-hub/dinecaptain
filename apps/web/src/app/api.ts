/** Thin fetch client for the DineCaptain API: JSON in/out, cookies, CSRF header, typed errors. */
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public fields: Record<string, string> = {},
    public requestId?: string,
  ) {
    super(message);
  }
}

const csrf = () => document.cookie.split("; ").find((c) => c.startsWith("dc_csrf="))?.slice(8) ?? "";

export async function api<T = unknown>(path: string, init: { method?: string; body?: unknown; signal?: AbortSignal } = {}): Promise<T> {
  const method = init.method ?? (init.body !== undefined ? "POST" : "GET");
  const headers: Record<string, string> = { accept: "application/json" };
  if (init.body !== undefined) headers["content-type"] = "application/json";
  if (method !== "GET") headers["x-csrf-token"] = decodeURIComponent(csrf());
  let res: Response;
  try {
    res = await fetch(`/api/v1${path}`, {
      method,
      headers,
      credentials: "same-origin",
      body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
      signal: init.signal,
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, "network", "Can't reach DineCaptain. Check your connection and try again.");
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const err = data?.error;
    throw new ApiError(
      res.status,
      err?.code ?? "server_error",
      err?.message ?? (res.status >= 500 ? "Something went wrong on our side. Please try again." : "Request failed."),
      err?.fields ?? {},
      err?.request_id,
    );
  }
  return data as T;
}

export type Role = "owner" | "manager" | "captain" | "waiter" | "chef" | "cashier" | "cleaner";
export interface Workspace { tenant_id: string; tenant_name: string; slug: string; role: Role }
export interface Me {
  user: { id: string; email: string; full_name: string; language: "en" | "hi" };
  workspaces: Workspace[];
  active: null | {
    id: string; name: string; slug: string; restaurant_type: string | null; primary_color: string; display_font: string; host: string; role: Role;
  };
}
export interface OnboardingStep { step: string; status: "not_started" | "in_progress" | "done" | "skipped"; data: Record<string, unknown>; available: boolean }
export interface Onboarding { steps: OnboardingStep[]; done: number; total: number }
export interface Tenant {
  id: string; name: string; slug: string; restaurant_type: string | null; status: string;
  branding: { primary_color: string; display_font: string; receipt_header: string | null; show_endorsement: boolean };
  domains: { hostname: string; kind: string; status: string }[];
}
export interface Outlet { id: string; name: string; address: string | null; timezone: string }
export interface Member { user_id: string; role: Role; status: "active" | "disabled"; full_name: string; email: string; created_at: string }
export interface Invite { id: string; email: string; role: Role; expires_at: string; created_at: string; expired: boolean }

export const ROLE_LABEL: Record<Role, string> = {
  owner: "Owner", manager: "Manager", captain: "Captain", waiter: "Waiter", chef: "Chef", cashier: "Cashier", cleaner: "Cleaner",
};
export const ROLE_HINT: Record<Exclude<Role, "owner">, string> = {
  manager: "Runs the floor and settings, manages staff",
  captain: "Leads a section, gets escalations",
  waiter: "Takes orders and answers table calls",
  chef: "Works the kitchen display",
  cashier: "Settles bills and payments",
  cleaner: "Resets tables after guests leave",
};
export const RESTAURANT_TYPES: { value: string; label: string }[] = [
  { value: "casual_dining", label: "Casual dining" },
  { value: "fine_dining", label: "Fine dining" },
  { value: "cafe", label: "Café" },
  { value: "qsr", label: "Quick service" },
  { value: "bar", label: "Bar or pub" },
  { value: "cloud_kitchen", label: "Cloud kitchen" },
  { value: "other", label: "Something else" },
];

// ---------- phase 2: floor, menu, shifts ----------
export type Shape = "square" | "round" | "rect";
export interface Section { id: string; name: string; sort: number }
export interface DiningTable { id: string; section_id: string; label: string; seats: number; shape: Shape; x: number; y: number; w: number; h: number; rotation: number; active: boolean }
export interface Floor { sections: Section[]; tables: DiningTable[] }
export interface Station { id: string; name: string; items: number }
export type Diet = "veg" | "egg" | "nonveg";
export interface ModifierOption { id?: string; name: string; price_delta_paise: number }
export interface ModifierGroup { id?: string; name: string; min_select: number; max_select: number; options: ModifierOption[] }
export interface MenuItem {
  id: string; category_id: string; name: string; description: string; price_paise: number; tax_bps: number; diet: Diet;
  allergens: string[]; station_id: string | null; prep_minutes: number; available: boolean; modifier_groups: ModifierGroup[];
}
export interface MenuCategory { id: string; name: string; items: MenuItem[] }
export interface Menu {
  categories: MenuCategory[];
  published: null | { version: number; item_count: number; published_at: string };
  has_unpublished_changes: boolean;
}
export interface Shift { id: string; name: string; start_time: string; end_time: string; days: number[] }
export type Duty = "primary" | "backup" | "captain";
export interface Shifts { shifts: Shift[]; assignments: { shift_id: string; section_id: string; duty: Duty; user_id: string }[] }
export const ALLERGENS = ["gluten", "dairy", "nuts", "peanuts", "soy", "egg", "fish", "shellfish", "sesame", "mustard"] as const;
