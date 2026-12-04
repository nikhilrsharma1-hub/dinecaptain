"""DNS lookups for custom-domain checks. Small and replaceable, so tests never touch the network."""

import asyncio

import dns.asyncresolver
import dns.exception
import dns.resolver

TIMEOUT = 4.0
# Public resolvers, asked directly: the server's own resolver keeps a "doesn't exist" answer for up to an hour after
# a restaurant's first check, so a record they have just added would look missing long after it is live.
PUBLIC = ["1.1.1.1", "8.8.8.8", "9.9.9.9"]


def _resolver() -> dns.asyncresolver.Resolver:
    r = dns.asyncresolver.Resolver(configure=False)
    r.nameservers = list(PUBLIC)
    r.lifetime = TIMEOUT
    r.cache = None
    return r


async def txt(name: str) -> list[str]:
    """TXT values at a name. Empty when there are none, or the name doesn't exist."""
    try:
        answer = await _resolver().resolve(name, "TXT")
    except (dns.exception.DNSException, OSError):  # no such name, no answer, timeout, resolver unreachable
        return []
    return [b"".join(r.strings).decode("utf-8", "replace") for r in answer]


async def addresses(name: str) -> set[str]:
    """Every IPv4 and IPv6 address a name resolves to (following CNAMEs)."""

    async def one(kind: str) -> set[str]:
        try:
            return {r.address for r in await _resolver().resolve(name, kind)}
        except (dns.exception.DNSException, OSError):  # no such name, no answer, timeout, resolver unreachable
            return set()

    a, aaaa = await asyncio.gather(one("A"), one("AAAA"))
    return a | aaaa


async def cname(name: str) -> str | None:
    """The CNAME target at a name (without the trailing dot), or None."""
    try:
        answer = await _resolver().resolve(name, "CNAME")
    except (dns.exception.DNSException, OSError):  # no such name, no CNAME, timeout, resolver unreachable
        return None
    for r in answer:
        return str(r.target).rstrip(".").lower()
    return None
