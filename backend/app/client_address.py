"""Which network address a request comes from, for counting wrong passwords."""

from ipaddress import IPv6Address, IPv6Network, ip_address

from fastapi import Request

from app.config import get_settings


def client_address(request: Request) -> str:
    """The address to count this request under.

    Normally that is the address of the connection. Behind a proxy every
    connection comes from the proxy, which writes the address it saw at the end
    of the X-Forwarded-For header. Only that last entry is used: the others were
    sent by the visitor, who can write anything there.
    """
    connected_from = request.client.host if request.client else ""
    if get_settings().behind_proxy:
        # The header can be on several lines, which together are one list.
        entries = ",".join(request.headers.getlist("x-forwarded-for")).split(",")
        return _shortened(entries[-1].strip()) or connected_from
    return _shortened(connected_from) or connected_from


def _shortened(address: str) -> str | None:
    """The part of an address that stands for one visitor, or None if it is not an address.

    One IPv6 connection owns all addresses that start with the same 64 bits, and
    could use a new one for every guess. So only those 64 bits count.
    """
    try:
        ip = ip_address(address)
    except ValueError:
        return None
    if not isinstance(ip, IPv6Address):
        return str(ip)
    if ip.ipv4_mapped:  # an IPv4 address in IPv6 form, such as ::ffff:203.0.113.9
        return str(ip.ipv4_mapped)
    return str(IPv6Network((int(ip), 64), strict=False))
