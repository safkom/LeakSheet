# AGENTS.md

LeakSheet parses Google Sheets music-leak trackers into JSON (FastAPI, `leaksheet/`) for native
SwiftUI apps (`LeakSheet-iOS/`: iOS and macOS from one project).

## Commands

- `uv run pytest` — the offline gate: markers exclude `live`/`accuracy`/`slow`, and
  `tests/conftest.py` refuses network access.
- `uv run pytest -m live` (real trackers) · `uv run pytest -m accuracy` (local corpus + labels)
- `uv run python -m tests.tools.weekly_check` — accuracy, live, yetracker.cc and artist photo
  checks together, with a macOS notification. `--install` runs it every Sunday at 11:00 on this
  Mac (launchd).
- `uv run ruff check .`
- `cd LeakSheet-iOS && swiftlint lint --only-rule no_comments` — the Swift comment ban (the
  Python one is in the offline gate).
- `uv run uvicorn leaksheet.api:app --reload` — local API on :8000.
- `uv run python -m tests.parse.test_wire_contract` — regenerate the Swift contract fixture
  after an intended change to the `/sheet` wire format.
- `uv run python -m tests.parse.test_link_rule_contract` — regenerate `stream_links.json`, the
  stream-host and tracker-URL vectors the Swift resolver and normalizer replay, after an
  intended change to a link rule.
- `uv run python tests/tools/yetracker_diff.py` — diff the Ye parse against yetracker.cc, an
  independent parser. Run it after parser changes.
- `uv run python -m tests.tools.artist_photos [--check]` — look up a photo for each tracker name
  that has no line in `leaksheet/artist_photos.json`. Look at every new photo before a commit:
  the lookup goes by name. The weekly check runs `--check`.
- `k6 run tests/load/api.js` — load test of the hot paths; CI runs it on the Docker image
  with a seeded cache. `k6 run -e PROFILE=smoke tests/load/journey.js` — an app user's journey
  through the public domain (profiles in the file header; the `load-prod` workflow runs it too).
- `uv run mutmut run "leaksheet.<module>*"` — mutation testing of one module; then
  `uv run mutmut results` and `uv run mutmut show <name>` for survivors. Never run it bare on a
  laptop for a quick check (about 9 minutes).
- `uv run python -m tests.tools.mutation_diff [--base main]` — mutation-test only the functions
  changed since `main` (a few minutes), against each module's baseline score. Run it before a commit.
- `uv run python -m tests.tools.mutation_gate [--update]` — the ratchet against
  `tests/mutation_baseline.json`. `--update` only after a clean full run (`rm -rf mutants && uv run mutmut run`).
- `HYPOTHESIS_PROFILE=nightly uv run pytest tests/property` — property tests at 2,000 examples;
  profiles are `dev` (100, default), `ci` (set when `CI` is) and `nightly`. The schema fuzz scales too.
- `cd tests/proofs && PYTHONPATH=../.. uv run crosshair check --analysis_kind=asserts crosshair_checks.py` —
  the CrossHair proofs of `docs/invariants.md` (minutes per contract).
- CI runs these in the `nightly-hardening` job when `NIGHTLY=1` is set on a scheduled or web pipeline.
- iOS: the Xcode MCP (`mcp__xcode__*`: BuildProject, RunAllTests) or
  `xcodebuild test -project LeakSheet-iOS/LeakSheet.xcodeproj -scheme LeakSheet -destination 'platform=iOS Simulator,name=iPhone 17 Pro'`.
  Also build the `My Mac` destination: it compiles its own views. `MacViewTests`,
  `MacPanelTests`, `MacLayoutTests` and `MacBrowseTests` run only there:
  `-only-testing:LeakSheetTests/MacViewTests -only-testing:LeakSheetTests/MacPanelTests -only-testing:LeakSheetTests/MacLayoutTests -only-testing:LeakSheetTests/MacBrowseTests -destination 'platform=macOS' PRODUCT_BUNDLE_IDENTIFIER=local.leaksheet.tests CODE_SIGN_IDENTITY=- DEVELOPMENT_TEAM=`
  (its own bundle id keeps the tests away from the data of the installed app).
- Deploy: `ops/deploy.sh` on the server. Never `docker compose up` in the checkout.

## Repositories

- GitLab (`origin`, gitlab.bevk.me, tailnet only) is the primary: branches and merge requests
  live there, and `.gitlab-ci.yml` runs the offline gate, scanners and SonarQube on its runner.
- GitHub (`github` remote) is the public mirror, pushed by GitLab's push mirror. GitHub Actions
  (`.github/workflows`) runs the Apple targets, which need a macOS runner GitLab does not have.
  Never merge on GitHub: the next mirror push would overwrite it.
- Dependency updates: Renovate (`renovate.json`) runs from a weekly GitLab pipeline schedule and
  opens merge requests. Swift packages live in the Xcode project, which it cannot read.

## Layout

- `leaksheet/api.py` — the app: middleware, lifespan, `/health`, and the routers below
- `leaksheet/sheet_routes.py` — `/sheet` (ETag, stale-while-revalidate, NDJSON progress), `/cache/clear`
- `leaksheet/covers.py` — `/image-proxy`, cover storage and warming · `leaksheet/tracker_feed.py` — `/trackers`
- `leaksheet/artist_photos.py` — the checked photo list (`artist_photos.json`) that `/trackers` joins
- `leaksheet/stream_proxy.py` — `/stream` (ranges, sniffing), `/hosts` · `leaksheet/metadata.py` — `/metadata`
- `leaksheet/rate_limit.py`, `leaksheet/app_logging.py` (log lines, Sentry; imported before any route),
  `leaksheet/media_types.py`, `leaksheet/http_helpers.py` — what the routes share
- `leaksheet/fetcher.py` — fetching, tab discovery, disk cache · `leaksheet/parser.py` — HTML → `Artist`
- `leaksheet/models.py` — Pydantic models; their `dict()` overrides define the wire format
- `leaksheet/sheets_api.py` — content tabs via one Sheets API v4 call (`LEAKSHEET_GOOGLE_API_KEY`);
  `parser.extract_grid` turns its JSON into the rows `extract_table` gives for htmlview
- `leaksheet/evolution.py` — links the versions of one song across titles and eras, and orders them
- `leaksheet/prewarm.py` — picks the catalogue tracker the daily refresh loop in `sheet_routes.py` loads next
- `leaksheet/streaming.py` — stream URL resolution and the SSRF-guarded httpx transport
- `leaksheet/host_health.py` — which stream hosts are down, probed once a minute and shared by the workers
- `leaksheet/tracker_seed.py` — the built-in tracker list, whose hosts are trusted without the ArtistGrid feed
- `leaksheet/config.py` — column aliases, host allowlists, `VERSION` (read from pyproject.toml)
- `tests/` — `unit/`, `parse/`, `fetch/`, `api/` (offline gate), `live/`, `quality/`
  (accuracy), `fixtures/synthetic/` (invented content only), `tools/`
- `LeakSheet-iOS/Shared/` — models, services (APIClient, CacheService, AudioEngine,
  PlaybackQueueLogic), view models; `LeakSheet/` iOS + macOS views
- `web/` — the nginx front (config only) · `ops/` — deploy script, CasaOS app definitions

## Invariants

- Never commit real tracker content (DMCA). Tests use `tests/fixtures/synthetic/` only.
- The API runs 3 gunicorn workers: anything in process memory (rate limiter, single-flight,
  backoff, caches) is per worker. After changing the worker model, grep for "per worker".
- Cached parsed bytes are the wire bytes: a serialization change changes every ETag, and
  removing a field needs a `WIRE_VERSION` bump (`leaksheet/fetcher.py`).
- The Swift side decodes some types through explicit CodingKeys (e.g. `MiscEntry`); the
  shared contract fixture fails when the two sides drift.
- Swift: default MainActor isolation; value types used off the main actor are `nonisolated`.

## Working rules

- **No comments.** Say it in a name, a type or a test. A why with no other home goes to
  `docs/decisions.md` / `LeakSheet-iOS/DECISIONS.md`, keyed `file::symbol`. Enforced by
  `tests/unit/test_comment_ban.py` and SwiftLint's `no_comments`; their messages list what may stay.
- **Corrections become checks:** a correction to how code is written lands as a test or lint
  rule whose failure message says what to do instead. A rule here is the last resort; delete
  it once a check enforces it.
- **View changes** show a simulator screenshot of each changed iOS or macOS view in the
  merge request, on synthetic content only.
- **Commits:** subject line plus a body of at most 8 lines.
- **Concurrency, caching and parsing changes** need a failing test first, and an
  adversarial review of the diff before merging, not another review round after it.
- **Plans and reviews:** every plan names its quality focus. On every change that is functional
  suitability, security, reliability and maintainability (ISO 25010). It adds interaction capability
  when the change touches iOS/macOS views. Every review asks two questions. Does the change add
  a layer leak (an upward import, or a module using another's `_private` names)? And for each
  network call, where does its failure show?
- **Fix bug classes, not instances:** when one input shape breaks, add a test that covers
  every place the shape can reach (e.g. `tests/unit/test_regex_linear.py` times every
  compiled regex in `leaksheet/`).
- **CI:** never hide a red job behind `continue-on-error`.
- **Reviews:** verify a finding against the cited lines before acting on it; a reviewer
  that read excerpts reports documented trade-offs as bugs. Check `docs/decisions.md` first.

## Gotchas

- The deploy pulls from the GitHub mirror: wait for GitLab's push mirror before deploying, or
  the script redeploys the old `main` and exits 0. Confirm a deploy by the `commit` in `/health`.
- GitLab is reachable only with the tailnet up; a push that cannot resolve the host means
  Tailscale is off, not that the remote is gone.
- Xcode reorders `project.pbxproj` while it is open: `git checkout` the file before
  committing unless you changed the project on purpose.
- `gh pr merge --auto` merges at once on the mirror (no required checks). Do not use it.
- `tests/tools/yetracker_diff.py` and `-m live` need the network; row counts move daily
  with the tracker, so compare the gaps before and after a change, not the totals.
- Offline scripts that import `leaksheet` outside pytest need `PYTHONPATH=.`.

## Docs

- `docs/decisions.md`, `LeakSheet-iOS/DECISIONS.md` — why non-obvious code is the way it
  is, keyed `file::symbol`; a source site keeps a pointer only on the check's `POINTER_SPOTS`.
- `README.md`, `LeakSheet-iOS/README.md`. Local, untracked notes may live in `AGENTS.local.md`.
- `docs/invariants.md` — implicit invariants, each proved, bounded or refuted, and the check in
  `tests/proofs/` or `tests/property/` that holds it.
- `docs/ROADMAP.md` — deferred work (e.g. a .NET rewrite) and what would trigger it.
