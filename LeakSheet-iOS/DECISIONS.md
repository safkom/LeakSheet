# iOS app decisions

Why the non-obvious lines in `LeakSheet-iOS/LeakSheet/` look the way they do. Same
convention as [`../docs/decisions.md`](../docs/decisions.md): the source carries no
comments (SwiftLint's `no_comments`), the why lives here. Entries are keyed `File.swift::symbol`.

---

## ContentView.swift::safeAreaBar — bottom bar registration

`safeAreaBar` (not `overlay`) registers the mini player as a bottom bar, so the
system stacks the floating search field above it instead of laying it out
underneath, and scroll content is automatically inset to clear the bar.

## ContentView.swift::mini-player-inset — the tracker list clears the bar itself

On iOS 27 (simulator) the automatic inset above does not reach the tracker
screen's list: its last rows rested under the mini player and sprang back when
released. The cause is not isolated: removing that screen's
`toolbarMinimizationSafeAreaAdjustment(.disabled)` did not help, and the landing
list under the same bar is inset correctly. `ContentView` measures the bar and
publishes `miniPlayerInset` (0 with no track, since the empty bar never
re-measures). `ArtistView` applies it with `safeAreaPadding`, not `contentMargins`,
so nested chip scroll rows don't inherit it. Re-check on each SDK bump: if the
system inset starts arriving, this padding doubles it.

## Models.swift::kept-badge — badge follows the versions actually shown

The row must wear a badge that belongs to the versions it actually shows. Carrying
the whole song's badge through made Best Of display 🗑️ on songs kept for a ✨ version
(Ye "Hurricane" in DONDA [V3]). Falls back to the song badge only when no kept
version carries one, so filters like No Snippets don't strip a song's badge entirely.

## TrackerURLNormalizer.swift::mirrors-backend — same identity as `_normalize_url`

A Google Sheet is its id: every spelling collapses to `.../d/{id}/htmlview`, found in
`docs.google.com` + path only when the host is docs.google.com (a mirror or a lookalike
keeps its own URL). A published sheet (`/d/e/{id}`) is the exception: its own id space
collapses to `.../d/e/{id}/pubhtml`, because htmlview 404s for it. Scheme and host fold,
userinfo and the scheme's default port go, the fragment goes, and a bare host gets a trailing
slash. The cache key and the recents dedup compare these strings, so a rule the backend reads
differently splits one tracker in two.

`sheetPagePath` mirrors the backend's `SHEET_ID_PATTERN` and `_sheet_page_path`, searched in
`"docs.google.com" + path`: `docs\.google\.com/spreadsheets(?:/u/\d+)?/d/(e/)?([A-Za-z0-9_-]+)`.

Changing a rule re-keys `CacheService` entries (a SHA-256 of the normalized URL). Old entries
are unreachable and age out through the 30-day sweep: the hash is one-way and the old rules
are gone, so there is nothing to migrate. Recents store the raw `sourceUrl` and derive their
identity on read, so they re-key by themselves.

`Fixtures/stream_links.json` replays the backend's answers; the few differences that remain
(Foundation encoding and parsing a URL where Python passes it raw; a Drive id escaped with
`%` in a query that also holds an invalid character) are pinned there as known differences.

## APIClient.swift::chunked-download — chunked delegate download

`URLSession` hands the body over in Data chunks (one memcpy each). The previous
`AsyncBytes` loop iterated byte-at-a-time — ~8M suspension points on a Ye-size
payload, burning seconds of CPU after the network was already done.

## AudioEngine.swift::no-deinit-cleanup — NotificationCenter observers survive deinit

Intentional: `AudioEngine` is a process-lifetime singleton, and the
`@MainActor`-isolated, non-`Sendable` observer tokens cannot be safely touched from a
nonisolated `deinit` under Swift 6 isolation rules.

## AudioEngine+Skip.swift::checkFile — one /metadata answer, two uses

The answer about a song that has started is a video hint and a file check. The backend's stream-HEAD fallback knows the mime before `AVAsset` finishes loading
tracks, so the Now Playing surface can show video without a late swap. The asset's
own track list (`captureStreamFormat`) stays authoritative once loaded.

## AudioEngine.swift::bitrate-source — estimatedDataRate over accessLog

`estimatedDataRate` reflects the container's own bitrate metadata and is available
for progressive downloads right away — unlike `accessLog`'s `indicatedBitrate`, which
is an HLS-transfer metric that's typically empty for the plain HTTP files every
supported host serves.

## EraColorExtractor.swift::cache-key — keyed by art URL, not era name

Era names like "Unreleased" or "Singles" repeat across different artists, and a
bare-name key would let one artist's cached color leak onto another artist's
same-named era. The cache is keyed by the era's raw art URL instead — unique per
image — and colors are seeded from the persisted cache on load so cards and headers
are tinted on first paint without any image download.

## EraColorExtractor.swift::sample-filtering — ColorThief sample selection

Skips transparent and near-pure-white pixels only. A mostly-white cover keeps its
off-white pixels and resolves to a neutral, and a warm multi-tone cover isn't
out-voted by one small flat region (median cut groups similar tones into one box
instead of splitting them across hundreds of fixed buckets).

## TrackerLoader.swift::sticky-artist-name — the name follows the URL, not the entry point

`/sheet` derives the artist slug from the name it is given (`sheet_routes.py`
`slug = slugify(req.artist_name)`), and favourites are keyed
`{artistSlug}::{eraName}::{baseName}`. Explore passed its curated name, but
reopening the same tracker from Recents (or by pasting the URL) passed nothing,
so the backend re-inferred the name from the page and returned a different
slug — every favourite saved through the other route silently stopped matching.
A sweep of the live corpus found 14 of 356 trackers where the curated and
inferred names disagree (e.g. `billie-eilish-alt-3` vs `billie-eilish`).

`load()` therefore resolves the name once, from the caller's override or else
from what Recents recorded for that normalized URL, so every entry point agrees.
The override stays first: a name inferred from a pasted alt tracker can collide
with the main tracker's slug, and opening it from Explore is what corrects that.
`replayFromCache` additionally refuses a cached copy whose name disagrees with
the resolved one: the client caches the *response*, which already has any
override applied, so a mismatched copy carries the other slug and would
reintroduce the split on the 304 fast path.

The tradeoff is deliberate: a tracker renamed upstream keeps the name it was
first opened under for as long as it stays in Recents, because the alternative
is silently splitting the user's favourites in two. Removing the Recents entry
(its context menu, or Clear All) drops the pin and the next open re-infers the name.

## PlaybackQueueLogic.swift::era-identity — era match excludes the version count

An era is located inside its artist's registered list by (name, artist, art
URL), never by its version count. The registered list follows the active filters
(`ArtistViewModel.eraPlaybackContexts`, rebuilt with each filter pass, so a chip
that hides snippets hides them from auto-advance too), but the playing context and
the list are built at different moments: a refresh or a filter change between them
leaves the counts different, and a count-based match would then stop auto-advance
at the end of the era instead of rolling into the next one.

The count is still consulted, but only as a tiebreaker *among* eras that match
on all three identity fields (a tracker can carry two "Bonus Tracks" eras with
the same art — pinned by `duplicate era names disambiguate via recorded
position`). Requiring it broke the common case to serve the rare one; as a
tiebreaker it serves the rare case without touching the common one.


## PlaybackQueueLogic.swift::playUpcoming — a jump keeps the own queue

A double-click on an "Up next" song plays it and goes on from there; the songs before it are passed
over, and the own queue stays, because the person built it. `next()` is the same step with offset 0.
`AudioEngine.playUpNext(_:at:)` plays only when the song at that position is still the one the row
was drawn with. The row ids cover the other half (`QueueList.swift::queue`).

## ArtistViewModel.swift::song-ordinal — disambiguating same-baseName songs

`ordinal` is the song's position within its era's flattened song list. Leak trackers
deliberately emit several distinct "???"/"Unknown" tracks per era (the parser keeps
them separate), and without a positional key their `EraRow` ids collide, so SwiftUI's
`ForEach` silently drops the duplicates.

## ArtistViewModel.swift::filtering-indicator — honest spinner timing

Filtering is marked pending from the moment the query changes, not only after the
debounce fires — previously the spinner never appeared during the 200ms debounce
window, which is most of a fast query's total latency.

## ArtistViewModel.swift::single-flight-filter — serialized filter passes

Waits for the previous detached filter pass to actually stop before starting the
next one. Overlapping passes would race on the shared static `DateFormatter`s in
`parseDate` (`DateFormatter` isn't safe for concurrent use); serializing also means a
burst of chip/search changes only ever has one compute in flight instead of piling up
wasted work.

## ArtistViewModel.swift::no-sync-rebuild — no synchronous rebuildEraRows() on toggle

A toggle closes the open era at once but leaves `eraRows` alone: `content` still belongs to
the old state, so a rebuild would flash old songs under the new filter. `applyFilters()`
rebuilds when the new content lands, or at once when the content already matches the wanted
state (a filter switched on and off before its list landed). When a badge filter leaves one
matching era, that era opens by itself.

## FavouritesManager.swift::tracker-key — favourites are keyed by tracker URL

The key is `{tracker}::{eraName}::{baseName}`, where `tracker` is the normalized tracker URL
(`trackerIdentity`) and the artist slug only when no URL is known. The slug comes from the
artist name, which one tracker can change (see `TrackerLoader.swift::sticky-artist-name`) and
two trackers can share; the URL does neither.

Views still ask by slug, because the player and the details sheet do not carry the URL.
`trackerUrlBySlug` answers which tracker a slug means: the one last loaded under it
(`noteTracker`, called by `TrackerLoader`), seeded at launch from the favourites themselves
when all of a slug's entries name one URL. A slug that two saved trackers share stays
unresolved until one of them is opened.

Stored entries migrate at load (`migratingTrackerKeys`): the slug at the front of the key is
swapped for the entry's URL, or the one Recents has for an unambiguous slug. An entry with no
URL to be found keeps its slug key, and the first tracker opened under that slug claims it
(`adoptingTracker`). The file as it was is copied beside the rewritten one.

## FavouritesManager.swift::concurrent-persist — why @concurrent is required

`@concurrent` forces `persist` off the caller's actor. Without it, under
`SWIFT_APPROACHABLE_CONCURRENCY` (SE-0461) a `nonisolated async` function runs on the
caller's actor — here the MainActor (`save()`'s `Task`) — so the encode + atomic write
would still block the main thread.

## FilterPipeline.swift::stable-row-id — content-derived id, not UUID()

A stable content-derived id lets SwiftUI's `ForEach` diff results across
filter/query changes instead of rebuilding every row each keystroke — a fresh
`UUID()` on every rebuild caused row flicker and lost expand state.

## FilterPipeline.swift::date-format-priority — dominant format tried first

`"Mar 20, 2023"` is the dominant format across live trackers (86% of all dated
versions in the 2026-07-20 TrackerHub sweep, incl. the whole Ye tracker). Without
prioritizing it, every such date degraded to year-only precision and Recents ordering
within a year was arbitrary. `"20 Mar 2023"` / `"20 March 2023"` (day-first ordering)
needs its own formatter too — none of the month-first formatters accept it.

## FilterPipeline.swift::iso8601-formatter — DateFormatter, not ISO8601DateFormatter

Full ISO-8601 with a time component (`"2023-03-20T14:30:00Z"`) is tried because the
web reference gets these free via `Date.parse`, while `_isoFmt`'s strict
`"yyyy-MM-dd"` rejects them — they fell back to the bare-year bucket without it.
`DateFormatter` is used instead of `ISO8601DateFormatter` because only the former is
`Sendable`, which a `nonisolated static` requires under Swift 6.

## RecentTrackersManager.swift::totalVersions-decode — backward-compatible decode

`totalVersions` was added after this type started persisting to `UserDefaults`, so
older entries on disk won't have it. Custom decode falls back to `totalSongs` rather
than dropping the whole decode (and silently wiping the user's recents list).

## RecentTrackersManager.swift::stats-source — single source of truth for stats

Delegates to `ArtistViewModel.computeEraStats` so the recents card and the artist
view never disagree — most notably that "confirmed" counts only non-streamable
versions (a streamable "Confirmed" version is really available, and was previously
double-reported here but not in the artist view).

## ArtistContentLists.swift::era-card-reuse — content tabs reuse EraCardView

Content tabs use literally the same `EraCardView` the main eras list uses (glass,
extracted era colors, cover art), so a content tab is visually a page of the same
app, not a different-looking list. Groups are prebuilt off-main in the filter
pipeline (`miscEraGroups`).

## ArtistRowViews.swift::glass-tint-opacity — tint via opacity, not color swap

Tinting via opacity keeps the glass effect structurally identical across states —
switching between `.clear` and a color changed the effect identity and tripped the
"glassEffect() tried to update multiple times per frame" fault on toggle.

## ArtistView.swift::content-state-branching — branch on computed state

Content branches follow the COMPUTED state (`content.state`), not the live chip
flags — the chips flip instantly while the previous content stays up until the new
one lands, so a branch never renders data computed for another mode. `FilteredContent.page`
is the one place that turns that state into a screen (eras, recents, groups, song results or
the entries of one tab). iPhone and Mac both switch over it, so a search and an open tab cannot
be combined differently in two views. A search whose matches are all in one section opens that
section directly, because a single group would only cost a tap.

## FilterPipeline.swift::row-ids — lists on one screen never share a row id

All lists sit in the same `LazyVStack`, in different branches. When a version had the same id
in two of them, typing a search while Recent was on kept the old row: the result carried the
recents date and era header. The ids start with the list's name. The rows of a search group are
previews of a full list, so `SearchGroup.previewRows` gives them ids of their own.

## FilterPipeline+Search.swift::entry-fields — all four fields of an entry are prepared

A search looks at the name, type, era and notes of every tab entry. Lowercasing and folding
them once per loaded tracker keeps a search over 5,000 entries near 25 ms; doing it during the
search took about 80 ms on the simulator, which is close to the 100 ms at which typing feels
slow. A query of only punctuation, such as `???`, is matched literally against names: folding drops
punctuation, so `Who???` is prepared as `who` and would never match. Notes are left out of that
search, since nearly every note holds a full stop.

## TrackerSections.swift::stems-last — Stems close the list on iPhone

On one large tracker 12 of 46 sampled stem links were archives of about 600 MB, which a phone
can neither play nor open. On iPhone, Stems therefore come last in the menu and in a search, and
a search shows only their heading and count. When Stems is the open section, its group comes
first and shows rows, because the user asked for it. The Mac treats Stems like any section.

## ArtistView.swift::refresh-handle — nothing big reachable from pull-to-refresh

SwiftUI keeps the `.refreshable` action of a tracker screen alive after the screen is popped
(seen on iOS 27: one `ArtistViewModel` and its tracker, 20-35 MB for a large one, per
tracker opened, never freed). The action closure therefore captures only a `RefreshHandle`,
whose `run` the screen sets on appear and clears on disappear. `ContentView` keeps its
prepared view model in a reference (`PreparedArtist`) for the same reason: old copies of the
view kept in SwiftUI's cached closures would each hold the view model they were made with.

## ArtistView.swift::search-field-placement — navigationBarDrawer, displayMode .always

`navigationBarDrawer` pins the search field under the navigation bar at the TOP of
the screen. The default iPhone placement (and the toolbar search item's minimized
form) both live in the bottom slot, where they end up behind the mini player
(`safeAreaBar`) — the drawer is the one placement that can never collide with it.
`displayMode .always` is required because the `.automatic` drawer minimizes into a
bare black capsule behind the Dynamic Island once content scrolls (audited
2026-07-13) — keeping the field visible avoids the glitch-looking pill and makes
search discoverable.

## EraCardView.swift::glass-gradient-layering — Liquid Glass + tinted gradient

Glass sits directly behind content (frosted refraction layer); the gradient is the
deeper background that bleeds through the glass. The glass shape stays constant; the
outer `clipShape(cardShape)` squares the bottom corners when expanded, so the glass
shape itself never animates — cheaper than reshaping the effect through the expand
spring, with an identical visual result.

## NowPlayingView.swift::video-in-artwork-slot — video renders in the artwork slot

Video items (e.g. an `.mp4` behind an opaque pillows id) render their picture in
place of the artwork, driven by the same player as the audio path — sized to the
video's own aspect ratio (16:9 fallback until the track reports its size).

## FlowLayout.swift::clamped-sizing — measure and place against maxWidth, not .unspecified

An `.unspecified` proposal gives `Text` its full intrinsic (single-line) width, so a
long credit pill placed first in a row would report a size wider than the container
and never trigger the wrap check — and at placement time, an unspecified proposal
lets a wrap-capable pill re-expand to its full single-line intrinsic width and clip
off the trailing edge. Both measurement and placement clamp to `maxWidth` so
wrap-capable subviews (`Text`) report, and are placed at, the narrower multi-line
size they were sized for.

## Platform.swift::shim-surface — one shim file, not conditionals at call sites

Porting to macOS needed exactly four cross-platform helpers: clipboard
access, a `CGImage` → platform-image bridge for `MPMediaItemArtwork`, URL-field
keyboard traits, and a pointer-hover highlight. Putting them in one file keeps
`#if os(...)` out of the ~20 call sites that use them. Everything else either
became platform-neutral outright (see the entries below) or forks inside a file
that was already platform-specific.

## No Apple TV app — removed on 2026-12-24

The project had a `LeakSheetTV` target until then. The owner never used it, it had no content tabs, and
every design change needed a third set of screens that nobody looked at. The last commit with it is the
parent of the one that removed `LeakSheetTV/`.

## DesignTokens.swift::color-resolve — resolve(in:) instead of UIColor(self)

`Color.rgbComponents` went through `UIColor(self)`, which has no macOS
equivalent, and it is the single chokepoint for `brightened`,
`relativeLuminance`, `contrastRatio`, `ensureReadable`, `preferredText` and
`blended`. SwiftUI's own `Color.resolve(in:)` is cross-platform, `nonisolated`,
and exact here because every colour in the file is a fixed literal — so
resolving against default `EnvironmentValues` cannot vary. `DesignTokensColorTests`
pins the resolved components so the derived contrast maths can't silently drift.

## ImageCache.swift::cgimage-currency — CGImage, not UIImage, end to end

The decode path was already `CGImage` (ImageIO's thumbnail API); `UIImage` was a
wrapper added at the end and unwrapped again by every consumer. Making `CGImage`
the currency type de-UIKits `ImageCache`, `EraColorExtractor`, `CachedImage`,
`EraCardView` and `AudioEngine.makeArtwork` at once, with no conditional
compilation anywhere. `Image(decorative:scale:)` renders identically to
`Image(uiImage:)` here — `UIImage(cgImage:)` already defaulted to scale 1 and
`.resizable()` discards intrinsic size.

The memory-warning observer became a **retained** `DispatchSourceMemoryPressure`.
`UIApplication.didReceiveMemoryWarningNotification` has no macOS analogue, and
unlike the old fire-and-forget NotificationCenter observer a DispatchSource is
cancelled as soon as its last reference drops — hence the stored property.

## AudioEngine.swift::audio-session-fork — guard on os(macOS), never os(iOS)

Only macOS lacks `AVAudioSession`, so the guards name the platform that is the exception.

## Toolbar placements — .primaryAction / .confirmationAction, not .topBar*

`.topBarLeading` and `.topBarTrailing` do not exist on macOS. Rather than shim a
`platformTrailing` placement, the 16 call sites moved to `.primaryAction`,
`.confirmationAction` and `.cancellationAction`, which exist on both
platforms and are semantically what those buttons already were. iOS renders
identically; on a Mac sheet `.confirmationAction` correctly lands in the
bottom-right button row instead of a toolbar the sheet doesn't have.

## contentShape goes INSIDE a .plain Button's label

`.buttonStyle(.plain)` hit-tests only its drawn content. A row-shaped Button
whose label ends in a `Spacer()` is therefore dead in the empty space — on macOS,
clicking a few pixels past a short tracker name did nothing at all. Applying
`.contentShape(Rectangle())` *outside* the Button does not fix it: the gesture is
attached to the label, not to the modified view. It has to go on the label's root,
which is what the pre-existing working usages in `ArtistRowViews` and
`MiniPlayerBar` already did.

## SongDetailPayload — model data, not a type nested in a view

`FavouritesManager` built a `SongDescriptionSheet.Payload`, so a view model
depended on a view. The payload is pure model data, so it moved to `Shared/Models`. `SongDescriptionSheet.Payload`
remains a typealias, leaving the iOS call sites untouched.

## make-icons.swift::note-punch — destinationOut per component

The note is punched out of the droplet inside a transparency layer, one
component at a time. A single even-odd fill against the droplet re-fills the
head/stem/flag overlaps and leaves notches; a single non-zero fill cancels where
the flag crosses the stem, because the flag is authored in the opposite winding
direction to the CG-generated ellipse and rounded rect. Punching each component
separately makes the hole their union regardless of winding.

## make-icons.swift::single-file — one file, no imports of siblings

`xcrun swift Tools/make-icons.swift` runs the script as a single compilation unit, so
everything it needs, including the geometry and the catalog writers, lives in that file.

## make-icons.swift::ios-entries-have-no-scale

The iOS app-icon entries deliberately omit the `scale` key. Its absence is what
marks them as the modern single-size icon; with `"scale": "1x"` present, actool
treats them as legacy sized slots and warns that the 1024, 60@2x, 76@2x and
83.5@2x icons are all missing.

## MacRootView.swift::selection-shell — sidebar selection, not a push stack

The detail column is driven by the sidebar selection; there is no
`NavigationStack`. The push-stack shape it replaced had to clear its path on
every section change to dodge a crash (the stack's root changed identity while a
value was pushed), which meant visiting Favourites threw the loaded tracker away.
Selection has no such coupling, so trackers stay parsed in `MacUIState` and the
three pieces of state that existed only to work around the push shape
(`prepared`, `refreshedArtist`, `refreshToken`) are gone.

## MacRootView.swift::geometry-clamp — the detail column is size-clamped

`GeometryReader` clamps the detail column to the size it is offered. A tall
`LazyVGrid` reports an ideal height of the whole grid, so a tracker with ~40 eras
sized the whole `NavigationSplitView` to that and pushed BOTH columns up under
the titlebar — taking hover hit-testing with them, so row controls appeared on
the row below. Small trackers fit and looked fine, which is why it only showed up
on the big ones.

## LeakSheetApp.swift::window-scene — `Window`, not `WindowGroup`

The commands raise the main window by id (⌘I, ⇧⌘0 and ⌃⌘I drive a panel only
that window shows). `openWindow(id:)` on a `WindowGroup` opens ANOTHER instance
instead of bringing the existing one forward, which produced two identical main
windows. A `Window` scene is a singleton, and it also removes File ▸ New and
contributes its own Window-menu item, so the explicit
`CommandGroup(replacing: .newItem)` and hand-rolled menu items are unnecessary.

## LeakSheetApp.swift::keeps-running — an app delegate for one window

An app whose only scene is a `Window` quits when that window closes, and the music stops with it.
The second window, Now Playing, prevented that by accident. `MacAppDelegate` answers "no" instead;
the Dock icon and every command that calls `openWindow(id: "main")` bring the window back. macOS
also remembers "no window" when the app is killed in that state, and the next start would show
nothing. `defaultLaunchBehavior(.presented)` and `restorationBehavior(.disabled)` do not change
that (tried on macOS 27). So the delegate asks for the window at the end of the launch when none is
up, with `applicationOpenUntitledFile`, the call AppKit itself makes after a click on the Dock icon.

## LeakSheetCommands.swift::arrow-modifiers — ⌥⌘←/→ for previous/next

A menu key equivalent is matched before the first responder sees the event, so
binding the bare-⌘ arrows — the system's move-to-start/end-of-line shortcuts —
made them play tracks instead of moving the caret in the tracker URL field. This
is the same trap the file's own header records for bare `Space`; `MacSongList`
can safely bind Space because `onKeyPress` only fires while the list has focus.

## MacEraGrid.swift::tile-sizing — a clear square with the cover inside

`aspectRatio(1, contentMode: .fill)` on the cover has no definite size to work
from — `CachedImage` is already `.resizable().aspectRatio(.fill)`, so the pair
grew without bound and tiles painted over the header and out of the window. A
`Color.clear` square sized by the grid cell, with the cover drawn into it as an
overlay and clipped, bounds it. The tracker tiles of Browse are built the same way, and `coverLift`
gives both the same shadow and hover.

## MacArtistView.swift::flat-modes — badge filters skip the grid

An open era stays open under every filter, Recent included, and the list shows its songs only.
Without an open era a badge filter leaves a few songs per era, so a grid would cost a click for
each handful: song results, the badge filters and Recent render one flat cross-era list, and a
search over several sections renders their groups in that same list. The page reads the landed
`content.state`, not the toggles, so it changes once, when the filtered list is there. Content
tabs carry `MiscEntry` values rather than songs, so they still render through the
shared `MiscListView` accordion.

## DesignTokens.swift::adaptive-palette — one dynamic-colour fork

SwiftUI has no cross-platform dynamic `Color` initialiser, so `Color.adaptive`
forks on AppKit/UIKit once and every token is built from it. `Color.tone`
derives each badge's light variant from the same hue rather than hand-authoring
30 second literals. Asset-catalog colour sets would also work, but the palette is
declared in HSB and the catalog would have to be kept in step by hand.

## DesignTokens.swift::scheme-parameter — contrast maths takes the scheme

`rgbComponents` used to hardcode `colorScheme = .dark`, which was honest while
the app forced dark. With an appearance-aware palette, resolving `.lsBackground`
in the wrong scheme hands the contrast maths the opposite backdrop and every
derived colour inverts. The scheme is a parameter now, defaulting to `.dark` so
the pinned literal tests keep their meaning.

## DesignTokens.swift::preferred-text-crossover — compare, don't split at 0.5

`preferredText` chose white below luminance 0.5 and black above. The WCAG
crossover is near 0.179, so every mid-tone backdrop in between got white text
where black reads better. It compares both candidates now.

## Models.swift::recent-leak-link — which link a recent leak played

A row can carry several links: Ye's "Living So Italian [V1]" has five, LQ MP3 snippets
from 2019/2023 followed by the lossless WAV snippets that leaked on the row's leak date.
Playing `links.first` from Recents played a 2019 MP3. Across the 106 multi-link Ye rows
that leaked in 2025-26 (checked through imgur.gg file names), Snippet / Partial / Stem
Bounce rows append each new leak after the older ones, while Full / OG File rows lead with
the complete file and trail older snippets. So Recents play the last playable link of a
snippet-type row and the first otherwise; the Sources list and "Play Source" menu cover
the rest.

## EraDisplayColors.swift::panel-tint — fixed lightness, not fixed opacity

The songs panel used to be the cover's dominant colour at 8% over the page. Over OLED
black that is 0.08 × cover, so the panel was as bright as the cover: light covers
(808s, Watch The Throne) showed a grey or gold panel and dark or blue ones (JESUS IS
KING, WAR) were black. `panel` now takes `lsCard`'s OKLab lightness and keeps only the
cover's hue. Chroma is capped at 0.028 (dark) / 0.018 (light), just under the sRGB gamut
edge at that lightness for every hue, so no hue clips and every era tints equally.
`readableHeader` is checked against the panel, the surface it is drawn on.

## EraDisplayColors.swift::adaptive-dimming — dark dimming scales with the cover

The dark card is the cover colour multiplied down toward black. A fixed 0.55/0.40
was tuned on mid-dark covers; a near-white one landed the card in a mid-tone band
where white clears AA on neither gradient stop and black clears it on neither
either. The multiplier steps down for bright covers until the card is dark enough
to title in white, floored at 0.20 so a white cover keeps a hint of its own tone.
The title itself is chosen against the LIGHTER of the two real stops — deriving
it from a separate blend is what let a dark cover title itself white on a
near-white light-appearance card.

## Metrics.swift::input-device-metrics — 44pt is a finger, not a pointer

Touch platforms want the 44pt HIG hit target; a Mac driven by a pointer wants
roughly half that, and rows sized for a finger waste about a third of a desktop
window's vertical space. Forked once rather than at the ~15 call sites that would
otherwise each carry an `#if os(macOS)`.

## QueueList.swift::panel-chrome — headings, not navigation chrome, in the panel

The inspector sits OUTSIDE the detail column's navigation container, so
`navigationTitle`/`toolbar` there do not label the panel — they overwrite the
window's own title and drop Clear into the main toolbar. On the Mac the list
therefore has the headings "Your queue · 2", with Clear, and "Up next · 53".
`QueueSheet` is the iPhone's sheet around the same list.

## PlayerViewModel.swift::facade-kept — the wrapper over AudioEngine stays

Removing it was assessed on 2026-09-13 and rejected. Apple's model-data guidance asks
for one source of truth, held in `@Observable` types and shared through the
environment. The facade holds no copies: its properties are computed forwards, so
Observation tracks the engine's stored properties straight through them. It also does
real work the engine should not own — `isNowPlaying(_:inEra:)` row identity, and the
scrub state (`seeking`, `seekValue`, `scrubPosition`) that the mini player and Now
Playing share. Deleting it would touch 29 files and change
nothing a user can see.

## ScrubberSlider.swift::isolated-time-reads — per-tick reads live in leaf views

`AudioEngine` writes `currentTime` about ten times a second. Any body that reads
`player.displayTime` re-runs at that rate, so the reads sit in `ScrubberSlider` and
`PlaybackElapsedText` rather than in `MiniPlayerBar` or `NowPlayingView`. Inline, the
whole Now Playing screen re-evaluated per tick, including a WCAG contrast search for
its era tint. Keep new per-tick reads inside leaf views.

The slider's VoiceOver adjustment seeks directly. Slider's built-in adjustment writes
only the binding, which sets the scrub target without calling `onEditingChanged`, so a
swipe moved nothing.

## ArtistContentLists.swift::recents-pagination — onAppear re-firing is harmless

`LazyVStack` re-fires `onAppear` when a row scrolls back into view, which reads like
over-eager paging. It is not: the check compares the row's index against the LIVE
`vm.visibleRecents.count`, so once a page lands, rows that were near the old end no
longer qualify. A row triggers a load only while it really is among the last eight.

## AudioEngine.swift::category-set-twice — the second set is not the slow case

`LeakSheetApp` sets the `.playback` category at launch, and `activateAudioSession()`
sets it again before the first playback. The warning about slow category changes
applies to an ACTIVE session; at that point the session has not been activated yet,
because activation follows the category set. Left as is.

## AppAppearance.swift — dark by default, light and system on request

The iOS app was locked to dark by `INFOPLIST_KEY_UIUserInterfaceStyle = Dark`, while a
full light palette — tuned tones, contrast-tested in both appearances — existed and only
the Mac could reach. Settings now offers Dark, Light and System, applied with
`preferredColorScheme` at every scene root. iOS defaults to Dark, the look the app was
drawn for; the Mac defaults to System, which is what it already did. Decided 2026-09-13.

The Info.plist key had to go: it overrides `preferredColorScheme`, so System could never
follow the device. `SettingsView` also applies the preference to its own sheet, because a
sheet already on screen is a separate presentation and did not follow a change made
inside it until it was closed.

The launch screen can't read the setting — it is drawn before any code runs — and without
the key it follows the device, so a Light-mode phone flashed white before Dark took over.
`UILaunchScreen.UIColorName` points at `LaunchBackground`, black in both appearances, to
match the default. Someone who picks Light gets a black launch instead; that is the rarer
choice.

## HostHealthStore.swift — down hosts dim, never block

A streaming provider that is down used to cost a 30 s wait per play attempt before the
generic error. The backend now tracks provider health (`GET /hosts`, see the API's
`docs/decisions.md::host_health.py`) and answers a known-down host at once. The app reads
it so a row's play button dims, with an accessibility note, and a failed play says which
host is down instead of "Playback failed".

The status only ever informs: Play stays enabled and nothing is skipped client-side,
because the list refreshes at most once a minute and the host may already be back. The
store refreshes when a tracker loads, before each play (throttled), and forced after a
failed play or a load timeout. A failed `/hosts` fetch keeps the last known state.

## AudioEngine.swift::original-quality-default — Original quality plays unless switched off

pillows is about 47 % of all sheet links, and the proxied path (`/api/get`) serves an
Ogg transcode of every file: 11 of 11 probed links answered `OggS`, at 2 to 43 % of the
original's size across six paired probes (one file: 1.3 MB against 3.6 MB). The owner
chose the original file as the default. `StreamResolver.originalQualityURL` sends pillows
to `/api/download/{id}`, which answers ranged requests with 206.

`@AppStorage(...) = true` only sets the default a view reads; it never writes the key, so
`UserDefaults.bool(forKey:)` still reads an unset key as false. `prefersOriginalQuality`
reads an unset key as true and an explicit choice as stored, so a user who turned it off
keeps it off. Costs: lossless files stream whole (one WAV: 72 MB against 1.5 MB), and
the original URL is fetched directly, so the backend's MIME sniffing, its 415 on non-media
bodies and its host-health outcomes do not apply to pillows plays; a failed item shows
its error and switching Settings → Playback Quality to Streaming is the manual fallback. froste stays proxied in original
mode because its download needs a Referer that AVPlayer does not send; pixeldrain and
pillows play direct. For froste the original and streaming URLs are therefore the same,
so the Playback Quality setting changes nothing there, and whether the proxied
`/song/{hash}/file` is the original file is unverified.

## EraInfoSheet.swift::two-stat-sources — tracker counts beside parsed counts

The era sheet shows two sets of numbers. The header and Quality card count the parsed
versions (`EraInsights`). The Tracker Counts card shows the era header's own figures
(`Era.stats`). They differ when a tracker's header is stale or counts differently, and
neither one is the truth, so the sheet labels the tracker's figures and never mixes them.

---

## CreditNames.swift::split — separator rules

Credit fields are split on `,` `&` `+` `/` `;` and on whole-word ` x `, case-insensitive. The word separator needs the spaces, so "Maxwell", "Alexander" and "Brandon" stay whole. ` and ` is not a separator: the backend keeps such a name whole, and "X and the Y" is a band, so splitting made two pages for one producer. A leading `feat.`, `ft.`, `prod.` or `prod. by` is removed from each part, and `???` is dropped as a placeholder. `CreditNames.key` goes through `Song.nameKey`, which drops Unicode format characters (U+200B, U+FEFF, …): an invisible character never makes a second page. The shortcut: a comma inside a name ("Tyler, The Creator") splits it. A known-names list would fix that, and is the upgrade if users report it.

## Models.swift::placeholder-mirror — same set, same normalisation as the backend

`Song.isPlaceholderName` mirrors `is_placeholder_name` (leaksheet/parser.py): leading symbols and spaces go (a line break ends the run), a trailing ` -` is a placeholder, the text after the last ` - ` is the core, a trailing `*` and surrounding `[]` go, then the core is a name in `placeholderBaseNames`, all `?`, or `Unknown [Label]`. The set copy in `LeakSheetBatchEightTests` and the spelling table pin it; change both sides together.

## FavouritesManager.swift::linkless-discriminator — telling link-less placeholders apart

A placeholder name identifies nothing, so its favourite key carries a discriminator. The first link stays the discriminator wherever there is one, so existing keys are unchanged. A link-less row (about 150 songs) takes its first OG filename (`og:` prefix), else its notes (`notes:` prefix); a row with neither still shares one key per era. `migratingPlaceholderKeys` re-keys a stored link-less favourite by the same rule, so the one entry that used to heart every sibling lands on its own song. The history key uses the same function. A placeholder song counts as favourited when a stored key equals the key of ANY of its versions (`FavouritesManager.favouriteKeys`), and a tap removes every such entry, so a refresh that adds a better version, reorders versions or changes the host allowlist keeps the heart and never creates a duplicate. New saves use `Song.keyVersion` (the best of all versions, playable first); the entry stores it as `primaryVersion`, which the migration reads. The version-level paths (player, details sheet, menus) resolve the owning song through `placeholderGroups`, which `noteSongs` fills when a tracker loads (a placeholder's title names no song to look up), and use the same rule; a version whose song is not registered stands alone.

## SongVersion.swift::derivedBaseName — the parser's base name from a bare version

The parser names a song `base_name` + the descriptive tags ("Moon Tape [Music Video]"), while a version carries the bare title and its tags in `version_tag`. `derivedBaseName` strips every tag the name holds (a Swift copy of `VERSION_TAG_PATTERN`, case-insensitive), appends the descriptive ones from the name and `version_tag` in the backend's order (sorted by lower-case tag, each once), and leaves a placeholder name bare. `Fixtures/base_names.json` (tests/parse/test_base_name_contract.py) holds the backend's answer for every tag class and the `DESCRIPTIVE_TAGS` list; regenerate it after a change on either side.

## ListeningHistory.swift::key-migration — stored history follows the key shape

A version key changed twice: descriptive tags joined the name part ("x" became "x [music video]"), and a link-less placeholder gained an `og:`/`notes:` discriminator. `ListeningHistory.migrating` runs on load and saves when it changed anything. Descriptive keys are rewritten from the key text alone (plays and recent ids), so tallies beyond the recent list survive. A link-less placeholder's old key was shared by its siblings and names no version, so a recent row receives a copy of the tally only when it is the single row on that key (never a guess shared by two), and the old key stays. It is idempotent: a key in the new shape maps to itself and a tally never overwrites one already under the new key.

## DesignTokens.swift::availability-vocabulary — wording the trackers use beyond the badge names

`availabilityRules` is first-match. `unconfirmed` and `unrecorded` sit before `confirmed` (which "unconfirmed" contains), and the era tally skips `unconfirmed` for the same reason. Closest existing variants: Unconfirmed and Questionable → rumored, Unrecorded → unavailable, Self-Bounce and Vocals Only → stem, Instrumental → beat only, Incomplete → partial, Master File → OG file, Multiple → conflicting (owner may repick Multiple and Vocals Only). `qualityVariant` reads Inaudible and Performance as recordings.

## FilterPipeline+Helpers.swift::lead-date — one date out of a free-text cell

`parseLeakDate` reads the first line starting `O:` (else the first line), without an `O:`/`C:` label, a `<` `>` `~` `≈` or `c.` prefix, or a trailing `?`/`*`; `Mon, YYYY` is `Mon YYYY`, and a day range ("Jan 4/5, 2025", "Jan 4-5, 2025") is its first day. Only then do the exact formats and the year fallback run. The version row folds a multi-line value onto one line (`DisplayValue.line`).

## DisplayValue.swift::known — one "nothing to show" check

Rows, the detail grid and the TV detail drop a blank cell, `N/A` and `?:??` through `DisplayValue.known`. Other free text ("Spring", "??") is shown as written.

## SongRowView.swift::SongPlayControl — no playable link

A version whose links are all on hosts the app cannot play (`hasOnlyUnplayableLinks`) shows a muted `play.slash` with a "No playable link" label where the play button would be. The Mac row shows the same symbol in its hover controls, which already own the Play slot. There is no new resolver, and `HostHealthStore` still covers hosts the app does play.

## ListeningHistory.swift::key-shape — why a version key carries the file link for placeholders

A version is identified by era, name and tag, all lower-cased, the way favourites
identify a song. Placeholder names ("???") name nothing, so two of them in one era would
share a row; for those alone the first link (the file) is appended, the same discriminator
`FavouritesManager` uses. Non-placeholder names never take the link, so a song that gains
a second mirror keeps its count.

---

## ListeningHistory.swift::listened-not-position — counting seconds, not seeks

The threshold uses the seconds the player actually advanced, not the playhead. A tick
adds to the total only when playback is running and the position moved by less than one
second since the last tick, so a seek forward or back adds nothing. A play is recorded
once per load: `playTrack` resets `recordedThisLoad`, so a retry starts a new count. A quality
switch goes through `setupPlayer` and keeps the current one.

---

## TrackerLoader.swift::keep-cache-on-failed-reload — refetch overwrites, never removes

The refetch after a 304 miss used to remove the cached entry first, so a failed reload left
nothing to fall back on. It now relies on `cacheTracker` overwriting the entry in place. A
failed reload keeps the previous copy, which the offline path can still show. Pinned by
`CacheServiceTests` ("cacheTracker overwrites data and etag for the same url").

## SettingsView.swift::backend-change — a new server clears what the old one sent

Cached trackers and `HostHealthStore` answers come from whichever backend fetched them. The
URL is compared on disappear, not per keystroke, so typing a server address does not clear
the cache mid-edit. A change clears `CacheService` and calls `HostHealthStore.reset()`.
`TVSettingsView.swift` follows the same rule.

## CreditPageView.swift::self-artist — the sheet's artist has no feature page

The tracker's own artist can feature on their own sheet, so their name would link to a page that
lists every song as a guest appearance. `CreditProfile.hasPage` refuses a feature page for the
names `EraInsights.selfNames` returns, and the description and era sheets then show the name as plain
text. A producer page for the same name still opens, since the artist can produce their own tracks.

## RadioBuilder.swift::stations — each station is a playInList, built from the filtered view

Era Radio, Credit Radio, Newest Leaks and Smart Shuffle are `[PlaybackListItem]` played through
`playInList`, not an era context. An era context rolls into the next era at its end, and a radio
must stop; a list stops at its own end. Era Radio uses the filtered era, like Play Era, and each song's
`bestPlayableVersion` (skipped when not streamable). Smart Shuffle suggests only versions the user has
not heard, from trackers already in the cache, so a favourite whose tracker was never loaded gets no
suggestion.

## MacSongList.swift::own-selection — the list keeps its own selection

`List(selection:)` is not used on the Mac song list. When the system selection changes after a
trackpad scroll, the table behind `List` drops the measured heights of the rows above the
viewport and falls back to estimates; with rows of different heights (page header, era
headers, wrapped badges) the content then shifts under the pointer. A change that stays
outside the `List` leaves the table alone, so the selection lives in `MacListSelection`, the
row background and the VoiceOver trait read it in their own views, and Up/Down are handled
with `onKeyPress` plus `ScrollViewReader`.

## SongResolver.swift::owner-index — one loaded tracker answers "which song is this?"

The backend now joins `Artist - Title`, strips leading symbols, renames a placeholder a titled row joins and moves version tags into `version_tag`, so a version's own name no longer gives its song. `SongResolver(artist:)` is built when a tracker loads (`FavouritesManager.noteSongs`, `ListeningHistory.noteSongs`; the view model builds its own `versionOwners` in `Precomputed`). `owners` maps `SongVersion.ownerKey(era:)` (era, name, tag, discriminator) to the owning song's base name and favourite discriminators; the version-level favourite paths and `crossEraRefs` read it and derive the name only when the tracker is not loaded. The same index migrates stored shapes by matching, never by rewriting text: a stored favourite resolves to the one song with the same title (symbols, non-descriptive tags and an `Artist - ` prefix ignored, descriptive tags kept, so "X" and "X [Music Video]" stay two songs), a stored history key to the one version with the same title and tag set, and a placeholder by its file (links with a `google.com/url` wrapper unwrapped, OG names without a `#1:` lead-in, notes). Zero or several matches leave the entry as stored; an entry landing on a key already stored folds into it. A run is idempotent: keys the tracker produces now are skipped. The earlier text migrations still run at launch; this pass runs after them.

Ambiguity and cost (SongResolver.swift::owner-index, continued): an owner key (era, name, tag, discriminator) that two different songs claim, such as link-less `???` namesakes, resolves to no owner, in `SongResolver.owners` and the view model's `versionOwners` alike (`Claims`), so those versions keep the derived-name behaviour instead of taking the last song's favourite. The owner index is the only eager part (no regex per version); the migration indexes are built on first use, and `noteSongs` touches them only when stored favourites or history exist for the tracker. TrackerLoader builds one `SongResolver` per load for both stores. A recent row that alone claims a shared link-less history key takes that tally by move, so it is neither duplicated nor retried.

## FavouritesManager.swift::flush — awaits the in-flight write

`flush()` (and `ListeningHistory.flush()`) awaits the in-flight save task instead of
cancelling it: once `persist` is running it checks no cancellation, so a second
writer could land an older snapshot last. `groupedByArtist` reads `entries` before
the cache check because `groupedCache` is `@ObservationIgnored`: a cache hit that
never touched `entries` would leave the reading view subscribed to nothing.

## ArtistViewModel.swift::era-color-flush — one eraDisplay write per burst

`setEraColor` buffers into `pendingEraColors` and a single main-actor task merges
them into `eraDisplay`, so a burst of cover extractions is one write. Per-card
writes trip the glassEffect multiple-updates fault.

## TrackerLoader.swift::load-gate — one load at a time, phases never rewind

Loads are gated across every call site: concurrent loads raced into multiple
navigation pushes. A default call drops when one is running; `waitForInFlight`
(Mac sidebar) queues behind it and re-checks cancellation before starting. Progress
phases only move forward by `rank`; two `.downloading` updates tie, so a late chunk
callback is also dropped when its byte count is lower.

## AudioEngine+Observers.swift::item-callbacks — KVO hops to the main actor and re-checks the item

`AVPlayerItem` is not `Sendable` and KVO fires on arbitrary threads, so observers capture
plain values and hop to the main actor. A hopped callback queued before a track change must
not act on the next track, so each re-checks the current item (and track key) first. The
`.status` observer can fire before a progressive or FLAC/VBR body knows its duration, so the
duration observer is separate and ignores a zero, which would destroy the duration seeded from
the tracker's length on a quality switch. The player's own status hops the same way and carries the
item it was observed for: a late "waiting" from a skipped zip switched the loading sign on again.

## AudioEngine+Observers.swift::stall-timeout — the load timeout is re-armed on a stall

The initial load timeout is cancelled at `.readyToPlay`. A mid-track stall on a dead stream
needs one too, so it is re-armed when the buffer runs dry and when playback waits to
minimize stalls. A pause during a stall is the user's choice, not a timeout. At the end of
an item with auto-advance off, playback pauses before the seek to the start, or the seek
would loop the track.

## AudioEngine.swift::seek-generation — only the newest seek clears seekInFlight

A seek bumps a generation and shows the target position at once, suppressing time-observer
writes until it lands. A superseded seek's completion still runs with `finished == false`, so
only the newest generation may clear `seekInFlight`. Changing the track bumps it too, so the
outgoing seek cannot freeze the new track's scrubber.

## AudioEngine+Skip.swift::advance — which failures are skipped

About half of the sampled stems and one in seventeen pillows files are zips, and a playlist used to stop on
each. Only a file that can never play is skipped: the API names it "not_media", or answers 410 for a deleted
one. A host that is down, a timeout or an unknown failure stops playback as before, or one outage would run
through a whole list. A song that the user tapped is never skipped, it says what the file is. "Tapped" is the
default; `skipsUnplayable` is set for auto-advance, Next, the queue and the buttons that play a whole list.
A failed `/metadata` request, or a 404 from it, marks nothing and is asked again. Try Again forgets the
answer, so a wrong one never needs a restart. Someone who paused during a check stays paused after the skip.
Previous steps over known zips on a copy of
the queue logic, so the place in the list stays right when only zips come before the song.

## AudioEngine+Prepare.swift::prepareNext — the next song waits in the same player

An `AVPlayerItem` belongs to one player for life, so the next song sits behind the current one in an
`AVQueuePlayer`. Measured on pillows: 0.16 s from one song to the next, against 0.23 to 0.65 s cold and up to
8 s on slower hosts. Reading only the headers early gained nothing. `actionAtItemEnd` stays `.none`: the queue
logic decides what follows, and the player must not move on by itself.

A waiting item keeps `status == .unknown` until its turn, even when it is fully loaded.
`isPlaybackLikelyToKeepUp` is the sign that it is ready; without it the song loads afresh, as it would have.
The item is swapped after each start and each queue change, never inside `syncQueue()`, which runs in the
middle of an advance. `NWPathMonitor` keeps it off in Low Data Mode, and is read once when the engine is
made, because a new monitor knows nothing yet. The asset option for that mode would stay with the song after
it takes over, and stop it when the phone changes to such a network.
The observers of a taken-over item start with `.initial`, because its duration and buffer no longer change,
and the player's status is read once by hand for the same reason.

## AudioEngine+NowPlaying.swift::sendable-handlers — remote commands and notifications are @Sendable

Remote command handlers and the session activation completion run off the main thread.
Unannotated closures would infer main-actor isolation and trap there, so they are
`@Sendable` and hop to the main actor. A discrete Play uses `resumePlayback`, never the
toggle: it must not pause. The Now Playing artwork provider is `nonisolated` for the same
reason (MediaPlayer calls it on a background queue). Artwork is fetched once per track:
`artworkAttemptedUrl` is set before the fetch because the info update runs every few seconds
and a cover that 404s would be re-requested each time.

## LoadActivity.swift::sendable-handlers — the background-task handlers run off the main actor

The scheduler calls the launch and expiration handlers on its own queue. A closure
inheriting the main actor traps there (`_dispatch_assert_queue_fail`), so both are
`@Sendable`. A request that cannot be queued fails instead of waiting for room: a stale
queued load is worse than none.

## CacheService.swift::disk-layout — raw payload plus a metadata sidecar

The payload file is the raw response bytes, with no envelope, so new API fields survive.
ETag, timestamp and version live in a small sidecar, so reading an ETag does not decode a
multi-MB payload. The payload is written first and the sidecar second: a payload without a
sidecar reads as a miss, the safe outcome of an interrupted write. The age sweep strips the
`_meta.json` suffix before checking the hex name, or it would delete every sidecar. Age never
invalidates a read: an old copy is still the offline fallback and its ETag still earns a 304.

## ImageCache.swift::decode-and-retry — decode off the actor, retry once

The downsampled decode runs in a detached task: a `nonisolated` function called from the
cache's actor still runs on that executor and would serialize every decode behind the cache.
A load retries once on a 429 or 5xx, honouring a clamped `Retry-After`, because a nil result
reads as "no such image" and callers never ask again.

## APIClient.swift::streamed-download — progress lines, buffer headroom and truncation

A cold parse streams NDJSON progress lines, then the artist header, then the payload bytes.
The header's byte count is exact, while the wire `Content-Length` also covers progress lines
and gzip bodies can exceed it, so progress drops its total rather than show more than 100%.
The buffer reserves one extra byte for the payload line's newline, or the last append would
reallocate a multi-MB buffer. A proxy that closes the connection cleanly mid-payload ends the
task without an error, so the byte count is checked and reported as truncation.

## PlaybackQueueLogic.swift::era-registrations — bounded per-artist lists

Every registered era list holds every streamable version of every era, so only the playing
artist plus the most recent registrations are kept. A registration for one artist resets
cursors only for that artist, since positions into the old array are meaningless for it alone.

## MusicLibraryService.swift::library-read — one read per process

The library is read once and shared: overlapping opens each held a full copy of tens of
thousands of songs. An empty result is not cached, since it can mean "no access yet", and
the next call must ask again. The walk runs off the main actor.

## StreamResolver.swift::link-parsing — literal reading, as the backend's patterns do

`StreamResolver` is one `URLComponents` parse plus host and path checks, not regex: `Regex`
is not `Sendable`, so it cannot be a static, and `isStreamable` is a hot path. The backend's
patterns read links literally, so the Swift side matches them. The authority must be plain
host characters (no userinfo or port; Foundation's folding of look-alikes onto ASCII does not
count), path segments stay percent-encoded and empty segments stay, an id is the run of id
characters a segment starts with, and froste has no `www.` form. Google Docs' redirect
parameters (`sa`, `source`, `ust`, `usg`, `ved`) are stripped only when every trailing
`&key=value` pair is one of them. A link nests into `/stream?url=` as a percent-encoded value
(unreserved characters only, since `.urlQueryAllowed` would let `&` and `=` split it).
`originalQualityURL` is the proxied stream for froste, imgur, kraken and gdrive: only the
backend knows their CDN URL or sends the Referer they need.

## SongVersion.swift::local-state — what the wire never carries

`chosenLink` is not in `CodingKeys`: it is the source picked to play, local only, and nil
plays the first playable link. The fields added after the first release (`sources`, the
`MiscEntry.rowIndex`) are optional so payloads cached before them still decode.
`MiscEntry.id` includes `rowIndex` when present because those tabs repeat content and
`ForEach` keeps only the first row of a duplicate id; without an index it falls back to
the content-derived shape.

## Models.swift::filtered-song — a filtered copy keeps the full version set

`Song.withFilteredVersions` returns a copy with the kept versions and carries the unfiltered set in
`unfilteredVersions`, so a row can still expand to every version and the detail sheet can
queue the whole song. `unfilteredVersions` is not in `CodingKeys`. It is `nonisolated` because the filter pipeline runs off the main actor.

## DesignTokens.swift::adaptive-isolation — colours resolve off the main actor

`Color.adaptive` is `nonisolated` and builds both platform colours before the dynamic
provider, so the provider closure captures plain values. SwiftUI resolves colours off the
main actor, where a provider inferred as MainActor-isolated would trap. The `tone`
palette entries are text on a low-opacity wash of themselves; their dark brightness
is too light for a white page, so the light appearance keeps the hue and lowers brightness.

## Platform.swift::platform-image — nonisolated artwork bridge

`platformImage(_:)` is `nonisolated` because `MPMediaItemArtwork`'s request handler runs on
an arbitrary thread.

## Telemetry.swift::failed-request-codes — only 520 and up

`failedRequestStatusCodes` starts at 520: the API's own 5xx are upstream outages it already
logs, while Cloudflare's 52x origin errors are visible from the client alone. Debug builds do
not start the SDK.

## MiscLinkClassifier.swift::youtube-id — the id alphabet is checked

A YouTube id goes into the embed URL's path, so it must be 6 to 20 ASCII letters, digits, `_`
or `-`: anything else could steer the embed to another youtube.com page.

## BadgePill.swift::opaque-base — the pill composites on the app background

`BadgePill` and the credit tags fill `lsBackground` under their translucent tint, so the
pill always composites against the app background (where its contrast is tested), not a
selected row's fill. Text over 40 characters is cut to 39 plus an ellipsis, since a whole
free-text cell can land in a pill and `fixedSize` would draw it past the row.

## CachedImage.swift::clear-on-change — no stale art under a new label

`CachedImage` sets `image = nil` before a load that missed the memory cache, and again when the
load fails, so the previous URL's bitmap is never shown under the new one. This can flash the
placeholder on a warm-disk hit; wrong art is worse than none.

## FlowLayout.swift::wrap-tolerance — one point of slack

A row wraps only when the next item overflows `maxWidth` by more than 1pt: the reported
width is the row's own width, and placement can hand back a hair less after pixel rounding,
which must not push the last item onto a row that was never measured.

## LeakSheetCommands.swift::menu-bar — shortcuts, gating and window routing

Play/Pause has no bare-`Space` shortcut: a modifier-less menu shortcut fires even while a
`TextField` has focus. Skip Forward is also disabled while `duration` is 0: before the asset
reports its length `min(currentTime + 15, 0)` is 0 and the skip would seek to the start. The main
scene is a singleton `Window`, so the menu needs no File ▸ New removal and no hand-rolled
Window-menu items. The empty Help group removes the stock item, since the app has no help book.
Find (⌘F) and the panel commands call `openWindow(id: "main")`: the artist screen's search
focus and the panel live only in the main window, so with Settings in front or the window closed
they would otherwise have no visible effect. Find bumps `focusSearchToken` because the artist
screen owns the search field's focus state.

## MacArtistView.swift::header-and-identity — layout and identity choices

The filter chips use `FlowLayout`, not a horizontal scroller: a Mac shows no scroll affordance on an
indicator-less strip, so chips past the fold would be invisible. The section menu's label is one
`Label` with the chevron inside its text: a separate image becomes a second menu button for
VoiceOver. The header sits inside the scrolling list so it does not take the top part of a short
window. The filter chips are its first row on every page, so a click on a filter does not move the
chips away from the pointer; the era header, notices and numbers follow them. "All Eras" is a
toolbar item of its own beside the title: in one group with the menus it sat at the far right. The
era-playback hook is keyed on the view model's identity, not the slug, since ⌘R replaces the parsed
tracker in place under the same slug. The era header reads the tracker (`artist.eras`,
`eraStatsByName`), not the filtered eras: a filter that leaves nothing in the era would take its
cover, name and text away. `MacArtistView+Content` re-ids the list per page and era so selection
starts fresh, and clears `selectedSong` itself because the new list starts unselected without
reporting it.

## MacEraGrid.swift::empty-state — every emptying chip is listed

The check that picks "No Matches" over "No Songs" must name every chip that can empty the list;
a missing one makes a filtered-out tracker claim it is empty.

## MacRootView.swift::detail-column — modifier order and load bookkeeping

The mini player's `safeAreaBar` sits on the detail column, not the split view: window-wide it covers
the sidebar and inspector. `.frame(minWidth:minHeight:)` comes after `.inspector` so the minimum
covers the inspector; before it, the content minimum grew past the default window when the inspector
opened. A selection change clears `selectedSong` and `selectedEra` so the Details panel cannot
resolve a stale song against another tracker's era tree. `MacUIState.selection` does that itself: an
`onChange` of the window does not run while the window is closed, and ⌘1 works then.
`MacUIState.open` keeps the last tracker chosen on Browse (`browseChoice`), and only that one opens
when its load ends, so a queued earlier load finishing late does not steal the selection. A second
⌘R while the same URL is re-parsing is ignored to avoid queuing another full parse. A failed refresh
writes its error to the loaded view model's `loadNotice`, because the loaded copy stays on screen; a
nil error means a cancel and says nothing. The loading pane shows phase progress only when
`loadingURL` is its own tracker's, since a queued open waits behind another tracker's load.
`TrackerLoader` keeps one error per URL (`error(for:)`), because queued loads start and fail one
after the other: with a single error the next load wiped it, and the pane spun with nothing running.
The pane shows its own tracker's error, and Browse that of the last load it started
(`browseChoice`). `keepsBrowseError` drops it when the user leaves Browse with nothing loading; a
load that fails while the user is elsewhere still shows its error on their return. A tracker that
already loads is not queued again: a double-click loaded it twice, and going back to it after
another click waited for the second load. The panel button is a toolbar item of the detail column,
on a clear view listed after the page. In the inspector's toolbar it shared a narrow section with
the search field: opening the search pushed the button into the overflow menu although the window had
room, and a high visibility priority did not change that. As a `.toolbar` on the column itself it
came before the page's own buttons, because SwiftUI lists a parent's items first. The clear view fills
the column, so a page smaller than it, such as Favourites without songs, stands in the middle.

## MiniPlayerBar.swift::column-width — the bar never widens its column

A `safeAreaBar` passes its minimum width on to the detail column. With the volume controls the bar
needed about 370 points; a 900-point window with the inspector open leaves 328, so the whole split
view grew past both window edges and cut the sidebar. The bar therefore reports a minimum width of
zero, and on the Mac `ViewThatFits` drops the volume and output controls when they do not fit. The
ideal width of the title part is fixed at 260 points, so a long title does not hide them and the
controls return in a column of about 460 points. They also go while the Playing tab is open, which
shows the same two controls.

## MacSheetSize.swift::sheet-size — a Mac sheet needs a size

A Mac sheet opens at the ideal size of its content. A `List` and a web view have none, so the sheet
shrinks to its title and buttons, about 113 points high. A `ScrollView` has the full height of its
content, so a long timeline opens as tall as the screen. `macSheetSize` sets the size on the Mac
only; `MacViewTests` measures every sheet the Mac opens except the file details. The Done button is added below that height, so Photo Credits stays under the 520 points of
the Settings window.

## MacSidebar.swift::remove — selection moves before the row goes

`MacUIState.remove` sets the selection to Browse before forgetting the tracker: removing the row the
split view is showing leaves the detail column pointed at a slug with no source URL. The page of a
tracker that fails to load offers the same step, so it lives in `MacUIState` and not in the sidebar.

## MacSongList.swift::clicks — taps, not a second gesture

Double-click is read from `NSApp.currentEvent.clickCount`: a `count: 2` gesture delays every
single click by the double-click interval. `clickCount` can be 2 on non-mouse events (a VoiceOver
press after arrowing), so only mouse-down and mouse-up events count. A multi-version song
expands on one click, and its arrow and ←/→ read the same `isOpen`, not the row that follows; the tap gesture takes the click from the `List`, so it sets the selection
itself. A `.song` row id includes the version id, because two versions of one song can both
match a search.

## MacSongRow.swift::row-chrome — title colour, hover controls, badges

The title is plain `.primary`, never the accent: SwiftUI inverts a primary label on a selected
row, while an accent title on the accent selection is blue on blue. `backgroundProminence` does
not reach that read, so the speaker glyph marks the playing row. Play and ⋯ exist only on the
row under the pointer and on the selected row, so the title gets their space on all others. The
title cell has a fixed minimum height, so the row does not grow when they come. `MacRowButtons`
reads the selection itself: read in the row, it would redraw every visible row on each arrow key.
The context menu and Return keep every action reachable without a pointer. Each column cell sits
in an `HStack`, because a cell without a value would otherwise vanish and pull the later columns
to the left. A collapsed multi-version row badges `bestPlayableVersion`, the version a play would
reach, not `versions.first`. The also-known-as title is `.secondary`: `.tertiary` falls under
2:1 contrast on the light background.

## MacUIState.swift::tracker-cache — bounded, LRU, playing tracker kept

A parsed tracker plus its view model is tens of MB, so `trackers` is capped (eight with 16 GB or
more, else three). `touch` runs on selection change, not from `tracker(_:)`, which `body` reads.
Eviction skips the playing tracker: the mini player and Details panel resolve through this cache.


## MacUIState.swift::panel-rules — a click marks, only a button opens

One click marks a song everywhere and never opens or closes the panel; a double-click plays. A click
on a song that is already marked reports it again, because the Playing tab's info button may have put
another song in Details since; `mark(_:)` ignores the song that Details already shows, or folding a
marked song would send Details back to its top. The
panel changes only by its toolbar button, a menu command, a song's info button or a click on the
player bar. Opened with nothing marked while a song plays, it starts on Playing, because an empty
Details tab helps nobody. Another page clears the marked song but keeps the panel. Details reads the
tracker of its own song (`detailsTracker`), not the one in the sidebar, which can be another one
after a click in Favourites. `isWindowOpen` exists because the state outlives a closed window: the
menu would say "Hide" for a panel nobody sees, and the command would bring the window back with the
panel gone. The panel has its own "Show Panel" command, not `InspectorCommands`, whose button cannot
choose the tab.

## ArtistView.swift::list-chrome — scroll, inset and toolbar behaviour

The screen's content is direct children of one `LazyVStack`, each branch its own `View` type
with narrow inputs, so toggling one mode does not share an invalidation boundary with the
others. The data-age chip always occupies its line (`" "` when there is no text), so a late
timestamp cannot shunt the list down under the user's finger; a `TimelineView` re-evaluates the
label so "N seconds ago" keeps ticking. The misc list is `.id`'d by tab key: without it the
`@State` set of expanded era names bleeds across tab switches. `scrollEdgeEffectStyle(.soft)`
keeps row text from bleeding through the floating mini player. The filtering spinner is
bottom-anchored so it cannot hide behind the navigation bar or the search drawer.
`toolbarMinimizationSafeAreaAdjustment(.disabled)` stays: with a large title, a search drawer
and a refresh control, the adjustment made the list jump while the bar collapsed. The era
playback registration is keyed on the view model, since a pull-to-refresh swaps in a new one.

## ArtistContentLists.swift::lists — tabs, empty states and rounding

Content-tab labels are `fixedSize()` because the scroll view scrolls the tabs; a label must
never truncate. The empty-state check must name every chip that can empty a list, or the empty
state claims "No Songs" when the truth is "No Matches". Search results use the eras branch's
song panel, with each era's run rounded at both ends. Tap opens Details and never plays; Play
is a swipe, long-press, menu or Details button away.

## ArtistRowViews.swift::rows — row identity, contrast and accessibility

`EraRowView` wraps its switch in a single-root container so each row is unary and `LazyVStack`
can template row identity from the `ForEach` ids without evaluating every row's body. The era
title uses `readableHeader`, not the dominant colour: a dark cover's raw colour is near-black on
the black background, and `EraDisplayColors` guarantees contrast. A song row renders the badges
of `bestPlayableVersion` and acts on it, so the two agree and the version is playable whenever
any is. A notice chip without a link is a plain label: a disabled `Button` dims the text past
legibility in Light. The spoken label starts with "Alert" or "Notice" because the kind icon is
hidden from VoiceOver, and the trailing arrow is decoration.

## ArtistStatsBarView.swift::count-nowrap — a count never breaks across lines

Each stat is `fixedSize()`: a formatted count like "9.381" split into "9.3" and "81" reads as
two numbers.

## EraCardView.swift::card-structure — separate controls, one text view

Only the header toggles the era: a `Button` inside another `Button`'s label never receives
taps, and the description needs its own control. The alt names and subtitle are part of the
header's accessibility value, not a hint, because a hint can be turned off. The title and alt
names use one font and one view in both states so expanding does not draw old and new text over
each other mid-animation. The border shape draws top and sides always and the bottom only when
collapsed, so an expanded card flushes into the song list without a seam. Colours are keyed on
the raw art URL, unique per image, unlike the era name.

## MiscEntryRowView.swift::row — one computation per row

`mediaLinks` classifies every link (URL parses) and `asSongVersion` rebuilds on each access, on
tabs of about 1,900 entries, so each is computed once per row. Images go through the proxy like
every other `CachedImage` call site: backend downscale, `429`/`Retry-After` handling and no
hotlink blocking. A video thumbnail is a still frame, so it carries a badge to read as playable.
The row mirrors `SongRowView` visually and shares its pieces; it cannot be one because that view
requires a `Song`.

## MiscListView.swift::list — flat rows, honest empties

Each card, section label and entry is a direct `LazyVStack` child so an expanded group does not
build every row at once. Empty states name the page and the responsible filter, not "the current
filters". A live search expands every group so results are never hidden. The era-card reuse is
in `ArtistContentLists.swift::era-card-reuse`.

## RecentsListView.swift::list — unary rows and live-count paging

Each row body has a single root so `LazyVStack` can template identity from the `ForEach` ids.
Paging compares against the live count, not the `visible` snapshot a fast scroll would append
from repeatedly, and fires eight rows early so the next page lands in time. The name wins the
row and the rule takes what is left. A date label shows only when it changes and sits inside
the panel so a group reads as one surface.

## SongContextMenu.swift::menu — Section shadowing and bare versions

`SwiftUI.Section` is spelled out because the app's own `Section` model (an era's song grouping)
shadows it in every file that imports both. A payload with no `Song` is still favouritable:
Now Playing, the player's description sheet and content-tab rows all carry a bare version.

## SongRowView.swift::row — symbol effects and host-down taps

Repeating symbol effects are not suppressed by Reduce Motion, so the playing glyph checks it
itself. The play control stays tappable while its host is down because the backend may already
be back. The summary row's badges describe the version its play button plays. One accessibility
element per song names its actions.

## BrowseArtistsView.swift::browse — states and refresh

This is the iPhone's sheet; the Mac has `MacBrowsePage`, and both share `BrowseViewModel`. The list
stays mounted (with its search field) and the no-results state overlays it when a query matches
nothing. The search field uses the artist screen's placement because `.automatic` puts it in the bottom slot on iPhone. `.task` runs once
per process, so pull-to-refresh and Retry are how the list picks up feed changes or recovers
from an error. `BrowseViewModel` re-sorts the list (best first, then name) so the order survives a
backend that does not. The library recommendation pass is not awaited: alias lookups take
seconds and would hold the refresh spinner. Cancellation arrives as `URLError.cancelled`, not
`CancellationError`, and a failed refresh keeps the list on screen. Denied and restricted
library access look alike, so no "go to Settings" is offered. A link-health warning shows only
for a definite `false` (the feed is tri-state), before the user opens a tracker whose files are
gone. Secondary text is `.secondary`: `.tertiary` fails WCAG AA on OLED black.

## LandingView.swift::pick — queued picks and progress

The loader refuses a second load while one is in flight, so a pick waits for it instead of
vanishing. The view-model build and first-screenful art warm run inside `preparing` so the
progress row stays up through them.

## LandingView.swift::startsWithRecents — which home, and when it changes

With recent trackers the home starts with them and the paste field comes last; without any
it starts with the paste field, as a first launch needs it. The order is read when the view
appears and changes only when the recents are cleared: the first tracker someone opens
would otherwise move the field away while its progress row is showing.

Progress and errors stand under the title, far from the field at the bottom. A load
therefore scrolls the page to the top: with the keyboard open the page is scrolled down,
and a bad link would look like a button that does nothing. The scroll reacts to
`loader.loading`. Set before the load, in the same step, it kept the progress row and the
spinner from showing at all (seen in the simulator, iOS 27.0).

## RecentTrackersShelfView.swift::track-count — the same number as the header

"N tracks" counts versions, like the artist header (`ArtistViewModel.artistStats.total`),
not unique songs. It uses `.formatted()`: interpolating an `Int` into a `String` skips the
locale grouping `Text` applies, so "9368" would not match the header's "9.368".

## RecentTrackersShelfView.swift::clear — role on the confirmation only

The Clear button has no destructive role: it only opens the confirmation, whose button is the
destructive one.

## ArtistThumbnail.swift — cropped from the top, in an overlay

Faces sit in the upper part of a portrait, so the square crop keeps the top. The image lies
in an overlay of the square: `clipShape` hides what a wide photo has too much, but does not
take it out of the layout, and the touch area then covers the next tile.

## RecentTrackersManager.swift::withPhotos — which photo belongs to a recent tracker

A recent tracker takes the photo of the listed tracker with the same link, else of the one
with the same normalised name (a tracker that moved to a new sheet). With no match it keeps
the photo it has, so an opened tracker that left the catalogue does not lose its picture.

## TrackerInputView.swift::field — glass, focus and paste

The line of progress sits below the glass shape, not inside it: growing the glass while it
faded in drew the line clipped under the field's edge. At accessibility sizes the action button
gets its own line so the field keeps usable width. Focus selects all, so retyping replaces the
old URL instead of appending to it. The system `PasteButton` is explicit consent, so it never
raises the "Allow Paste?" prompt. The Parse label is one line at any text size, or the field's
greedy width squeezes it into a letter-per-line column. Honest progress escalates its label by
the seconds spent in `.connecting`, one long server-side wait.

## MiniPlayerBar.swift::bar — sheet host and spinner

The sheet hangs off the outer `Group`, not the bar: attached inside the `if`, it is torn down
when the track ends and `currentTrack` goes nil. The loading spinner overlays the play button
rather than replacing it, so a slow stream can still be paused while it loads. A failed play is
reported on the bar, not only in Now Playing. The label's empty space is claimed inside the
`Button` label (see "contentShape goes INSIDE a .plain Button's label").

## NowPlayingView.swift::layout — what scrolls, what gives way

This screen is the iPhone's only; the Mac shows the playing song in `MacPlayingTab`.
At standard text sizes the controls are fixed and the artwork gives way; only accessibility
sizes, where the text alone can outgrow the screen, scroll. The artwork is a clear square
the artwork fills rather than an aspect-fit image, because covers are not always square and the
frame is. Video breaks out of the 1:1 frame and renders full width at its natural aspect ratio.
The era-tinted progress indicator is explicitly untinted inside glass buttons: `.tint` applies
to the whole button subtree and would draw it in the era colour on a button filled with it.
The secondary controls row has incompressible children, so tight spacing plus horizontal
padding keeps it inside a non-Max iPhone's width. The artwork request uses the lock-screen
artwork's size so both share one download and cache entry. Text on the era gradient
uses `.primary` at 75 %: `.secondary` measured 3:1 on a blue cover in light mode.

## ScrubberSlider.swift::accessibility — adjustable action and labels

`Slider`'s built-in adjustment writes only the binding and never calls `onEditingChanged`, so a
VoiceOver swipe would move nothing; `accessibilityAdjustableAction` seeks directly. With no
known length (loading, or a live stream) it returns early: clamping to 0 would send every swipe
to the start. The value is spoken in words ("2 minutes, 22 seconds"), as "2:22" reads
ambiguously, and without a label VoiceOver reads the raw `TimeInterval`. The elapsed-time label
is hidden from VoiceOver: the slider already speaks the position.

## VideoSurfaceView.swift::surfaces — macOS and iOS hosts

The Mac uses AppKit's `AVPlayerView`, not SwiftUI's `VideoPlayer`, which has no full-screen button.
`updatesNowPlayingInfoCenter` is off because `AudioEngine` writes that information. The view lets go
of its player before it is removed: `AVPlayerView` pauses the player when it goes away in full
screen, so a video that ended there would have silenced the next song. On iOS the presenter
dismisses itself when the track loses its video (autoplay to an audio-only song) so the full-screen
player is not orphaned, and its view controller reports its own dismissal so the SwiftUI binding
stays in sync.

## EmbedPlayerView.swift::embed — pausing and inline playback

The sheet pauses `AudioEngine` on appear: the Mac has no audio session to arbitrate two players.
`allowsInlineMediaPlayback` is iOS-only because macOS plays inline unconditionally. The
navigation guard keeps the sheet on the provider's player, which has no address bar; a page it
links to opens in the browser, and the providers' own sites, subdomains included, stay inside
(a consent page is one of them).

## AppAppearance.swift::system-follow — nil needs no plist override

A nil colour scheme follows the system only because the iOS Info.plist does not force
`UIUserInterfaceStyle`.

## SettingsView.swift::appearance-and-draft — presenter scheme and typed address

`preferredColorScheme(nil)` on a sheet does not release an override it already applied, and a
presented sheet does not pick up the root's new appearance until reopened, so the sheet takes
`appearance.colorScheme ?? presenterScheme`. The server address is edited in a draft: binding the
field to `APIClient.baseURL`, which reads the stored key live, made every half-typed address the
server for requests in flight. The draft is compared on disappear, not per keystroke, and an
invalid draft is dropped so the stored address keeps working. The appearance picker is the stock
inline picker: a checkmark row per option, selection announced by VoiceOver for free.

## FavouritesView.swift::list — macOS selection and toolbar

On the Mac the row button eats the click `List` selects on, so the button sets `selectedKey`
itself. Entries read `primaryVersion` first because new writes leave the legacy flat fields
nil. `swipeActions` are ignored on macOS, so the context menu is its only way to un-favourite.
Clear All is `Self.clearPlacement` because a Mac puts `.secondaryAction` mid-toolbar, away from
Smart Shuffle. Done sits where every sheet puts it and Clear All out of the cancel slot; the
`if` wraps the item so no empty glass capsule remains. Rows have no play glyph: a tap opens
Details on the iPhone. On the Mac a click marks the row and a double-click plays it, as in the song
list. The button counts its own clicks with `MacClick`, because a second tap gesture on the row
would delay the first click.

## QueueList.swift::queue — indices, moves, ids and chrome

The item's position is resolved at tap time (`index(of:)`): a captured row index goes stale as
soon as the queue advances or is reordered. `moveInQueue` takes a destination in the pre-move
queue, so moving down one lands two past the source, and `.before(id)` is that item's index while
`.end` is the count. Drag is the only visible way to reorder, which VoiceOver and Switch Control
cannot do, so per-item move actions exist too, and `swipeActions` are ignored on macOS so remove
is also in the context menu. In the sheet, Clear sits in `.destructiveAction`, not the leading slot
where Cancel lives, and asks first; its condition wraps the item or an empty glass capsule would
remain, and the role alone renders neutral text in the glass toolbar, hence the explicit colour.
"Up next" rows have text ids: a queued song's id is a whole number, and with an equal id in both
sections the Mac list drew the queued song in place of the upcoming one, so a double-click played
the wrong song. The id counts the songs left from that row on, not its position, so it stays with
its song when the list moves up. With a position, a song that started between the two clicks of a
double-click put its neighbour under the half-finished click, and the neighbour played.

## SongDescriptionSheet.swift::active-version — the sheet follows one value

Everything reads `active`, never `payload`, so opening a row re-points the whole sheet. An
era-unique song is recovered by base name from the tracker rather than trusting the payload's
copy, since `songKeyEras` drops single-era keys and a badge filter may have truncated the
payload's song. Playing uses `allVersions`: a filtered copy would queue only the versions that
matched the badge filter, so playback stopped after one track. The environment's view model
is used only when it describes the payload's artist (the Favourites sheet gets the playing
artist's). Contrast is judged against the Mac inspector's real appearance.

## SongDescriptionSheet+Body.swift::body — art, accent and actions

The accent extraction is keyed on `artUrl`: opening a version from a different era swaps the
art, so the accent must re-run, not just the image, and a version from an era without art has no
extraction to replace the old accent. The title is plain `.primary`: run through the contrast
maths, a stand-in colour comes out mid-grey in light appearance. In the inspector there is no
toolbar to hang the overflow menu on, so it moves to the bottom bar.

Play sits in the bottom bar, not under the header, because the page opens on the tapped version,
which can be in the middle of a hundred. Playing an evolution keeps the page open, so the timeline
can be read along with the music. A lone version closes the sheet, as Play always did.

## SongDescriptionSheet+Sections.swift::sections — credits and dates

Credit roles are one row each, the label in a fixed column so it lines up with the first pill.
"with" is a collaboration and the credit index files it with features. Date cells show verbatim,
digits or not: trackers write "Spring" or "Late 2004 sessions", and hiding them loses
information. Actions sit trailing (`+Chrome`), not in the leading slot other sheets use to
close; Done is the confirmation.

## SongTimeline.swift::timeline — exactly one row is open

The header, the heart, the accent and the ⋯ menu follow the open row, so there must always be one
and never two. A row's own play button queues only that song's versions in that era, like every
other play button; the whole evolution plays from the bottom bar alone.

## SongDescriptionSheet.swift::path — one way to push pages

Song pages and credit pages push by value on one path. With `navigationDestination(item:)` for songs,
a credit page opened from a pushed song landed underneath it. File details may use `isPresented`
because nothing is pushed on top of them.

## SongPage.swift::init — a tapped entry opens a version when the audio is the same

A stem or a recent play whose playable link stands on the timeline is that version, so the page
opens it. Anything else gets a card above the timeline: a fake or a removed version must not look
like one of the song's versions. Play evolution never plays the card.

A tab entry is compared by audio only: without a link its version id is just the name, which a real
version can share. A favourite is also found by its tag, name and era, because the id holds the first
link and changes the day the song leaks.

## SongPage.swift::single — Play means the open one

With fewer than two playable versions there is no evolution to play. The large button then plays what
the header shows, a stem on its card included. If that has no audio, the label names the version it
will play ("Play V2") and the page stays open.

## SongPage.swift::chosenLinks — a picked source stays picked

The page keeps the choice per version, so the row, its menu, Play evolution and the queue all use it.
People switch sources because the first host is down, and playing it again would fail again.

## SongFileDetails.swift::links — only what the page can open

The link list filters to valid URLs first so its header never renders above an empty list, and
shows only links the page can open, since a pill for anything else does nothing. Picking a source
plays it and leaves the page open so sources can be compared. The page has its own web sheet,
because a sheet attached below it in the stack would be covered.

## SongInfoSections.swift::sections — async state and untrusted images

`.task(id:)` restarts but keeps `@State`, so the previous version's info is reset first or it
would stay on screen under the new one. A metadata failure is never worth surfacing in the
sheet, so `try?` falls through to the player's captured format; the player result can arrive
while the request awaits, so a good published result is not overwritten. Evidence screenshots
load only through the image proxy: a direct fetch would reach a third party.

## TrackerStatsSheet.swift::full-count — max of two fields

Trackers use `full` or `totalFull` and send the other as 0 (not nil), so the row takes the max;
`??` would never fall through past `Optional(0)`.

## EraTimelineList.swift::date-above — dates sit over the event

The date is above the event, not beside it: tracker dates run from "2009" to "Dec 8th, 2023 -
Mar 12th, 2024", and a fixed column wraps the long ones.

## CreditPageView.swift::profile-task — recompute only on a new role

Popping back from a collaborator's page re-runs the task; the guard on the stored role skips
recomputation because the profile still stands. Eras build lazily: a prolific producer's page
holds hundreds of rows.

## ContentView.swift::prepared-artist — one loading state, held by reference

The view model is built inside the landing screen's `onArtistLoaded`, while its spinner is still
up, so the app shows one loading state per tracker instead of "Loading…" then "Preparing…".
`PreparedArtist` is a class: SwiftUI keeps old copies of the view in closures it caches, and a
value in `@State` would keep every tracker opened alive. `vmForCurrentPlayback` reads the
singleton, not `@Environment`, because this view installs `PlayerViewModel` itself. A deep link
first closes the sheets and pops the stack: behind either, the load would run unseen.

## LeakSheetIntents.swift::intents — isolation and index upkeep

`OpenTrackerIntent` is not a `nonisolated` type: a `nonisolated` `@Parameter var` does not
compile, so only its statics are. `DeepLinkRouter` carries the tracker to the UI because an
intent can run before any view exists; the views also check it on first appearance. The
Spotlight indexer skips songs: thousands of rows per tracker, and a song needs its tracker
loaded before it can play. Offline it adds to the last good catalog instead of wiping it down
to the recents, so a favourite removed meanwhile stays findable until the next online refresh;
online it deletes everything first so removed favourites do not linger.

## LeakSheetApp.swift::audio-session — category only at launch

Launch sets the `.playback` category but does not activate the session: activating would
interrupt other apps' audio, and `AudioEngine` activates it right before playback. macOS has no
`AVAudioSession`.

## TVArtistView.swift::focus-sections — up/down stays inside a group

Each era's songs, the filter chip row, and each favourites artist group carry
`.focusSection()`, so up/down walks the rows of one group before leaving it and
left/right on the chip row cannot escape into the song list.

## TVArtistView.swift::song-row-id — offset, not baseName

The era's song `ForEach` keys rows by `offset`: several distinct "???" songs in one
era share a `baseName` and would collide, the same reason `EraRow.id` carries an ordinal.

## TVRootView.swift::swiftui-tab — qualified `SwiftUI.Tab`

The nested `TVRootView.Tab` enum shadows `SwiftUI.Tab`, so the tab declarations
spell it `SwiftUI.Tab`.

## LeakSheetTests::contract-fixtures — the Python side builds them

`contract.json` (`WireContractTests`), `stream_links.json` (`LinkRuleContractTests`) and
`base_names.json` (`LeakSheetBatchEightTests`) are generated by the backend's tests
from its own serializer, resolver and grouping code. A field or rule the two sides read
differently fails on both. `stream_links.json` lists the known differences, and a test
pins them both ways, so closing one also fails until it is moved out of the list.

## LeakSheetTests::one-by-one — tests run one after another

The scheme sets `parallelizable = "NO"`. Nearly all of the code and its tests run on the main actor, so 570
tests started together only wait for each other. On a slow runner a playback test had one or two turns in
8 seconds and failed while the player was fine. One by one the suite takes 9 seconds in place of 4.

`.audioReady` plays a file once before the playback suites. The first sound after a start took up to 36
seconds on GitHub's runner, longer than the player's own 15 second limit. It waits outside the time limit of
the tests. Playback tests use `AudioFixture.engine()`, never `AudioEngine.shared`: the shared one asks the
live API about each file, and its "deleted" answer emptied the player in the next test.

`AudioFixture.waitUntil` waits up to 30 seconds. It returns as soon as its condition holds, so only a failing
test takes longer. With 8 seconds a song that started late on an overloaded runner failed the test, although
the player's own limit is 15 seconds. The time limit of one minute still ends a test that hangs.

A test that needs an answer to arrive while a song plays sends it itself, through `answerAfter:` of
`AudioFixture.engine()`. It used to come after 400 milliseconds. On a slow runner the song was not ready by
then, so the player rightly stopped it as a zip, and no wait was long enough for it to play.

## SongFilter.swift::remembered — what the app remembers about filters

Only the four chips are stored. Worst Of, Grails & Wanted and Hide Snippets are for one visit:
a tracker that opened on them would look half empty, with no chip on to say why. A tracker with
no Best Of songs or no leak dates opens on All, but the stored choice stays, so the next
tracker still opens on the filter the listener uses.

On iOS a search ignores Best Of. The chip row hides while searching, so a filter remembered
from an earlier visit would report songs as missing with nothing on screen to explain it.
macOS keeps its filters in view, so there Best Of still narrows a search.

## SongTitles.swift::own-title — a version shows the title it had in its era

The owner's rule: songs change name as they evolve, and each version shows the name it had
then. The app never swaps in the released title. A row that a filter cuts to one version
stands for that version, so it shows that version's title and tag. A version whose name is
the song's own name shows no second title.

## PlaybackTypes.swift::badge — the badge describes the file, not its history

"Lossless" means that the file that plays is FLAC, ALAC or PCM. A lossless file made from an
MP3 gets the badge too, which is why the tracker's own quality label stands next to it. Hi-Res
starts above 48 kHz, as in Apple Music. The badge is hidden while the format belongs to
another track.

## ArtistViewModel+Lookup.swift::liveSong — the open tracker decides the evolution

The API numbers evolutions afresh in every response. A song saved in Favourites, or a details
page left open during a refresh, can carry an old number that now means another song. So the
details page looks the song up in the open tracker by name, era and version, and reads the
number there. A song kept apart from others of its name has a number of its own, which stops
the same-title lookup from joining them again.

When the saved era no longer exists, the version decides, and then the first song of that name.
Showing every song of the name instead would mix songs that the tracker keeps apart.

## ArtistViewModel+Lookup.swift::linkedRefs — namesakes lend their links

A song kept apart from others of its name still shows the songs that those others link to.
Before evolutions all of them shared one page, so without this their links would be gone from it.

## VersionStrip.swift::init — an entry's id holds its place in the strip

A tracker can list the same row twice, with no link and no number. Without the place both chips
had one id, and SwiftUI drew the first one twice.

## SongRelatedSection.swift::groups — what belongs to a song without being a version

Entries of other tabs show in one closed group per tab, because one song can have 26 of them.
Playing one queues its group, never the evolution. "Linked Songs" holds songs that the tracker
links but that are not the same song: a song that was merged in, a sample, another song of the
same name. Each is listed once, under the first title that matched, because its page shows the
rest.

## VersionStrip.swift::playback — Play stays with one song

An evolution can hold 100 versions over many eras. Play on a timeline row lists only
the versions of the chosen song in its era, as it did before the picker could reach other eras.

## StoredFile.swift — a file that cannot be read is not an empty one

Favourites and listening history treated any read error as "no file yet", and the next save replaced
the real file. iOS can start the app before the first unlock after a restart, when the file is still
locked. A failed read now blocks saving. The next time the app becomes active it reads again, and only a
second failure moves the file aside, so new plays and favourites can be saved.

## SongInfoSections.swift::evidenceImage — the picture is an overlay

An aspect-fill image reports its own width, so a wide screenshot made the whole song sheet wider than
the screen. A clear frame sets the size and the picture fills it as an overlay.

## MacSongList.swift::row-container — one container per row

Every row sits in one `HStack`, and the separator and selection rules stand outside it. `List`
can only jump to a row when each `ForEach` element is exactly one view; with a bare `switch` it
walks the rows from the top for every row that moved. In an era of 650 songs a sort blocked the
main thread for 950 ms without the container and for 150 ms with it (debug build, M3 Pro).
Opening that era went from 577 to 202 ms, opening one song in it from 450 to 100 ms.

## MacSongList.swift::width-steps — the width is stored in steps

The columns depend on the width and on the list, so the view keeps the width and works them out.
It rounds down to 10 points: the exact width would redraw every visible row on each frame of a
resize.

## MacSongColumns.swift::drop-order — which column goes first

Credits go first, then Era, Quality and Leaked; Title and Length always stay. The widths are
fixed, so the values stay in one line down the list and a row never measures its neighbours. A
column without any value in the list hides, and Era shows only where the list mixes eras and has
no era headings.

## SongSort.swift::order — how songs sort

A song that stands for several versions sorts by the version its row shows. Songs without a value
stay at the end in both directions: turning a list round should not put the blanks on top. Ties
keep the order of the list before the sort, which is the tracker's. The first click sorts the way
people look for something (A to Z, longest, newest), the second turns it round, and the third
brings the tracker's order back, as another list or era does. Recent has no tracker order to
show, so there the third click brings its newest-first order. The date is the first of leak, file
and preview date that can be read, so "TBD" or "-" does not hide a real file date; if none can be
read, the row shows the first one and sorts last. The row shows the same date that the sort uses.

## FilterTypes.swift::sort-in-state — the sort is part of the filter state

`FilterState` carries the sort and the open era, so one background pass returns lists in their
final order, and Recent's pages, Next and Up Next read that order. A sort in the view would sort
only the rows that are loaded and would leave playback in the tracker's order. `FilteredEra.order`
holds positions in `allSongs` instead of a sorted copy: the position is part of a row's id and of
the key of an open song, so sorting must not change it. A sorted era has no section headings.

## ArtistViewModel.swift::filtersStayInEra — the Mac keeps the era, the iPhone does not

The Mac shows an era on a page of its own, where a filter that closes the page looks like a
mistake. The iPhone shows all eras in one list and opens them in place, so its filters go across
all eras, as before. The Mac also gets Recent's newest-first order as a real sort, by the date
each row shows; the iPhone keeps the order of the leak dates.

## FilterPipeline+Helpers.swift::parseLeakDate-cache — each text is read once

A tracker repeats its dates: 6,670 dated versions of the largest one hold far fewer texts, and
reading them took 1.9 s. The fixed formats come first when the text has no line break, and each
distinct text is read once per launch, which takes 0.12 s. The cache grows with the distinct
dates of the trackers opened since launch (about 22,000 in all saved trackers together).

## MacPage.swift::margins — one edge for lists and scroll pages

Every Mac page starts 20 points from the side (`Metrics.pageMargin`) and 14 from the top. A plain
`List` adds 8 points at each side on its own and nothing at the top, and it ignores
`contentMargins`, so its rows take 12 points through `listRowInsets`. Section headers ignore
`listRowInsets` too: they get the same 12 points as padding. The 24-point minimum row height of the
list can add space above a low row, which is why the header row carries the top margin itself.

## MacBrowsePage.swift::one-scroll — the paste field scrolls with the tiles

The paste field and the recent plays used to stay above a scrolling list and took half of a short
window. Now the page is one scroll view. A search hides them and shows only its results, and each
change of the search goes back to the top, because the offset of the long list lies past the end of
a short result. Loading, a failed list and an empty search replace only the tiles, so a tracker can
be pasted while the list is down. The search field belongs to the page and not to one of those
states: attached to the list, it was missing while the list loaded or failed. A row of tiles is aligned at
its top, since names take one or two lines.

## MacLoadStrip.swift::always-in-view — progress and errors stay at the top

A tile can be clicked far down the page, where a message above the first tile is out of sight. The
strip is a `safeAreaInset`, so it stays in view and pushes the page down instead of covering it. It
names the tracker because the message no longer sits beside what was clicked, but progress gets a
name only if the running load is the chosen one: a queued tracker waits behind another one's
progress. The strip sits in a `VStack` in `MacBrowsePage`: on macOS 27 a `safeAreaInset` whose
content is an `EmptyView` drops the whole page.

## MacPicture.swift::ink — layout tests read drawn pixels

`accessibilityChildren()` is empty in a test window, so the Mac layout tests draw the page and look
for the first pixel that differs from the background. The sum of the three colour differences must
reach 21: the shadow of a cover stays below that and the fill of a card above it. A 1-point border is
centred on its edge, so its ink starts half a point outside the view, and tests allow that half point.
`picture()` waits for three equal drawings, because covers and lists arrive over several frames.
