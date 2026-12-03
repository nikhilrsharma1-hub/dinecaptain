"""Gateway-facing endpoints: the signed webhook, and the built-in test gateway's hosted page."""

import json
import uuid

from fastapi import APIRouter, Header, Request
from sqlalchemy import text

from .. import billing
from ..config import get_settings
from ..db import tx
from ..errors import ApiError, not_found
from ..schemas import SandboxOutcomeIn

router = APIRouter(prefix="/api/v1", tags=["payments"])


@router.post("/payments/webhook/sandbox")
async def webhook(request: Request, x_dc_signature: str = Header(default="")):
    """Called by the gateway, not by browsers. Trust comes from the signature over the exact bytes received."""
    _sandbox_only()  # with online payments off there is nothing a gateway could be telling us
    return {"result": await billing.process_webhook(await request.body(), x_dc_signature)}


def _sandbox_only() -> None:
    if not get_settings().online_payments:
        raise not_found("Not available.")


async def _lookup(ref: str):
    async with tx() as conn:
        tid = (await conn.execute(text("select app.payment_tenant(:r)"), {"r": ref})).scalar()
    if tid is None:
        raise not_found("This payment link isn't valid.")
    async with tx(tid) as conn:
        return (
            (
                await conn.execute(
                    text(
                        "select p.amount_paise, p.tip_paise, p.status, p.return_path, p.label, tn.name restaurant, coalesce(t.label, 'Takeaway ' || ss.pickup_code) table_label "
                        "from payments p join bills b on b.id = p.bill_id left join dining_tables t on t.id = b.table_id join dining_sessions ss on ss.id = b.session_id "
                        "join tenants tn on tn.id = p.tenant_id where p.provider_ref = :r"
                    ),
                    {"r": ref},
                )
            )
            .mappings()
            .one()
        )


@router.get("/pay/sandbox/{ref}")
async def sandbox_page(ref: str):
    _sandbox_only()
    return dict(await _lookup(ref)) | {"test_mode": True}


@router.post("/pay/sandbox/{ref}/complete")
async def sandbox_complete(ref: str, body: SandboxOutcomeIn):
    """The test gateway "decides" and then does what a real one does: sends our webhook a signed event."""
    _sandbox_only()
    p = await _lookup(ref)
    if p["status"] != "pending":
        raise ApiError(409, "already_done", "This payment has already been completed.")
    event = json.dumps(
        {
            "event_id": uuid.uuid4().hex,
            "ref": ref,
            "status": "succeeded" if body.outcome == "success" else "failed",
            "amount_paise": p["amount_paise"] + p["tip_paise"],
            "reason": None if body.outcome == "success" else "declined in test mode",
        }
    ).encode()
    result = await billing.process_webhook(event, billing.sign(event))
    return {"result": result, "return_path": p["return_path"]}
