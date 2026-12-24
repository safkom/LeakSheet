# Invariants register

Implicit invariants of the API, each with where it lives, its status and the check that holds it.

Status:
- **proved**: CrossHair exhausted every path of the contract for all inputs its preconditions allow.
- **bounded**: no counterexample within a stated bound. That bound is either Hypothesis examples, or an
  exhaustive search of a finite event alphabet to depth *k* driven by the real code.
- **refuted**: a counterexample exists. It is pinned as a strict `xfail` until it is fixed.
- **fixed**: it was refuted; the fix turned the `xfail` into a passing check, which now holds it.
- **by construction**: it follows from an OS or library guarantee, and an example test pins the use.

CrossHair runs nightly: `cd tests/proofs && PYTHONPATH=../.. crosshair check --analysis_kind=asserts crosshair_checks.py`.
Leading asserts in a contract are preconditions. `tests/proofs/test_crosshair.py` runs every contract
as a Hypothesis test in the offline gate. Model checks read `LEAKSHEET_MODEL_DEPTH`, else 6-7 under
`HYPOTHESIS_PROFILE=nightly`, else 4-5.

## Cache

| # | Invariant | Where | Status | Check |
|---|---|---|---|---|
| 1 | Past `SERVE_STALE_TTL` the old entry never wins | `fetcher.py::_refuses_collapse` | **proved** (whole-second ages) | `crosshair_checks.py::check_collapse_past_the_window_never_prefers_the_old_entry` |
| 1a | An empty parse is never stored | `fetcher.py::_collapse_reason` | bounded | `tests/property/test_cache_state_machine.py` |
| 1b | Growth always writes; a shrink below 0.8 inside `COLLAPSE_GUARD_TTL` is refused | `fetcher.py::_refuses_collapse` | bounded: CrossHair does not finish the float products in 300 s | `check_collapse_growth_always_writes`, `check_collapse_refuses_a_shrink_inside_the_window` |
| 1c | Lost content tabs are refused only inside `COLLAPSE_GUARD_TTL` | `fetcher.py::_refuses_collapse` | bounded: CrossHair finds no counterexample in 300 s but does not confirm | `check_collapse_lost_tabs_refused_only_inside_the_short_window` |
| 2 | Repeated partial parses cannot ratchet a good entry down | `fetcher.py::_collapse_reason` | **fixed**: 100 → 81 → 66 → 53 → 43 passed, each step at least 0.8 of the last write. The guard now compares with the peak since the window opened, versions and tab entries alike; the cache state machine models the peak | `tests/proofs/test_cache_write_model.py::test_repeated_partials_cannot_ratchet_a_good_entry_down` |
| 3 | The guard check and the write are atomic per entry | `fetcher.py::_set_cached_parsed` | **fixed**: the check ran outside `_entry_lock`, so a writer that passed it landed a partial over a good parse written meanwhile. It now runs under the lock | `test_cache_write_model.py::test_a_partial_parse_never_lands_over_a_good_one_with_two_writers` |
| 4 | Stored bytes match their `content_hash` | `fetcher.py::_set_cached_parsed` | bounded | `test_cache_state_machine.py::stored_bytes_match_their_hash` |
| 4a | A reader never pairs one write's bytes with another's hash | `fetcher.py::get_cached_parsed_bytes` | **fixed**: meta and body were read without `_entry_lock`, so a write between the reads served new bytes under the old ETag. The reader now holds the lock shared | `test_cache_write_model.py::test_a_reader_never_pairs_new_bytes_with_the_old_hash` |
| 5 | `_entry_lock` never has two holders, eviction unlinking idle locks included | `fetcher.py::_entry_lock`, `_remove_idle_lock` | bounded (forced interleaving + 3-thread run) | `tests/proofs/test_eviction_invariants.py` |
| 6 | Eviction never touches image, pointer, shared-state, held-lock or in-flight files; keeps or drops an entry whole; ends at or under the cap; evicts by last write; stops as soon as it is under | `fetcher.py::_evict_sheet_cache` | bounded (Hypothesis; 8 of 8 mutants caught) | `test_eviction_invariants.py` |
| 6a | A cached answer to a URL is what a fresh parse of that URL gives, gids included | `fetcher.py::_entry_url`, `_FetchRun.store` | **fixed**: a gid open on a workbook with no tab named Unreleased stored its tab under the gid-less key, so `#gid=<Snippets>` replaced the tracker for every user; a stale entry's revalidation did it past the guard window. A gid now shares the entry only when proven to open the tracker | `tests/fetch/test_gid_cache_entries.py` |

`eraart_*.json` files in old caches have no writer left. Eviction treats them as ordinary entries, which is harmless.

## Requests

| # | Invariant | Where | Status | Check |
|---|---|---|---|---|
| 7 | One parse per tracker per worker; a cancelled caller never cancels others; every caller gets its own generation's outcome; `_parses` empties | `sheet_routes.py::_parse_once` | bounded (every join/cancel/finish/fail sequence to depth 5; 7 nightly) | `tests/proofs/test_single_flight_model.py` |
| 8 | Downloads per stale entry | `sheet_routes.py::_background_revalidate` | bounded by argument: one per worker (#7), and across workers only the age check dedupes. That allows up to 3 per stale event, or 3 per 15 min while the cache refuses the result | none |
| 9 | An ETag served with a 200 validates to a 304 for the same request, for any display name | `sheet_routes.py::_validated_304`, `_cached_sheet` | bounded | `tests/proofs/test_api_invariants.py::test_a_served_etag_always_validates` |
| 10 | The display-name splice equals a JSON round trip with the name set, and is idempotent | `sheet_routes.py::_with_display_name` | bounded | `test_api_invariants.py::test_display_name_splice_equals_a_json_round_trip` |
| 11 | `If-None-Match` reads back every tag form the API emits | `http_helpers.py::parse_if_none_match` | bounded (CrossHair does not finish string paths) | `check_if_none_match_reads_back_every_emitted_tag` |
| 12 | `normalize_url` is idempotent; every spelling of one sheet has one cache key | `fetcher.py::normalize_url` | bounded | `tests/property/test_url_and_tab_properties.py` |
| 13 | A request's `artist_name` never reaches the shared parse | `sheet_routes.py::_parse_once` | bounded | `test_api_invariants.py::test_a_request_name_never_reaches_the_shared_parse` |
| 14 | Range answers: a 206 stays inside the file, an open end reads to the last byte, a suffix ends at the last byte, an unknown size never promises a 206 | `stream_proxy.py::_plan_range` | **proved** | `crosshair_checks.py::check_range_*` |

## Host health and the Sheets API

| # | Invariant | Where | Status | Check |
|---|---|---|---|---|
| 15 | Soft down = 3 failures in 120 s over 2 links; hard down at once; half-open after 300 s; one admitted probe per 30 s lease across workers | `host_health.py` | bounded (spec vs real code over every event sequence to depth 4: 7,381 states; 6 nightly: 597,871) | `tests/proofs/test_host_health_model.py` |
| 16 | At most one prober per round; the lock is released on exit | `host_health.py::probe_once` | by construction (`LOCK_NB` flock inside `with`) | `tests/unit/test_host_health.py` |
| 16a | One prewarm claim per 5 minutes across workers; a tracker that never loads cannot starve the others | `prewarm.py::claim_due` | by construction (state read and written under one flock) | `tests/unit/test_prewarm.py` |
| 17 | Only the key or the quota pauses the Sheets API, never one document | `sheets_api.py::_exact_titles` | **fixed**: an Office-file sheet answered 400 `FAILED_PRECONDITION`, and the title lookup then paused the API for every tracker in the worker for 60 s. Now only a range 400 triggers the lookup; five document errors are checked | `tests/proofs/test_sheets_api_invariants.py` |

## Wire format and parser

| # | Invariant | Where | Status | Check |
|---|---|---|---|---|
| 18 | Serialization is deterministic and a fixed point (validate, serialize again: same bytes) | `fetcher.py::serialize_artist` | bounded (Hypothesis; all 2,766 local corpus pages) | `test_api_invariants.py::test_serialization_is_a_fixed_point` |
| 19 | Data rows = songs + classified non-song rows | `parser.py::parse_sheet` | bounded | `tests/property/test_parser_bug_properties.py` |
| 20 | Every regex in `leaksheet/` runs in linear time | all modules | bounded | `tests/unit/test_regex_linear.py`, `tests/property/test_models_bug_properties.py` |
| 21 | Name and tag cleaners are idempotent | `fetcher.py::_clean_tab_name`, `_infer_artist_name`, `_strip_title_suffixes` | **fixed**: each stripped one qualifier per call (`"Moon Tape (WIP) (v2)"`, `"()[]"`); each now loops to a fixed point | `tests/property/test_url_and_tab_properties.py`, `test_models_bug_properties.py` |
| 22 | No version number stands in two songs of one evolution, and every version has one place in it | `evolution.py::link_evolutions` | bounded | `tests/property/test_evolution_properties.py` |
| 23 | The number on a tab entry always belongs to a song of the same response, and that song's versions have a complete order | `evolution.py::link_tab_entries` | bounded | `tests/property/test_evolution_properties.py` |

## Other counterexamples found by the bug-class properties

All are **fixed**; the property in `tests/property/` that found each now holds:
- A `dir.` credit needed a space after the dot: `"Moon Tape (dir.Ana Vex)"` kept the credit in the title.
- The `og link(s)` column alias was unreachable, because the header lookup cut at `(`. A notice line
  holding `(` above a column name hid that column too.
- `parse_song_credits` was quadratic on unclosed `(prod.` lines: 64 KB took 0.7 s.
- `/image-proxy` answered 503, not 4xx, to a bad port on an allowlisted host.
- `parse_content_length` accepted `-5`, `+5`, `1_000` and non-ASCII digits.
