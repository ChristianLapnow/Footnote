"""Application settings, read from environment variables.

Every setting has a default that works with `docker compose up`, so the app
starts without any configuration. Three things have no usable default, because
they are yours alone: the contact email for the SEC, the embedding API key, and
the key that visitors' addresses are hashed with, which accounts need.
Real values come from environment variables and are never written in code.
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

    # Which service turns text into vectors: "ollama", "openai", "voyage" or "fake".
    # "ollama" runs a free model on your own machine. "fake" needs nothing and
    # makes meaningless vectors, which is enough for tests.
    embedding_provider: str = "openai"
    embedding_model: str = ""  # empty means the provider's default model
    # One key per provider, under the name that provider's own tools use.
    # Only the key of the chosen provider is needed. SecretStr hides the value
    # if the settings are ever printed or logged.
    openai_api_key: SecretStr = SecretStr("")
    voyage_api_key: SecretStr = SecretStr("")
    embedding_batch_size: int = 64  # how many passages to send per request

    # Where Ollama listens. It runs on your machine, not in a container, and
    # "host.docker.internal" is the name a container uses for the machine it is on.
    ollama_url: str = "http://host.docker.internal:11434"

    # Which service writes the answer to a question: "ollama", "fake" or "off".
    # "off" is the default, so a server that was never told otherwise (the
    # public site) answers no questions and can run up no bill. Docker Compose
    # turns it on for local use. "fake" writes a canned answer, for tests.
    answer_provider: str = "off"
    answer_model: str = ""  # empty means the provider's default model

    # A public site can be asked to ingest filings all day, and each one costs
    # SEC requests and embedding tokens. This caps how many are done in 24 hours.
    max_ingests_per_day: int = 25
    # Every question costs model time (and money, with a paid provider). This
    # caps how many are answered in 24 hours, across all visitors.
    max_questions_per_day: int = 100

    # Whether readers can have an account. Off by default, so that a deployment never
    # opens public sign-up without somebody choosing that. Docker Compose turns it on.
    accounts_enabled: bool = False
    # The key for the hashes under which usernames and network addresses of failed
    # sign-ins are counted. There is no default: without it accounts do not work.
    # Any long random text will do. Changing it only forgets the counts of the last day.
    ip_hash_key: SecretStr = SecretStr("")
    # True on a server that sits behind a proxy, such as Azure. The address a request
    # comes from is then the proxy's own, and the visitor's is in a header it adds.
    behind_proxy: bool = False
    # Anybody can sign up, so this caps how many accounts are made in 24 hours.
    max_signups_per_day: int = 20

    @property
    def answers_enabled(self) -> bool:
        """Whether this server answers questions at all.

        Only a provider that exists counts. A mistyped name is treated as
        "off", so a slip in the settings can never offer a box that fails.
        """
        return self.answer_provider.strip().lower() in ("ollama", "fake")

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return the settings, building them once and reusing them afterwards."""
    return Settings()
