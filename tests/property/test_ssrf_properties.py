"""_ip_is_public refuses every non-global address, however an IPv6 form wraps an IPv4 one."""

from __future__ import annotations

import ipaddress

from hypothesis import given
from hypothesis import strategies as st

from leaksheet.streaming import _ip_is_public

_V4_BLOCKED = [
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
    "192.0.2.0/24", "192.168.0.0/16", "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24",
    "224.0.0.0/4", "240.0.0.0/4",
]
_V6_BLOCKED = ["::/128", "::1/128", "fe80::/10", "fec0::/10", "fc00::/7", "ff00::/8", "2001:db8::/32"]
_GLOBAL = ["8.8.8.8", "1.1.1.1", "93.184.216.34", "151.101.1.69", "2606:4700:4700::1111", "2001:4860:4860::8888"]


def _blocked_v4():
    return st.sampled_from(_V4_BLOCKED).flatmap(lambda net: st.ip_addresses(v=4, network=net))


def _wrapped(v4: ipaddress.IPv4Address) -> list[str]:
    n = int(v4)
    return [f"::ffff:{v4}", str(ipaddress.IPv6Address(n)), str(ipaddress.IPv6Address(int(ipaddress.IPv6Address("64:ff9b::")) + n))]


@given(_blocked_v4() | st.sampled_from(_V6_BLOCKED).flatmap(lambda net: st.ip_addresses(v=6, network=net)))
def test_non_global_addresses_are_refused(ip):
    assert not _ip_is_public(str(ip))


@given(_blocked_v4())
def test_ipv6_forms_of_a_blocked_ipv4_are_refused(v4):
    for form in _wrapped(v4):
        assert not _ip_is_public(form), form


@given(st.sampled_from(_GLOBAL))
def test_known_global_addresses_are_allowed(ip):
    assert _ip_is_public(ip)
    if ":" not in ip:
        assert all(_ip_is_public(form) for form in _wrapped(ipaddress.IPv4Address(ip)))
