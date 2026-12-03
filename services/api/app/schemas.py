import re
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

Role = Literal["owner", "manager", "captain", "waiter", "chef", "cashier", "cleaner"]
InviteRole = Literal["manager", "captain", "waiter", "chef", "cashier", "cleaner"]
RestaurantType = Literal["fine_dining", "casual_dining", "cafe", "qsr", "bar", "cloud_kitchen", "other"]
SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,38}[a-z0-9])$")
RESERVED_SLUGS = {"www", "app", "api", "admin", "mail", "static", "assets", "help", "support", "status", "dinecaptain", "demo"}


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


class SwitchIn(In):
    tenant_id: uuid.UUID


class ProfileIn(In):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    language: Literal["en", "hi"] | None = None


class TenantPatch(In):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    restaurant_type: RestaurantType | None = None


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


class OutletIn(In):
    name: str = Field(min_length=1, max_length=80)
    address: str | None = Field(default=None, max_length=300)
    timezone: str = Field(default="Asia/Kolkata", max_length=64)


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
