"""FastAPI application entry point: creates the app and attaches the routes."""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.routes import companies, health
from app.sec.client import EdgarNotConfigured, EdgarUnavailable

app = FastAPI(
    title="Footnote API",
    description="Search SEC filings by ticker and read them section by section.",
)

# The web app is served from a different origin than the API, so browsers
# block its requests unless the API explicitly allows that origin (CORS).
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(companies.router)


# Problems reaching the SEC can surface in any endpoint, so they are turned
# into HTTP responses here, once, instead of in every endpoint.


@app.exception_handler(EdgarNotConfigured)
def edgar_not_configured(request: Request, error: EdgarNotConfigured) -> JSONResponse:
    # 503 Service Unavailable: the server itself is not set up correctly.
    return JSONResponse(status_code=503, content={"detail": str(error)})


@app.exception_handler(EdgarUnavailable)
def edgar_unavailable(request: Request, error: EdgarUnavailable) -> JSONResponse:
    # 502 Bad Gateway: we are fine, but the server we depend on is not.
    return JSONResponse(
        status_code=502, content={"detail": "SEC EDGAR did not answer. Try again in a minute."}
    )
