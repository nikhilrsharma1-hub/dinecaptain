from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ApiError(Exception):
    """Typed API error: a stable machine code, a human message, an HTTP status."""

    def __init__(self, status: int, code: str, message: str, fields: dict[str, str] | None = None):
        self.status, self.code, self.message, self.fields = status, code, message, fields or {}


def _body(request: Request, code: str, message: str, fields: dict[str, str] | None = None) -> dict:
    return {"error": {"code": code, "message": message, "fields": fields or {}, "request_id": getattr(request.state, "request_id", None)}}


async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(_body(request, exc.code, exc.message, exc.fields), status_code=exc.status)


async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    fields: dict[str, str] = {}
    for e in exc.errors():
        loc = [str(p) for p in e["loc"] if p not in ("body", "query", "path")]
        msg = str(e.get("msg", "Invalid value")).removeprefix("Value error, ")
        fields[".".join(loc) or "_"] = msg
    return JSONResponse(_body(request, "validation_error", "Some fields need attention.", fields), status_code=422)


def not_found(what: str = "Not found") -> ApiError:
    return ApiError(404, "not_found", what)


def forbidden(msg: str = "You don't have access to this.") -> ApiError:
    return ApiError(403, "forbidden", msg)
