"""Which network address a request is counted under."""

import pytest
from starlette.requests import Request

from app.client_address import client_address
from app.config import get_settings


def request(*forwarded_for: str, socket: str | None = "10.0.0.7") -> Request:
    """A request from `socket`, with one X-Forwarded-For header line for each value."""
    return Request(
        {
            "type": "http",
            "headers": [(b"x-forwarded-for", line.encode()) for line in forwarded_for],
            "client": (socket, 40000) if socket else None,
        }
    )


@pytest.fixture
def behind_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "behind_proxy", True)


def test_without_a_proxy_the_header_is_ignored() -> None:
    # Anybody can send this header, so it means nothing unless a proxy wrote it.
    assert client_address(request("203.0.113.9")) == "10.0.0.7"


@pytest.mark.usefixtures("behind_proxy")
def test_behind_a_proxy_only_the_last_entry_counts() -> None:
    # The proxy adds the address it saw at the end. What comes before was sent by the visitor.
    assert client_address(request("1.1.1.1, 2.2.2.2, 203.0.113.9")) == "203.0.113.9"


@pytest.mark.usefixtures("behind_proxy")
def test_with_several_header_lines_the_last_entry_of_the_last_line_counts() -> None:
    assert client_address(request("1.1.1.1", "2.2.2.2, 203.0.113.9")) == "203.0.113.9"


@pytest.mark.usefixtures("behind_proxy")
@pytest.mark.parametrize("nonsense", ["", "unknown", "203.0.113.9,", "1.2.3.4.5", "<script>"])
def test_nonsense_falls_back_to_the_address_of_the_connection(nonsense: str) -> None:
    assert client_address(request(nonsense)) == "10.0.0.7"


@pytest.mark.usefixtures("behind_proxy")
def test_without_the_header_the_address_of_the_connection_counts() -> None:
    assert client_address(request()) == "10.0.0.7"


@pytest.mark.usefixtures("behind_proxy")
def test_two_ipv6_addresses_of_one_connection_are_one_address() -> None:
    # A home or a server gets 64 bits' worth of addresses and can use a new one each time.
    first = client_address(request("2001:db8:1:2::1"))

    assert client_address(request("2001:db8:1:2:ffff:ffff:ffff:ffff")) == first
    assert client_address(request("2001:db8:1:3::1")) != first


@pytest.mark.usefixtures("behind_proxy")
def test_an_ipv4_address_written_as_ipv6_is_still_an_ipv4_address() -> None:
    # All of these start with the same 64 bits, so they would otherwise all be one visitor.
    assert client_address(request("::ffff:203.0.113.9")) == "203.0.113.9"


def test_an_ipv6_connection_is_shortened_too() -> None:
    assert client_address(request(socket="2001:db8:1:2::1")) == "2001:db8:1:2::/64"


def test_a_connection_without_an_address_is_no_reason_to_fail() -> None:
    assert client_address(request(socket=None)) == ""
    assert client_address(request(socket="testclient")) == "testclient"
