"""The seed script: a scripted visitor that gets the demo companies' newest filings ready."""

from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.sec.client import SUBMISSIONS_URL
from app.seed import DEMO_TICKERS, GIVE_UP_AFTER_SECONDS, POLL_SECONDS, main, seed
from tests.fake_sec import FakeSec, filing_row
from tests.sample_filing import SAMPLE_10K_HTML

ARCHIVE = "https://www.sec.gov/Archives/edgar/data/1234567"
NEWEST_10K_URL = f"{ARCHIVE}/000123456725000001/exmp-20241231.htm"
NEWEST_10Q_URL = f"{ARCHIVE}/000123456724000003/exmp-20240930.htm"


@pytest.fixture
def example_corp(sec: FakeSec) -> None:
    """A company with two annual and two quarterly reports. Only the newest of each can be read."""
    sec.add_company(
        "EXMP",
        1234567,
        "Example Corp",
        [
            filing_row(
                "10-K", "0001234567-25-000001", "2025-02-01", "2024-12-31", "exmp-20241231.htm"
            ),
            filing_row(
                "10-Q", "0001234567-24-000003", "2024-11-01", "2024-09-30", "exmp-20240930.htm"
            ),
            filing_row(
                "10-Q", "0001234567-24-000002", "2024-08-01", "2024-06-30", "exmp-20240630.htm"
            ),
            filing_row(
                "10-K", "0001234567-24-000001", "2024-02-01", "2023-12-31", "exmp-20231231.htm"
            ),
        ],
    )
    # The older filings have no document here: if the script asked for one, it would fail.
    sec.add_document(NEWEST_10K_URL, SAMPLE_10K_HTML)
    sec.add_document(NEWEST_10Q_URL, SAMPLE_10K_HTML)


def filings_of(client: TestClient, ticker: str = "EXMP") -> list[tuple[str, str, str]]:
    filings = client.get(f"/companies/{ticker}").json()["filings"]
    return [(f["form_type"], f["filing_date"], f["status"]) for f in filings]


# --- Against the real API, with a fake SEC behind it ---------------------------


def test_the_newest_10k_and_10q_become_ready_and_older_filings_are_left_alone(
    client: TestClient, example_corp: None
) -> None:
    lines: list[str] = []

    problems = seed(client, ["EXMP"], report=lines.append)

    assert problems == 0
    assert filings_of(client) == [
        ("10-K", "2025-02-01", "ready"),
        ("10-Q", "2024-11-01", "ready"),
        ("10-Q", "2024-08-01", "listed"),
        ("10-K", "2024-02-01", "listed"),
    ]
    assert lines == [
        "EXMP: Example Corp",
        "  10-K filed 2025-02-01: ready",
        "  10-Q filed 2024-11-01: ready",
    ]


def test_running_it_again_asks_the_sec_for_nothing(
    client: TestClient, sec: FakeSec, example_corp: None
) -> None:
    seed(client, ["EXMP"], report=lambda line: None)
    requests_so_far = len(sec.requests)
    lines: list[str] = []

    problems = seed(client, ["EXMP"], report=lines.append)

    assert problems == 0
    assert len(sec.requests) == requests_so_far
    assert lines == [
        "EXMP: Example Corp",
        "  10-K filed 2025-02-01: already ready",
        "  10-Q filed 2024-11-01: already ready",
    ]


def test_an_unknown_ticker_is_reported_and_the_others_are_still_seeded(
    client: TestClient, example_corp: None
) -> None:
    lines: list[str] = []

    problems = seed(client, ["NOPE", "EXMP"], report=lines.append)

    assert problems == 1
    assert lines[0] == "NOPE: No company found for ticker NOPE."
    assert ("10-K", "2025-02-01", "ready") in filings_of(client)


def test_a_filing_that_fails_is_reported_with_the_reason(
    client: TestClient, sec: FakeSec, example_corp: None
) -> None:
    del sec.pages[NEWEST_10Q_URL]  # the SEC answers 404 for the quarterly report
    lines: list[str] = []

    problems = seed(client, ["EXMP"], report=lines.append)

    assert problems == 1
    assert lines == [
        "EXMP: Example Corp",
        "  10-K filed 2025-02-01: ready",
        "  10-Q filed 2024-11-01: failed. The filing could not be downloaded from the SEC.",
    ]


def test_a_company_without_annual_or_quarterly_reports_is_reported(
    client: TestClient, sec: FakeSec
) -> None:
    sec.add_company("FRGN", 7654321, "Foreign Filer plc", [])
    lines: list[str] = []

    problems = seed(client, ["FRGN"], report=lines.append)

    assert problems == 1
    assert lines == ["FRGN: Foreign Filer plc", "  no annual or quarterly reports are listed"]


def test_it_stops_when_the_sites_daily_limit_is_used_up(
    client: TestClient, sec: FakeSec, example_corp: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "max_ingests_per_day", 1)
    sec.add_company("NEXT", 7654321, "Next Corp", [])
    lines: list[str] = []

    problems = seed(client, ["EXMP", "NEXT"], report=lines.append)

    assert problems == 1
    assert lines[-1].startswith("Stopped: This site processes at most 1 new filings a day")
    # It did not go on to the next company: every further filing would be refused too.
    asked_for = [str(request.url) for request in sec.requests]
    assert SUBMISSIONS_URL.format(cik=7654321) not in asked_for


def test_it_stops_at_once_when_the_server_is_not_set_up(client: TestClient) -> None:
    # No fake SEC here: the real client refuses to work without a contact email.
    lines: list[str] = []

    problems = seed(client, ["EXMP", "NEXT"], report=lines.append)

    assert problems == 1
    [only_line] = lines
    assert only_line.startswith("Stopped: ")
    assert "SEC_CONTACT_EMAIL" in only_line


# --- Against a scripted API, to control how long a filing takes ----------------


class SlowApi:
    """Stands in for the Footnote API, with one filing that is slow to become ready."""

    def __init__(self, checks_until_ready: float) -> None:
        self.checks = 0
        self.sleeps: list[float] = []
        self._checks_until_ready = checks_until_ready

    def client(self) -> httpx2.Client:
        return httpx2.Client(
            base_url="http://api.test", transport=httpx2.MockTransport(self.handle)
        )

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if path == "/companies/SLOW":
            company = {"cik": 1, "name": "Slow Corp", "tickers": ["SLOW"]}
            return httpx2.Response(200, json={**company, "filings": [self._filing("listed")]})
        if path == "/filings/1/ingest":
            return httpx2.Response(202, json=self._filing("ingesting"))
        if path == "/filings/1":
            self.checks += 1
            status = "ready" if self.checks > self._checks_until_ready else "ingesting"
            return httpx2.Response(200, json={**self._filing(status), "error": None})
        return httpx2.Response(404, json={"detail": "Not Found"})

    @staticmethod
    def _filing(status: str) -> dict[str, Any]:
        return {"id": 1, "form_type": "10-K", "filing_date": "2025-02-01", "status": status}


def test_it_checks_back_until_the_filing_is_ready() -> None:
    api = SlowApi(checks_until_ready=2)
    lines: list[str] = []

    problems = seed(api.client(), ["SLOW"], sleep=api.sleeps.append, report=lines.append)

    assert problems == 0
    assert api.sleeps == [POLL_SECONDS, POLL_SECONDS]
    assert lines[-1] == "  10-K filed 2025-02-01: ready"


def test_it_gives_up_on_a_filing_that_never_finishes() -> None:
    api = SlowApi(checks_until_ready=float("inf"))
    lines: list[str] = []

    problems = seed(api.client(), ["SLOW"], sleep=api.sleeps.append, report=lines.append)

    assert problems == 1
    assert sum(api.sleeps) == GIVE_UP_AFTER_SECONDS
    assert lines[-1] == "  10-K filed 2025-02-01: still being processed after 10 minutes"


def test_an_api_that_cannot_be_reached_is_reported_instead_of_crashing() -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=request)

    api = httpx2.Client(base_url="http://api.test", transport=httpx2.MockTransport(refuse))
    lines: list[str] = []

    problems = seed(api, ["EXMP"], report=lines.append)

    assert problems == 1
    [only_line] = lines
    assert only_line.startswith("Stopped: ")
    assert "http://api.test" in only_line


# --- The command line -----------------------------------------------------------


def test_the_demo_list_is_ten_tickers_with_no_repeats() -> None:
    assert len(DEMO_TICKERS) == 10
    assert len(set(DEMO_TICKERS)) == 10


@pytest.mark.parametrize(
    "arguments",
    [
        ["--api-url", "localhost:8000"],  # no http:// or https://
        ["../filings/1"],  # not a ticker; would otherwise end up in a URL
    ],
)
def test_the_command_refuses_arguments_that_are_not_what_they_should_be(
    arguments: list[str],
) -> None:
    with pytest.raises(SystemExit):
        main(arguments)
