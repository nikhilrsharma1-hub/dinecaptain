import json
import uuid

from sqlalchemy import text


async def audit(
    conn, tenant_id: uuid.UUID | None, actor: uuid.UUID | None, action: str, target: str | None = None, meta: dict | None = None
) -> None:
    await conn.execute(
        text("insert into public.audit_log (tenant_id, actor_user_id, action, target, meta) values (:t, :a, :act, :tg, cast(:m as jsonb))"),
        {"t": tenant_id, "a": actor, "act": action, "tg": target, "m": json.dumps(meta or {})},
    )
