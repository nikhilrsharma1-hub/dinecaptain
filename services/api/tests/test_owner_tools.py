"""Owner tools: the date-range report, incidents, and the extra E-Operator questions."""

from datetime import date, timedelta

from .test_live import restaurant
from .test_setup import join


async def test_range_report_and_incidents(client, new_client):
    await restaurant(client)
    today = date.today()
    rep = (
        await client.get("/api/v1/reports/range", params={"start": (today - timedelta(days=6)).isoformat(), "end": today.isoformat()})
    ).json()
    assert rep["days"] == 7 and rep["sales"]["bills"] == 0 and rep["tables"]["tables"] == 2 and rep["branches"] == []
    assert set(rep) >= {"sales", "tables", "service", "kitchen", "bookings"}
    too_long = await client.get("/api/v1/reports/range", params={"start": "2026-01-01", "end": "2026-12-31"})
    assert too_long.status_code == 422

    waiter, _ = await join(client, new_client, "waiter")
    tables = (await client.get("/api/v1/floor")).json()["tables"]
    d = (
        await waiter.post(
            "/api/v1/incidents", json={"kind": "safety", "severity": "high", "title": "Glass broken near T01", "table_id": tables[0]["id"]}
        )
    ).json()
    assert d["open"] == 1 and d["incidents"][0]["table_label"] == "T01"
    assert (await waiter.post(f"/api/v1/incidents/{d['id']}/resolve", json={"resolution": "Swept up"})).status_code == 403
    ans = (await client.post("/api/v1/operator/ask", json={"question": "incidents"})).json()
    assert "Glass broken" in ans["lines"][0]["text"] and ans["lines"][0]["level"] == "critical"
    d = (await client.post(f"/api/v1/incidents/{d['id']}/resolve", json={"resolution": "Swept up and floor dried"})).json()
    assert d["open"] == 0 and d["incidents"][0]["status"] == "resolved"
    duty = (await client.post("/api/v1/operator/ask", json={"question": "duty"})).json()
    assert duty["lines"][0]["text"].startswith("On duty:")
    book = (await client.post("/api/v1/operator/ask", json={"question": "bookings"})).json()
    assert book["lines"]
