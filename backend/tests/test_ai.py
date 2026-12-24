"""The embeddings interface: one way to get vectors, whichever provider is configured."""

import json
import math
from typing import Any

import httpx2
import pytest

from app.ai import (
    PROVIDERS,
    RETRY_WAITS_SECONDS,
    ApiEmbedder,
    EmbeddingError,
    EmbeddingNotConfigured,
    FakeEmbedder,
    build_embedder,
)
from app.config import Settings
from app.models import EMBEDDING_DIMENSIONS


def settings(**overrides: Any) -> Settings:
    """Settings built only from what the test passes in, ignoring any .env file."""
    return Settings(_env_file=None, **overrides)


def vector(first: float) -> list[float]:
    return [first] + [0.0] * (EMBEDDING_DIMENSIONS - 1)


class FakeProvider:
    """Stands in for an embeddings API: records requests and plays back queued responses."""

    def __init__(self, *responses: httpx2.Response) -> None:
        self.requests: list[httpx2.Request] = []
        self.sleeps: list[float] = []
        self._responses = list(responses)

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self._responses.pop(0)

    def embedder(self, provider: str = "voyage", model: str = "voyage-4-lite") -> ApiEmbedder:
        return ApiEmbedder(
            PROVIDERS[provider],
            model=model,
            api_key="test-key",
            transport=httpx2.MockTransport(self.handle),
            sleep=self.sleeps.append,
        )


def ok(*first_values: float) -> httpx2.Response:
    """A successful response carrying one vector per value."""
    data = [{"index": index, "embedding": vector(v)} for index, v in enumerate(first_values)]
    return httpx2.Response(200, json={"data": data})


# --- The fake embedder -------------------------------------------------------


def test_fake_embedder_gives_one_vector_of_the_right_size_per_text() -> None:
    vectors = FakeEmbedder().embed(["one", "two", "three"])

    assert [len(v) for v in vectors] == [EMBEDDING_DIMENSIONS] * 3


def test_fake_embedder_gives_the_same_vector_for_the_same_text() -> None:
    first, second, other = FakeEmbedder().embed(["same", "same", "different"])

    assert first == second
    assert first != other


def test_fake_vectors_have_length_one() -> None:
    [v] = FakeEmbedder().embed(["anything"])

    assert math.sqrt(sum(x * x for x in v)) == pytest.approx(1.0)


def test_fake_embedder_gives_a_question_the_vector_it_gives_the_same_text() -> None:
    fake = FakeEmbedder()

    assert fake.embed_query("same") == fake.embed(["same"])[0]


# --- Real providers, called over HTTP ---------------------------------------


def test_voyage_request_carries_the_key_the_model_and_the_texts() -> None:
    provider = FakeProvider(ok(0.1, 0.2))

    provider.embedder("voyage", "voyage-4-lite").embed(["first text", "second text"])

    [request] = provider.requests
    assert str(request.url) == "https://api.voyageai.com/v1/embeddings"
    assert request.headers["Authorization"] == "Bearer test-key"
    assert json.loads(request.content) == {
        "model": "voyage-4-lite",
        "input": ["first text", "second text"],
        "input_type": "document",
        "output_dimension": EMBEDDING_DIMENSIONS,
    }


def test_openai_request_asks_for_vectors_of_our_size() -> None:
    provider = FakeProvider(ok(0.1))

    provider.embedder("openai", "text-embedding-3-small").embed(["a text"])

    [request] = provider.requests
    assert str(request.url) == "https://api.openai.com/v1/embeddings"
    assert json.loads(request.content) == {
        "model": "text-embedding-3-small",
        "input": ["a text"],
        "dimensions": EMBEDDING_DIMENSIONS,
    }


def test_voyage_is_told_when_a_text_is_a_question() -> None:
    # Voyage embeds a question differently from the passages it is matched against.
    provider = FakeProvider(ok(0.1))

    for_question = provider.embedder("voyage", "voyage-4-lite").embed_query("a question")

    [request] = provider.requests
    assert json.loads(request.content) == {
        "model": "voyage-4-lite",
        "input": ["a question"],
        "input_type": "query",
        "output_dimension": EMBEDDING_DIMENSIONS,
    }
    assert for_question == vector(0.1)


def test_openai_embeds_a_question_the_way_it_embeds_a_passage() -> None:
    provider = FakeProvider(ok(0.1))

    provider.embedder("openai", "text-embedding-3-small").embed_query("a question")

    [request] = provider.requests
    assert json.loads(request.content) == {
        "model": "text-embedding-3-small",
        "input": ["a question"],
        "dimensions": EMBEDDING_DIMENSIONS,
    }


def test_vectors_come_back_in_the_order_of_the_texts() -> None:
    out_of_order = [
        {"index": 1, "embedding": vector(0.2)},
        {"index": 0, "embedding": vector(0.1)},
    ]
    provider = FakeProvider(httpx2.Response(200, json={"data": out_of_order}))

    vectors = provider.embedder().embed(["first", "second"])

    assert [v[0] for v in vectors] == [0.1, 0.2]


def test_a_rate_limited_request_is_retried_after_a_pause() -> None:
    provider = FakeProvider(httpx2.Response(429), ok(0.1))

    vectors = provider.embedder().embed(["a text"])

    assert len(vectors) == 1
    assert provider.sleeps == [RETRY_WAITS_SECONDS[0]]


def test_it_gives_up_when_the_rate_limit_does_not_clear() -> None:
    always_limited = [httpx2.Response(429) for _ in range(len(RETRY_WAITS_SECONDS) + 1)]
    provider = FakeProvider(*always_limited)

    with pytest.raises(EmbeddingError):
        provider.embedder().embed(["a text"])

    assert provider.sleeps == list(RETRY_WAITS_SECONDS)


def test_a_rejected_request_is_an_error_and_is_not_retried() -> None:
    provider = FakeProvider(httpx2.Response(401, json={"detail": "Invalid API key"}))

    with pytest.raises(EmbeddingError, match="401"):
        provider.embedder().embed(["a text"])

    assert provider.sleeps == []


def test_a_network_failure_is_an_error() -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=request)

    embedder = ApiEmbedder(
        PROVIDERS["voyage"], "voyage-4-lite", "test-key", transport=httpx2.MockTransport(refuse)
    )

    with pytest.raises(EmbeddingError):
        embedder.embed(["a text"])


def test_the_wrong_number_of_vectors_is_an_error() -> None:
    provider = FakeProvider(ok(0.1))  # one vector for two texts

    with pytest.raises(EmbeddingError):
        provider.embedder().embed(["first", "second"])


def test_a_vector_of_the_wrong_size_is_an_error() -> None:
    too_short = {"data": [{"index": 0, "embedding": [0.1, 0.2, 0.3]}]}
    provider = FakeProvider(httpx2.Response(200, json=too_short))

    with pytest.raises(EmbeddingError):
        provider.embedder().embed(["a text"])


def test_an_error_never_contains_the_api_key() -> None:
    provider = FakeProvider(httpx2.Response(401, text="bad key"))

    with pytest.raises(EmbeddingError) as raised:
        provider.embedder().embed(["a text"])

    assert "test-key" not in str(raised.value)


# --- Choosing the provider from settings ------------------------------------


def test_openai_is_the_provider_unless_another_is_chosen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EMBEDDING_PROVIDER")  # the test setup chooses "fake"; undo that here

    embedder = build_embedder(settings(openai_api_key="k"))

    assert isinstance(embedder, ApiEmbedder)
    assert embedder.model == "text-embedding-3-small"


def test_the_fake_provider_needs_no_key() -> None:
    embedder = build_embedder(settings(embedding_provider="fake"))

    assert isinstance(embedder, FakeEmbedder)
    assert embedder.model == "fake"


def test_a_real_provider_uses_its_default_model_unless_one_is_set() -> None:
    default = build_embedder(settings(embedding_provider="voyage", voyage_api_key="k"))
    chosen = build_embedder(
        settings(embedding_provider="voyage", voyage_api_key="k", embedding_model="voyage-4")
    )

    assert default.model == "voyage-4-lite"
    assert chosen.model == "voyage-4"


def test_provider_names_are_not_case_sensitive() -> None:
    embedder = build_embedder(settings(embedding_provider="OpenAI", openai_api_key="k"))

    assert embedder.model == "text-embedding-3-small"


def test_each_provider_is_sent_its_own_key_and_no_other() -> None:
    provider = FakeProvider(ok(0.1), ok(0.1))
    transport = httpx2.MockTransport(provider.handle)
    keys = {"openai_api_key": "openai-key", "voyage_api_key": "voyage-key"}

    build_embedder(settings(embedding_provider="openai", **keys), transport).embed(["a text"])
    build_embedder(settings(embedding_provider="voyage", **keys), transport).embed(["a text"])

    sent = [(request.url.host, request.headers["Authorization"]) for request in provider.requests]
    assert sent == [
        ("api.openai.com", "Bearer openai-key"),
        ("api.voyageai.com", "Bearer voyage-key"),
    ]


@pytest.mark.parametrize(
    ("provider", "missing"), [("openai", "OPENAI_API_KEY"), ("voyage", "VOYAGE_API_KEY")]
)
def test_a_provider_without_its_key_names_the_variable_to_set(provider: str, missing: str) -> None:
    no_keys = settings(embedding_provider=provider, openai_api_key="", voyage_api_key="")

    with pytest.raises(EmbeddingNotConfigured, match=missing):
        build_embedder(no_keys)


def test_an_unknown_provider_is_a_configuration_error() -> None:
    with pytest.raises(EmbeddingNotConfigured, match="EMBEDDING_PROVIDER"):
        build_embedder(settings(embedding_provider="nonesuch", openai_api_key="k"))


# --- Ollama: a model running on this machine ---------------------------------


def ollama(provider: FakeProvider, **overrides: Any) -> Any:
    chosen = settings(embedding_provider="ollama", openai_api_key="openai-key", **overrides)
    return build_embedder(chosen, httpx2.MockTransport(provider.handle))


def test_ollama_needs_no_key_and_uses_bge_m3_unless_another_model_is_set() -> None:
    default = build_embedder(settings(embedding_provider="ollama"))
    chosen = build_embedder(settings(embedding_provider="ollama", embedding_model="other-model"))

    assert default.model == "bge-m3"
    assert chosen.model == "other-model"


def test_ollama_is_asked_at_the_address_in_the_settings() -> None:
    provider = FakeProvider(ok(0.1))

    ollama(provider, ollama_url="http://my-laptop:11434/").embed(["a text"])

    request = provider.requests[0]
    assert str(request.url) == "http://my-laptop:11434/v1/embeddings"
    assert json.loads(request.content) == {"model": "bge-m3", "input": ["a text"]}


def test_ollama_is_never_sent_a_key() -> None:
    provider = FakeProvider(ok(0.1))

    ollama(provider).embed(["a text"])

    assert "Authorization" not in provider.requests[0].headers


def test_when_ollama_cannot_be_reached_the_error_says_to_start_it() -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused")

    embedder = build_embedder(settings(embedding_provider="ollama"), httpx2.MockTransport(refuse))

    with pytest.raises(EmbeddingError, match="Ollama is running"):
        embedder.embed(["a text"])


def test_when_ollama_lacks_the_model_the_error_gives_the_command_that_downloads_it() -> None:
    provider = FakeProvider(httpx2.Response(404, json={"error": "model not found"}))

    with pytest.raises(EmbeddingError, match="ollama pull bge-m3"):
        ollama(provider).embed(["a text"])
