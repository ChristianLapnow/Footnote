"""The one place that talks to AI providers.

Which provider and model are used is decided by environment variables
(EMBEDDING_PROVIDER and EMBEDDING_MODEL, plus the provider's own key:
OPENAI_API_KEY or VOYAGE_API_KEY), so switching provider is a settings change
and not a code change. The rest of the app only knows the small Embedder
interface below.

One provider, Ollama, is not a company's service but a program running on your
own machine. It needs no key and costs nothing.

Passages are embedded when a filing is ingested, and a reader's question is
embedded when it is asked, so that the two can be compared. The language model
that answers questions sits behind the same kind of interface in answering.py.
"""

import logging
import math
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx2

from app.config import Settings
from app.models import EMBEDDING_DIMENSIONS

logger = logging.getLogger(__name__)

# How long to pause before trying again when a provider says "too many requests".
RETRY_WAITS_SECONDS = (2.0, 10.0, 30.0)


class EmbeddingNotConfigured(Exception):
    """The embedding settings are missing or wrong."""


class EmbeddingError(Exception):
    """The provider could not turn our texts into vectors."""


class Embedder(Protocol):
    """Turns texts into vectors. Texts with similar meaning get vectors that point the same way."""

    model: str  # stored next to each vector, so we always know what produced it

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one vector per passage, in the same order."""
        ...

    def embed_query(self, text: str) -> list[float]:
        """Return the vector for a question, comparable with the vectors of passages."""
        ...


class FakeEmbedder:
    """Makes up a vector from the text itself: no network, no key, no cost.

    The vectors carry no meaning, but the same text always gives the same
    vector. That is all the tests need, and it lets the whole app run on a
    laptop without an account anywhere.
    """

    model = "fake"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)

    @staticmethod
    def _vector(text: str) -> list[float]:
        numbers = random.Random(text)  # seeded with the text, so always the same sequence
        raw = [numbers.uniform(-1, 1) for _ in range(EMBEDDING_DIMENSIONS)]
        length = math.sqrt(sum(value * value for value in raw))
        return [value / length for value in raw]


@dataclass(frozen=True)
class Provider:
    """What differs between embedding APIs. Everything else about them is the same."""

    url: str
    default_model: str
    # Extra request fields, including the one that asks for our vector size.
    options: dict[str, Any] = field(default_factory=dict)
    # Fields that differ when the text is a question and not a passage. Some
    # models embed the two differently so that a question lands near its answer.
    query_options: dict[str, Any] = field(default_factory=dict)
    # What to check when a request fails, added to the error. "{model}" is filled in.
    hint: str = ""


def ollama_provider(base_url: str) -> Provider:
    """Ollama on this machine. Its address is a setting, so it is built on request.

    Ollama speaks the same embeddings format as OpenAI at /v1/embeddings, which
    is why it needs no code of its own. bge-m3 makes 1,024 numbers per text:
    exactly the size of our database column, so there is no size to ask for.
    """
    return Provider(
        url=f"{base_url.rstrip('/')}/v1/embeddings",
        default_model="bge-m3",
        hint="Check that Ollama is running on this machine and has the model: ollama pull {model}",
    )


PROVIDERS = {
    "openai": Provider(
        url="https://api.openai.com/v1/embeddings",
        default_model="text-embedding-3-small",
        options={"dimensions": EMBEDDING_DIMENSIONS},
    ),
    "voyage": Provider(
        url="https://api.voyageai.com/v1/embeddings",
        default_model="voyage-4-lite",
        options={"input_type": "document", "output_dimension": EMBEDDING_DIMENSIONS},
        query_options={"input_type": "query"},
    ),
}


class ApiEmbedder:
    """Gets vectors from a provider's HTTP API."""

    def __init__(
        self,
        provider: Provider,
        model: str,
        api_key: str,
        transport: httpx2.BaseTransport | None = None,  # tests pass a fake here
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.model = model
        self._provider = provider
        self._hint = f" {provider.hint.format(model=model)}" if provider.hint else ""
        self._sleep = sleep
        # A provider without a key (Ollama) is sent no Authorization header at all.
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = httpx2.Client(headers=headers, timeout=60.0, transport=transport)

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts, self._provider.options)

    def embed_query(self, text: str) -> list[float]:
        options = {**self._provider.options, **self._provider.query_options}
        return self._embed([text], options)[0]

    def _embed(self, texts: list[str], options: dict[str, Any]) -> list[list[float]]:
        payload = {"model": self.model, "input": texts, **options}
        try:
            response = self._post(payload)
            # Each item says which text it belongs to; sort to be sure of the order.
            items = sorted(response.json()["data"], key=lambda item: item["index"])
            vectors: list[list[float]] = [item["embedding"] for item in items]
        except httpx2.HTTPError as error:
            raise EmbeddingError(
                f"Could not reach the embedding provider: {error}.{self._hint}"
            ) from error
        except (KeyError, TypeError, ValueError) as error:
            raise EmbeddingError("The embedding provider sent an unexpected response.") from error

        if len(vectors) != len(texts):
            raise EmbeddingError(f"Asked for {len(texts)} vectors but received {len(vectors)}.")
        if any(len(vector) != EMBEDDING_DIMENSIONS for vector in vectors):
            raise EmbeddingError(
                f"The model {self.model} did not return {EMBEDDING_DIMENSIONS}-dimensional vectors."
            )
        return vectors

    def _post(self, payload: dict[str, Any]) -> httpx2.Response:
        """Send the request, pausing and retrying while the provider is rate-limiting us."""
        for wait in (*RETRY_WAITS_SECONDS, None):
            response = self._http.post(self._provider.url, json=payload)
            if response.status_code == 429 and wait is not None:
                logger.info("Embedding provider is rate-limiting; retrying in %s seconds", wait)
                self._sleep(wait)
                continue
            break
        if response.is_error:
            # The provider's own explanation helps debugging and never contains our key.
            detail = response.text[:200]
            raise EmbeddingError(
                f"The embedding provider answered {response.status_code}: {detail}{self._hint}"
            )
        return response


def build_embedder(
    settings: Settings,
    transport: httpx2.BaseTransport | None = None,  # tests pass a fake here
) -> Embedder:
    """Create the embedder that the settings ask for."""
    name = settings.embedding_provider.strip().lower()
    if name == "fake":
        return FakeEmbedder()
    if name == "ollama":
        local = ollama_provider(settings.ollama_url)
        model = settings.embedding_model or local.default_model
        return ApiEmbedder(local, model, api_key="", transport=transport)
    if name not in PROVIDERS:
        choices = ", ".join(["ollama", *PROVIDERS, "fake"])
        raise EmbeddingNotConfigured(
            f"EMBEDDING_PROVIDER is {name!r}, but it must be one of: {choices}."
        )
    # Each provider is only ever given its own key, never another provider's.
    api_keys = {"openai": settings.openai_api_key, "voyage": settings.voyage_api_key}
    api_key = api_keys[name].get_secret_value()
    if not api_key:
        raise EmbeddingNotConfigured(
            f"{name.upper()}_API_KEY is not set, and the {name} provider needs it. "
            "Add it to .env, or set EMBEDDING_PROVIDER=fake to run without a key."
        )
    provider = PROVIDERS[name]
    model = settings.embedding_model or provider.default_model
    return ApiEmbedder(provider, model, api_key, transport)
