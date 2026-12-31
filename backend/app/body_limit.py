"""How large a request may be."""

from starlette.datastructures import Headers
from starlette.middleware.body_limit import RequestBodyLimitMiddleware
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send


class BodyLimit(RequestBodyLimitMiddleware):
    """Refuses a request that says it is too large before any of the app's code runs.

    Starlette's own class refuses it only when the body is read or the answer is sent.
    A route that reads no body would do its work first, and then the reader would be
    told that nothing was done. A request that does not say its size beforehand is
    left to Starlette, which counts while the body is read.
    """

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and _declared_size(scope) > self.max_body_size:
            refusal = JSONResponse(
                {"detail": "This request is too large."}, 413, {"Cache-Control": "no-store"}
            )
            await refusal(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


def _declared_size(scope: Scope) -> int:
    try:
        return int(Headers(scope=scope).get("Content-Length", "0"))
    except ValueError:
        return 0  # not a number: the server refuses it, or the body is counted while it is read
