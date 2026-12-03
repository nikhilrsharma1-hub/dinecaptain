"""Phase 4: bills, discounts, split payments, the signed gateway webhook, refunds, till shifts, closing tables."""

import json
import uuid

from app import billing

from .conftest import app_sql
from .test_live import dish, restaurant, scan
from .test_setup import join


def key() -> str:
    return uuid.uuid4().hex


async def served_table(client, new_client, qty=3) -> dict:
    """A table that has eaten: 3 x Masala papad (₹99, 5%) ordered by a waiter and marked ready."""
    r = await restaurant(client)
    papad = dish((await client.get("/api/v1/ops/menu")).json(), "Masala papad")
    board = (
        await client.post(
            "/api/v1/ops/orders",
            json={"table_id": r["tables"][0], "idempotency_key": key(), "items": [{"item_id": papad["id"], "qty": qty}]},
        )
    ).json()
    order = board["tables"][0]["session"]["orders"][0]
    r["session"] = board["tables"][0]["session"]["id"]
    r["papad"] = papad["id"]
    r["order"] = order["id"]
    return r


async def ready(client, r) -> None:
    assert (await client.post(f"/api/v1/kds/tickets/{r['order']}", json={"to": "ready"})).status_code == 200


def bill_of(desk: dict) -> dict:
    return desk["tables"][0]["bill"]


def test_bill_arithmetic_is_exact():
    items = [
        {"name": "A", "qty": 1, "unit_price_paise": 3333, "tax_bps": 500, "modifiers": []},
        {"name": "B", "qty": 2, "unit_price_paise": 3333, "tax_bps": 1800, "modifiers": []},
        {"name": "C", "qty": 1, "unit_price_paise": 1, "tax_bps": 500, "modifiers": []},
    ]
    for discount in (0, 1, 7, 999, 5000, 10000, 10**9):
        c = billing.compute(items, discount)
        assert sum(ln["discount_paise"] for ln in c["lines"]) == c["discount_paise"] == min(discount, 10000)
        assert sum(ln["gross_paise"] for ln in c["lines"]) == c["total_paise"] == c["subtotal_paise"] - c["discount_paise"] + c["tax_paise"]
        assert all(0 <= ln["discount_paise"] <= ln["amount_paise"] for ln in c["lines"])
    assert billing.compute(items, 10**9)["total_paise"] == 0
    assert billing.discount_amount(10000, "percent", 1250) == 1250 and billing.discount_amount(10000, "amount", 99999) == 10000


async def test_issue_discount_and_pay_in_parts(client, new_client):
    r = await served_table(client, new_client)
    waiter, _ = await join(client, new_client, "waiter")
    cashier, _ = await join(client, new_client, "cashier")
    chef, _ = await join(client, new_client, "chef")
    assert (await chef.get("/api/v1/billing")).status_code == 403

    busy = await cashier.post(f"/api/v1/sessions/{r['session']}/bill")
    assert busy.status_code == 409 and busy.json()["error"]["code"] == "kitchen_busy"
    await ready(client, r)
    desk = (await waiter.post(f"/api/v1/sessions/{r['session']}/bill")).json()
    b = bill_of(desk)
    assert (b["status"], b["invoice_number"], b["total_paise"], b["balance_paise"]) == ("issued", "INV-000001", 29700 + 1485, 31185)
    assert desk["can"] == {"pay": False, "approve": False}
    # Issuing twice gives the same bill, and nothing more can be ordered onto it.
    assert bill_of((await cashier.post(f"/api/v1/sessions/{r['session']}/bill")).json())["id"] == b["id"]
    more = await waiter.post(
        "/api/v1/ops/orders", json={"table_id": r["tables"][0], "idempotency_key": key(), "items": [{"item_id": r["papad"], "qty": 1}]}
    )
    assert more.status_code == 409 and more.json()["error"]["code"] == "bill_issued"

    # Discounts need an approver and a reason; tax follows the discounted amount.
    ten = {"kind": "percent", "value": 1000, "reason": "Regular guest"}
    assert (await cashier.put(f"/api/v1/bills/{b['id']}/discount", json=ten)).status_code == 403
    assert (await client.put(f"/api/v1/bills/{b['id']}/discount", json=ten | {"reason": ""})).status_code == 422
    b = bill_of((await client.put(f"/api/v1/bills/{b['id']}/discount", json=ten)).json())
    assert (b["discount_paise"], b["tax_paise"], b["total_paise"]) == (2970, 1337, 28067)  # 5% of 267.30 = 13.365, half up

    # Three people split it: 93.56 + 93.56 + 93.55. The parts must add up, and a fourth payment has nothing left.
    def pay(amount, **kw):
        return cashier.post(
            f"/api/v1/bills/{b['id']}/payments", json={"method": "upi", "amount_paise": amount, "idempotency_key": key()} | kw
        )  # noqa: E731

    assert (
        await waiter.post(f"/api/v1/bills/{b['id']}/payments", json={"method": "cash", "amount_paise": 100, "idempotency_key": key()})
    ).status_code == 403
    k = key()
    first = await pay(9356, idempotency_key=k, tip_paise=500, label="Share 1 of 3")
    assert first.status_code == 201 and bill_of(first.json())["balance_paise"] == 28067 - 9356
    assert bill_of((await pay(9356, idempotency_key=k, tip_paise=500)).json())["balance_paise"] == 28067 - 9356  # retry: not charged twice
    over = await pay(28067)
    assert over.status_code == 409 and over.json()["error"]["code"] == "over_balance"
    await pay(9356, method="cash")
    b2 = bill_of((await pay(9355, method="card")).json())
    assert (b2["status"], b2["balance_paise"], len(b2["payments"])) == ("paid", 0, 3)
    assert (await pay(1)).json()["error"]["code"] == "bill_not_payable"
    # A paid bill can't be discounted or voided out from under its payments.
    assert (await client.put(f"/api/v1/bills/{b['id']}/discount", json=ten)).status_code == 409
    assert (await client.post(f"/api/v1/bills/{b['id']}/void", json={"reason": "Mistake"})).status_code == 409

    # Paid: now anyone on the floor may free the table.
    board = (await waiter.post(f"/api/v1/ops/sessions/{r['session']}/close")).json()
    assert board["tables"][0]["state"] == "cleaning"
    receipt = (await cashier.get(f"/api/v1/bills/{b['id']}/receipt")).json()
    assert receipt["table_label"] == "T01" and receipt["bill"]["invoice_number"] == "INV-000001"


async def test_unpaid_table_needs_a_lead_and_a_reason(client, new_client):
    r = await served_table(client, new_client)
    waiter, _ = await join(client, new_client, "waiter")
    await ready(client, r)
    refused = await waiter.post(f"/api/v1/ops/sessions/{r['session']}/close")
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "unpaid"
    assert (await client.post(f"/api/v1/ops/sessions/{r['session']}/close")).json()["error"]["code"] == "reason_required"
    ok = await client.post(f"/api/v1/ops/sessions/{r['session']}/close", json={"reason": "Guests left without paying"})
    assert ok.status_code == 200
    meta = app_sql("select meta from audit_log where action = 'session.closed_unpaid'", r["tenant"])[0][0]
    assert meta == {"balance_paise": 31185, "reason": "Guests left without paying"}


async def test_guest_pays_online_through_the_signed_webhook(client, new_client):
    r = await served_table(client, new_client)
    g = await scan(new_client, r["qr"][0])
    assert (await g.post("/api/v1/guest/payments", json={"amount_paise": 100, "idempotency_key": key()})).json()["error"][
        "code"
    ] == "no_bill"
    await ready(client, r)
    state = (await g.post("/api/v1/guest/bill")).json()
    assert state["bill"]["status"] == "issued" and state["bill"]["online"] is True

    # Two phones each try to pay the whole bill: the second is told part of it is already being paid.
    g2 = await scan(new_client, r["qr"][0])
    start = await g.post("/api/v1/guest/payments", json={"amount_paise": 31185, "tip_paise": 1500, "idempotency_key": key()})
    assert start.status_code == 201 and start.json()["status"] == "pending"
    held = await g2.post("/api/v1/guest/payments", json={"amount_paise": 31185, "idempotency_key": key()})
    assert held.status_code == 409 and held.json()["error"]["code"] == "over_balance"
    ref = start.json()["checkout_path"].rsplit("/", 1)[1]
    page = (await g.get(f"/api/v1/pay/sandbox/{ref}")).json()
    assert (page["amount_paise"], page["tip_paise"], page["status"], page["test_mode"]) == (31185, 1500, "pending", True)

    async def hook(event: dict, signature: str | None = None):
        body = json.dumps(event).encode()
        return await new_client().post(
            "/api/v1/payments/webhook/sandbox",
            content=body,
            headers={"content-type": "application/json", "x-dc-signature": signature or billing.sign(body)},
        )

    paid = {"event_id": "evt_1", "ref": ref, "status": "succeeded", "amount_paise": 32685}
    assert (await hook(paid, "0" * 64)).status_code == 401  # forged
    assert (await g.get("/api/v1/guest/state")).json()["bill"]["status"] == "issued"
    assert (await hook(paid | {"ref": "sbx_unknown"})).status_code == 404
    assert (await hook(paid)).json() == {"result": "applied"}
    assert (await hook(paid)).json() == {"result": "duplicate"}  # the gateway retries: nothing happens twice
    bill = (await g.get("/api/v1/guest/state")).json()["bill"]
    assert (bill["status"], bill["balance_paise"], len(bill["payments"])) == ("paid", 0, 1)
    assert bill["payments"][0]["tip_paise"] == 1500 and bill["payments"][0]["method"] == "online"
    assert app_sql("select count(*) from payments where status = 'succeeded'", r["tenant"])[0][0] == 1


async def test_webhook_rejects_wrong_amounts_and_failures_free_the_balance(client, new_client):
    r = await served_table(client, new_client)
    await ready(client, r)
    g = await scan(new_client, r["qr"][0])
    await g.post("/api/v1/guest/bill")

    async def attempt(amount=31185):
        res = await g.post("/api/v1/guest/payments", json={"amount_paise": amount, "idempotency_key": key()})
        assert res.status_code == 201, res.text
        return res.json()["checkout_path"].rsplit("/", 1)[1]

    ref = await attempt()
    body = json.dumps({"event_id": "e", "ref": ref, "status": "succeeded", "amount_paise": 100}).encode()
    short = await g.post(
        "/api/v1/payments/webhook/sandbox", content=body, headers={"content-type": "application/json", "x-dc-signature": billing.sign(body)}
    )
    assert short.json() == {"result": "mismatch"}  # the gateway says less was paid than we asked for: not accepted
    assert (await g.get("/api/v1/guest/state")).json()["bill"]["balance_paise"] == 31185

    # The hosted test page: a declined payment releases its hold, so the guest can try again.
    ref = await attempt()
    assert (await g.post(f"/api/v1/pay/sandbox/{ref}/complete", json={"outcome": "failure"})).json()["result"] == "applied"
    ref = await attempt()
    done = (await g.post(f"/api/v1/pay/sandbox/{ref}/complete", json={"outcome": "success"})).json()
    assert done["result"] == "applied" and done["return_path"] == f"/t/{r['qr'][0]}?tab=bill"
    assert (await g.post(f"/api/v1/pay/sandbox/{ref}/complete", json={"outcome": "success"})).status_code == 409
    assert (await g.get("/api/v1/guest/state")).json()["bill"]["status"] == "paid"


async def test_refund_reopens_the_bill_and_void_allows_more_orders(client, new_client):
    r = await served_table(client, new_client)
    cashier, _ = await join(client, new_client, "cashier")
    await ready(client, r)
    b = bill_of((await cashier.post(f"/api/v1/sessions/{r['session']}/bill")).json())
    paid = bill_of(
        (
            await cashier.post(
                f"/api/v1/bills/{b['id']}/payments",
                json={"method": "cash", "amount_paise": 31185, "tip_paise": 1000, "idempotency_key": key()},
            )
        ).json()
    )
    pid = paid["payments"][0]["id"]
    assert (await cashier.post(f"/api/v1/payments/{pid}/refund", json={"amount_paise": 100, "reason": "Wrong dish"})).status_code == 403
    assert (await client.post(f"/api/v1/payments/{pid}/refund", json={"amount_paise": 99999, "reason": "Too much"})).json()["error"][
        "code"
    ] == "over_refund"
    part = bill_of(
        (await client.post(f"/api/v1/payments/{pid}/refund", json={"amount_paise": 10395, "reason": "One papad was burnt"})).json()
    )
    assert (part["status"], part["balance_paise"], part["payments"][0]["refunded_paise"]) == ("issued", 10395, 10395)
    # Refund the rest, including the tip; then the bill can be voided and the table can order again.
    await client.post(f"/api/v1/payments/{pid}/refund", json={"amount_paise": 20790, "tip_paise": 1000, "reason": "Full refund"})
    assert (await client.post(f"/api/v1/payments/{pid}/refund", json={"amount_paise": 1, "reason": "Again"})).json()["error"][
        "code"
    ] == "over_refund"
    desk = (await client.post(f"/api/v1/bills/{b['id']}/void", json={"reason": "Guest wants dessert"})).json()
    assert bill_of(desk)["status"] == "open"
    more = await client.post(
        "/api/v1/ops/orders", json={"table_id": r["tables"][0], "idempotency_key": key(), "items": [{"item_id": r["papad"], "qty": 1}]}
    )
    assert more.status_code == 201
    await client.post(f"/api/v1/kds/tickets/{more.json()['tables'][0]['session']['orders'][1]['id']}", json={"to": "ready"})
    again = bill_of((await cashier.post(f"/api/v1/sessions/{r['session']}/bill")).json())
    assert again["invoice_number"] == "INV-000002" and again["total_paise"] == 41580  # numbers are never reused


async def test_till_shift_reconciles_cash(client, new_client):
    r = await served_table(client, new_client)
    cashier, _ = await join(client, new_client, "cashier")
    waiter, _ = await join(client, new_client, "waiter")
    await ready(client, r)
    assert (await waiter.post("/api/v1/cashier/shift/open", json={"opening_cash_paise": 0})).status_code == 403
    assert (await cashier.post("/api/v1/cashier/shift/close", json={"counted_cash_paise": 0})).json()["error"]["code"] == "no_shift"
    desk = (await cashier.post("/api/v1/cashier/shift/open", json={"opening_cash_paise": 200000})).json()
    assert desk["shift"]["expected_cash_paise"] == 200000
    assert (await cashier.post("/api/v1/cashier/shift/open", json={"opening_cash_paise": 1})).json()["error"]["code"] == "shift_open"
    b = bill_of((await cashier.post(f"/api/v1/sessions/{r['session']}/bill")).json())

    def pay(m, a, tip=0):
        return cashier.post(
            f"/api/v1/bills/{b['id']}/payments", json={"method": m, "amount_paise": a, "tip_paise": tip, "idempotency_key": key()}
        )  # noqa: E731

    await pay("cash", 20000, 500)
    desk = (await pay("upi", 11185)).json()
    s = desk["shift"]
    assert (
        s["by_method"]["cash"] == {"amount_paise": 20000, "tip_paise": 500, "count": 1} and s["by_method"]["upi"]["amount_paise"] == 11185
    )
    assert (s["expected_cash_paise"], s["sales_paise"], s["tips_paise"], s["outstanding_paise"]) == (220500, 31185, 500, 0)
    closed = (await cashier.post("/api/v1/cashier/shift/close", json={"counted_cash_paise": 220000, "note": "Short by five rupees"})).json()
    assert closed["shift"] is None and closed["closed"]["difference_paise"] == -500 and closed["closed"]["expected_cash_paise"] == 220500

    report = (await client.get("/api/v1/reports/daily")).json()
    assert (report["bills"], report["sales_paise"], report["average_bill_paise"], report["orders"]) == (1, 31185, 31185, 1)
    assert report["top_dishes"][0] == {"name": "Masala papad", "qty": 3, "amount": 29700}
    assert (await cashier.get("/api/v1/reports/daily")).status_code == 403


async def test_money_is_isolated_between_restaurants(client, new_client):
    a = await served_table(client, new_client)
    await ready(client, a)
    b = bill_of((await client.post(f"/api/v1/sessions/{a['session']}/bill")).json())
    paid = bill_of(
        (
            await client.post(f"/api/v1/bills/{b['id']}/payments", json={"method": "cash", "amount_paise": 31185, "idempotency_key": key()})
        ).json()
    )
    other = new_client()
    o = await restaurant(other)
    assert (await other.get("/api/v1/billing")).json()["tables"] == []
    assert (await other.post(f"/api/v1/sessions/{a['session']}/bill")).status_code == 404
    assert (
        await other.post(f"/api/v1/bills/{b['id']}/payments", json={"method": "cash", "amount_paise": 1, "idempotency_key": key()})
    ).status_code == 404
    assert (
        await other.post(f"/api/v1/payments/{paid['payments'][0]['id']}/refund", json={"amount_paise": 1, "reason": "Nope"})
    ).status_code == 404
    assert (await other.get(f"/api/v1/bills/{b['id']}/receipt")).status_code == 404
    assert (await other.get("/api/v1/reports/daily")).json()["sales_paise"] == 0
    for table in ("bills", "payments", "refunds", "cashier_shifts"):
        assert app_sql(f"select count(*) from {table}", o["tenant"])[0][0] == 0  # noqa: S608
        assert app_sql(f"select count(*) from {table}")[0][0] == 0  # noqa: S608


async def test_operator_reports_only_what_was_recorded(client, new_client):
    r = await served_table(client, new_client)
    waiter, _ = await join(client, new_client, "waiter")
    assert (await waiter.get("/api/v1/operator/briefing")).status_code == 403
    g = await scan(new_client, r["qr"][0])
    await g.post("/api/v1/guest/requests", json={"kind": "call_waiter"})
    b = (await client.get("/api/v1/operator/briefing")).json()
    assert b["headline"] == "1 thing needs attention right now."
    assert (
        b["lines"][0]["level"] == "attention"
        and "Table T01 asked for a waiter" in b["lines"][0]["text"]
        and "nobody has taken it yet" in b["lines"][0]["text"]
    )
    texts = " ".join(x["text"] for x in b["lines"])
    assert "1 of 2 tables occupied." in texts and "working on 3 dishes across 1 order" in texts and "Cameras aren't connected yet" in texts

    task = (await waiter.get("/api/v1/ops/board")).json()["tasks"][0]["id"]
    await waiter.post(f"/api/v1/ops/tasks/{task}/ack")
    b = (await client.get("/api/v1/operator/briefing")).json()
    assert b["headline"] == "Service is running smoothly."
    assert any("Waiter Person took it and hasn't marked it done yet" in x["text"] for x in b["lines"])  # taken is not the same as attended

    await ready(client, r)
    bill = bill_of((await client.post(f"/api/v1/sessions/{r['session']}/bill")).json())
    await client.post(f"/api/v1/bills/{bill['id']}/payments", json={"method": "cash", "amount_paise": 31185, "idempotency_key": key()})
    sales = (await client.post("/api/v1/operator/ask", json={"question": "sales"})).json()
    assert "Recorded sales today: ₹311.85 from 1 order (cash ₹311.85)." in [x["text"] for x in sales["lines"]]
    assert (await client.post("/api/v1/operator/ask", json={"question": "drop table users"})).status_code == 422
    team = (await client.post("/api/v1/operator/ask", json={"question": "team"})).json()
    assert any(x["text"].startswith("Waiter Person: 1 open task") for x in team["lines"])

    events = [e["text"] for e in (await client.get("/api/v1/operator/timeline")).json()["events"]]
    assert "Table T01 paid ₹311.85 in cash." in events and "Waiter Person took the task at table T01." in events
    assert any(e.startswith("Order #1 placed at table T01") for e in events)
