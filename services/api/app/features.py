"""Which parts of DineCaptain a restaurant uses, defaulted from its type and changeable by the owner."""

FEATURES = ("tables", "reception", "takeaway", "kitchen", "cameras", "loyalty", "inventory", "branches")

# What a new restaurant of each type starts with. Everything not listed is on.
DEFAULT_OFF: dict[str, tuple[str, ...]] = {
    "cloud_kitchen": ("tables", "reception", "cameras"),
    "qsr": ("reception",),
    "cafe": ("reception",),
    "bar": (),
    "fine_dining": ("takeaway",),
    "casual_dining": (),
    "other": (),
}


def defaults(restaurant_type: str | None) -> dict[str, bool]:
    off = DEFAULT_OFF.get(restaurant_type or "other", ())
    return {f: f not in off for f in FEATURES}


def effective(restaurant_type: str | None, stored: dict | None) -> dict[str, bool]:
    return defaults(restaurant_type) | {k: bool(v) for k, v in (stored or {}).items() if k in FEATURES}
