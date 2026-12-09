"""Bounded model check of stream host health against its documented rules.

Every sequence of failures, successes, admission checks and clock steps up to DEPTH
runs against the real functions and a spec written from docs/decisions.md::host_health.py.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

import pytest

from leaksheet import host_health

DEPTH = int(os.environ.get("LEAKSHEET_MODEL_DEPTH") or (6 if os.environ.get("HYPOTHESIS_PROFILE") == "nightly" else 4))
P = "pillows"
LINKS = ("https://pillows.su/f/a", "https://pillows.su/f/b")
# Steps straddle every threshold: the soft window, the half-open delay and the probe lease.
WAITS = (1, host_health._PROBE_LEASE_S + 1, host_health._SOFT_WINDOW_S + 1, host_health.HALF_OPEN_AFTER_S + 1)
EVENTS = (
    *(("soft", link) for link in LINKS),
    ("hard", LINKS[0]),
    ("ok",),
    ("ask",),
    *(("wait", w) for w in WAITS),
)


@dataclass
class Spec:
    down: bool = False
    retry_at: float = 0.0
    failures: list[tuple[float, str]] = field(default_factory=list)

    def fail(self, now: float, link: str, hard: bool) -> None:
        if self.down:
            self.retry_at = now + host_health.HALF_OPEN_AFTER_S
            return
        self.failures = [f for f in self.failures if now - f[0] <= host_health._SOFT_WINDOW_S] + [(now, link)]
        distinct = {f[1] for f in self.failures}
        if hard or (len(self.failures) >= host_health._SOFT_FAILURES and len(distinct) >= host_health._SOFT_DISTINCT_LINKS):
            self.down, self.retry_at, self.failures = True, now + host_health.HALF_OPEN_AFTER_S, []

    def ok(self) -> None:
        self.down, self.retry_at, self.failures = False, 0.0, []

    def admits(self, now: float) -> bool:
        if not self.down:
            return True
        if now < self.retry_at:
            return False
        self.retry_at = now + host_health._PROBE_LEASE_S
        return True

    def copy(self) -> Spec:
        return Spec(self.down, self.retry_at, list(self.failures))


def test_host_health_matches_its_spec_on_every_sequence(monkeypatch):
    clock = [1_000_000.0]
    monkeypatch.setattr(host_health.time, "time", lambda: clock[0])
    path = host_health._path()
    path.parent.mkdir(parents=True, exist_ok=True)
    explored = 0

    def snapshot() -> bytes | None:
        return path.read_bytes() if path.exists() else None

    def restore(saved: bytes | None) -> None:
        if saved is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(saved)
        host_health._cache = None  # an in-place restore can keep the inode and mtime tick

    def apply(event: tuple, spec: Spec, trail: list) -> None:
        now = clock[0]
        kind = event[0]
        if kind in ("soft", "hard"):
            host_health.record_failure(P, event[1], hard=kind == "hard", error="x")
            spec.fail(now, event[1], kind == "hard")
        elif kind == "ok":
            host_health.record_success(P)
            spec.ok()
        elif kind == "ask":
            admitted = host_health.refusing(P) is None
            assert admitted == spec.admits(now), trail
        else:
            clock[0] += event[1]
        assert (host_health.down(P) is not None) == spec.down, trail

    def explore(spec: Spec, trail: list, depth: int) -> None:
        nonlocal explored
        explored += 1
        if depth == DEPTH:
            return
        for event in EVENTS:
            saved, saved_clock, child = snapshot(), clock[0], spec.copy()
            apply(event, child, [*trail, event])
            explore(child, [*trail, event], depth + 1)
            restore(saved)
            clock[0] = saved_clock

    explore(Spec(), [], 0)
    assert explored == sum(len(EVENTS) ** d for d in range(DEPTH + 1))


@pytest.mark.parametrize("asks", [2, 5])
def test_one_admission_per_lease_when_due(monkeypatch, asks):
    clock = [1_000_000.0]
    monkeypatch.setattr(host_health.time, "time", lambda: clock[0])
    host_health.record_failure(P, LINKS[0], hard=True, error="x")
    clock[0] += host_health.HALF_OPEN_AFTER_S
    assert [host_health.refusing(P) is None for _ in range(asks)] == [True] + [False] * (asks - 1)
    clock[0] += host_health._PROBE_LEASE_S
    assert host_health.refusing(P) is None
