# Roadmap

Work we have decided to keep in mind but not schedule. Each item says what would
make it worth picking up.

## Later

### .NET rewrite of the API (ASP.NET Core + AngleSharp)

Not scheduled. Measured 2026-10-16, parsing is at most 1.5 s of a 1.6-12 s cold request
(the rest is downloading tabs), and warm requests serve cached bytes with no parse, so a
port buys little today: an estimated 3-5x on parsing, about 1 s off a 12 s cold Ye load.
The cost is a full port of the parser heuristics, the ~1,200-test suite and
`docs/decisions.md`. The full comparison is in `docs/decisions.md` (Backend language).

Revisit when production `sheet_timing` log lines show the `parse` phase taking more
than half of cold-request time, or when the Python runtime itself becomes the
operational problem.

### Open findings from the 2026-12-24 review

Confirmed in code, Low severity, not fixed. Pick them up when the file is open anyway.

- **Large modules**: `api.py`, `parser.py` and `models.py` hold several subjects each, and modules import
  each other's `_private` names. Split out image and art serving, then metadata, then streams.
  `link_tab_entries` (complexity 32) and `_load_secondary_tabs` (12 parameters) are the functions to split first.
- **`TrackerLoader.load` is untested**: it reaches the network and the cache through singletons. Inject both,
  then cover the fallback, the 304 replay and the queue of picks.
- **Work on the main actor per load**: `SongResolver` is built there after every load and refresh.
- **Saved copy refused after a rename**: the name check for the 304 replay also blocks the offline copy
  (`TrackerLoader.cachedFallback`), although favourites are now keyed by URL.
- **Queue stops at 200 without a word** (`PlaybackQueueLogic.addToQueue`).
- **Slug collisions on the Mac**: two trackers with one artist name share a sidebar row and a view model.
- **A name plus a length is read as a section** when the Era cell is empty and the length is a word such as
  "Snippet": 5 of 111,698 songs in the saved tabs. A fix changes the section rule for every tracker.
- **"Artist - Title" links only through version numbers** in `evolution.py`.
- **Content tabs are missing on tvOS.** Owner decision.
- **Outages reach nobody**: GlitchTip has no alert rule, and nothing watches free disk space. The disk was full
  for half an hour on 2026-12-19 and no message was sent. Owner decision on where alerts go.
- **Tests named after a review round** (`*_a7_kills.py`, `LeakSheetBatchEightTests`, `LeakSheetFixRoundTests`,
  `KeyResolverRoundTwoTests`): move each case to the suite of its subject.
- **Mac app design review not done.** Left for its own session by the owner; the Mac app builds.
  iPad and Apple TV screens were not looked at either.
- **Small iPhone leftovers**: some buttons under 44 points, the keyboard stays after closing a song page, small
  sections open although eras are closed, "0 snippets 0 full HQ" on empty eras, "Lossless" twice in the player.
- **Accuracy tests run nowhere on a schedule**: they were red from 2026-12-03 to 2026-12-24. They need the local
  corpus, so a scheduled run must live on the owner's Mac.

### Open findings from the 2026-12-09 correctness audit

Reproduced (scripts in the audit's ledger entry), Low severity, not yet fixed.

- **Body and hash split by a failed write**: `_set_cached_parsed` replaces the body before the
  meta, so a crash between the two leaves new bytes under the old ETag, and a client holding
  the old copy gets a 304. Name a content-addressed body file in the meta, so that the meta
  replace is the only commit point.
- **304 past the serve window**: `_validated_304` reads the tag and the age in two unlocked meta
  reads; a write between them pairs the old tag with the new age. Read both from one meta read.
- **Cover `?v=` lags one parse**: the era-art warm bumps the version after the payload is
  written, so the first payload with a new cover still names the old version
  (`decisions.md::_era_art_base` says the payload changes exactly when the cover does).
- **Base page with a table skips secondary tabs**: `_parse_base_page` returns without
  `run.load_secondary`, so Misc, Art and content tabs are dropped. Not yet seen in production.
- **Silent network failures**: `_fetch_gid_page` drops the status (a 429 reads as an empty tab);
  cover warm downloads log at DEBUG.

Pick these up with the next fix batch.

### Open findings from the 2026-12-09 practices audit

Confirmed in code, Low severity, not yet fixed.

- **Upstream stream left open**: `_UpstreamBody` closes `resp` in a generator's `finally`, which
  never runs if the client leaves before the body starts; `sniff` catches `Exception`, so a
  `CancelledError` skips `aclose`. Close it through the response's `background` task as well, and
  catch `BaseException` in `sniff`. Needs a check of Starlette's disconnect path first.
- **Lifespan shutdown**: the prober task is cancelled but not awaited, outside `try/finally`.
- **No fsync before `os.replace`**: a power cut can leave an empty `.parsed.json`. Decide whether
  the reader must reject one, or fsync the file (not the directory) before the rename.
- **Gunicorn heartbeat on overlayfs** in plain `docker-compose.yml` (CasaOS mounts tmpfs): add
  `--worker-tmp-dir /dev/shm` to the image's command.
- **Hypothesis `ci` profile** is the library's built-in one: register it next to `dev` and `nightly`.

Pick these up with the next fix batch.

### Open findings from the 2026-11-10 review

Confirmed in code, not yet fixed. Each needs a live check or an owner decision first.

- **Contract fixture that can fail**: most optional fields in `contract.json` are null, so a
  renamed wire key decodes to nil unnoticed. Populate every field and assert the key paths.
- **Stream pool isolation**: `/metadata`, the resolvers and the health prober's resolve step
  share the 50-connection stream client, so slow stream readers can starve them.
- **Harvested tracker hosts are per worker**: persist the list in the cache directory.
- **Failed stream halts auto-advance** (`AudioEngine` `.failed`): skip to the next item, or
  keep stopping. Owner decision.
- **imgur answer without `cdnUrl`**: `docs/decisions.md` (host health) says it counts as the
  host answering; the code counts a soft failure. Pick one. Owner decision.
- **Same-named songs in one era** resolve to the first in the details sheet
  (`ArtistViewModel.resolvedSong`), and the era sheet looks its era up by name.
- **Image cache orphans**: eviction sweeps `img_*.bin` only, not metas or temp files.
- **Apple Music library tally on the main actor** on every tracker-list load
  (`MusicLibraryService.libraryArtists`).
- **A cover that times out is missed for the session** (`ImageCache.loadImage`).

Pick these up when a user reports one, or as the next fix batch.

### Open findings from the 2026-11-23 audit

- **No backups** of the server's `.env`, the GlitchTip database (`pg_dump`), the Uptime
  Kuma data directory or the CasaOS app definitions. The owner deferred it. The target
  (a disk on the server, a pull from the Mac, or a cloud bucket) is the open decision.
- **sentry-sdk 3.0**: `enable_logs` and `send_default_pii` are removed, the logging
  integration becomes opt-in, `ignore_logger_for_sentry_logs` is renamed
  `ignore_logger`, and self-hosted Sentry needs 26.4.2+ for the new span format. It is
  unknown whether GlitchTip accepts it. Migrate on a branch, then confirm in GlitchTip
  that an API log line and an error arrive.
- **Starlette's TestClient** warns that `httpx` support is deprecated in favour of
  `httpx2`. Add `httpx2` to the dev group when a Starlette release drops `httpx`.
- **Badge colours mix three dimensions**: blue is Lossless and also Full, green is OG
  File and also CD Quality, red is Snippet and also Low Quality. One hue family per
  dimension (quality, availability, type) would make the colour readable. Owner decision.
- **Explore Trackers shows initials** where Recent shows cover art for the same tracker.
  `/trackers` carries no artwork; adding it would let the list show covers.
- **Persisted cover keys go stale**: about four `/image-proxy?url=leaksheet:art/v2/<key>`
  requests a day answer 404. The likely cause is a key saved in favourites, history or
  recents that outlives the server's 30-day `_IMAGE_ALIAS_TTL`. Confirm, then fall back to
  the original URL or refresh the key.
- **"OG Filename" without a colon stays in the notes** (Ye: "Love Me The Most [V9]"), so
  the line is neither extracted nor stripped.
- **`BGTaskScheduler.submit` is deprecated** in the iOS 27.2 SDK (`LoadActivity.swift`).
  The replacement, `submitTaskRequest`, calls back on the scheduler's queue, so its
  closure needs `@Sendable`: a main-actor closure there traps, as in 1.0.1. Verify on a
  device.
- **Covers can stall for a whole revalidation**: five `/image-proxy` art-slot requests took
  38 s and finished the instant a background revalidation finished on the same worker.
  The proxy path awaits no parse; the suspects are the shared `to_thread` executor and
  `_resize_slot()`, both busy with the art warm (`_warm_era_art`, `_cap_original`).
  Confirm with `py-spy dump` during a revalidation before choosing a fix (a separate
  executor or slot budget for the proxy, or a timeout that serves the stored original).

### Open findings from the 2026-12-04 parse fixes (1.1.0)

- **Rows whose Era cell names an earlier era** than the block they sit in land in the block's era.
- **Alias joins from one side only**: `X (Y)` beside a bare `Y` stays split when only the paren
  side records the alias; shared producers could decide it, as `_join_prefixed_songs` does.
- **Unhandled title tags**: `[Vn.n]`, `[Vn - Vm]`, `[Mix N]`, `[Inst.]`, `[Visualizer]`,
  `[Mixtape]`, `[Song #N]`; `[Freestyle]` may belong with the descriptive tags.
- **Junk eras**: a notes tab yields label rows as eras, a banner above the first era becomes an
  empty era, and `_section_separator` takes Era-cell text as a section label.
- **`parse_song_credits` is quadratic** on many unclosed `(prod. X` lines (2 s at 72 KB).
- **iOS keys**: a version opened before its tracker loads stands alone; a history tally with a
  single claimant keeps the shared count; stored keys of a never-loaded tracker stay unmigrated;
  TV and misc-tab rows have no no-audio state.
