"""Custom domains: ownership has to be proven in DNS before a hostname goes live or gets a certificate."""

import pytest

from app import dns
from app.config import Settings, get_settings
from app.routers.domains import normalise

from .conftest import signup, uniq


@pytest.fixture
def zone(monkeypatch):
    """A pretend DNS: {name: [txt values]}, {name: {addresses}} and {name: cname target}."""
    records = {"txt": {}, "a": {"edge.dc.test": {"203.0.113.10"}}, "cname": {}}

    async def txt(name):
        return records["txt"].get(name, [])

    async def addresses(name):
        return set(records["a"].get(name, set()))

    monkeypatch.setattr(dns, "txt", txt)

    async def cname(name):
        return records["cname"].get(name)

    monkeypatch.setattr(dns, "addresses", addresses)
    monkeypatch.setattr(dns, "cname", cname)
    monkeypatch.setattr(get_settings(), "edge_hostname", "edge.dc.test")
    return records


def custom(payload):
    return [d for d in payload["domains"] if d["kind"] == "custom"]


async def live(client, host) -> int:
    return (await client.get("/api/internal/tls-ask", params={"domain": host})).status_code


async def test_domain_goes_live_only_with_both_records(client, new_client, zone):
    me = await signup(client)
    host = f"order.{uniq('r')}.in"
    r = await client.post("/api/v1/domains", json={"hostname": f"  https://{host.upper()}/menu "})
    assert r.status_code == 201, r.text
    d = custom(r.json())[0]
    assert d["hostname"] == host and d["status"] == "pending"
    cname, txt = d["records"]
    assert cname == {"type": "CNAME", "name": host, "host": "order", "value": "edge.dc.test", "purpose": cname["purpose"]}
    assert txt["name"] == f"_dc-verify.{host}" and txt["host"] == "_dc-verify.order" and txt["value"].startswith("dc-verify=")
    assert d["mode"] == "cname" and d["share_path"].startswith("/dns-steps/")
    assert await live(client, host) == 403

    # Nothing in DNS yet.
    d = custom((await client.post(f"/api/v1/domains/{d['id']}/verify")).json())[0]
    assert d["status"] == "pending" and "TXT record" in d["check_detail"]
    # Ownership proven, but the domain still points elsewhere: not live.
    zone["txt"][txt["name"]] = [txt["value"]]
    zone["a"][host] = {"198.51.100.7"}
    d = custom((await client.post(f"/api/v1/domains/{d['id']}/verify")).json())[0]
    assert d["status"] == "pending" and "points somewhere other" in d["check_detail"]
    assert await live(client, host) == 403
    # One address ours, one not: still no.
    zone["a"][host] = {"203.0.113.10", "198.51.100.7"}
    assert custom((await client.post(f"/api/v1/domains/{d['id']}/verify")).json())[0]["status"] == "pending"

    zone["a"][host] = {"203.0.113.10"}
    d = custom((await client.post(f"/api/v1/domains/{d['id']}/verify")).json())[0]
    assert d["status"] == "active" and d["records"] == [] and d["check_detail"] is None
    assert await live(client, host) == 200
    assert await live(client, me["active"]["host"]) == 200  # the included address is live from the start
    assert (await new_client().get("/api/v1/public/tenant", params={"host": host})).json()["name"] == me["active"]["name"]

    # Removing it stops certificates and branding at once.
    assert custom((await client.delete(f"/api/v1/domains/{d['id']}")).json()) == []
    assert await live(client, host) == 403
    assert (await new_client().get("/api/v1/public/tenant", params={"host": host})).status_code == 404


async def test_a_request_cannot_squat_or_steal(client, new_client, zone):
    await signup(client)
    other = new_client()
    await signup(other)
    host = f"dine.{uniq('r')}.com"
    mine = custom((await client.post("/api/v1/domains", json={"hostname": host})).json())[0]
    # Someone else asking for the same name doesn't block the owner, and can't see the owner's token.
    theirs = custom((await other.post("/api/v1/domains", json={"hostname": host})).json())[0]
    assert theirs["records"][1]["value"] != mine["records"][1]["value"]
    zone["a"][host] = {"203.0.113.10"}
    zone["txt"][f"_dc-verify.{host}"] = [mine["records"][1]["value"]]
    # The other restaurant's token isn't in DNS: it stays pending.
    assert custom((await other.post(f"/api/v1/domains/{theirs['id']}/verify")).json())[0]["status"] == "pending"
    assert custom((await client.post(f"/api/v1/domains/{mine['id']}/verify")).json())[0]["status"] == "active"
    # Even if their token later appears, a live hostname belongs to one restaurant.
    zone["txt"][f"_dc-verify.{host}"].append(theirs["records"][1]["value"])
    r = await other.post(f"/api/v1/domains/{theirs['id']}/verify")
    assert r.status_code == 409 and r.json()["error"]["code"] == "in_use"
    # Another restaurant's domain id is simply not found.
    assert (await other.delete(f"/api/v1/domains/{mine['id']}")).status_code == 404
    assert (await other.post(f"/api/v1/domains/{mine['id']}/verify")).status_code == 404


async def test_rules_and_roles(client, zone):
    await signup(client)
    for bad in [
        "restaurant.in",
        "10.0.0.5",
        "order.restaurant.local",
        "a b.example.com",
        f"x.{get_settings().base_domain}",
        "edge.dc.test",
        "*.foo.example.org",
        "-bad.foo.org",
    ]:
        r = await client.post("/api/v1/domains", json={"hostname": bad})
        assert r.status_code == 422 and "hostname" in r.json()["error"]["fields"], bad
    stem = uniq("r")
    for n in range(3):
        assert (await client.post("/api/v1/domains", json={"hostname": f"o{n}.{stem}.in"})).status_code == 201
    assert (await client.post("/api/v1/domains", json={"hostname": f"o1.{stem}.in"})).status_code == 409
    assert (await client.post("/api/v1/domains", json={"hostname": f"o9.{stem}.in"})).json()["error"]["code"] == "too_many"
    # The included address can't be removed.
    included = next(d for d in (await client.get("/api/v1/domains")).json()["domains"] if d["kind"] == "default")
    assert (await client.delete(f"/api/v1/domains/{included['id']}")).status_code == 404
    assert await live(client, "nobody.example.org") == 403
    assert await live(client, "app.test") == 200  # the platform's own address (DC_PUBLIC_APP_URL in tests)
    assert await live(client, "evil.app.test") == 403


async def test_off_until_an_edge_is_configured(client):
    await signup(client)
    assert (await client.get("/api/v1/domains")).json()["enabled"] is False
    assert (await client.post("/api/v1/domains", json={"hostname": "order.cafe.in"})).status_code == 409


def test_normalise_handles_international_names():
    assert normalise("Order.MÜNCHEN.de.") == "order.xn--mnchen-3ya.de"


def test_production_refuses_unsafe_settings():
    key = "x" * 43 + "="
    good = {
        "env": "production",
        "camera_secret_key": key,
        "cookie_secure": True,
        "public_app_url": "https://app.example.com",
        "payment_provider": "none",
    }
    Settings(**good)
    for change in [{"cookie_secure": False}, {"public_app_url": "http://app.example.com"}, {"payment_provider": "sandbox"}]:
        with pytest.raises(ValueError):
            Settings(**(good | change))
