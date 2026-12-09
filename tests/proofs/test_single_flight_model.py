"""Bounded model check of the per-worker single-flight parse (api._parse_once).

Every sequence up to DEPTH of callers joining, callers cancelling, and the upstream
parse finishing or failing, checked against what each caller must observe.
"""

from __future__ import annotations

import asyncio
import itertools
import os

from leaksheet import api
from leaksheet.models import Artist

DEPTH = int(os.environ.get("LEAKSHEET_MODEL_DEPTH") or (7 if os.environ.get("HYPOTHESIS_PROFILE") == "nightly" else 5))
URL = "https://docs.google.com/spreadsheets/d/model-check-tracker/htmlview"
EVENTS = ("join", "cancel", "finish", "fail")


async def _run(trail: tuple[str, ...], monkeypatch) -> None:
    upstream: list[asyncio.Future] = []

    async def fake_fetch(url, **_kw):
        gate = asyncio.get_running_loop().create_future()
        upstream.append(gate)
        return await gate

    async def no_art(*_a, **_kw):
        return None

    monkeypatch.setattr(api, "async_fetch_and_parse", fake_fetch)
    monkeypatch.setattr(api, "_warm_era_art", no_art)
    api._parses.clear()

    callers: list[tuple[asyncio.Task, int]] = []  # (task, upstream generation it joined)
    cancelled: set[int] = set()
    outcomes: dict[int, object] = {}  # generation -> Artist or the exception

    async def settle() -> None:
        for _ in range(6):
            await asyncio.sleep(0)

    for event in trail:
        live = [g for g in upstream if not g.done()]
        if event == "join":
            before = len(upstream)
            task = asyncio.create_task(api._parse_once(URL, cache_ttl=0, use_cache=False, write_cache=False))
            await settle()
            # Joins a running parse, or starts exactly one new one.
            assert len(upstream) == before + (0 if live else 1), trail
            callers.append((task, len(upstream) - 1))
        elif event == "cancel":
            waiting = [i for i, (t, _g) in enumerate(callers) if not t.done() and i not in cancelled]
            if waiting:
                callers[waiting[-1]][0].cancel()
                cancelled.add(waiting[-1])
        elif live and event == "finish":
            outcomes[len(upstream) - 1] = Artist(name="Moon Tape", slug="moon-tape", eras=[])
            live[0].set_result(outcomes[len(upstream) - 1])
        elif live and event == "fail":
            outcomes[len(upstream) - 1] = RuntimeError("upstream down")
            live[0].set_exception(outcomes[len(upstream) - 1])
        await settle()
        # At most one upstream parse runs for the key at any moment.
        assert sum(not g.done() for g in upstream) <= 1, trail

    for i, (task, gen) in enumerate(callers):
        if i in cancelled:
            continue
        # Another caller's cancel never reaches this one.
        assert task.done() == (gen in outcomes), trail
        if gen in outcomes:
            assert task.done(), trail
            want = outcomes[gen]
            if isinstance(want, Exception):
                assert task.exception() is want, trail
            else:
                assert task.result()[0] is want, trail
    # A finished parse leaves no entry behind, so the next caller starts a fresh one.
    if upstream and upstream[-1].done():
        assert not api._parses, trail
    for task, _gen in callers:
        task.cancel()
    for gate in upstream:
        if not gate.done():
            gate.cancel()
    await settle()


async def test_single_flight_on_every_sequence(monkeypatch):
    runs = 0
    for depth in range(1, DEPTH + 1):
        for trail in itertools.product(EVENTS, repeat=depth):
            await _run(trail, monkeypatch)
            runs += 1
    assert runs == sum(len(EVENTS) ** d for d in range(1, DEPTH + 1))
