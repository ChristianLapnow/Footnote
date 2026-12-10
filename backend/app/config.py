"""Application settings, read from environment variables.

Every setting has a default that works with `docker compose up`, so the app
starts without any configuration. Real values (API keys, the production
database) come from environment variables and are never written in code.
"""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # A local .env file is read if present; real environment variables win over it.
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    database_url: str = "postgresql+psycopg://footnote:footnote@localhost:5432/footnote"

    # Comma-separated list of web origins allowed to call this API from a browser.
    cors_origins: str = "http://localhost:5173"

    # The SEC requires a contact email on every request to EDGAR. There is no
    # default: without it the app refuses to call the SEC.
    sec_contact_email: str = ""
    # The SEC allows 10 requests per second; we stay well under that.
    sec_requests_per_second: float = 5.0

    # Which service turns text into vectors: "voyage", "openai" or "fake".
    # "fake" needs no key and makes meaningless vectors, which is enough for
    # tests and for trying the app locally.
    embedding_provider: str = "fake"
    embedding_model: str = ""  # empty means the provider's default model
    # SecretStr hides the value if the settings are ever printed or logged.
    embedding_api_key: SecretStr = SecretStr("")
    embedding_batch_size: int = 64  # how many passages to send per request

    # A public site can be asked to ingest filings all day, and each one costs
    # SEC requests and embedding tokens. This caps how many are done in 24 hours.
    max_ingests_per_day: int = 25

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return the settings, building them once and reusing them afterwards."""
    return Settings()
