"""The kind of route whose answers are about one reader."""

from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Request, Response
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as AnyHTTPException

NO_STORE = {"Cache-Control": "no-store"}


class PrivateRoute(APIRoute):
    """Adds to every answer, errors too, that browsers and proxies must not keep a copy.

    FastAPI makes one answer outside the route, where this cannot reach it: the 422
    for input of the wrong type. So a private route checks its input by hand.
    """

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()

        async def handle_privately(request: Request) -> Response:
            try:
                response = await handle(request)
            except AnyHTTPException as error:
                error.headers = {**(error.headers or {}), **NO_STORE}
                raise
            response.headers.update(NO_STORE)
            return response

        return handle_privately
