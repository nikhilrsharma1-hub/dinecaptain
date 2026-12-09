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
  user: { id: string; email: string; full_name: string; language: "en" | "hi"; platform_admin?: boolean };
  workspaces: Workspace[];
  active: null | {
    id: string; name: string; slug: string; restaurant_type: string | null; primary_color: string; display_font: string; host: string; role: Role;
    branches?: { id: string; name: string }[]; branch_id?: string | null; features?: Record<string, boolean>;
  };
}
export interface OnboardingStep { step: string; status: "not_started" | "in_progress" | "done" | "skipped"; data: Record<string, unknown>; available: boolean }
export interface Onboarding { steps: OnboardingStep[]; done: number; total: number }
export interface Tenant {
  id: string; name: string; slug: string; restaurant_type: string | null; status: string; table_access: TableAccess;
  branding: { primary_color: string; display_font: string; receipt_header: string | null; show_endorsement: boolean; logo_url: string | null };
  domains: { hostname: string; kind: string; status: string }[];
  features?: Record<string, boolean>;
}
export interface Outlet { id: string; name: string; address: string | null; timezone: string; hours?: Record<string, [string, string][]> | null }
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
  name_hi?: string; description_hi?: string; photo_url?: string | null;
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

// ---------- phase 3: live operations ----------
export type ItemStatus = "queued" | "preparing" | "ready" | "served" | "cancelled";
export interface ChosenModifier { group: string; name: string; price_delta_paise: number }
export interface LiveOption { id: string; name: string; price_delta_paise: number }
export interface LiveGroup { id: string; name: string; min_select: number; max_select: number; options: LiveOption[] }
export interface LiveMenuItem extends Omit<MenuItem, "category_id" | "station_id" | "modifier_groups"> { modifier_groups: LiveGroup[] }
export interface LiveMenu { version: number; categories: { id: string; name: string; items: LiveMenuItem[] }[] }
export interface OrderLine {
  id: string; name: string; diet: Diet; qty: number; unit_price_paise: number; modifiers: ChosenModifier[]; note: string; status: ItemStatus;
  station_name?: string | null;
}
export interface LiveOrder { id: string; number: number; source?: "guest" | "staff"; note: string; allergy_note: string; created_at: string; items: OrderLine[] }
export interface BillLine { name: string; qty: number; unit_price_paise: number; modifiers: string[]; tax_bps: number; amount_paise: number; discount_paise: number; tax_paise: number; gross_paise: number }
export type PayMethod = "cash" | "upi" | "card" | "online";
export interface Payment {
  id: string; method: PayMethod; provider: string; amount_paise: number; tip_paise: number; status: "pending" | "succeeded"; label: string;
  source: "staff" | "guest"; created_at: string; confirmed_at: string | null; refunded_paise: number; tip_refunded_paise: number;
}
export interface Bill {
  id: string | null; status: "open" | "issued" | "paid"; invoice_number: string | null; lines: BillLine[];
  subtotal_paise: number; discount_paise: number; discount_reason: string; tax_paise: number; total_paise: number;
  issued_at: string | null; paid_at: string | null; paid_paise: number; held_paise: number; balance_paise: number; payments: Payment[];
  online?: boolean;
  reward_id?: string | null;
}
export interface Takings { by_method: Record<PayMethod, { amount_paise: number; tip_paise: number; count: number }>; sales_paise: number; tips_paise: number }
export interface TillShift extends Takings {
  id: string; opened_at: string; closed_at: string | null; opening_cash_paise: number; counted_cash_paise: number | null; note: string;
  expected_cash_paise: number; refunds_paise: number; discounts_paise: number; outstanding_paise: number; difference_paise?: number;
}
export interface Desk {
  tables: { id: string; opened_at: string; table_id: string; label: string; bill: Bill }[];
  shift: TillShift | null; closed?: TillShift; can: { pay: boolean; approve: boolean }; now: string;
}
export interface Receipt { table_label: string; restaurant: string; outlet: string; address: string | null; receipt_header: string | null; logo_url: string | null; bill: Bill }
export interface DailyReport extends Takings {
  day: string; timezone: string; bills: number; billed_paise: number; average_bill_paise: number; discounts_paise: number; refunds_paise: number;
  orders: number; visits: number; avg_prep_seconds: number | null; tasks: number; avg_ack_seconds: number | null; escalated: number;
  top_dishes: { name: string; qty: number; amount: number }[]; by_hour: { hour: number; amount_paise: number }[];
}
export type Level = "critical" | "attention" | "normal";
export interface OperatorLine { level: Level; text: string; source: string; link: string | null }
export interface Briefing { headline: string; lines: OperatorLine[]; generated_at: string; now: string }
export interface Timeline { events: { at: string; level: Level; text: string }[]; now: string }
export type TaskKind = "call_waiter" | "water" | "bill" | "serve" | "clean" | "other" | "greet";
export interface GuestState {
  restaurant: { name: string; primary_color: string; logo_url?: string | null };
  table: { label: string; section: string };
  orders: LiveOrder[];
  requests: { kind: TaskKind; status: "open" | "acked"; created_at: string }[];
  bill: Bill;
  member_linked?: boolean;
  now: string;
}
export interface LiveTask {
  id: string; table_id: string; table_label: string; session_id: string | null; order_id: string | null; kind: TaskKind;
  source: "guest" | "kitchen" | "staff" | "system" | "camera"; confidence: number | null; note: string; status: "open" | "acked"; escalation_level: number;
  created_at: string; acked_at: string | null; acked_by: string | null; acked_by_name: string; mine: boolean;
}
export type TableState = "free" | "seated" | "ordered" | "attention" | "cleaning";
export interface BoardTable extends DiningTable {
  state: TableState; level: number;
  /** What a camera currently sees at this table. Null when no camera covers it. An estimate, never the table's real state. */
  vision: null | { camera: string; state: "occupied" | "vacant" | "unknown"; guest_count: number; since: string | null; reason: string; looks_empty: boolean };
  session: null | { id: string; opened_at: string; orders: LiveOrder[]; bill: Bill };
}
export type Availability = "on_duty" | "on_break" | "off";
export interface Board {
  sections: { id: string; name: string }[]; tables: BoardTable[]; tasks: LiveTask[]; now: string;
  team?: { user_id: string; role: Role; availability: Availability; full_name: string }[]; my_availability?: Availability | null;
}
export interface KdsItem {
  id: string; name: string; diet: Diet; qty: number; modifiers: ChosenModifier[]; note: string; status: "queued" | "preparing" | "ready";
  station_name: string | null; prep_minutes: number; started_at: string | null; ready_at: string | null;
}
export interface KdsTicket {
  order_id: string; number: number; table_label: string; takeaway: boolean; contact_name: string | null; pickup_at: string | null;
  source: "guest" | "staff"; note: string; allergy_note: string; created_at: string;
  status: "new" | "preparing" | "ready"; prep_minutes: number; items: KdsItem[];
}
export interface Kds { stations: { id: string; name: string; open: number }[]; unassigned: number; open: number; tickets: KdsTicket[]; now: string }

export type CameraStatus = "off" | "waiting" | "offline" | "ok" | "degraded" | "frozen" | "dark" | "unreachable";
export type VisionModule = "occupancy" | "raised_hand";
export type Polygon = [number, number][];
export interface Camera {
  id: string; name: string; section_id: string | null; source_kind: "rtsp" | "fixture" | "connector"; network: "internet" | "onsite"; stream_label: string;
  connector_id: string | null; relay_status: string; stages: { s0_frames: number; s1_runs: number; s1_p95_ms: number | null } | null;
  enabled: boolean; modules: VisionModule[]; status: CameraStatus; health_detail: string; last_heartbeat_at: string | null; last_frame_at: string | null;
  fps: number | null; width: number | null; height: number | null; has_snapshot: boolean; snapshot_at: string | null; snapshot_requested_at: string | null;
  mapping_version: number; mapping_checked_at: string | null;
  zones: { table_id: string; polygon: Polygon }[];
  seen: { table_id: string; state: "occupied" | "vacant"; guest_count: number; confidence: number; observed_at: string }[];
}
export type FoundDevice = { host: string; vendor: "hikvision" | "dahua" | "generic"; model: string; name: string; recorder: boolean; rtsp_open: boolean; activated: boolean };
export type ConnectorRead = {
  id: string; host: string; status: "waiting" | "sent" | "done" | "failed" | "added"; error: string | null; created_at: string; can_add: boolean;
  result: { model: string; name: string; rtsp_open: boolean; cameras: { number: number; name: string; online: boolean; added: boolean }[] } | null;
};
export type SiteConnector = {
  id: string; name: string; version: string; platform: string; created_at: string; last_seen_at: string | null; online: boolean; paired: boolean;
  pair_expires_at: string | null; scanning: boolean; found: { devices: FoundDevice[]; networks: string[]; checked_every_address: boolean } | null;
  found_at: string | null; reads: ConnectorRead[]; downloads: { version: string | null; platforms: { id: string; label: string; size: number | null }[] };
};
export interface CamerasData {
  cameras: Camera[]; tables: { id: string; label: string; section_id: string; seats: number }[]; sections: { id: string; name: string }[];
  workers: { id: string; name: string; version: string; created_at: string; last_seen_at: string | null; online: boolean; cloud: boolean }[];
  connectors: SiteConnector[];
  cloud_ai: boolean;
  media: { live: boolean; publish_ready: boolean };
  recent: { id: string; kind: VisionModule; confidence: number; outcome: string; observed_at: string; state: string | null; table_label: string | null; camera: string }[];
  can_manage: boolean; fixtures_allowed: boolean; thresholds: { raised_hand: number; occupancy: number }; token?: string; publish_ready?: boolean; now: string;
}

export interface DomainRecord { type: "CNAME" | "TXT" | "A"; name: string; host: string; value: string; purpose: string }
export interface DomainCheck { ownership: "ok" | "missing"; routing: "ok" | "missing" | "wrong"; hints: string[] }
export interface DomainRow {
  id: string; hostname: string; kind: "default" | "former" | "custom"; mode: "cname" | "apex"; status: "pending" | "verified" | "active";
  verified_at: string | null; checked_at: string | null; check_detail: string | null; check: DomainCheck | null;
  records: DomainRecord[]; share_path: string | null;
}
export interface DomainsData {
  enabled: boolean; can_manage: boolean; max_custom: number; base_domain: string; slug: string; edge_hostname: string;
  bare_domains: boolean; renames_left: number; domains: DomainRow[];
}
export interface DnsSteps {
  restaurant: string; hostname: string; zone: string; mode: "cname" | "apex"; status: "pending" | "active";
  records: DomainRecord[]; check_detail: string | null; check: DomainCheck | null; checked_at: string | null;
}
export type TableAccess = "guest_starts" | "staff_opens";
export interface QrTable { id: string; label: string; seats: number; url: string }
export interface QrKit {
  restaurant: { name: string; primary_color: string; display_font: string; logo_url?: string | null }; host: string; menu_url: string;
  table_access: TableAccess; sections: { id: string; name: string; tables: QrTable[] }[];
}

export type StockUnit = "g" | "ml" | "pc";
export interface Ingredient { id: string; name: string; unit: StockUnit; on_hand: number; reorder_at: number; auto_sold_out: boolean; supplier_id: string | null; used_7d: number; wasted_7d: number; state: "ok" | "low" | "out" | "recount" }
export interface Supplier { id: string; name: string; phone: string; note: string }
export interface StockMovement { id: string; ingredient_id: string; ingredient: string; unit: StockUnit; kind: "purchase" | "usage" | "return" | "wastage" | "count"; delta: number; balance_after: number; note: string; cost_paise: number | null; created_at: string; by_name: string; supplier: string | null }
export interface InventoryData { can_manage: boolean; ingredients: Ingredient[]; recipes: Record<string, { ingredient_id: string; qty: number }[]>; dishes: { id: string; name: string; category: string; available: boolean; stock_out: boolean }[]; movements: StockMovement[]; suppliers: Supplier[] }

// --- Growth: members and takeaway ---
export interface GrowthSettings { members_enabled: boolean; join_offer: string; takeaway_enabled: boolean; takeaway_lead_minutes: number; name: string }
export interface MemberConfig { enabled: boolean; restaurant: string; join_offer: string; consent_wording: string; methods: ("staff" | "whatsapp")[]; signed_in: boolean }
export interface MemberVisit { id: string; kind: "dine_in" | "takeaway"; opened_at: string; paid_paise: number }
export interface Member {
  id: string; name: string; phone: string; birthday: string | null; anniversary: string | null; preferences: Record<string, string>;
  visit_count: number; first_visit_at: string | null; last_visit_at: string | null; created_at: string; marketing: boolean; visits: MemberVisit[];
}
export interface CustomerRow { id: string; name: string; phone: string; visit_count: number; last_visit_at: string | null; created_at: string; birthday: string | null; marketing: boolean; spend_paise: number }
export type Segment = "all" | "new" | "repeat" | "inactive" | "frequent" | "birthday" | "opted_in";
export interface CustomersData { customers: CustomerRow[]; counts: Record<Segment, number>; can_export: boolean; settings: GrowthSettings }
export interface CustomerDetail extends Member { consents: { granted: boolean; version: string; source: string; created_at: string }[] }
export type PickupState = "placed" | "accepted" | "ready" | "collected" | "cancelled";
export interface TakeawayOrder {
  id: string; pickup_code: string; pickup_at: string; pickup_state: PickupState; contact_name: string; contact_phone?: string; opened_at: string;
  accepted_at: string | null; ready_at: string | null; collected_at: string | null; cancel_reason: string | null; number: number | null;
  items: { name: string; qty: number; unit_price_paise: number; modifiers: ChosenModifier[]; status: string }[];
  bill: { id?: string | null; subtotal_paise: number; tax_paise: number; total_paise: number; paid_paise?: number; balance_paise?: number; status: string };
  restaurant?: { name: string; primary_color: string };
}
export interface TakeawayQueue { orders: TakeawayOrder[]; enabled: boolean; lead_minutes: number; now: string }
export interface TakeawayPage { enabled: boolean; restaurant: { name: string; primary_color: string }; lead_minutes: number; menu?: LiveMenu }

// --- Growth: offers and loyalty ---
export type RewardType = "free_item" | "fixed_amount" | "percent" | "buy_x_get_y" | "bonus_points";
export type Audience = "all" | "new" | "returning" | "inactive" | "birthday";
export type OrderMode = "both" | "dine_in" | "takeaway";
export interface OfferInput {
  title: string; description: string; reward_type: RewardType; item_id: string | null; qty: number; amount_paise: number | null; percent_bps: number | null;
  max_discount_paise: number | null; buy_qty: number | null; bonus_points: number | null; audience: Audience; modes: OrderMode; min_order_paise: number;
  starts_at: string | null; ends_at: string | null; claim_mode: "instant" | "next_visit"; valid_days: number; per_customer_limit: number; total_limit: number | null;
}
export interface Offer extends OfferInput {
  id: string; item_name: string | null; status: "draft" | "active" | "paused" | "expired" | "archived"; version: number; created_at: string;
  issued: number; redeemed: number; outstanding: number;
}
export interface OffersData { offers: Offer[]; menu: { id: string; name: string; price_paise: number; category: string }[]; loyalty_enabled: boolean }
export interface LoyaltyProgram { enabled: boolean; earn_mode: "spend" | "visit"; paise_per_point: number; points_per_visit: number; min_spend_paise: number; modes: OrderMode; expiry_days: number | null }
export interface RewardDefinition { id: string; title: string; reward_type: "free_item" | "fixed_amount"; item_id: string | null; item_name: string | null; qty: number; amount_paise: number | null; points_cost: number; active: boolean }
export interface LoyaltyData { program: LoyaltyProgram; rewards: RewardDefinition[]; stats: { given: number; used: number; members: number } }
export interface HeldReward {
  id: string; source: "offer" | "points"; title: string; points_cost: number; status: "available" | "reserved"; valid_from: string; valid_until: string; bill_id: string | null;
  terms: { reward_type: RewardType; item_name: string | null; qty: number; amount_paise: number | null; percent_bps: number | null; min_order_paise: number; modes: OrderMode };
}
export interface MemberRewards {
  program: LoyaltyProgram | null; points: number; rewards: HeldReward[];
  offers: { id: string; title: string; description: string; reward_type: RewardType; claim_mode: "instant" | "next_visit"; valid_days: number; min_order_paise: number; modes: OrderMode; ends_at: string | null }[];
  catalogue: { id: string; title: string; reward_type: string; item_name: string | null; qty: number; amount_paise: number | null; points_cost: number }[];
  history: { kind: string; points: number; reason: string; created_at: string }[];
}
export interface BillRewards { member: { name: string; points: number } | null; rewards: HeldReward[]; bill: Bill }

// --- Growth: referrals, feedback, messaging, dashboard ---
export interface Referral { enabled: boolean; code?: string; link?: string; joined?: number; qualified?: number }
export interface FeedbackRow { id: string; food: number; service: number; comment: string; complaint: boolean; created_at: string; resolved_at: string | null; resolution: string | null; kind: string; label: string; customer: string | null }
export interface FeedbackData { feedback: FeedbackRow[]; last_30: { food: number | null; service: number | null; n: number; open: number }; google_review_url: string | null }
export interface MsgTemplate { key: string; provider_name: string; language: string; body: string; purpose: "transactional" | "marketing"; approved: boolean }
export interface MsgDelivery { id: string; trigger: string; template_key: string; purpose: string; status: "queued" | "sent" | "delivered" | "read" | "failed" | "opted_out" | "skipped"; error: string | null; created_at: string; updated_at: string; customer: string; phone_end: string }
export interface Campaign { id: string; name: string; segment: string; status: string; scheduled_at: string | null; sent_at: string | null; audience_count: number | null; template_key: string; sent: number; delivered: number }
export interface MessagingData {
  channel: { provider: "none" | "test" | "meta"; status: string; display_number: string | null; phone_number_id: string | null; last_error: string | null; connected_at: string | null; has_token: boolean; verify_token: string | null; webhook_url: string };
  templates: MsgTemplate[]; automations: { trigger: string; enabled: boolean; offset_days: number }[]; deliveries: MsgDelivery[]; counts: Record<string, number>; campaigns: Campaign[]; queued: number;
}
export interface ReferralSettings { referral_enabled: boolean; referral_referrer_offer: string | null; referral_friend_offer: string | null; referral_min_order_paise: number; google_review_url: string | null }
export interface GrowthSummary {
  members: { total: number; new_30: number; repeat: number }; identified_visits_30: number; repeat_sales_paise_30: number;
  rewards_30: { issued: number; redeemed: number }; referrals_30: { joined: number; qualified: number }; messages_30: Record<string, number>; opt_outs_30: number;
  feedback_30: { food: number | null; service: number | null; open: number }; takeaway: { ready: number; orders_30: number }; since: string;
}
