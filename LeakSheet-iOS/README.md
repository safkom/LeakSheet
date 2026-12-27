# LeakSheet — Apple platform apps

Native SwiftUI clients for [LeakSheet](../README.md): **iOS 27** and **macOS 27**.
Browse trackers, stream audio, and manage favourites with full lock-screen / Now Playing integration.

One Xcode project, one app target, one shared codebase.

## Stack

- **SwiftUI**, iOS 27+ / macOS 27+
- **Swift 6** (strict concurrency, `MainActor` default isolation)
- **Observation framework** (`@Observable`) for state
- **AVQueuePlayer** + `MPNowPlayingInfoCenter` for playback
- **Liquid Glass** design language — available on both platforms
- **One third-party dependency:** `sentry-cocoa`, which sends crash and error reports to a self-hosted GlitchTip (`Telemetry.swift`)

## Targets

| Target | Platforms | Folders |
|---|---|---|
| `LeakSheet` | iOS + macOS | `Shared/` + `LeakSheet/` |
| `LeakSheetTests` | iOS + macOS | `LeakSheetTests/` |

`Shared/` holds everything that is not a platform's own view tree: models,
services, view models and the handful of presentational views that are
genuinely identical everywhere.

## Setup

Requires **Xcode 27+**.

```bash
open LeakSheet.xcodeproj
```

The apps talk to the FastAPI backend (see [root README](../README.md)) at
`https://sheets.safko.eu/api` by default. To point elsewhere — a local
`uvicorn`, say — use **Settings → Backend URL** in the app; no code change
needed. Both platforms read the same `UserDefaults` key.

## Build and test

```bash
xcodebuild test -project LeakSheet.xcodeproj -scheme LeakSheet -destination 'platform=iOS Simulator,name=iPhone 17 Pro,OS=27.0'
```

```bash
xcodebuild test -project LeakSheet.xcodeproj -scheme LeakSheet -destination 'platform=macOS,arch=arm64'
```

Swift Testing (`import Testing`) in `LeakSheetTests/`, all of which
run unchanged on both iOS and macOS. The scheme is shared, so this all works
from a clean clone.

## Features

Common to every platform:

- 🔗 Tracker URL input and recent trackers
- 🖼️ Artist photos from Wikimedia Commons, with credits in Settings
- 📚 Browse artists from the live ArtistGrid feed (`GET /trackers`)
- 🗂️ Sections menu: content tabs (Released / Stems / Misc / Music Videos / Fakes)
  render as pages of era cards; highlight tabs annotate songs with badges
- 🔍 One debounced search over every section, with grouped results on iOS and macOS; All / Best Of / Recent / Recent + Best chips and an eras grid; Worst Of / Grails / Hide Snippets in a menu
- 🎨 Era cards with dominant-colour gradients; covers prefetched per tracker
- 🎵 Streaming with a player bar, full Now Playing, and a queue
  (pillows, imgur.gg, froste, krakenfiles, pixeldrain, Google Drive)
- ⭐ Favourites grouped by artist/era (file-backed JSON in Application Support)
- 💾 CacheService v2 disk cache with ETag validation; bucketed image cache
- 🔒 System Now Playing integration (lock screen / Control Centre)

Per platform:

| | iOS | macOS |
|---|---|---|
| Shell | NavigationStack | NavigationSplitView, sidebar selection |
| Browse trackers | sheet with a list | page of photo tiles |
| Era browsing | accordion | grid of covers, drill into one |
| Song list | flattened LazyVStack | `List(selection:)` |
| Song actions | swipe + context menu | hover controls, double-click, right-click |
| Details | sheet | inspector panel |
| Refresh | pull to refresh | ⌘R |
| Now Playing and queue | two sheets | Playing tab of the inspector panel (⇧⌘0) |
| Settings | sheet | `Settings` scene (⌘,) |
| Web links | in-app Safari | default browser |
| Embeds | WKWebView | WKWebView |
| Video | inline `AVPlayerLayer` + native fullscreen | AVKit `AVPlayerView` |
| Extras | haptics | menu bar commands, hover states |

Both follow the system appearance; the palette is appearance-aware
(`Shared/Utilities/DesignTokens.swift`) and control metrics fork per input
device (`Shared/Utilities/Metrics.swift`).

## Project layout

```
Shared/                 — no platform's own views
├── Models/             — Artist, Era, Song, SongVersion, Badge, StreamResolver, SongDetailPayload
├── Services/           — APIClient/CacheService/ImageCache (actors), AudioEngine (@MainActor), PlaybackQueueLogic
├── ViewModels/         — ArtistViewModel + FilterPipeline (pure, off-main), TrackerLoader,
│                         BrowseViewModel, PlayerVM, Favourites, RecentTrackers
├── Utilities/          — DesignTokens, Platform (the whole shim surface), BadgeLogic,
│                         EraColorExtractor, Haptics, …
└── Views/              — BadgePill, BadgeRowView, CreditTagsView, CachedImage, FlowLayout

LeakSheet/              — iOS + macOS
├── LeakSheetApp.swift  — Scene body forks; macOS adds commands and an app delegate
├── ContentView.swift   — iOS NavigationStack root
├── Assets.xcassets
└── Views/
    ├── Landing/        — LandingView, TrackerInput, BrowseArtists (iOS sheet), RecentTrackers*
    ├── Artist/         — ArtistView + ArtistContentLists + ArtistRowViews, EraCard, SongRow, …
    ├── Player/         — MiniPlayerBar, NowPlayingView (iOS), PlayingTrackInfo, VideoSurfaceView
    ├── Shared/         — SongDescriptionSheet, Settings, Queue, Favourites, sheets
    └── macOS/          — MacRootView, MacSidebar, MacBrowsePage, MacTrackerTile,
                          MacLoadStrip, MacPage, MacArtistView, MacEraGrid,
                          MacSongList, MacSongRow, MacInspector, MacPlayingTab,
                          LeakSheetCommands, MacUIState

LeakSheetTests/         — Swift Testing suites (filter pipeline, queue logic, models, cache, colours, …)
Tools/make-icons.swift  — regenerates every app icon
```

## Icons

All app icons are generated, not hand-drawn:

```bash
xcrun swift Tools/make-icons.swift
```

Emits the iOS light/dark/tinted 1024s and the macOS `mac`-idiom sizes with the
standard inset and shadow.
It rewrites the `Contents.json` files too, so it is idempotent.

For the full design spec, see [SPEC.md](SPEC.md), and [DECISIONS.md](DECISIONS.md)
for the rationale log.
