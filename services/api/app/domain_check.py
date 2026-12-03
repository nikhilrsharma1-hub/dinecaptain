"""Connecting a restaurant's own domain: the records to add, and a plain-words diagnosis of what DNS shows.

Two ways to connect:
- a subdomain (order.myrestaurant.in) by CNAME to the platform's edge hostname;
- a bare domain (myrestaurant.in) by A records to the platform's IPv4 addresses (a CNAME isn't allowed there).
Either way a TXT record proves the restaurant controls the domain.

DNS panels (GoDaddy, Hostinger, Cloudflare...) mostly want the name relative to the domain ("order", "@"), so
every record carries both the full name and the short one. Finding the domain from a hostname needs the
public suffix; a short built-in list covers the common multi-part ones (co.in, co.uk...).
"""

import ipaddress

from . import dns
from .config import get_settings

TXT_PREFIX = "_dc-verify"

MULTI_PART_SUFFIXES = {
    "co.in", "net.in", "org.in", "firm.in", "gen.in", "ind.in", "ac.in", "edu.in", "res.in", "gov.in",
    "co.uk", "org.uk", "me.uk", "ltd.uk", "plc.uk", "com.au", "net.au", "org.au", "co.nz", "net.nz", "org.nz",
    "com.sg", "com.my", "co.za", "com.br", "co.jp", "com.cn", "com.hk", "co.id", "com.ph", "com.pk", "com.bd",
    "com.np", "com.lk", "co.ae", "com.sa", "com.qa", "com.kw", "com.om", "com.bh", "com.tr", "com.mx", "com.ar",
}  # fmt: skip

# Cloudflare's published ranges. A hostname resolving here has Cloudflare's proxy ("orange cloud") switched on,
# which hides the real target, so HTTPS for the restaurant can't be set up until it is set to "DNS only".
CLOUDFLARE = [
    ipaddress.ip_network(n)
    for n in (
        "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18", "108.162.192.0/18",
        "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
        "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22", "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32",
        "2405:b500::/32", "2405:8100::/32", "2a06:98c0::/29", "2c0f:f248::/32",
    )
]  # fmt: skip


def zone_of(host: str) -> str:
    """The registered domain a hostname belongs to: order.myrestaurant.co.in -> myrestaurant.co.in."""
    labels = host.split(".")
    n = 3 if len(labels) >= 3 and ".".join(labels[-2:]) in MULTI_PART_SUFFIXES else 2
    return ".".join(labels[-n:])


def is_apex(host: str) -> bool:
    return host == zone_of(host)


def relative(name: str, zone: str) -> str:
    """The name as most DNS panels want it: '@' for the domain itself, otherwise without the domain."""
    if name == zone:
        return "@"
    return name[: -(len(zone) + 1)] if name.endswith("." + zone) else name


def edge_ipv4() -> list[str]:
    return [ip for ip in get_settings().edge_ips if ipaddress.ip_address(ip).version == 4]


def records(hostname: str, mode: str, token: str) -> list[dict]:
    """What the restaurant (or their web person) has to add, in the order to add it."""
    s = get_settings()
    zone = zone_of(hostname)
    txt_name = f"{TXT_PREFIX}.{hostname}"
    out: list[dict] = []
    if mode == "apex":
        for ip in edge_ipv4():
            out.append({"type": "A", "name": hostname, "host": "@", "value": ip, "purpose": "Sends visitors to DineCaptain."})
    else:
        out.append(
            {
                "type": "CNAME",
                "name": hostname,
                "host": relative(hostname, zone),
                "value": s.edge_hostname,
                "purpose": "Sends visitors to DineCaptain.",
            }
        )
    out.append(
        {
            "type": "TXT",
            "name": txt_name,
            "host": relative(txt_name, zone),
            "value": f"dc-verify={token}",
            "purpose": "Proves the domain is yours.",
        }
    )
    return out


def _cloudflare(addrs: set[str]) -> bool:
    out = False
    for a in addrs:
        try:
            ip = ipaddress.ip_address(a)
        except ValueError:
            continue
        out = out or any(ip in n for n in CLOUDFLARE)
    return out


async def diagnose(hostname: str, mode: str, token: str) -> dict:
    """Look the domain up and explain what is right and what is missing.

    Returns {"ownership": "ok"|"missing", "routing": "ok"|"missing"|"wrong", "hints": [..], "live": bool, "detail": str|None}.
    """
    s = get_settings()
    zone = zone_of(hostname)
    want = f"dc-verify={token}"
    txt_name = f"{TXT_PREFIX}.{hostname}"
    hints: list[str] = []

    found = [v.strip().strip('"') for v in await dns.txt(txt_name)]
    owned = want in found
    if not owned:
        if found:
            hints.append(f"There is a TXT record at {relative(txt_name, zone)}, but its value isn't {want}. Copy the value again exactly.")
        elif want in [v.strip().strip('"') for v in await dns.txt(f"{txt_name}.{zone}")]:
            hints.append(
                f"The TXT record was added as {relative(txt_name, zone)}.{zone}: the panel added your domain a second time. "
                f"Type only {relative(txt_name, zone)} in the name field."
            )
        elif want in [v.strip().strip('"') for v in await dns.txt(hostname)]:
            hints.append(f"The TXT value is on {relative(hostname, zone)}. Move it to the name {relative(txt_name, zone)}.")

    points = await dns.addresses(hostname)
    edge = set(s.edge_ips) or await dns.addresses(s.edge_hostname)
    routing = "ok"
    if mode == "apex":
        v4 = set(edge_ipv4())
        if not points:
            routing = "missing"
        elif _cloudflare(points):
            routing = "wrong"
            hints.append("Cloudflare's proxy is on for this domain. Set the A record to “DNS only” (grey cloud).")
        elif not points & v4:
            routing = "wrong"
            hints.append(f"The domain points to {', '.join(sorted(points))}. Change the A record for @ to {', '.join(sorted(v4))}.")
        elif points - edge:
            routing = "wrong"
            extra = ", ".join(sorted(points - edge))
            hints.append(f"The domain also points to {extra}. Delete the other A or AAAA records for @ (often a parking page).")
    else:
        target = None if (points and edge and points <= edge) else await dns.cname(hostname)
        if points and edge and points <= edge:
            routing = "ok"
        elif not points and target is None:
            routing = "missing"
        elif _cloudflare(points):
            routing = "wrong"
            hints.append("Cloudflare's proxy is on for this name. Set the CNAME record to “DNS only” (grey cloud).")
        elif target is not None and target != s.edge_hostname.lower():
            routing = "wrong"
            hints.append(f"The CNAME for {relative(hostname, zone)} points to {target}. Change it to {s.edge_hostname}.")
        elif target is None:
            routing = "wrong"
            hints.append(
                f"{relative(hostname, zone)} has an A record ({', '.join(sorted(points))}) instead of a CNAME. "
                f"Delete it and add the CNAME to {s.edge_hostname}."
            )
        else:
            routing = "wrong"  # the CNAME is right but resolves elsewhere: usually an old record still cached

    live = owned and routing == "ok"
    if live:
        detail = None
    elif not owned and routing != "ok":
        what = "A record" if mode == "apex" else "CNAME"
        detail = f"Neither the {what} nor the TXT record shows yet. DNS changes usually show within minutes, sometimes up to an hour."
    elif not owned:
        detail = "Visitors are reaching DineCaptain. The TXT record that proves the domain is yours isn't there yet."
    elif routing == "missing":
        what = "A record" if mode == "apex" else "CNAME record"
        detail = f"The TXT record is right. The {what} isn't there yet."
    else:
        detail = "The TXT record is right, but the domain points somewhere other than DineCaptain."
    return {"ownership": "ok" if owned else "missing", "routing": routing, "hints": hints, "live": live, "detail": detail}
