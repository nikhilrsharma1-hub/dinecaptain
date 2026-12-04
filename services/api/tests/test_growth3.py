"""Growth phase 3: referrals rewarded once after the friend's paid order, private feedback with a neutral review
link, and WhatsApp-only messaging that respects consent, dedupes, caps frequency, keeps work when disconnected,
follows signed provider statuses and stops on STOP."""

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime

import httpx

from app import messaging

from .conftest import admin_sql
from .test_live import restaurant, scan
from .test_members_takeaway import enable, host_of, join_as_member
from .test_offers_loyalty import menu_ids, pay_all, publish, seated_member_with_bill
from .test_setup import join


def key() -> str:
    return uuid.uuid4().hex


async def tenant_id(c) -> uuid.UUID:
    return uuid.UUID((await c.get("/api/v1/tenant")).json()["id"])


async def join_with_code(owner, new_client, host, phone, code, name="Friend"):
    g = new_client()
    j = (
        await g.post("/api/v1/public/members/join", params={"host": host}, json={"name": name, "phone": phone, "referral_code": code})
    ).json()
    assert (await owner.post("/api/v1/members/confirm", json={"phone": phone, "code": j["code"]})).status_code == 200
    await g.get(f"/api/v1/public/members/join/{j['challenge_id']}", params={"host": host})
    return g


async def test_referral_rewards_both_once_after_the_friends_paid_order(client, new_client):
    r = await restaurant(client)
    host = await host_of(client)
    await enable(client)
    await client.put("/api/v1/loyalty", json={"enabled": True, "earn_mode": "visit", "points_per_visit": 1})
    friend_offer = await publish(client, title="Rs 50 off for friends", reward_type="fixed_amount", amount_paise=5000)
    bonus = await publish(client, title="100 points for referring", reward_type="bonus_points", bonus_points=100)
    s = await client.put(
        "/api/v1/tenant/referrals",
        json={
            "referral_enabled": True,
            "referral_referrer_offer": bonus,
            "referral_friend_offer": friend_offer,
            "referral_min_order_paise": 20000,
        },
    )
    assert s.status_code == 200 and s.json()["referral_enabled"] is True
    asha = await join_as_member(client, new_client, host, phone="9811100001", name="Asha")
    ref = (await asha.get("/api/v1/public/members/referral", params={"host": host})).json()
    assert ref["enabled"] and len(ref["code"]) == 7 and ref["link"].endswith(f"/rewards?ref={ref['code']}")
    friend = await join_with_code(client, new_client, host, "9811100002", ref["code"].lower())
    assert (await asha.get("/api/v1/public/members/referral", params={"host": host})).json()["joined"] == 1
    # A small order doesn't qualify.
    g, bill = await seated_member_with_bill(client, new_client, r, friend, [("Masala papad", 1)])
    await pay_all(client, bill["id"], bill["total_paise"])
    assert (await asha.get("/api/v1/public/members/referral", params={"host": host})).json()["qualified"] == 0
    await client.post(f"/api/v1/ops/sessions/{(await client.get('/api/v1/billing')).json()['tables'][0]['id']}/close")
    await client.post(f"/api/v1/ops/tables/{r['tables'][0]}/seat")  # staff clear the table and seat the next guests
    # A qualifying one rewards both, once.
    g, bill = await seated_member_with_bill(client, new_client, r, friend, [("Paneer tikka", 1)])
    pid = await pay_all(client, bill["id"], bill["total_paise"])
    assert (await asha.get("/api/v1/public/members/referral", params={"host": host})).json()["qualified"] == 1
    asha_r = (await asha.get("/api/v1/public/members/rewards", params={"host": host})).json()
    assert asha_r["points"] == 100
    friend_r = (await friend.get("/api/v1/public/members/rewards", params={"host": host})).json()
    assert [w["title"] for w in friend_r["rewards"]] == ["Rs 50 off for friends"]
    # A refund on the qualifying bill withdraws the friend's unused reward.
    assert (await client.post(f"/api/v1/payments/{pid}/refund", json={"amount_paise": 100, "reason": "Mistake"})).status_code == 201
    assert (await friend.get("/api/v1/public/members/rewards", params={"host": host})).json()["rewards"] == []
    # Nobody refers themselves.
    own = await join_with_code(client, new_client, host, "9811100003", "ZZZZZZZ", name="Nobody")
    assert (await own.get("/api/v1/public/members/me", params={"host": host})).status_code == 200
    assert (
        admin_sql("select count(*) from referral_events e join customers c on c.id = e.friend_id where c.phone = '+919811100003'")[0][0]
        == 0
    )


async def test_feedback_is_private_and_the_review_link_is_the_same_for_everyone(client, new_client):
    r = await restaurant(client)
    host = await host_of(client)
    await enable(client)
    await client.put("/api/v1/tenant/review-link", json={"google_review_url": "https://g.page/r/example/review"})
    member = await join_as_member(client, new_client, host, phone="9822200001")
    g, bill = await seated_member_with_bill(client, new_client, r, member, [("Masala papad", 1)])
    assert (await g.post("/api/v1/guest/feedback", json={"food": 5, "service": 5})).json()["error"]["code"] == "not_finished"
    await pay_all(client, bill["id"], bill["total_paise"])
    unhappy = (await g.post("/api/v1/guest/feedback", json={"food": 1, "service": 2, "comment": "Cold"})).json()
    assert unhappy == {"thanks": True, "review_url": "https://g.page/r/example/review"}
    assert (await g.post("/api/v1/guest/feedback", json={"food": 5, "service": 5})).json()["error"]["code"] == "already_given"
    # A complaint becomes a follow-up task for the floor, and is listed until resolved.
    board = (await client.get("/api/v1/ops/board")).json()
    assert any(t["kind"] == "other" and "Follow up on feedback" in (t.get("note") or "") for t in board["tasks"])
    fb = (await client.get("/api/v1/feedback")).json()
    assert fb["last_30"]["open"] == 1 and fb["feedback"][0]["comment"] == "Cold" and fb["feedback"][0]["customer"] == "Meera"
    fid = fb["feedback"][0]["id"]
    assert (await client.post(f"/api/v1/feedback/{fid}/resolve", json={"resolution": "Called, apologised, next starter free"})).json()[
        "last_30"
    ]["open"] == 0
    # Another table, a happy guest without membership: the very same review link.
    g2 = await scan(new_client, r["qr"][1])
    menu = (await g2.get("/api/v1/guest/menu")).json()
    papad = next(i for c in menu["categories"] for i in c["items"] if i["name"] == "Masala papad")
    await g2.post("/api/v1/guest/orders", json={"idempotency_key": key(), "items": [{"item_id": papad["id"], "qty": 1, "option_ids": []}]})
    for t in (await client.get("/api/v1/kds/tickets")).json()["tickets"]:
        await client.post(f"/api/v1/kds/tickets/{t['order_id']}", json={"to": "ready"})
    b2 = (await g2.post("/api/v1/guest/bill")).json()["bill"]
    await pay_all(client, b2["id"], b2["total_paise"])
    happy = (await g2.post("/api/v1/guest/feedback", json={"food": 5, "service": 5})).json()
    assert happy["review_url"] == unhappy["review_url"]
    waiter, _ = await join(client, new_client, "waiter")
    assert (await waiter.get("/api/v1/feedback")).status_code == 403


async def test_messaging_consent_dedupe_and_disconnected_channel(client, new_client):
    await restaurant(client)
    host = await host_of(client)
    await enable(client)
    tid = await tenant_id(client)
    manager, _ = await join(client, new_client, "manager")
    assert (await manager.put("/api/v1/messaging/channel", json={"provider": "test"})).status_code == 403
    await client.put("/api/v1/messaging/automations/pickup_ready", json={"enabled": True})

    # Takeaway with the channel still disconnected: the message waits, with the reason.
    page = (await new_client().get("/api/v1/public/takeaway", params={"host": host})).json()
    papad = next(i for c in page["menu"]["categories"] for i in c["items"] if i["name"] == "Masala papad")
    order = {
        "name": "Ravi",
        "phone": "9833300001",
        "idempotency_key": key(),
        "items": [{"item_id": papad["id"], "qty": 1, "option_ids": []}],
    }
    assert (await new_client().post("/api/v1/public/takeaway/orders", params={"host": host}, json=order)).status_code == 201
    await messaging.dispatch(tid)
    m = (await client.get("/api/v1/messaging")).json()
    assert m["deliveries"][0]["status"] == "queued" and "isn't connected" in m["deliveries"][0]["error"]
    # Connected (test mode, which records without sending): it goes out, once.
    m = (await client.put("/api/v1/messaging/channel", json={"provider": "test"})).json()
    assert m["channel"]["status"] == "connected" and m["channel"]["has_token"] is False
    admin_sql("update message_deliveries set next_attempt_at = now() where status = 'queued'")
    await messaging.dispatch(tid)
    sent = (await client.get("/api/v1/messaging")).json()["deliveries"]
    assert [d["template_key"] for d in sent] == ["order_received"] and sent[0]["status"] == "sent" and sent[0]["purpose"] == "transactional"
    # Kitchen finishes: "ready" message, deduplicated however often it's triggered.
    tk = next(t for t in (await client.get("/api/v1/kds/tickets")).json()["tickets"] if t["takeaway"])
    await client.post(f"/api/v1/kds/tickets/{tk['order_id']}", json={"to": "ready"})
    await messaging.dispatch(tid)
    keys = [d["template_key"] for d in (await client.get("/api/v1/messaging")).json()["deliveries"]]
    assert keys.count("pickup_ready") == 1

    # Marketing reaches only members who said yes, and is capped at 2 a week.
    yes = await join_as_member(client, new_client, host, phone="9833300002", name="Yes", marketing=True)
    await join_as_member(client, new_client, host, phone="9833300003", name="No", marketing=False)
    assert (await client.get("/api/v1/campaigns/preview", params={"segment": "all"})).json()["reach"] == 1
    for n in range(3):
        r = await client.post("/api/v1/campaigns", json={"name": f"Weekend {n}", "template_key": "inactive", "segment": "all"})
        assert r.status_code == 201, r.text
    async with __import__("app.db", fromlist=["tx"]).tx(tid) as conn:
        await messaging.launch_due_campaigns(conn, tid, "http://x")
    admin_sql("update message_deliveries set next_attempt_at = now() where status = 'queued'")
    # Daytime, so quiet hours don't hold the test back.
    orig = messaging._quiet
    messaging._quiet = lambda now: False
    try:
        await messaging.dispatch(tid)
    finally:
        messaging._quiet = orig
    camp = [d for d in (await client.get("/api/v1/messaging")).json()["deliveries"] if d["trigger"] == "campaign"]
    assert sorted(d["status"] for d in camp) == ["sent", "sent", "skipped"] and {d["customer"] for d in camp} == {"Yes"}
    assert (
        await client.post("/api/v1/campaigns", json={"name": "Bad", "template_key": "pickup_ready", "segment": "all"})
    ).status_code == 422
    # Opting out later: queued marketing to them is dropped at send time.
    await yes.patch("/api/v1/public/members/me", params={"host": host}, json={"marketing": False})
    assert (await client.get("/api/v1/campaigns/preview", params={"segment": "all"})).json()["reach"] == 0


def test_quiet_hours():
    from zoneinfo import ZoneInfo

    ist = ZoneInfo("Asia/Kolkata")
    assert messaging._quiet(datetime(2026, 12, 4, 22, 0, tzinfo=ist)) and messaging._quiet(datetime(2026, 12, 4, 7, 59, tzinfo=ist))
    assert not messaging._quiet(datetime(2026, 12, 4, 12, 0, tzinfo=ist))
    nxt = messaging._after_quiet(datetime(2026, 12, 4, 22, 30, tzinfo=ist))
    assert nxt.astimezone(ist).hour == 9 and nxt.astimezone(ist).day == 5
    assert messaging.variables("Hi {{name}}, {{restaurant}} says {{name}} {{link}}") == ["name", "restaurant", "link"]


async def test_meta_payload_signed_webhook_statuses_and_stop(client, new_client, monkeypatch):
    await restaurant(client)
    host = await host_of(client)
    await enable(client)
    m = (
        await client.put(
            "/api/v1/messaging/channel",
            json={
                "provider": "meta",
                "phone_number_id": "1234567890",
                "access_token": "EAAG-test",
                "app_secret": "s3cret",
                "display_number": "+91 98000 00000",
            },
        )
    ).json()
    assert m["channel"]["provider"] == "meta" and m["channel"]["has_token"] and "access_token" not in json.dumps(m["channel"])
    verify = m["channel"]["verify_token"]
    anon = new_client()
    ok = await anon.get("/api/v1/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": verify, "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.text == "42"
    assert (
        await anon.get("/api/v1/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "42"})
    ).status_code == 403

    # Unapproved templates are never sent.
    sent = []

    class FakeClient:
        """Stands in for WhatsApp's API inside the messaging module only (the test's own client is untouched)."""

        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None, **kw):  # noqa: A002
            sent.append({"url": url, "json": json, "auth": (headers or {}).get("authorization")})
            return httpx.Response(200, json={"messages": [{"id": f"wamid.{len(sent)}"}]}, request=httpx.Request("POST", url))

    import types

    monkeypatch.setattr(messaging, "httpx", types.SimpleNamespace(AsyncClient=FakeClient, HTTPError=httpx.HTTPError))
    r = await client.post("/api/v1/messaging/test", json={"phone": "9844400001"})
    assert r.json()["deliveries"][0]["status"] == "failed" and "approved" in r.json()["deliveries"][0]["error"] and sent == []
    t = next(x for x in r.json()["templates"] if x["key"] == "welcome")
    await client.put(
        "/api/v1/messaging/templates/welcome",
        json={"provider_name": t["provider_name"], "language": "en", "body": t["body"], "approved": True},
    )
    r = await client.post("/api/v1/messaging/test", json={"phone": "9844400001"})
    assert r.json()["deliveries"][0]["status"] == "sent"
    p = sent[0]
    assert p["url"].endswith("/1234567890/messages") and p["auth"] == "Bearer EAAG-test" and p["json"]["to"] == "919844400001"
    assert p["json"]["template"]["name"] == "dinecaptain_welcome" and len(p["json"]["template"]["components"][0]["parameters"]) == 3

    def signed(payload: dict, secret: str = "s3cret") -> tuple[bytes, dict]:
        body = json.dumps(payload).encode()
        sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return body, {"content-type": "application/json", "x-hub-signature-256": sig}

    def status(sid: str, st: str) -> dict:
        return {
            "entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "1234567890"}, "statuses": [{"id": sid, "status": st}]}}]}]
        }

    body, h = signed(status("wamid.1", "read"))
    body2, _ = signed(status("wamid.1", "delivered"))
    # Unsigned or wrongly signed: ignored.
    await anon.post(
        "/api/v1/webhooks/whatsapp", content=body, headers={"content-type": "application/json", "x-hub-signature-256": "sha256=bad"}
    )
    assert (await client.get("/api/v1/messaging")).json()["deliveries"][0]["status"] == "sent"
    await anon.post("/api/v1/webhooks/whatsapp", content=body, headers=h)
    _, h2 = signed(status("wamid.1", "delivered"))
    await anon.post("/api/v1/webhooks/whatsapp", content=body2, headers=h2)  # arrives late: never steps back
    assert (await client.get("/api/v1/messaging")).json()["deliveries"][0]["status"] == "read"

    # STOP from a member: consent off at once.
    member = await join_as_member(client, new_client, host, phone="9844400002", marketing=True)
    reply = {
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "metadata": {"phone_number_id": "1234567890"},
                            "messages": [{"from": "919844400002", "type": "text", "text": {"body": "Stop"}}],
                        }
                    }
                ]
            }
        ]
    }
    body, h = signed(reply)
    await anon.post("/api/v1/webhooks/whatsapp", content=body, headers=h)
    assert (await member.get("/api/v1/public/members/me", params={"host": host})).json()["marketing"] is False


async def test_growth_summary_counts(client, new_client):
    r = await restaurant(client)
    host = await host_of(client)
    await enable(client)
    ids = await menu_ids(client)
    await publish(client, title="Welcome papad", reward_type="free_item", item_id=ids["Masala papad"], audience="new")
    member = await join_as_member(client, new_client, host, phone="9855500001")
    g, bill = await seated_member_with_bill(client, new_client, r, member, [("Masala papad", 1)])
    s = (await client.get("/api/v1/growth/summary")).json()
    assert s["members"]["total"] == 1 and s["members"]["new_30"] == 1 and s["identified_visits_30"] == 1
    assert s["rewards_30"]["issued"] == 1 and s["rewards_30"]["redeemed"] == 0 and s["since"] <= datetime.now(UTC).date().isoformat()


async def test_briefing_mentions_growth_facts(client, new_client):
    await restaurant(client)
    host = await host_of(client)
    await enable(client)
    ids = await menu_ids(client)
    await publish(client, title="Welcome papad", reward_type="free_item", item_id=ids["Masala papad"], audience="new")
    await join_as_member(client, new_client, host, phone="9866600001")
    await client.put("/api/v1/messaging/automations/pickup_ready", json={"enabled": True})
    page = (await new_client().get("/api/v1/public/takeaway", params={"host": host})).json()
    papad = next(i for c in page["menu"]["categories"] for i in c["items"] if i["name"] == "Masala papad")
    await new_client().post("/api/v1/public/takeaway/orders", params={"host": host},
                            json={"name": "Ravi", "phone": "9866600002", "idempotency_key": key(), "items": [{"item_id": papad["id"], "qty": 1, "option_ids": []}]})  # fmt: skip
    texts = [x["text"] for x in (await client.get("/api/v1/operator/briefing")).json()["lines"]]
    assert "1 welcome reward is unused." in texts
    assert "The WhatsApp connection is unavailable; 1 eligible message is queued." in texts
