"""Single-writer model of the parsed cache: an empty or collapsed parse never replaces a good entry."""

from __future__ import annotations

import itertools
import json
import time as real_time
from types import SimpleNamespace
from unittest import mock

from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from leaksheet import fetcher
from leaksheet.models import Artist, Era, Section, Song, SongVersion

_URLS = itertools.count()


def _artist(versions: int) -> Artist:
    songs = [Song(base_name=f"s{n}", versions=[SongVersion(name=f"s{n}")]) for n in range(versions)]
    return Artist(name="Moon Tape", slug="moon-tape", eras=[Era(name="Glass Era", sections=[Section(songs=songs)])])


class CacheMachine(RuleBasedStateMachine):
    def __init__(self):
        super().__init__()
        self.url = f"https://docs.google.com/spreadsheets/d/model-{next(_URLS)}/htmlview"
        self.key = fetcher._cache_key(self.url)
        self.now = 1_000_000.0
        # The oracle's own peak: the most versions written since the guard window last expired.
        self.peak: int | None = None
        # Only time() is faked: the rest of the clock module stays real.
        clock = SimpleNamespace(time=lambda: self.now)
        self._patch = mock.patch.object(fetcher, "time", mock.Mock(wraps=real_time, **{"time.side_effect": clock.time}))
        self._patch.start()

    def teardown(self):
        self._patch.stop()

    def _meta(self) -> dict:
        return fetcher._read_meta(self.key)

    def _body(self) -> bytes | None:
        path = fetcher.CACHE_DIR / f"{self.key}.parsed.json"
        return path.read_bytes() if path.exists() else None

    @rule(n=st.integers(1, 200), failed=st.integers(0, 2))
    def write_parse(self, n, failed):
        self._write(n, failed)

    @rule(failed=st.integers(0, 2))
    def write_empty_parse(self, failed):
        self._write(0, failed)

    @rule(seconds=st.integers(0, 3 * fetcher.COLLAPSE_GUARD_TTL) | st.sampled_from([1, fetcher.COLLAPSE_GUARD_TTL, fetcher.SERVE_STALE_TTL]))
    def advance(self, seconds):
        self.now += seconds

    @rule()
    def drop(self):
        fetcher.drop_cached_entry(self.url)
        self.peak = None
        assert self._body() is None
        assert fetcher.get_cached_parsed_bytes(self.url) is None

    @rule()
    def lose_parsed_file(self):
        (fetcher.CACHE_DIR / f"{self.key}.parsed.json").unlink(missing_ok=True)
        self.peak = None
        assert fetcher.get_cached_parsed_bytes(self.url) is None

    def _write(self, n: int, failed: int) -> None:
        before_meta, before_body = self._meta(), self._body()
        fetcher._set_cached_parsed(self.url, _artist(n), failed_tabs=failed)
        if before_body is None:
            # Nothing to protect: only an empty parse is refused.
            assert (self._body() is not None) == (n > 0)
            self.peak = n or None
            return
        old = before_meta.get("total_versions")
        age = self.now - before_meta.get("parsed_timestamp", 0)
        # Compared with the peak, not the last write: accepted partials must not ratchet it down.
        refused = n == 0 or (
            self.peak is not None and age <= fetcher.COLLAPSE_GUARD_TTL and n < self.peak * fetcher.CACHE_COLLAPSE_RATIO
        )
        if refused:
            assert self._body() == before_body
            assert self._meta() == before_meta
        elif self._meta() == before_meta:
            # Failed tab loads widen the protected window to SERVE_STALE_TTL; a rewrite of the same
            # parse at the same instant also leaves the meta as it was.
            assert (failed and age <= fetcher.SERVE_STALE_TTL) or (old == n and age == 0)
        else:
            assert self._meta()["total_versions"] == n
            expired = age > (fetcher.SERVE_STALE_TTL if failed else fetcher.COLLAPSE_GUARD_TTL)
            self.peak = n if expired or self.peak is None else max(self.peak, n)

    @invariant()
    def entry_never_drops_below_the_peak(self):
        # Each accepted write either clears the ratio against the peak or, past the window, resets it.
        body = self._body()
        if body is not None and self.peak:
            assert json.loads(body)["total_versions"] >= self.peak * fetcher.CACHE_COLLAPSE_RATIO

    @invariant()
    def stored_entry_is_never_empty(self):
        meta = self._meta()
        if self._body() is not None and meta:
            assert meta.get("total_versions") != 0

    @invariant()
    def stored_bytes_match_their_hash(self):
        body, meta = self._body(), self._meta()
        if body is not None and meta.get("content_hash"):
            assert fetcher.content_hash(body) == meta["content_hash"]
            assert json.loads(body)["total_versions"] == meta["total_versions"]

    @invariant()
    def served_entry_is_consistent(self):
        served = fetcher.get_cached_parsed_bytes(self.url)
        if served is not None:
            body, etag, _age = served
            assert fetcher.content_hash(body) == etag
            assert json.loads(body)["total_versions"] > 0


TestCacheMachine = CacheMachine.TestCase
