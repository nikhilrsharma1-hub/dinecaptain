import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from .config import get_settings

_engine: AsyncEngine | None = None


def engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_async_engine(get_settings().database_url, pool_size=10, max_overflow=10, pool_pre_ping=True)
    return _engine


async def dispose() -> None:
    global _engine
    if _engine is not None:
        await _engine.dispose()
        _engine = None


# The branch the current request works in, as (tenant, outlet). Set from the session by deps.optional_principal;
# empty in background jobs. tx() applies it only to transactions for that same restaurant.
OUTLET: ContextVar[tuple[uuid.UUID, uuid.UUID] | None] = ContextVar("dc_outlet", default=None)


@asynccontextmanager
async def tx(tenant_id: uuid.UUID | None = None, user_id: uuid.UUID | None = None) -> AsyncIterator[AsyncConnection]:
    """One transaction with the tenant context set LOCAL to it.

    Row-level security policies read app.tenant_id, so every tenant-scoped query in this
    transaction can only see and write that tenant's rows, whatever the SQL says.
    """
    async with engine().begin() as conn:
        scope = OUTLET.get()
        outlet = str(scope[1]) if scope and tenant_id and scope[0] == tenant_id else ""
        await conn.execute(
            text(
                "select set_config('app.tenant_id', :t, true), set_config('app.user_id', :u, true), set_config('app.outlet_id', :o, true)"
            ),
            {"t": str(tenant_id) if tenant_id else "", "u": str(user_id) if user_id else "", "o": outlet},
        )
        yield conn
