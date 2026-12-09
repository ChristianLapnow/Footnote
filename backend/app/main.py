"""FastAPI application entry point: creates the app and attaches the routes."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.routes import health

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
