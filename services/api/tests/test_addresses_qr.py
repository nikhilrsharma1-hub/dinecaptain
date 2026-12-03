"""Restaurant addresses and the QR kit: renaming the included address without breaking printed codes, bare
domains, plain-words DNS diagnosis, DNS steps shared with a web person, background re-checks, who may start
a visit at a table, and the codes a restaurant prints."""

import pytest

from app import dns
from app.config import get_settings
from app.routers import domains

from .conftest import PASSWORD, signup, uniq
from .test_domains import custom, live
from .test_live import restaurant
from .test_setup import join


@pytest.fixture
def zone(monkeypatch):
    records = {"txt": {}, "a": {"edge.dc.test": {"203.0.113.10"}}, "cname": {}}

    async def txt(name):
        return records["txt"].get(name, [])

    async def addresses(name):
        return set(records["a"].get(name, set()))

    async def cname(name):
        return records["cname"].get(name)

    monkeypatch.setattr(dns, "txt", txt)
    monkeypatch.setattr(dns, "addresses", addresses)
    monkeypatch.setattr(dns, "cname", cname)
    monkeypatch.setattr(get_settings(), "edge_hostname", "edge.dc.test")
    monkeypatch.setattr(get_settings(), "edge_ips", ["203.0.113.10"])
    return records


def base() -> str:
    return get_settings().base_domain


# --- The included address -------------------------------------------------------------------------------------


async def test_renaming_keeps_old_address_and_its_printed_codes(client, new_client):
    me = await signup(client)
    old = me["active"]["host"]
    old_slug = old.split(".")[0]
    new_slug = uniq("new")
    r = await client.patch("/api/v1/tenant/address", json={"slug": new_slug.upper()})
    assert r.status_code == 200, r.text
    hosts = {d["kind"]: d["hostname"] for d in r.json()["domains"] if d["kind"] != "custom"}
    assert hosts == {"default": f"{new_slug}.{base()}", "former": old} and r.json()["slug"] == new_slug
    # Both names keep their certificate; the old one sends visitors on.
    assert await live(client, old) == 200 and await live(client, f"{new_slug}.{base()}") == 200
    anon = new_client()
    assert (await anon.get("/api/v1/public/host", params={"host": old})).json() == {"canonical": f"{new_slug}.{base()}"}
    assert (await anon.get("/api/v1/public/host", params={"host": f"{new_slug}.{base()}"})).json() == {"canonical": None}
    assert (await anon.get("/api/v1/public/host", params={"host": "nobody.example.org"})).json() == {"canonical": None}
    # Nobody else can take the old name, at sign-up or by renaming.
    other = new_client()
    r = await other.post(
        "/api/v1/auth/signup",
        json={"full_name": "Other Owner", "email": f"{uniq()}@example.com", "password": PASSWORD, "restaurant_name": "Other",
              "slug": old_slug, "accept_terms": True},
    )  # fmt: skip
    assert r.status_code == 422 and "slug" in r.json()["error"]["fields"]
    await signup(other)
    r = await other.patch("/api/v1/tenant/address", json={"slug": old_slug})
    assert r.status_code == 422 and "slug" in r.json()["error"]["fields"]
    # The restaurant itself can take its old name back.
    r = await client.patch("/api/v1/tenant/address", json={"slug": old_slug})
    hosts = {d["kind"]: d["hostname"] for d in r.json()["domains"] if d["kind"] != "custom"}
    assert hosts == {"default": old, "former": f"{new_slug}.{base()}"}
    assert (await client.get("/api/v1/tenant")).json()["slug"] == old_slug


async def test_rename_rules(client, new_client):
    await signup(client)
    for bad in ["ab", "Has Space", "-dash", "edge", "staging", "app", "x" * 41]:
        r = await client.patch("/api/v1/tenant/address", json={"slug": bad})
        assert r.status_code == 422, bad
    manager, _ = await join(client, new_client, "manager")
    assert (await manager.patch("/api/v1/tenant/address", json={"slug": uniq("m")})).status_code == 403
    for _ in range(domains.MAX_FORMER):
        assert (await client.patch("/api/v1/tenant/address", json={"slug": uniq("n")})).status_code == 200
    r = await client.patch("/api/v1/tenant/address", json={"slug": uniq("n")})
    assert r.status_code == 409 and r.json()["error"]["code"] == "too_many_renames"


# --- Own domains ----------------------------------------------------------------------------------------------


async def test_bare_domain_by_a_record(client, zone):
    await signup(client)
    host = f"{uniq('cafe')}.co.in"
    d = custom((await client.post("/api/v1/domains", json={"hostname": host})).json())[0]
    assert d["mode"] == "apex"
    a, txt = d["records"]
    assert (a["type"], a["host"], a["value"]) == ("A", "@", "203.0.113.10")
    assert (txt["type"], txt["host"]) == ("TXT", "_dc-verify")
    zone["txt"][txt["name"]] = [txt["value"]]
    # A parking page's address left behind next to ours: not live, and the owner is told what to delete.
    zone["a"][host] = {"203.0.113.10", "198.51.100.7"}
    d = custom((await client.post(f"/api/v1/domains/{d['id']}/verify")).json())[0]
    assert d["status"] == "pending" and d["check"]["routing"] == "wrong" and "198.51.100.7" in d["check"]["hints"][0]
    zone["a"][host] = {"203.0.113.10"}
    d = custom((await client.post(f"/api/v1/domains/{d['id']}/verify")).json())[0]
    assert d["status"] == "active" and await live(client, host) == 200


async def test_bare_domain_needs_platform_addresses(client, zone, monkeypatch):
    await signup(client)
    monkeypatch.setattr(get_settings(), "edge_ips", ["2001:db8::1"])  # no IPv4 to give out
    r = await client.post("/api/v1/domains", json={"hostname": f"{uniq('cafe')}.in"})
    assert r.status_code == 422 and "subdomain" in r.json()["error"]["message"]


async def test_diagnosis_names_the_usual_mistakes(client, zone):
    await signup(client)
    stem = f"{uniq('r')}.in"
    host = f"order.{stem}"
    d = custom((await client.post("/api/v1/domains", json={"hostname": host})).json())[0]
    _, txt = d["records"]
    verify = f"/api/v1/domains/{d['id']}/verify"

    # The panel added the domain twice to the TXT name.
    zone["txt"][f"{txt['name']}.{stem}"] = [txt["value"]]
    d = custom((await client.post(verify)).json())[0]
    assert d["check"]["ownership"] == "missing" and "second time" in d["check"]["hints"][0]
    zone["txt"] = {txt["name"]: [txt["value"]]}

    # Cloudflare's proxy is on.
    zone["a"][host] = {"104.16.1.1"}
    d = custom((await client.post(verify)).json())[0]
    assert d["check"]["routing"] == "wrong" and any("Cloudflare" in h for h in d["check"]["hints"])

    # A CNAME to the wrong place.
    zone["a"][host] = {"198.51.100.7"}
    zone["cname"][host] = "old-host.example.net"
    d = custom((await client.post(verify)).json())[0]
    assert any("old-host.example.net" in h and "edge.dc.test" in h for h in d["check"]["hints"])

    # An A record where the CNAME should be.
    zone["cname"].pop(host)
    d = custom((await client.post(verify)).json())[0]
    assert any("instead of a CNAME" in h for h in d["check"]["hints"])

    zone["a"][host] = {"203.0.113.10"}
    d = custom((await client.post(verify)).json())[0]
    assert d["status"] == "active" and d["check"] is None


async def test_shared_dns_steps_for_a_web_person(client, new_client, zone):
    await signup(client)
    host = f"order.{uniq('r')}.in"
    d = custom((await client.post("/api/v1/domains", json={"hostname": host})).json())[0]
    token = d["share_path"].rsplit("/", 1)[1]
    web = new_client()  # no account
    steps = (await web.get(f"/api/v1/public/dns-steps/{token}")).json()
    assert steps["hostname"] == host and steps["zone"] == host.split(".", 1)[1] and steps["status"] == "pending"
    assert [r["type"] for r in steps["records"]] == ["CNAME", "TXT"] and "tenant_id" not in steps
    # They add the records and check from the link.
    zone["txt"][steps["records"][1]["name"]] = [steps["records"][1]["value"]]
    zone["a"][host] = {"203.0.113.10"}
    steps = (await web.post(f"/api/v1/public/dns-steps/{token}/check")).json()
    assert steps["status"] == "active" and steps["records"] == []
    assert await live(client, host) == 200
    # Removing the domain kills the link.
    await client.delete(f"/api/v1/domains/{d['id']}")
    assert (await web.get(f"/api/v1/public/dns-steps/{token}")).status_code == 404
    assert (await web.get("/api/v1/public/dns-steps/not-a-token")).status_code == 404


async def test_background_recheck_brings_a_domain_live(client, zone):
    await signup(client)
    host = f"order.{uniq('r')}.in"
    d = custom((await client.post("/api/v1/domains", json={"hostname": host})).json())[0]
    zone["txt"][d["records"][1]["name"]] = [d["records"][1]["value"]]
    zone["a"][host] = {"203.0.113.10"}
    for _ in range(20):  # other tests' pending domains may be due too
        await domains.recheck_pending(limit=50)
        if custom((await client.get("/api/v1/domains")).json())[0]["status"] == "active":
            break
    assert custom((await client.get("/api/v1/domains")).json())[0]["status"] == "active"
    assert await live(client, host) == 200


# --- Tables and the QR kit ------------------------------------------------------------------------------------


async def test_staff_open_the_table_before_a_code_works(client, new_client):
    r = await restaurant(client)
    kit = (await client.patch("/api/v1/tenant/table-access", json={"table_access": "staff_opens"})).json()
    assert kit["table_access"] == "staff_opens"
    g = new_client()
    res = await g.post("/api/v1/guest/session", json={"qr_token": r["qr"][0]})
    assert res.status_code == 409 and res.json()["error"]["code"] == "table_not_open"
    assert (await client.post(f"/api/v1/ops/tables/{r['tables'][0]}/seat")).status_code == 200
    res = await g.post("/api/v1/guest/session", json={"qr_token": r["qr"][0]})
    assert res.status_code == 200 and res.json()["table"]["label"] == "T01"
    # Another table is still closed.
    assert (await new_client().post("/api/v1/guest/session", json={"qr_token": r["qr"][1]})).status_code == 409
    # Back to guests starting visits themselves.
    await client.patch("/api/v1/tenant/table-access", json={"table_access": "guest_starts"})
    assert (await new_client().post("/api/v1/guest/session", json={"qr_token": r["qr"][1]})).status_code == 200
    assert (await client.patch("/api/v1/tenant/table-access", json={"table_access": "anyone"})).status_code == 422


async def test_qr_kit_uses_the_included_address(client, new_client, zone):
    r = await restaurant(client, tables=3)
    kit = (await client.get("/api/v1/qr-kit")).json()
    host = kit["host"]
    assert host.endswith("." + base()) and kit["menu_url"] == f"http://{host}/menu"
    tables = [t for s in kit["sections"] for t in s["tables"]]
    assert [t["label"] for t in tables] == ["T01", "T02", "T03"]
    assert {t["url"] for t in tables} == {f"http://{host}/t/{q}" for q in r["qr"]}
    # A connected custom domain doesn't change what is printed.
    d = custom((await client.post("/api/v1/domains", json={"hostname": f"order.{uniq('r')}.in"})).json())[0]
    zone["txt"][d["records"][1]["name"]] = [d["records"][1]["value"]]
    zone["a"][d["hostname"]] = {"203.0.113.10"}
    await client.post(f"/api/v1/domains/{d['id']}/verify")
    assert (await client.get("/api/v1/qr-kit")).json()["host"] == host
    # After a rename, new prints use the new name (old prints still work through the former address).
    slug = uniq("renamed")
    await client.patch("/api/v1/tenant/address", json={"slug": slug})
    assert (await client.get("/api/v1/qr-kit")).json()["host"] == f"{slug}.{base()}"
    waiter, _ = await join(client, new_client, "waiter")
    assert (await waiter.get("/api/v1/qr-kit")).status_code == 403


async def test_public_menu_by_address(client, new_client):
    await restaurant(client)
    host = (await client.get("/api/v1/qr-kit")).json()["host"]
    anon = new_client()
    body = (await anon.get("/api/v1/public/menu", params={"host": host})).json()
    names = [i["name"] for c in body["menu"]["categories"] for i in c["items"]]
    assert "Paneer tikka" in names and body["restaurant"]["name"].startswith("Spice Route")
    assert "station_id" not in body["menu"]["categories"][0]["items"][0]
    assert (await anon.get("/api/v1/public/menu", params={"host": "nobody.example.org"})).status_code == 404
