import re
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

Role = Literal["owner", "manager", "captain", "waiter", "chef", "cashier", "cleaner"]
InviteRole = Literal["manager", "captain", "waiter", "chef", "cashier", "cleaner"]
RestaurantType = Literal["fine_dining", "casual_dining", "cafe", "qsr", "bar", "cloud_kitchen", "other"]
SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,38}[a-z0-9])$")
RESERVED_SLUGS = {
    "www", "app", "api", "admin", "mail", "static", "assets", "help", "support", "status", "dinecaptain", "demo",
    "edge", "staging", "dev", "test", "menu", "billing", "docs", "blog", "cdn", "ns1", "ns2", "smtp", "ftp",
}  # fmt: skip


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _email(v: str) -> str:
    return v.strip().lower()


class SignupIn(In):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)
    restaurant_name: str = Field(min_length=2, max_length=80)
    slug: str | None = Field(default=None, max_length=40)
    restaurant_type: RestaurantType | None = None
    accept_terms: bool

    _norm = field_validator("email")(lambda cls, v: _email(v))

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str | None) -> str | None:
        if v in (None, ""):
            return None
        v = v.lower()
        if not SLUG_RE.match(v):
            raise ValueError("Use 3–40 lowercase letters, numbers or hyphens.")
        if v in RESERVED_SLUGS:
            raise ValueError("This address is reserved.")
        return v

    @field_validator("accept_terms")
    @classmethod
    def _terms(cls, v: bool) -> bool:
        if not v:
            raise ValueError("Please accept the terms to continue.")
        return v


class LoginIn(In):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)
    _norm = field_validator("email")(lambda cls, v: _email(v))


class ForgotIn(In):
    email: EmailStr
    _norm = field_validator("email")(lambda cls, v: _email(v))


class ResetIn(In):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=1, max_length=200)


class ChangePasswordIn(In):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=1, max_length=200)


class BranchIn(In):
    outlet_id: uuid.UUID | None = None


class SwitchIn(In):
    tenant_id: uuid.UUID


class ProfileIn(In):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    language: Literal["en", "hi"] | None = None


class TenantPatch(In):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    restaurant_type: RestaurantType | None = None


class AddressIn(In):
    slug: str = Field(min_length=1, max_length=40)

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str) -> str:
        v = v.lower()
        if not SLUG_RE.match(v):
            raise ValueError("Use 3–40 lowercase letters, numbers or hyphens.")
        if v in RESERVED_SLUGS:
            raise ValueError("This address is reserved.")
        return v


class TableAccessIn(In):
    table_access: Literal["guest_starts", "staff_opens"]


class DomainIn(In):
    hostname: str = Field(min_length=1, max_length=260)


class LogoIn(In):
    type: Literal["image/png", "image/jpeg", "image/webp"]
    data: str = Field(min_length=8, max_length=360_000)  # base64 of at most 256 KB


class BrandingPatch(In):
    primary_color: str | None = None
    display_font: Literal["Plus Jakarta Sans", "Young Serif"] | None = None
    receipt_header: str | None = Field(default=None, max_length=200)
    show_endorsement: bool | None = None

    @field_validator("primary_color")
    @classmethod
    def _color(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.lower()
        if not re.fullmatch(r"#[0-9a-f]{6}", v):
            raise ValueError("Use a hex colour like #282c80.")
        return v


DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class OutletIn(In):
    name: str = Field(min_length=1, max_length=80)
    address: str | None = Field(default=None, max_length=300)
    timezone: str = Field(default="Asia/Kolkata", max_length=64)
    # {"mon": [["11:00", "15:30"], ["18:30", "23:00"]], ...}; a missing or empty day is closed. None = not set.
    hours: dict[str, list[tuple[str, str]]] | None = None

    @field_validator("hours")
    @classmethod
    def _hours(cls, v):
        if v is None:
            return v
        for day, spans in v.items():
            if day not in DAYS or len(spans) > 3:
                raise ValueError("Use mon to sun with at most three opening spans a day.")
            for a, b in spans:
                if (
                    not (re.fullmatch(r"[0-2]\d:[0-5]\d", a) and re.fullmatch(r"[0-2]\d:[0-5]\d", b))
                    or a > "24:00"
                    or b > "24:00"
                    or a == b
                ):
                    raise ValueError("Times look like 11:00 or 23:30.")
        return v


class CopyMenuIn(In):
    from_outlet_id: uuid.UUID


class OnboardingPatch(In):
    status: Literal["not_started", "in_progress", "done", "skipped"] | None = None
    data: dict | None = None


class InviteIn(In):
    email: EmailStr
    role: InviteRole
    _norm = field_validator("email")(lambda cls, v: _email(v))


class AcceptInviteIn(In):
    token: str = Field(min_length=20, max_length=200)
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    password: str = Field(min_length=1, max_length=200)


class MemberPatch(In):
    role: InviteRole | None = None
    status: Literal["active", "disabled"] | None = None


# ---------- phase 2: floor, menu, shifts ----------
class SectionIn(In):
    name: str = Field(min_length=1, max_length=60)


class TableBulkIn(In):
    section_id: uuid.UUID
    count: int = Field(ge=1, le=60)
    prefix: str = Field(default="T", max_length=6)
    start: int = Field(default=1, ge=0, le=999)
    seats: int = Field(default=4, ge=1, le=40)
    shape: Literal["square", "round", "rect"] = "square"


class TablePatch(In):
    label: str | None = Field(default=None, min_length=1, max_length=12)
    seats: int | None = Field(default=None, ge=1, le=40)
    shape: Literal["square", "round", "rect"] | None = None
    section_id: uuid.UUID | None = None
    rotation: int | None = Field(default=None, ge=0, le=359)
    active: bool | None = None


class TablePos(In):
    id: uuid.UUID
    x: int = Field(ge=0, le=1200)
    y: int = Field(ge=0, le=800)
    w: int = Field(ge=48, le=400)
    h: int = Field(ge=48, le=400)
    rotation: int = Field(default=0, ge=0, le=359)


class LayoutIn(In):
    tables: list[TablePos] = Field(max_length=300)


class StationIn(In):
    name: str = Field(min_length=1, max_length=40)


class CategoryIn(In):
    name: str = Field(min_length=1, max_length=60)


class ReorderIn(In):
    ids: list[uuid.UUID] = Field(max_length=500)


class ModifierOptionIn(In):
    name: str = Field(min_length=1, max_length=60)
    price_delta_paise: int = Field(default=0, ge=0, le=10_000_000)


class ModifierGroupIn(In):
    name: str = Field(min_length=1, max_length=60)
    min_select: int = Field(default=0, ge=0, le=20)
    max_select: int = Field(default=1, ge=1, le=20)
    options: list[ModifierOptionIn] = Field(min_length=1, max_length=30)

    @field_validator("max_select")
    @classmethod
    def _range(cls, v: int, info):
        if v < info.data.get("min_select", 0):
            raise ValueError("Maximum can't be less than the minimum.")
        return v


Diet = Literal["veg", "egg", "nonveg"]
ALLERGENS = {"gluten", "dairy", "nuts", "peanuts", "soy", "egg", "fish", "shellfish", "sesame", "mustard"}


class ItemIn(In):
    category_id: uuid.UUID
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=300)
    price_paise: int = Field(ge=0, le=100_000_000)
    tax_bps: int = Field(default=500, ge=0, le=2800)
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list, max_length=10)
    station_id: uuid.UUID | None = None
    prep_minutes: int = Field(default=15, ge=1, le=180)
    available: bool = True
    modifier_groups: list[ModifierGroupIn] = Field(default_factory=list, max_length=10)
    name_hi: str = Field(default="", max_length=80)  # optional Hindi name, shown to guests who choose Hindi
    description_hi: str = Field(default="", max_length=300)

    @field_validator("allergens")
    @classmethod
    def _allergens(cls, v: list[str]) -> list[str]:
        bad = [a for a in v if a not in ALLERGENS]
        if bad:
            raise ValueError(f"Unknown allergen: {bad[0]}")
        return sorted(set(v))


class AvailabilityIn(In):
    available: bool


class ImportRow(In):
    category: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=300)
    price_paise: int = Field(ge=0, le=100_000_000)
    diet: Diet = "veg"


class MenuImportIn(In):
    rows: list[ImportRow] = Field(min_length=1, max_length=500)


class ShiftIn(In):
    name: str = Field(min_length=1, max_length=40)
    start_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    days: list[int] = Field(min_length=1, max_length=7)

    @field_validator("days")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        if any(d < 0 or d > 6 for d in v):
            raise ValueError("Days are 0 (Monday) to 6 (Sunday).")
        return sorted(set(v))


class AssignmentIn(In):
    section_id: uuid.UUID
    duty: Literal["primary", "backup", "captain"]
    user_id: uuid.UUID | None


class AssignmentsIn(In):
    assignments: list[AssignmentIn] = Field(max_length=300)


# ---------- phase 3: live operations ----------


class GuestSessionIn(In):
    qr_token: str = Field(min_length=10, max_length=100)


class OrderLineIn(In):
    item_id: uuid.UUID
    qty: int = Field(ge=1, le=20)
    option_ids: list[uuid.UUID] = Field(default_factory=list, max_length=30)
    note: str = Field(default="", max_length=200)


class OrderIn(In):
    # Made up by the client once per order attempt, so a retry on a bad connection can't order twice.
    idempotency_key: str = Field(min_length=8, max_length=80)
    items: list[OrderLineIn] = Field(min_length=1, max_length=40)
    note: str = Field(default="", max_length=300)
    allergy_note: str = Field(default="", max_length=300)


class StaffOrderIn(OrderIn):
    table_id: uuid.UUID


class GuestRequestIn(In):
    kind: Literal["call_waiter", "water", "bill", "other"]
    note: str = Field(default="", max_length=200)


class CancelItemIn(In):
    reason: str = Field(min_length=2, max_length=120)


class AdvanceIn(In):
    to: Literal["preparing", "ready"]
    station_id: uuid.UUID | None = None


# ---------- phase 4: checkout ----------


class DiscountIn(In):
    kind: Literal["percent", "amount"]
    value: int = Field(ge=0, le=100_000_000)  # percent: basis points (1000 = 10%); amount: paise
    reason: str = Field(default="", max_length=200)

    @field_validator("value")
    @classmethod
    def _pct(cls, v: int, info):
        if info.data.get("kind") == "percent" and v > 10000:
            raise ValueError("A discount can't be more than 100%.")
        return v


class ReasonIn(In):
    reason: str = Field(min_length=2, max_length=200)


class CloseIn(In):
    reason: str = Field(default="", max_length=200)


class PaymentIn(In):
    method: Literal["cash", "upi", "card"]
    amount_paise: int = Field(gt=0, le=1_000_000_000)
    tip_paise: int = Field(default=0, ge=0, le=100_000_000)
    idempotency_key: str = Field(min_length=8, max_length=80)
    label: str = Field(default="", max_length=60)


class GuestPaymentIn(In):
    amount_paise: int = Field(gt=0, le=1_000_000_000)
    tip_paise: int = Field(default=0, ge=0, le=100_000_000)
    idempotency_key: str = Field(min_length=8, max_length=80)
    label: str = Field(default="", max_length=60)


class RefundIn(In):
    amount_paise: int = Field(ge=0, le=1_000_000_000)
    tip_paise: int = Field(default=0, ge=0, le=100_000_000)
    reason: str = Field(min_length=2, max_length=200)


class ShiftOpenIn(In):
    opening_cash_paise: int = Field(ge=0, le=1_000_000_000)


class ShiftCloseIn(In):
    counted_cash_paise: int = Field(ge=0, le=1_000_000_000)
    note: str = Field(default="", max_length=300)


class SandboxOutcomeIn(In):
    outcome: Literal["success", "failure"]


class AskIn(In):
    question: Literal["attention", "sales", "waiting", "kitchen", "team", "bookings", "duty", "incidents"]


# ---------- phase 5: cameras ----------

Module = Literal["occupancy", "raised_hand"]


class CameraIn(In):
    name: str = Field(min_length=1, max_length=60)
    section_id: uuid.UUID | None = None
    source_kind: Literal["rtsp", "fixture", "connector"] = "rtsp"
    network: Literal["internet", "onsite"] = "onsite"
    stream_url: str = Field(min_length=3, max_length=500)
    connector_id: uuid.UUID | None = None  # for source_kind "connector": the site connector that relays it
    modules: list[Module] = Field(default_factory=lambda: ["occupancy", "raised_hand"], max_length=2)


class CameraPatch(In):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    section_id: uuid.UUID | None = None
    network: Literal["internet", "onsite"] | None = None
    # Leave out to keep the stored address. It is never sent back, so it can't be edited in place.
    stream_url: str | None = Field(default=None, min_length=3, max_length=500)
    enabled: bool | None = None
    modules: list[Module] | None = Field(default=None, max_length=2)


class ZoneIn(In):
    table_id: uuid.UUID
    # Corners as fractions of the picture, in drawing order.
    polygon: list[tuple[float, float]] = Field(min_length=3, max_length=12)

    @field_validator("polygon")
    @classmethod
    def _inside(cls, v):
        if any(not (0 <= x <= 1 and 0 <= y <= 1) for x, y in v):
            raise ValueError("Every corner must be inside the picture.")
        area = abs(sum(v[i][0] * v[(i + 1) % len(v)][1] - v[(i + 1) % len(v)][0] * v[i][1] for i in range(len(v)))) / 2
        if area < 0.002:
            raise ValueError("This area is too small to be a table.")
        return [(round(x, 4), round(y, 4)) for x, y in v]


class ZonesIn(In):
    zones: list[ZoneIn] = Field(max_length=60)


class WorkerIn(In):
    name: str = Field(min_length=1, max_length=60)


class StageStats(In):
    """The S0 -> S1 ladder on one camera: frames S0 looked at, model runs, model speed."""

    s0_frames: int = Field(ge=0)
    s1_runs: int = Field(ge=0)
    s1_p95_ms: float | None = Field(default=None, ge=0)


class CameraBeat(In):
    id: uuid.UUID
    health: Literal["ok", "degraded", "frozen", "dark", "unreachable"]
    detail: str = Field(default="", max_length=200)
    last_frame_at: datetime | None = None
    fps: float | None = Field(default=None, ge=0, le=240)
    width: int | None = Field(default=None, ge=1, le=10000)
    height: int | None = Field(default=None, ge=1, le=10000)
    stages: StageStats | None = None


class HeartbeatIn(In):
    version: str = Field(default="", max_length=40)
    cameras: list[CameraBeat] = Field(default_factory=list, max_length=64)


class ObservationIn(In):
    idempotency_key: str = Field(min_length=8, max_length=80)
    camera_id: uuid.UUID
    table_id: uuid.UUID
    kind: Module
    confidence: float = Field(ge=0, le=1)
    observed_at: datetime
    mapping_version: int = Field(ge=1)
    model: str = Field(default="", max_length=60)
    # occupancy only
    state: Literal["occupied", "vacant"] | None = None
    guest_count: int = Field(default=0, ge=0, le=50)

    @field_validator("observed_at")
    @classmethod
    def _aware(cls, v: datetime):
        if v.tzinfo is None:
            raise ValueError("Include a timezone.")
        return v

    @model_validator(mode="after")
    def _shape(self):
        if self.kind == "occupancy" and self.state is None:
            raise ValueError("An occupancy report needs a state.")
        return self


class ObservationsIn(In):
    events: list[ObservationIn] = Field(min_length=1, max_length=100)


class SnapshotIn(In):
    jpeg_b64: str = Field(min_length=100, max_length=540_000)


# ---------- inventory ----------
Qty = Annotated[Decimal, Field(gt=0, le=10_000_000, max_digits=12, decimal_places=3)]


class IngredientIn(In):
    name: str = Field(min_length=1, max_length=80)
    unit: Literal["g", "ml", "pc"]
    reorder_at: Decimal = Field(default=Decimal(0), ge=0, le=10_000_000, max_digits=12, decimal_places=3)
    auto_sold_out: bool = True
    supplier_id: uuid.UUID | None = None
    # Stock on the shelf today, recorded as the first count.
    opening: Decimal = Field(default=Decimal(0), ge=0, le=10_000_000, max_digits=12, decimal_places=3)


class IngredientPatch(In):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    reorder_at: Decimal | None = Field(default=None, ge=0, le=10_000_000, max_digits=12, decimal_places=3)
    auto_sold_out: bool | None = None
    supplier_id: uuid.UUID | None = None
    clear_supplier: bool = False


class StockMoveIn(In):
    # purchase: stock arrived. wastage: spoiled, spilled or thrown away. count: what is actually on the shelf now.
    kind: Literal["purchase", "wastage", "count"]
    qty: Decimal = Field(ge=0, le=10_000_000, max_digits=12, decimal_places=3)
    note: str = Field(default="", max_length=200)
    supplier_id: uuid.UUID | None = None
    cost_paise: int | None = Field(default=None, ge=0, le=10_000_000_00)


class RecipeLineIn(In):
    ingredient_id: uuid.UUID
    qty: Qty


class RecipeIn(In):
    lines: list[RecipeLineIn] = Field(max_length=40)


class SupplierIn(In):
    name: str = Field(min_length=1, max_length=80)
    phone: str = Field(default="", max_length=30)
    note: str = Field(default="", max_length=200)


# --- Growth: members and takeaway ------------------------------------------------------------------------------

PHONE_RE = re.compile(r"^\+[1-9][0-9]{7,14}$")
MMDD_RE = re.compile(r"^(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$")
# Shown next to the opt-in box. A change of wording needs a new version, so each consent records what was agreed.
CONSENT_WORDING = "Send me offers and news from this restaurant on WhatsApp. I can stop them at any time."
CONSENT_VERSION = "wa-1"


def phone_e164(v: str) -> str:
    """+91 98765 43210, 098765 43210 or 9876543210 -> +919876543210. Other countries need the + and code."""
    s = re.sub(r"[\s().-]", "", v or "")
    if s.startswith("00"):
        s = "+" + s[2:]
    if re.fullmatch(r"0?[6-9][0-9]{9}", s):  # an Indian mobile without the country code
        s = "+91" + s[-10:]
    if not PHONE_RE.match(s):
        raise ValueError("Enter a mobile number, like 98765 43210 or +44 7700 900123.")
    return s


def _mmdd(v: str | None) -> str | None:
    if v in (None, ""):
        return None
    if not MMDD_RE.match(v):
        raise ValueError("Use month and day, like 08-24.")
    return v


class MemberJoinIn(In):
    name: str = Field(min_length=1, max_length=80)
    phone: str = Field(min_length=6, max_length=30)
    birthday: str | None = None
    marketing: bool = False  # separate from joining; unticked by default
    referral_code: str | None = Field(default=None, max_length=10, pattern=r"^[A-Za-z0-9]{6,10}$")

    _p = field_validator("phone")(lambda cls, v: phone_e164(v))
    _b = field_validator("birthday")(lambda cls, v: _mmdd(v))


class MemberConfirmIn(In):
    phone: str = Field(min_length=6, max_length=30)
    code: str = Field(pattern=r"^[0-9]{6}$")

    _p = field_validator("phone")(lambda cls, v: phone_e164(v))


class CustomerPatch(In):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    birthday: str | None = None
    anniversary: str | None = None
    preferences: dict[str, Annotated[str, Field(max_length=200)]] | None = Field(default=None, max_length=10)
    marketing: bool | None = None

    _b = field_validator("birthday", "anniversary")(lambda cls, v: _mmdd(v))


class TakeawayOrderIn(OrderIn):
    name: str = Field(min_length=1, max_length=80)
    phone: str = Field(min_length=6, max_length=30)
    pickup_at: datetime | None = None  # None: as soon as it's ready

    _p = field_validator("phone")(lambda cls, v: phone_e164(v))


class PickupIn(In):
    code: str | None = Field(default=None, pattern=r"^[0-9]{4}$")  # what the customer says at the counter


class CancelTakeawayIn(In):
    reason: str = Field(min_length=2, max_length=200)


class GrowthSettingsIn(In):
    members_enabled: bool | None = None
    join_offer: str | None = Field(default=None, max_length=120)
    takeaway_enabled: bool | None = None
    takeaway_lead_minutes: int | None = Field(default=None, ge=5, le=180)


# --- Growth: offers and loyalty --------------------------------------------------------------------------------

RewardType = Literal["free_item", "fixed_amount", "percent", "buy_x_get_y", "bonus_points"]


class OfferIn(In):
    title: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=300)
    reward_type: RewardType
    item_id: uuid.UUID | None = None
    qty: int = Field(default=1, ge=1, le=10)
    amount_paise: int | None = Field(default=None, gt=0, le=10_000_000)
    percent_bps: int | None = Field(default=None, ge=100, le=10000)
    max_discount_paise: int | None = Field(default=None, gt=0, le=10_000_000)
    buy_qty: int | None = Field(default=None, ge=1, le=10)
    bonus_points: int | None = Field(default=None, ge=1, le=100000)
    audience: Literal["all", "new", "returning", "inactive", "birthday"] = "all"
    modes: Literal["both", "dine_in", "takeaway"] = "both"
    min_order_paise: int = Field(default=0, ge=0, le=10_000_000)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    claim_mode: Literal["instant", "next_visit"] = "instant"
    valid_days: int = Field(default=30, ge=1, le=365)
    per_customer_limit: int = Field(default=1, ge=1, le=100)
    total_limit: int | None = Field(default=None, ge=1, le=1_000_000)


class LoyaltyProgramIn(In):
    enabled: bool
    earn_mode: Literal["spend", "visit"] = "spend"
    paise_per_point: int = Field(default=1000, ge=100, le=1_000_000)
    points_per_visit: int = Field(default=10, ge=1, le=10000)
    min_spend_paise: int = Field(default=0, ge=0, le=10_000_000)
    modes: Literal["both", "dine_in", "takeaway"] = "both"
    expiry_days: int | None = Field(default=None, ge=30, le=1095)


class RewardDefinitionIn(In):
    title: str = Field(min_length=2, max_length=80)
    reward_type: Literal["free_item", "fixed_amount"]
    item_id: uuid.UUID | None = None
    qty: int = Field(default=1, ge=1, le=10)
    amount_paise: int | None = Field(default=None, gt=0, le=10_000_000)
    points_cost: int = Field(ge=1, le=1_000_000)


class ActiveIn(In):
    active: bool


class PointsAdjustIn(In):
    points: int = Field(ge=-100000, le=100000)
    reason: str = Field(min_length=2, max_length=200)


class ApplyRewardIn(In):
    reward_id: uuid.UUID


# --- Growth: referrals, feedback, messaging --------------------------------------------------------------------


class ReferralSettingsIn(In):
    referral_enabled: bool
    referral_referrer_offer: uuid.UUID | None = None
    referral_friend_offer: uuid.UUID | None = None
    referral_min_order_paise: int = Field(default=0, ge=0, le=10_000_000)


class ReviewLinkIn(In):
    google_review_url: str | None = Field(default=None, max_length=500, pattern=r"^https://")


class FeedbackIn(In):
    food: int = Field(ge=1, le=5)
    service: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=1000)


class ResolveIn(In):
    resolution: str = Field(min_length=2, max_length=500)


class ChannelIn(In):
    provider: Literal["none", "test", "meta"]
    display_number: str | None = Field(default=None, max_length=30)
    phone_number_id: str | None = Field(default=None, max_length=40, pattern=r"^[0-9]+$")
    access_token: str | None = Field(default=None, max_length=1000)
    app_secret: str | None = Field(default=None, max_length=200)


class TemplateIn(In):
    provider_name: str = Field(min_length=1, max_length=512, pattern=r"^[a-z0-9_]+$")
    language: str = Field(default="en", min_length=2, max_length=10)
    body: str = Field(min_length=1, max_length=1024)
    approved: bool = False


class AutomationIn(In):
    enabled: bool
    offset_days: int = Field(default=0, ge=0, le=60)


class CampaignIn(In):
    name: str = Field(min_length=2, max_length=80)
    template_key: str = Field(min_length=2, max_length=40)
    segment: str = Field(min_length=2, max_length=20)
    scheduled_at: datetime | None = None


class TestMessageIn(In):
    phone: str = Field(min_length=6, max_length=30)

    _p = field_validator("phone")(lambda cls, v: phone_e164(v))


class ConnectorIn(In):
    name: str = Field(min_length=1, max_length=60)


class ConnectorCameraBeat(In):
    id: uuid.UUID
    status: Literal["relaying", "connecting", "failed"]
    detail: str = Field(default="", max_length=200)


class FoundDevice(BaseModel):
    """One device the connector found on its own network. Extra fields from newer connectors are ignored."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)
    host: str = Field(max_length=15)
    vendor: Literal["hikvision", "dahua", "generic"] = "generic"
    model: str = Field(default="", max_length=100)
    name: str = Field(default="", max_length=100)
    http_port: int = Field(default=80, ge=1, le=65535)
    onvif_path: str = Field(default="", max_length=100)
    recorder: bool = False
    activated: bool = True
    found_by: str = Field(default="", max_length=20)
    rtsp_open: bool = False

    @field_validator("host")
    @classmethod
    def _private(cls, v: str) -> str:
        import ipaddress

        ip = ipaddress.ip_address(v)
        if ip.version != 4 or not ip.is_private or ip.is_loopback or ip.is_link_local:
            raise ValueError("a private address on the restaurant's network")
        return str(ip)


class Found(BaseModel):
    model_config = ConfigDict(extra="ignore")
    networks: list[str] = Field(default_factory=list, max_length=4)
    devices: list[FoundDevice] = Field(default_factory=list, max_length=128)
    checked_every_address: bool = False
    at: float | None = None


class JobResult(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: uuid.UUID
    ok: bool = False
    error: str = Field(default="", max_length=300)
    result: dict | None = None


class ConnectorBeatIn(In):
    version: str = Field(default="", max_length=40)
    platform: str = Field(default="", max_length=60)
    cameras: list[ConnectorCameraBeat] = Field(default_factory=list, max_length=64)
    found: Found | None = None
    results: list[JobResult] = Field(default_factory=list, max_length=20)
    scanning: bool = False


class ReadDeviceIn(In):
    host: str = Field(max_length=15)
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class AddFoundCamera(In):
    number: int = Field(ge=1, le=256)
    name: str = Field(min_length=1, max_length=60)
    section_id: uuid.UUID | None = None


class ConnectorCameraIn(In):
    number: int = Field(ge=1, le=256)
    name: str = Field(min_length=1, max_length=60)
    stream: str = Field(min_length=8, max_length=300)


class ConnectorAddIn(In):
    """Cameras the owner ticked on the connector's own page, with the device login typed there."""

    host: str = Field(max_length=15)
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    cameras: list[ConnectorCameraIn] = Field(min_length=1, max_length=32)


class AddFoundIn(In):
    job_id: uuid.UUID
    cameras: list[AddFoundCamera] = Field(min_length=1, max_length=32)


# --- Reception: bookings and the waiting list ---------------------------------------------------------------------


def _phone(v: str | None) -> str | None:
    if v is None:
        return None
    v = re.sub(r"[\s()-]", "", v)
    if not v:
        return None
    if not re.fullmatch(r"\+?[0-9]{6,15}", v):
        raise ValueError("Enter a phone number with digits only, e.g. +91 98765 43210.")
    return v


class BookingIn(In):
    name: str = Field(min_length=1, max_length=80)
    phone: str | None = Field(default=None, max_length=24)
    party_size: int = Field(ge=1, le=60)
    starts_at: datetime
    duration_minutes: int = Field(default=90, ge=15, le=480)
    table_id: uuid.UUID | None = None
    notes: str = Field(default="", max_length=300)

    @field_validator("phone")
    @classmethod
    def _ph(cls, v: str | None) -> str | None:
        return _phone(v)

    @field_validator("starts_at")
    @classmethod
    def _aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("Send the time with its time zone.")
        return v


class WaitlistIn(In):
    name: str = Field(min_length=1, max_length=80)
    phone: str | None = Field(default=None, max_length=24)
    party_size: int = Field(ge=1, le=60)
    quote_minutes: int | None = Field(default=None, ge=0, le=240)
    notes: str = Field(default="", max_length=300)

    @field_validator("phone")
    @classmethod
    def _ph(cls, v: str | None) -> str | None:
        return _phone(v)


class ReservationPatch(In):
    status: Literal["booked", "waiting", "notified", "cancelled", "no_show"] | None = None
    name: str | None = Field(default=None, min_length=1, max_length=80)
    phone: str | None = Field(default=None, max_length=24)
    party_size: int | None = Field(default=None, ge=1, le=60)
    starts_at: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=15, le=480)
    quote_minutes: int | None = Field(default=None, ge=0, le=240)
    table_id: uuid.UUID | None = None
    clear_table: bool = False
    notes: str | None = Field(default=None, max_length=300)

    @field_validator("phone")
    @classmethod
    def _ph(cls, v: str | None) -> str | None:
        return _phone(v)


class SeatIn(In):
    table_id: uuid.UUID
    table_ready: bool = False  # the host checked a table still marked for clearing


class PushKeys(In):
    p256dh: str = Field(min_length=80, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    auth: str = Field(min_length=16, max_length=30, pattern=r"^[A-Za-z0-9_-]+$")


class PushSubIn(In):
    endpoint: str = Field(min_length=20, max_length=1000)
    keys: PushKeys
    user_agent: str = Field(default="", max_length=200)
    expirationTime: int | None = None  # noqa: N815 - the browser's own field name


class PushUnsubIn(In):
    endpoint: str = Field(min_length=20, max_length=1000)


class StaffAvailabilityIn(In):
    availability: Literal["on_duty", "on_break", "off"]


class ReassignIn(In):
    user_id: uuid.UUID


class ServiceRulesIn(In):
    escalate: list[int] = Field(min_length=3, max_length=3)  # seconds: remind, backup, captain
    late_food_minutes: int = Field(ge=1, le=60)
    clear_hold_minutes: int = Field(default=10, ge=0, le=60)  # 0 = guests may sit at a table before it is marked cleared

    @model_validator(mode="after")
    def _order(self):
        a, b, c = self.escalate
        if not (10 <= a < b < c <= 1800):
            raise ValueError("Each step must come after the one before, between 10 seconds and 30 minutes.")
        return self


class PublicBookingIn(In):
    host: str = Field(max_length=253)
    name: str = Field(min_length=1, max_length=80)
    phone: str = Field(min_length=6, max_length=24)
    party_size: int = Field(ge=1, le=20)
    starts_at: datetime
    notes: str = Field(default="", max_length=300)

    @field_validator("phone")
    @classmethod
    def _ph(cls, v: str) -> str:
        out = _phone(v)
        if not out:
            raise ValueError("Enter your phone number so the restaurant can reach you.")
        return out

    @field_validator("starts_at")
    @classmethod
    def _aware(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("Send the time with its time zone.")
        return v


class OnlineBookingIn(In):
    enabled: bool


class IncidentIn(In):
    kind: Literal["complaint", "safety", "equipment", "staff", "hygiene", "other"]
    severity: Literal["low", "normal", "high"] = "normal"
    title: str = Field(min_length=3, max_length=120)
    details: str = Field(default="", max_length=2000)
    table_id: uuid.UUID | None = None


class IncidentResolveIn(In):
    resolution: str = Field(min_length=3, max_length=1000)


class FeaturesIn(In):
    features: dict[str, bool]

    @field_validator("features")
    @classmethod
    def _known(cls, v: dict[str, bool]) -> dict[str, bool]:
        from .features import FEATURES

        bad = [k for k in v if k not in FEATURES]
        if bad:
            raise ValueError(f"Unknown feature: {bad[0]}")
        return v


class CloseRestaurantIn(In):
    confirm_name: str = Field(min_length=1, max_length=80)
    reason: str = Field(default="", max_length=300)


class PairIn(In):
    code: str = Field(min_length=8, max_length=12)
