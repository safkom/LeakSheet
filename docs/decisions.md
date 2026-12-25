# Parser & fetcher decisions

Why the non-obvious branches in `leaksheet/` look the way they do. Each entry is the
*history* behind a rule — the evidence that produced it and what breaks without it.
The source keeps a one-line pointer plus whatever warning a future reader needs; the
archaeology lives here so the hot files stay readable.

Entries are keyed `file.py::symbol`. Add to this file when you fix something whose
rationale isn't obvious from the code, and leave a `see docs/decisions.md` pointer
at the site.

---

## parser.py::parse_sheet — era header checked before section separator

The era-header test must run **before** both the section-separator test and the
footer test.

- *Before the separator*: a sparse two-cell header (stats + `Collaboration with X`)
  otherwise gets swallowed as a separator and the era is never created. A genuine
  separator row never carries era stats in column 0, so the ordering is safe.
- *Before the footer*: Carti's era stats contain "Total Full", which is also a
  footer keyword.

Matching an era header also resets footer state: if data resumes after a
footer-looking row, it's a new era, not leftover footer.

Found in the 2026-07-20 review.

## parser.py::_is_tracker_footer

A footer row stays footer until the next era header, so one false positive drops
every later song in the era. Matching a keyword anywhere in a cell did exactly that
to song rows whose notes mention one in prose: "leaked via the changelog drop", "a
beat idea for TrackerHub" (Trackerism 2 lost 13 of 80 versions). Real footer cells
open with the keyword once emoji and counts are skipped ("🔗 616 Total Links",
"Changelogs", "Want to contribute? …"), so the keyword must start a cell line.
Over a 70-tab corpus the rule changed no other tab's songs.

## parser.py::parse_sheet — positional-prior era matching

Three rules, all guarding the same failure: a similarly-named **sibling era**
stealing every row from the era a song actually sits under, starving it.

1. **Exact positional prior.** If a row's era value names the era we are currently
   under — any of that era's own key forms — it belongs there, full stop. Sibling
   eras that share a stripped key (`Fre3$tyle [V2]`/`[V3]`,
   `38 Baby 2 [V1] / …`/`[V3] / Post`) otherwise route every bare row to whichever
   sibling registered the shared key first. Cases: Glocky, NBA Youngboy.

2. **Fuzzy positional prior**, applied before the global fuzzy search. A row-era
   value that fuzzy-matches the current header is an abbreviation of it — e.g.
   `Get Rich Or Die Tryin' OST` rows directly beneath a
   `Get Rich Or Die Tryin' Soundtrack` header. The global search would let a
   similarly-worded sibling outscore it (`Get Rich Or Die Tryin'` scores 4/4 = 1.0
   against the header's 4/5 = 0.8) and silently steal the lot. Case: 50 Cent.

3. **A tagged row names its version.** A row-era value carrying version tags
   (`Album [V1]`) goes to the nearest era declared so far whose own name (or slash part)
   carries the same tags (`_era_tag_key`), even when the current header shares the
   stripped key. Trackers that sort by recording date interleave V1 rows under the V2
   header; rule 1 alone sent them all to whichever header was current. The hop is per
   row: the header stays current, so the bare and blank-era rows after it keep rule 1.
   Only own names count: a single-line `Album [V3]` heading that stays a section label
   is not one, so its rows keep the old routing; one that its rows name is an era
   (`tagged-name-row-era`) and counts. Tag keys never enter
   `era_by_key`, so they cannot shadow a later era's name or feed fuzzy matching. A row
   placed before its version's header still lands in the current era (one pass).

**When touching era matching, verify PLACEMENT, not just counts** — the accuracy
suite counts totals, so a wholesale re-attribution between two eras passes it.

## parser.py::parse_sheet — auto-created eras keep their row's song

When a row names an era that doesn't exist yet, the branch that creates it used to
drop the parsed version on the floor: silent data loss, not even counted as
skipped. The no-current-era auto-create path had always kept it; the two agree now
(2026-07-20 review).

## parser.py — dedicated credit and filename columns

From the 2026-07-20 TrackerHub sweep, all user-confirmed:

- A **Producer** column fills `producers` only when the name cell's `(prod. …)`
  didn't already set it — the inline credit is the more specific source.
- **Artist / Credited Artist** columns land in `credited_artists`, which is
  additive and distinct from `featuring`: it is the row's *performing* artist
  (collab-style trackers), not a guest.
- **File Name / Instrumental Name** columns merge into `og_filenames` alongside the
  `OG Filename:` notes convention, deduped.

## parser.py::_clean_link — http(s) only

Tracker cells are untrusted and the apps open every link they get: `javascript:`, `file:`, `smb:`
and `x-apple.systempreferences:` URLs crash `SFSafariViewController` on iOS and run URL handlers
through `NSWorkspace` on macOS. `_clean_link` returns "" for anything that is not http(s), after
unwrapping Google `url?q=` wrappers (nested ones too, and an inner `q%3D`), so every producer (rows, Source column, notes, notices, misc tabs)
drops them in one place. The apps check again (`SafariItem.isWebURL`) for cached or older payloads.

Only a URL that is itself a Google wrapper unwraps again: a `web.archive.org` payload keeps its own. The
`q=` value is read by hand, which gives what `parse_qs(urlparse(url).query)["q"][0]` gives at a fraction of
the cost.

## parser.py::_text_links — URLs typed in a link cell

A link cell's text can hold URLs its hrefs lack (a text-only cell, an extra line, or a visible
URL naming a different file than its href), so `_cell_links`, the Sources column and misc
links read both. Links compare on `_link_key` (family, id): one file in another URL form
(youtu.be vs watch, temp.imgur.gg vs imgur.gg, i.imgur.gg/<id>-<name> vs imgur.gg/f/<id>,
pillows mirror hosts, twitter vs x, SoundCloud path case, Spotify query or intl path) is the
same file. A typed URL is skipped when any href of the row repeats it, extends it (a truncated
display) or has an id within two edits (at least 8 characters): hand-typed text carries typos
while the href is right. On the stream hosts a typed URL must carry the host's id shape
(pillows 32 hex, imgur.gg 7, pixeldrain 8): a split or truncated id is a broken file, so it
is dropped and a word glued after a full id is cut. Near-copy and truncation folding
applies only to families with a fixed id shape (stream hosts, YouTube, Spotify): on other
sites `…/moon-tape-1` and `…/moon-tape-2` are different pages, and a parent page next to a
child page is a second link. The notes cell is not read this way: its text mentions URLs as prose.

The held links are indexed by canon and by (family, scope), so a typed URL meets only the keys it can
match. One cell spends at most `_MAX_FUZZY_PER_CELL` edit-distance checks (400 typed URLs against 800
hrefs took 10 s unbounded); past it only exact and prefix matches dedupe.

## parser.py::sources-as-links — listen links versus evidence

A column's header does not settle what its URLs are, so two rules route them:

- With no Link(s) column, a "Source(s)" column is the link column (Young Thug):
  URLs the `/stream` resolver accepts become `links`, the rest stay `sources`.
  With a Link(s) column (Travis), Sources stays evidence.
- A row whose audio never leaked (availability Rumored/Confirmed, or quality
  "Not Available") demotes only the URLs `/stream` cannot play, plus images (a
  file extension, or any imgur.gg link: that host carries the screenshots on Ye
  and Kendrick, with extensionless ids). Streamable links stay `links`: the
  tracker may still link the file, and the app's Play fails visibly when it is
  not audio. Demoting every URL hid real files on rows marked Rumored.

- A no-audio row also keeps a hyperlink from any cell other than name, notes, links, alt
  links and sources in `sources` (a proof link on the Quality cell). The name cell never
  feeds `links`.

`tests/_health.py` flags a tracker where under 5% of versions have any listen
link, which is how a misread link column shows up. Links on hosts `/stream`
cannot play are a host gap, which the ArtistGrid sweep reports instead.

## models.py::parse_song_credits — credit delimiters

Trackers write credits in either style — `(prod. X)` (Ye, Kendrick) or `[prod. X]`
(Travis) — and hand-typed sheets mix the two by accident (`[prod. Travis Scott)`
appears three times on the live Travis tracker), so the closer is not required to
match the opener. Every pattern is anchored on its keyword, so bracket support
cannot swallow a version tag like `[V1]` or `[Demo 8]`.

## models.py::_scan_credit_groups — unbalanced, nested and wrapped credit groups

A credit group runs to its **matching** closer (paren depth, either bracket kind closing
either kind), so `(prod. A (JPN), B)` is one group with the producers `A (JPN), B`. Before
this the group ended at the first `)`, which cut `Cash (XO) & Money Musik` and left `, B)`
in an alt title. Around that:

- A nested group that opens with a keyword is its own part: `(feat. A (prod. B))`.
- An **unclosed** group (`(prod. X` with no closer) runs to the end of its line, title
  line included. The group is only ever opened by a keyword, so `(Some Title` is not one.
- A **doubled opener** (`((prod. X)`, `((prod. X))`) drops the outer bracket: 9 raw cells
  in the cached corpus, each of which turned the credit into an alt title.
- A group **wrapped over physical lines** (`(prod. A\nB)`, `(prod.\nA)`) is joined when
  it closes within 10 more lines. This replaces the earlier rule that joined only after a
  `,`/`&`/`.` and refused the rest: that rule guarded an unclosed `(prod. ` against
  swallowing the alt-title lines below it, and the guard now is "the group must close":
  `(prod. A\n(Alias One)` never does, so `Alias One` stays an alias. A line ending in
  ` -` joins the next one (a ` - ` title split by a line break).
- A group that does not open with a keyword is kept whole, inner credits included:
  `(Alias (prod. X))` stays an alias.

Values are collected in text order, line by line. Two unclosed groups used to come out
reversed and glued (`"\n(feat. 0\n(feat. [V1]"` gave `[V1, 0`), found by the credit property.
`_bracket_pairs` is one linear pass, so a line of unclosed openers cannot go quadratic.

## models.py::_CREDIT_FIELDS — credit labels

Defaults chosen with the owner (A7 batch 6). `add.`, `perf.`, `nar.` and `starring` fold
into `featuring`; `add. prod.` and `add. vocals` are not `add.` credits (the first stays a
producer, the second a title). `engineer.` / `eng.` / `engineered by` fill the existing
`engineer` field, which a dedicated column fills only when the name cell has none: no new
wire field, no `WIRE_VERSION` bump. `with.` reads like `with`. A `;` or `,` before any
label starts a new credit (`(feat. A; add. B)`), so no value keeps a `; add. B` tail. Counts
that drove this: `engineer.` 662 alts on one tracker, `add.` ~85, `perf.` 7, `starring` 8.

`&` and `/` start a new credit only before **another** field's label (`(prod. A & eng. B)`),
never while the part is still a bare label.
Inside one list a repeated label of the **same** field is dropped (`A & Prod. B` →
`A & B`), and `ref. / feat. X` gives `X` to both fields. Names are never split on " and ":
`X and the Y` is one name (about 205 credits on one tracker). `???. Name` alts stay alts on
placeholder rows (see `_route_alt_line`).

## models.py::split_alt_aliases — alias lists

A comma splits an alias list except inside quotes, between two digits (`10,000 Days`) and
before `Vol. N` / `Pt. N` / `Part N` (the continuation joins the part before it, so
`A, Pt. 1, B` is `A, Pt. 1` and `B`). A list with no letter (`1, 2, 3`) stays whole. The
earlier rule kept a whole list when any part was under 3 characters, which kept `K9, A, B`
and `3, A` as one alias (about 79 strings) and split inside quotes. A list whose title
really contains a comma (`good kid, m.A.A.d city`) is rejoined in
`parser.py::_reconcile_title_misreads` against song titles **and era names**. Era alias lists keep the old floor (`parser.py::_era_alias_parts`): a part under 3
characters would register a key like `4` that claims every numeric era cell. On the last
alias line an unclosed `(` is closed (`(Bad Taste, Law Of Attraction` → two aliases).

## models.py::_route_alt_line — credit tails on alt lines

A line like `(???. Name) prod. A, B & C)` has a closed group followed by an unbracketed
credit whose own opener was lost. It starts with `(` and ends with `)`, so the alias-list
rule split it at the commas into `???. Name) prod. A` and friends. The tail now goes
through `_split_credit_parts` (`ft. X, prod. Y` fills both fields), a closer with no
partner is dropped, and the group stays an alias. Only feature, producer, ref and
director keywords qualify: a bare `with` is ambiguous. `???. Name` alts are kept on
purpose: they bridge placeholder rows into one song (commit 6205387, the grouping rule
in `parser.py` song identity), so they must not become refs.

## parser.py::_reconcile_title_misreads — song identity from titles and alt titles

Decided with the user, 2026-09-13, after the iOS version picker showed split songs.

- **Versions group by `song_key`, not the exact title.** Trackers change case and
  punctuation between rows of one song ("Touch The Sky" / "Touch the Sky", 21 songs of
  VULTURES 1 in capitals and in title case). Grouping by the exact string produced Ye
  alone 40 extra songs, while cross-era linking already used the key. The label
  baselines were re-pinned for exactly these merges; version counts did not move.
- **Alt titles link songs; they never merge them.** Trackers cross-list distinct
  released songs as each other's alt titles (Ye's "Self Conscious" and "All Falls
  Down"), so a merge would fuse different songs. Clients link one hop — a song whose
  title matches one of this song's names — for the version picker and search.
- **Slash titles are names, not groups.** "Stay On Em / Precious" is one song with two
  names; "LOVE ME / TOO EASY" is two songs in one file. Each part is a linkable name and
  the row stays its own song.
- **Two misreads are undone using the tracker's own names**, since a single cell cannot
  tell them apart. "(With Child, Stay On Em)" matches the "(with X)" credit form even
  capitalised, and "(With Eminem)" really is one, so it becomes alt titles only when
  every name matches a title or alt title in the same song family (3 cells across 415
  cached trackers). "(Bitch, Don't Kill My Vibe)" is split by the alias-list rule, so
  consecutive aliases are rejoined when the joined text is a song title or an era name
  (with or without its alt names) in the tracker.
- **A capitalised `(With X)` alone on a later line stays a collaborator** (census, A7
  batch 6, all 2,766 cached tabs). Distinct strings of that shape: 43, 149 occurrences;
  about 20 of the 43 are artists (`KAROL G`, `Wiz Khalifa`, `Kylie Minogue`, `Sugababes`)
  and the rest alt titles (`That`, `The Reds`, `Your Friends`). Lowercase `(with X)` alone
  on a later line: about 4,470 occurrences, almost all real collaborators. Reading the
  capitalised line as an alt title would drop about 20 real credits to fix about 23 alt
  titles, so the rule stays; the 8 review trackers, where 0 of 972 collaborators were
  capitalised, were not representative. `(With X)` is still undone when X is a title.

## parser.py::_badge_target — which version a highlight row names

A song's `version_tag` is its tags joined in sheet order, so a row tag matches as a set of parts: the
exact set first, else the first version holding all its parts ("V2" lands on "V2, Unfinished",
"V2, Music Video" on "Music Video, V2"). A row title also narrows the versions to those named like it,
and the song index answers to each version's own name, so "Nova Vale - Moon Tape" still finds the song
a prefix join folded into "Moon Tape".

## parser.py::apply_badge_tabs — emoji stripping and per-row badges

Highlight tabs routinely prefix **every row** with the badge emoji
(`🏆 Snaily [V2]`). That emoji is part of the raw name, so keying the match on it
matched nothing at all — 0 of 11 rows on Steve Lacy. Both sides of the match drop a
leading badge emoji before the key is computed.

28 of 415 trackers ship a combined `Grails / Wanted` tab, which classifies as the
single kind `grails`. Badges therefore resolve **per row**: the row's own emoji
(`🏆` vs `🏅`/`🥇`/`🥉`), then the block's separator-row label, then the tab kind.
The separator's column varies by tracker (Notes on Steve Lacy and MAVI, Title on
Travis), so it is detected as "exactly one non-empty cell" rather than by position.

## fetcher.py::async_fetch_and_parse — tab selection ranks songs first

Candidates rank by `(has_songs, era_count, song_count)` and selection never
short-circuits on a song-less tab.

A **hub** tab parses to eras with zero songs — it is a page of category
descriptions, not a catalogue. Avicii's is literally named "Main", which is in
`_UNRELEASED_TAB_NAMES`, so under the old "unreleased tab wins with ≥1 era" rule it
won outright and the whole workbook returned 0 of its ~1400 songs.

## fetcher.py::_aggregate_hub_workbook — sibling catalogue tabs

Some workbooks split the catalogue across sibling tabs that each use the ordinary
era grammar and match no keyword set (Avicii: "Avicii Leaks", "Unreleased",
"Instrumentals & Acapellas", "Rare & Lost", "Snippets"). Nothing else picks them up.

The pass is **gated on the hub signal** so healthy trackers never pay for the extra
fetches. An era the artist already has gains a `Section` named after the tab, so the
tracker's own grouping stays visible; a new era is appended whole, since its name is
already unique to that tab. A tab whose songs the winner already has is skipped as a
duplicate view ("Recent"-style tabs).

## fetcher.py::_clean_tab_name — what gets normalized away

The 2026-07-20 sweep found `(WIP)`-suffixed content tabs (`Released (WIP)`,
`Stems [WIP]`, `Art (wip)`) 60+ times across TrackerHub, falling out of
classification entirely — hence the trailing parenthetical/bracket strip. Slash
spacing is normalized so `Grails/ Wanted` matches the `grails / wanted` keyword set.

`_get_unreleased_tab_gid` originally carried its own inline copy of this
normalization and never received the `(WIP)` strip, so `Unreleased (WIP)` (Mag.Lo)
was invisible to it while every other classifier saw it. **One normalizer, used
everywhere** — that is the rule the duplication broke.

`_display_tab_name` is the separate, casing-preserving variant for anything shown to
a user; `_clean_tab_name` lowercases, so running `.title()` back over it mangles real
names (`OG Files` → `Og Files`).

## fetcher.py — content-tab keyword sets

The extra content tabs (Released / Best Of / Worst Of / Stems / other) come from a
2026-07-17 live census of the Ye / Travis / Kendrick / Carti trackers.

Deliberately **not** parsed: `recent` duplicates the main tab; tracklists, album
copies, groupbuys, buys, compilations, tours, samples, `og files (wip)` and
`og snippets` have bespoke non-song grammars; `key`, `socials` and `bpm & keys` are
lookup tables. These live in `_EXCLUDED_TAB_NAMES` as a named set rather than a
comment because the hub aggregation needs the same exclusions.

## fetcher.py — sheet cache size cap

The image cache had a cap; the sheet HTML + parsed-JSON cache did not, so it grew
without bound (a Ye-size tracker is ~10 MB of HTML plus a ~6.5 MB parse). Capped at
1 GB, evicted per hash stem so no orphan `.meta.json` or `.parsed.json` survives
(2026-07-20 review).

## fetcher.py::_infer_artist_name — title suffix stripping

Tracker page titles carry version and visibility suffixes (`Tracker 2.0`,
`Tracker v3`, `Tracker PUBLIC`, `Tracker [Currently in Use]`) that are not part of
the artist name. yetracker.net titles itself `- Google disk` (sic), which is why the
suffix list is compared case-insensitively and includes the misspelling.

The steps repeat until nothing changes: stripping a trailing `(WIP)` can expose a
`Tracker [Official]`. Longer suffixes go first, so ` Leak Tracker` wins over its own tail. A
bare `New ` prefix is not stripped, as it begins "New Order". The title is capped at
`_MAX_TITLE_CHARS`, which keeps the strip-until-unchanged loops linear.

## fetcher.py::paren-strip-s8786 — the rewrite is not behaviour-preserving

The trailing parenthetical strip in `_infer_artist_name` and `_clean_tab_name` used
`[\(\[][^)\]]*[\)\]]`. SonarQube flagged it super-linear (S8786): with no closing
bracket the scan-to-end restarts from every opening one — 6s on a 32 KB cell, and
tab names come from a sheet whose author is not us. The inner class now excludes
`(` and `[` as well, which makes each start position stop at the next bracket.

That **changes the match** for one shape: a mismatched inner opener. `Name (a [b)`
stripped to `Name` before (the old class scanned straight through the stray `[`)
and strips to `Name (a` now, because the search falls through to the `[b)` group.
Real names carry sloppy brackets but not usually *mismatched* ones, so the trade is
worth it — the divergence is pinned in
`tests/unit/test_linear_fetcher_regexes.py::test_mismatched_inner_brackets_strip_the_inner_group_now`
rather than left to the oracle test, which generates bracket groups atomically and
therefore never produces this shape.

## covers.py — image width buckets

Buckets bound the disk-cache cardinality; clients snap up to the next one. `1600`
was added 2026-07-17 because the old `1280` top bucket sat below iPhone full-screen
width (~1290 px), so Now Playing art was being upscaled on device.

## rate_limit.py::_client_ip — X-Forwarded-For is trusted by count only

In production the app sits behind a platform router, so `scope["client"]` is that
router for every request; bucketing the rate limiter on it puts the whole internet
in one bucket. `X-Forwarded-For` is caller-controlled, so it is consulted only when
`LEAKSHEET_TRUSTED_PROXY_HOPS` states how many hops to trust, and the entry is taken
**from the right** — the portion a client cannot forge. A chain shorter than the
declared count means the request didn't arrive through the expected path, so nothing
in it is trusted.

## config.py — the /sheet host allowlist

`POST /sheet` fetches a caller-supplied URL. Without a host check the backend reaches
cloud metadata and RFC1918, returns any internal page containing a `<table>` as
parsed data, and its distinct 400/404/502 mappings make it an internal port scanner.

The check covers every tab of a workbook, not just the URL it was handed: a sheet's
page-switcher JavaScript can name absolute tab URLs, which are honoured only for an
allowlisted host or the sheet's own site (`fetcher._build_sheet_html_url`).

`drive.google.com` is not in the seed: it has no `/htmlview/sheet` path, so a Drive URL
would build a request that drops the file id. The image proxy still reaches it through
the `google.com` parent domain.

## config.py::curated_host_allowed — the image proxy does not trust the feed

`/sheet` auto-accepts every host the ArtistGrid CSV lists, so a tracker added to the
community feed works without a redeploy. `/image-proxy` deliberately does not: the
feed is third-party, and that endpoint returns bytes to any origin
(`Access-Control-Allow-Origin: *`). It trusts Google's image CDNs, the built-in seed
and `LEAKSHEET_EXTRA_SHEET_HOSTS` only. Cost: a feed-only tracker whose covers are
self-hosted (`/assets/<sha>.jpg`) shows no art until its host is added to the seed —
which is why `tylertracker.net`, 40 era covers, is in it. Decided 2026-09-13.

## fetcher.py::_get_sheets_client — redirects are not re-checked against the allowlist

`/sheet` checks the allowlist on the URL it is handed and on every tab URL
(`_build_sheet_html_url`), but the client follows redirects without re-checking the
host. The image proxy does re-check. The difference is deliberate:

- A redirect only happens if an allowlisted host sends one. A tracker host that is
  compromised can already serve whatever content it likes under its own URL, so a
  redirect gives it nothing extra.
- `PublicOnlyAsyncTransport` still rejects non-public addresses on every hop, so a
  redirect cannot reach internal services.
- A strict per-hop check would also reject redirects real trackers rely on (`x.net` to
  `www.x.net`, Google sending a private sheet to `accounts.google.com`). Each one would
  need seeding, and nothing short of a live sweep of every tracker would catch the ones
  that were missed.

The remaining gap is an open redirect on an allowlisted host, which would make the
backend fetch a public URL someone else chose. Only the parsed tracker is returned,
never the raw body. Revisit if the image proxy's per-hop check is ever moved into the
transport and can be shared. Decided 2026-09-13, after the branch review.

## fetcher.py::_build_sheet_html_url — advertised tab paths

Some custom tracker hosts (deftonestracker.net, franktracker.net, tylertracker.net)
answer the `?gid=` query form with a ~52 KB shell page that has no `<table>`, so every
tab failed with `NoTablesError` until the fetcher followed the URL the page's own
switcher advertises (`items.push({name: "Unreleased", pageUrl:
"\/htmlview\/sheet\/554276433.html"})`). `_build_sheet_html_url` prefers that path.

Those hosts do emit `gid:` on every switcher entry too, so merging names from the
pageUrl-keyed switcher is a no-op for them. It stays as a cheap fallback for a host
that omits `gid`, which has not been observed.

## fetcher.py::published-sheets — /d/e/ links keep their own id space

`.../spreadsheets/d/e/2PACX-…/pubhtml` is a published-to-web sheet. Its id is not a sheet
id: `.../d/e/{id}/htmlview` answers 404, and `pubhtml` answers 200 with the same tab
switcher (`items.push`, no `<table>`) that htmlview pages carry. Tabs are served at
`.../pubhtml/sheet?headers=true&gid={gid}`, which the parser reads like any htmlview tab
(checked against a public published sheet on 2026-10-17). `SHEET_ID_PATTERN` therefore
captures the `e/` and `_sheet_page_path` maps a published sheet to `pubhtml` and any other
to `htmlview`. `TrackerURLNormalizer` mirrors it.

## models.py — fields kept on the wire with no client reader

`stats` / `stats_raw` / `highlighted_producers` stay in the payload even though no
current client reads them: **the cached bytes ARE the wire bytes**. Dropping a field
from serialization silently invalidates every cached parse, so removals need a
deliberate cache-version bump, not a quiet edit.

## streaming.py — non-streamable hosts are not errors

A link to YouTube, Instagram or imgbb is normal tracker content, not a failure.
`resolve_stream_url` returning `None` means "not playable here", and callers must
treat it as such rather than surfacing an error.

## fetcher.py::WIRE_VERSION — retiring every stored parse

The fast path serves stored bytes unvalidated for up to 7 days (`sheet_routes.py::swr-fast-path`,
`sheet_routes.py::serve-stale-window`), so a wire-format change that old bytes must not survive
needs a switch: `WIRE_VERSION` is written into each entry's meta, and an entry under
another version is a miss on every read path and never outranks a new parse in the
collapse guard. Bump it when a field is removed or renamed or a value changes meaning;
a field that is only added needs no bump, since the apps decode it as optional. A bump
costs one cold parse per tracker. An entry with no version is version 1. The first parse
after a bump is written without the collapse guard, since the retired entry no longer
counts: a partial parse landing then is served until the next revalidation replaces it.

## sheet_routes.py::swr-fast-path — stale-while-revalidate serves raw cached bytes

The fast path returns the cached JSON bytes as-is: no pydantic validation, no
re-serialization, no content re-hash. Those steps cost ~400ms on a 6.5MB artist
payload and were the bulk of warm-request latency.

## fetcher.py::packed-sidecar — a hit serves a body compressed once

Gzipping the largest trackers took 0.08-0.10 s of CPU on every hit. The first hit that accepts
gzip stores its compressed body as `<key>.packed`; later hits send those bytes and never open
`.parsed.json`. The file starts with the display ETag it was built for (16 characters, then the
gzip stream), so one rename publishes tag and body together. New content or another
`artist_name` gives another ETag, and the next hit packs again. Every parse that is written
deletes the file, even when the content is the same: otherwise a file damaged by a power cut
would match its ETag and be served until the tracker changed.

There is one file per tracker, since the catalogue gives each tracker one name. Two clients
alternating names compress on every hit, as before, and also rewrite the file. `artist_name`
stops at 300 characters because it now reaches the disk.

`store_packed` checks `content_hash` under the entry lock, so a hit that overlaps
`drop_cached_entry` cannot leave a withdrawn tracker's body on disk. `/cache/clear` and
eviction take no entry lock: a hit overlapping them can leave a `.packed` without its meta. It
is never served; a second clear removes it.

Two gzip members (renamed head, unchanged rest) would make a rename cheaper, but many HTTP
clients, httpx among them, stop after the first member.

## sheet_routes.py::serve-stale-window — a cached tracker is served for 7 days

`/sheet` answers a 304 or serves the stored bytes while the entry is younger than
`SERVE_STALE_TTL` (7 days); a background revalidation starts once it is over an hour
old. Past 24 h the server used to do neither, so a client holding its own copy waited
for a full cold parse anyway: production cold opens took 7.8-20.5 s. The app keeps its
copy for days, so a week of stale-but-instant matches how it is used, and each served
request refreshes the entry for the next one.

`COLLAPSE_GUARD_TTL` (24 h) is the window of `fetcher.py::cache-collapse-guard`. It
is a different question: how long a *larger* old parse outranks a smaller new one. A
week there would freeze a tracker that really shrank (DMCA, restructure) for a week,
while a day still covers a partial fetch landing on a recently refreshed copy. The two
constants are not meant to be equal. A parse that recorded failed tab loads is the
exception: the guard then covers the whole serve window (see `fetcher.py::cache-collapse-guard`).

The window must not prolong content its source has revoked (DMCA). A failed revalidation
only sets the 15-minute backoff, so a deleted or private sheet would otherwise be served
for the whole week. `_background_revalidate` therefore calls `drop_cached_entry` (HTML,
parse and metadata, under the entry lock) when the fetch fails with `SourceGoneError`
(base page 404 or 410) or `SignedOutError`: for a docs.google.com sheet, a base page
whose redirect chain ended on `accounts.google.com`. A plain 403 (`AccessDeniedError`)
keeps the copy, as it may be a challenge page or a blip. Google answers
a private sheet with a redirect to the sign-in page, which comes back as a 200 with no
table (`_raise_if_signed_out`; `_get_capped` keeps the final request so `.url` shows
where the chain ended). Nothing else deletes: a timeout, a connection error, a 429 or
any 5xx (all `NetworkError`, which `_first_tab_with_table` also raises when a tab never
answered), `NoTablesError` (every tab answered, none held a table), a disallowed host, and a mirror that redirects elsewhere keep
serving the stale copy too. The next request after a drop is a cold parse that returns the
real 400 or 403. `SourceGoneError` subclasses `InvalidURLError` so the cold-path 400 is
unchanged.

## covers.py::google-size-suffix-regex — Google image URL suffix grammar

Google's sizing suffix (`=s0-c-rw...`) is a `"="`-prefixed, `"-"`-joined list of
option tokens, not just `w`/`h`/`s`: `no` (don't upscale), `c` (crop), `p` (padding)
etc. all appear with no following digits. So a token is *letters + optional digits*,
not *one of {s,w,h} + required digits* — `_GOOGLE_SIZE_SUFFIX_RE` has to match the
looser grammar or it silently stops resizing.

## fetcher.py::art-tab-identity — an Art-tab cover must be the same picture

The Art tab is a gallery, not a cover list: under an era's name it can hold a single's
art, a sibling era's cover or a promo. Adopting its image by name alone replaced 42 of
Ye's 43 main-tab covers, and Yandhi [V2] showed the "Brothers" single instead of its
lilac CD. The main-tab image is the tracker's own cover but only ~100 px wide; the Art
tab's copy of the same art is ~340 px.

So the cover warm (`covers.py::warm_era_art`) downloads both and stores the Art-tab image only when a 16x16
difference hash of the two is within 40 of 256 bits. Across 91 downloadable pairs from
five trackers (2026-09-27), same artwork measured 0–27 and different artwork 65+; the
one near miss (Ca$ino, 103) is the same photo recropped to a portrait, which rightly
stays on the main-tab image. When either download fails (Ye's proxied tokens are often
already dead) the main-tab cover stays, and an era with no main-tab cover gets no
Art-tab image. The per-era cover slot moved to `v2` at the same time, so name-matched
v1 images are not served again.

The comparison runs after the response, not during the parse: on a slow link to
Google it added 15-20 s to every cold load. Since the payload carries the slot key,
an upgrade changes the slot's bytes, never the payload. If a later Art-tab download
fails, a stored copy of the same picture is kept rather than downgraded.

## covers.py::full-size-covers — a sheet image is fetched at full size

A `sheets-images-rt/<token>=wN-hN` URL asks for the image at its cell's rendered
size: 100-130 px on most trackers, 20 px in a short row (Carti). The same token
with `=w1600` redirects to the original (Carti MUSIC [V2] 130 to 1179 px, Ye 102
to 800, Young Thug 109 to 500). The warm tries that first and falls back to the
URL as emitted.

Two rules keep a good copy: a smaller copy of the same picture never replaces a
stored one (a failed full-size download), and a sharper copy bumps the slot
version, or clients keep the thumbnail they cached. The Art-tab identity gate
(`fetcher.py::art-tab-identity`) stays: by name alone it picked the wrong cover
for 42 of Ye's 43 eras. Of two copies of the same picture the larger one wins.

## covers.py::warm_era_art — covers are downloaded at parse time

Google's `docs.google.com/sheets-images-rt/<token>` cover URLs are signed. A new token
is minted on every page fetch, and it stops working: one fetched directly from Google
still loaded after 28 minutes, and every page served 42 or more minutes after Google
rendered it had dead tokens. A parse, though, is served for up to 7 days and clients
keep it for days. Covers therefore loaded only while the parse was young. On 2026-09-13
production showed no covers for Ye and Travis, while recently parsed Kendrick and Baby
Keem were fine.

After every server-side parse (cold miss, stream, background revalidation), each
era cover is downloaded while its token still works and stored in the image cache under
the exact URL the payload carries (width 0). `/image-proxy` reads that copy before going
upstream, so a cover keeps loading for the image cache's 7-day life.

yetracker.net is a Cloudflare proxy of the Google page with `max-age=3600`, and it
ignores query strings and `Accept-Encoding` when choosing a cached copy. Its tokens are
often dead before we ever parse: a 208-second-old copy worked, a 19-minute-old one did
not. So a cover that fails to download keeps the era's last good copy in its
`era_art_base` slot. Ye's covers fill in once any parse lands on a young Cloudflare
copy, and stay.

Every parse downloads again and overwrites the slot when it succeeds, so a cover the
sheet changes shows up on the next good parse instead of after the 7-day TTL; the
slot's width thumbnails are dropped when the bytes differ.

## covers.py::era_art_base — covers keyed by tracker and era

A cover's `sheets-images-rt/<token>` URL is reminted on every parse, so nothing in it
is stable. Keying the image cache on it filed the same bytes under a fresh name every
hour and left the LRU to evict the previous one, so a client holding a payload a few
hours old asked for an evicted entry, went upstream, and got Google's 403 on the
expired token — 16% of all `/image-proxy` traffic on 2026-09-21.

`(tracker_url, era_name)` is stable, so the bytes live under a slot derived from it,
with a tiny `imgalias_*` pointer left behind for every URL that has ever named it. Old
payloads keep resolving, and one entry per era replaces one per era per parse.

The payload carries that slot too (`fetcher.py::_finalize`): an `art_url` holding the
re-signed token changed every era's URL, and so the ETag, on every revalidation (all
43 Ye covers between two fetches on 2026-10-10), so clients rarely got a 304. `art_url`
is now `leaksheet:art/v2/<tracker>/<era>?v=<n>`, which every client already passes
opaquely to `/image-proxy`. An `imgsrc_*` pointer holds the slot's latest token URL,
to fill a cold slot, and its picture version `v`. The warm bumps `v` only when a new
download is a different picture, so the payload changes exactly when the cover does. The
sheet-cache eviction skips `imgalias_*` for the same reason, and a cache hit touches
the entry's mtime so a cover still in use is not evicted before stale copies.

## fetcher.py::_is_title_art — a wide title logo is not a cover

Some trackers put the era's title logo in the header row (Carti's Narcissist: a white,
transparent 1600x398 PNG) and no cover, so the parser's first header image is the logo.
Nothing in the sheet says so: htmlview's `=wW-hH` suffix is the cell box (every
$uicideboy$ era reads `w102-h20`), and the Sheets API has no in-cell images. Only the
bytes do. `_finalize` reads the size of the slot's warmed original, and an image at
least 2:1 wide moves from `art_url` to `title_art_url`, which the apps show whole in
place of the name. Photo covers reach 3:2 (Tyler's), so 2:1 leaves room. An image never
warmed stays the cover until the parse after its first warm: probing every header
image during a cold parse would cost more than one revalidation of delay. The verdict
is read from the stored image, so an evicted original or a sheet that swaps its art is
judged one parse late, then corrects itself.

A title era's cover is the first image in another content tab's header for the same
era (Carti's Official tracker shows the cover there, in `<era>\0cover`), else the era's
Art-tab image (`<era>\0art`), without the same-picture check of `art-tab-identity`:
there is no header cover to compare with. Each source has its own slot, so one whose
stored image is the logo again is skipped without flapping. Sheets API rows carry no
images, so the API-served tabs whose header names a title era are read once more from
htmlview; other trackers pay nothing. dHash squashes every image to 17x16, so a
white-on-clear logo and a dark square cover can hash alike: "same picture" also needs
aspect ratios within 25%, or the warm would overwrite the logo with an Art-tab cover.

## covers.py::image-proxy-etag — ETag is scoped to the disk cache

Only width-bounded image-proxy requests are disk-cached, so only they get an ETag —
and it has to reflect a real, still-live cache entry rather than a pure hash of the
request. Otherwise an expired or `/cache/clear`'d entry (or an unsized request, which
is never cached) would revalidate as unchanged forever.

The tag is the cache key plus a digest of the stored bytes, written into the entry's
meta. A tag built from write time instead let a same-second rewrite with different
bytes keep its tag, so a client holding the old image got a 304.

An original that already fits its width bucket is filed under that width too
(main-tab covers are ~100 px and the app asks for 320): otherwise every request
re-read and re-decoded it and it never got a tag. An original that does not decode,
or exceeds the pixel cap, is still never filed under a width.

## metadata.py::video-codec-regex — codec is the strongest audio/video signal

mp4/mov containers hold audio-only m4a files too, so an ambiguous container without
codec info stays `"unknown"` rather than guessing video. The regex is
substring-tolerant because pillows' codec strings look like `"H.264 High Profile"` or
`"AAC LC"`, not bare codec names.

## stream_proxy.py::gdrive-interstitial — never proxy HTML as audio

Google Drive can return (and keep returning, even after the confirm-token retry) an
HTML virus-scan interstitial instead of file bytes. `/stream` must not proxy that as
audio — it maps to a 409 so the client falls back to opening the original share link
in a browser instead of playing garbage.

## media_types.py::mime-sniffing — magic-byte detection of the real container

Some file hosts (e.g. pillows.su) always report `Content-Type: audio/mp4` regardless
of the actual container. Chrome lenient-decodes the bytes; Safari strictly validates
Content-Type against the data and shows "source not supported" when an Ogg file is
served as `audio/mp4`. Because the range starts at byte 0 on a fresh request, the
first 16 bytes are read, the real format is sniffed from magic bytes, `Content-Type`
is corrected, and those bytes are prepended back into the stream so none are lost.

The upstream is read with `aiter_bytes()` and no chunk size: httpx buffers a fixed
chunk size in full before its first yield, which delayed the response headers (the
sniff gates them) by a 64 KiB download. A read may return fewer than 16 bytes, so the
sniff accumulates reads until it has 16 or the body ends; every later chunk is relayed
as it arrives.

## metadata.py::metadata-deadline — /metadata gives up after 10 s

The shared httpx client is tuned for audio (120 s read timeout), so a provider that
accepts the connection and never answers held a worker for two minutes per call.
`/metadata` bounds all its upstream calls (the metadata fetch and the pillows HEAD
fallback) with one `asyncio.timeout` of 10 s, plus a per-call 5 s connect timeout. A
timeout answers 503 like any other provider failure and logs at WARNING.

## stream_proxy.py::range-fallback — HTTP 200, not a synthesized 206, when length is unknown

When total size is unknown (or the upstream ignored the Range header), the endpoint
returns the full stream from byte 0 as plain `HTTP 200` rather than faking a `206`.
iOS Safari interprets an `HTTP 200` reply to a Range request as "full file from byte
0" and resyncs; returning partial data with a `200` status would corrupt its
byte-offset-to-timestamp mapping instead.

## fetcher.py::extra-tab-grammars — Released/Best Of/Worst Of/Stems tabs

Added 2026-07-17 from a live tab census of the Ye / Travis / Kendrick / Carti
trackers. Released tabs use the Misc-tab grammar; Best Of / Worst Of / Stems and the
"other" set use the Unreleased-tab grammar — both parse via `parse_misc_tab`'s alias
table.

## fetcher.py::badge-tab-kinds — highlight tabs never become pages

Tab kinds whose entries duplicate main-tab songs with a highlight (⭐/🗑/✨/🏆/🥇) never
become switchable pages. Instead their entries are matched against the era tree and
stamp the corresponding badge onto the existing song — this is what covers trackers
that only mark highlights in a dedicated tab rather than inline.

## fetcher.py::unreleased-tab-priority — main tab is tried first

When discovered, the unreleased/leaks tab is tried before any other GID so that
trackers with a "Recent" landing tab (e.g. Travis Scott 2.0) don't fool the fetcher
into treating the small Recent sheet as the primary data.

## fetcher.py::tab-qualifier-rank — a newer copy beats its plain namesake

Trackers keep the old tab when they rebuild one: "Unreleased" next to "Unreleased [NEW]"
(The Beatles), "Unreleased (Archive)", "Unreleased (Old)". All clean to the same name,
so `_first_tab_gid` ranks by the trailing qualifier: a qualifier that is only a newness
marker ("[NEW]", "(Updated)", "[2.0]") first, then the plain name, then other qualifiers
("(WIP)"), then stale ones ("(Archive)", "(Outdated)") last. "New" must be the whole
qualifier: "(New Leaks)" names a subset of the catalogue, not its successor. A stack of
qualifiers ranks by its worst one: "Unreleased [NEW] (WIP)" is a work copy, below the plain tab.

## fetcher.py::duplicate-tab-keys — filtering "Recent"-style duplicate tabs

A tab whose songs the winner already has is a filtered view of it, not extra
catalogue. Unidentifiable titles (`"???"`, `"??"`) all key to `""` and are excluded
from the comparison — otherwise a whole tab of mystery tracks would read as one big
duplicate and get dropped.

## fetcher.py::gid-subpage-discovery — per-GID pages need the base page first

Per-GID sub-pages don't embed the workbook's tab listing — only the base `/htmlview`
page does. So a link straight to the Misc/Music-Videos tab (e.g. copied from the
browser while viewing it) can only be told apart from the main tab by asking the base
page. This matters because `parse_sheet`'s Era/Name/Available/Quality columns are
similar enough to the misc-tab grammar that it can extract a plausible-looking but
wrong "eras" list from that tab — which would then short-circuit discovery of the
real main tab and skip parsing it as misc entries entirely. When the GID turns out to
be the Misc/Music-Videos tab itself, the code falls through to full discovery, which
finds the real main tab and parses this one correctly via `parse_misc_tab`.

The same holds for the tabs in `_EXCLUDED_TAB_NAMES` (Recent, Tracklist, …), in both
the gid path and discovery (`_prioritize_gids`). A gid that falls through shares the
gid-less entry every user reads (`fetcher.py::gid-cache-entries`), so a `#gid=<Recent>`
link must never parse the Recent subset as the tracker; and an excluded tab with more
songs than the real main tab could otherwise win discovery outright.

## fetcher.py::gid-cache-entries — a gid shares the tracker's entry only when proven

A gid can pick the content: a link copied while viewing a side tab, or a catalogue entry
that names one artist's tab in a multi-artist workbook. So a gid URL reads the plain URL's
cache entry only when the gid is proven to open the tracker: its tab is named Unreleased,
or it is a tab that fell through to discovery (a content, excluded or songless tab). The
tracker's meta lists those gids (`gids`, the last 32) and every tab gid the base page shows
(`tabs`). A gid that names no tab reads the plain entry without being listed, so made-up
gids cost one parse and evict nothing; a gid past 10 digits is no gid, as Google mints
int32. Any other tab, and the fallback that re-reads the requested tab, is cached under
`<url>#gid=<gid>`, which only that gid reads, and keeps its covers in its own slots so a
side tab never repaints the tracker's. Listing a gid deletes its own entry, so a lost
listing cannot bring an old answer back. Nothing is routed when the requested tab failed,
as a 5xx proves nothing about where it leads, nor stored when the base page that names
the tabs failed. Single-flight and the revalidation backoff key on `request_key`, which
keeps the gid, so a plain open never joins a gid parse. The costs: a gid tab that is the
tracker but not named Unreleased is parsed apart from the plain URL's entry, and a tab
added after the last plain parse reads the tracker's entry until the next one.

## fetcher.py::gid-fetch-priority — Unreleased first, the rest only if needed

A tab named Unreleased is fetched and parsed on its own first. The remaining GIDs
start concurrently only if it is missing or yields no songs, and are then consumed
in priority order, the rest cancelled once a winner is found. Large trackers expose
15+ tabs; starting them all alongside Unreleased downloaded megabytes that were
thrown away (Ye: 20 requests / 31.8 MB before, 11 / 21.2 MB after, same output).

Winner ranking is the tuple `(songs-or-not, era count, song count)`: a tab with eras
but no songs is a hub/landing page (Avicii's "Main" is a list of category
descriptions) and must never beat a real catalogue tab, however many eras it appears
to have.

## models.py::VERSION_TAG_PATTERN — version tag forms handled

Extracts version tags like `[V1]`, `[V2]`, `[Alt.]`, `[Radio Mix]`, `[MASTER]`. Forms
seen across trackers:

- `V1, V2, v3` — numbered versions
- `V1-V3, V2-V25` — version ranges with known endpoints
- `V1-V?, V2-V??, V5-??` — version ranges with unknown upper bound
- `V?` — unknown version number
- `Alt, Alt.` — alternate versions
- `Radio Mix, Unfinished` — descriptor versions
- `MASTER, CD VERSION` — recording format versions (Carti tracker)
- `Album, Clean` — release variant versions
- `Song 1, Song 2` — ordered song variants (Carti tracker)
- `V3?, V??, V?-V4, V3-V5?` — uncertain version numbers
- `OG, File 2, Tagged, Pre-Master` — file labels; `Demos, Demos 2-5, Demo 3 - Piano, Demo 3 / Piano`
- Descriptive tags, owner decision 2026-12 (`DESCRIPTIVE_TAGS` in models.py): `Music Video, Tour
  Version, Tour Mix, Rehearsal, Promotional Demo, Sample Clearance Version, EDM Remix` and the
  style tags `Jersey Club, Rock Style, Deep Voice, Freestyle` (`Freestyle` is not on the owner's list: it
  joined the class because bracket lines such as `[Freestyle]` name a cut, not an alias). They fill `version_tag` and leave
  the version's `name`, but stay in the song identity: `song_key` and `base_name` keep them
  (`X [Music Video]`), so the row never joins `X` and a Music Videos section keeps its rows
  (iOS `Song.id` is the base name, so two songs named `X` would collide). Rows with the same
  descriptive tags group (`X [Music Video]` with `X [Music Video] [V2]`); different ones do not.
  Every other tag is version-class and merges into the bare song (`X [OG]` joins `X [V2]`).
  Bracketed aliases (`[AKA: …]`, `[Mixed: …]`, `[X cover]`) are not tags and stay in the title.

Several tags on one row (`H [V77] [Clean]`, or a bracket-only line under the title) are all read:
`version_tag` holds them in sheet order joined by `", "` (`"V77, Clean"`); no tag contains a
comma. `version_sort_key` orders by the first tag it recognises. Clients show the string as is.

## models.py::_ALIAS_LABEL_RE — stripping the redundant "AKA:" label

Some trackers label the alias line instead of just writing it: Travis uses "(AKA:
iLLamerica)" on 220 of its 259 alias lines. The field IS the alias, so the label is
redundant, and clients that prefix their own "aka" would render it twice — only the
a.k.a. family is stripped, other lead-ins are treated as part of the name.

Parenthetical lines may list several aliases: `"(A, B)"` → two alts. The label is
dropped *before* splitting, so `"(AKA: A, B)"` still yields two clean aliases rather
than one labelled and one bare.

## models.py::_OG_LEADIN_PATTERN — OG Filename lead-in forms

Observed forms the regex has to match:

- `"OG Filename (Metadata): Bitch Im In The CLub NEW"`
- `"OG Filename: Broke My Heart 1"`
- `"OG Filename (?): Blazin' (KW Verse)"`
- `"OG Filenames: Ohh Yeah Tellem RUFF &\nOhh Yeah Tellem RUFF 73.3"` (multi, `&`
  continues on next line)
- `"OG Filename KW - Where Are We Ref (1.15.13)"` (no colon)
- `"OG Filename - Tel Aviv [melody demo 1]"` (dash separator)
- Markers between the label and the separator are dropped: `OG Filename*:`,
  `OG Filename [?]:`, `OG Filename[1]:`, `OG Filename #1:`, `OG Filename #2 -` (the
  numbered form is a list of files, one per line; about 125 versions kept `#1:`, `[?]:`
  or `*` in the value).
- **A `Rumored` / `Potential` / `Partial` lead-in keeps its qualifier** (owner decision):
  those lines go to `og_filenames` as `Rumored: <name>`, `Potential: <name>`,
  `Partial: <name>` (`Rumoured` is read as `Rumored`; every name of an `&` list gets the
  prefix). iOS shows each `og_filenames` string verbatim, monospaced, under "OG File(s)"
  (`SongDescriptionSheet+Body.swift`), so the app never shows a rumored name as certain.
  The line leaves the notes like any OG line. A bare marker with no name stays in notes.

## models.py::artist-cleanup — trailing sentence-noise heuristic

Handles cases like `"George Benson and the Common vs. Kanye…"` where the capture ran
into prose. The `"and"` strip is a heuristic that may affect compound band names;
`"&"`-joined names are unaffected.

## parser.py::ERA_STATS_PATTERN — era stats row forms

Matches "0 OG File(s)1 Full0 Tagged2 Partial..." and "1 Total Full0 OG File0 Partial
/ Cut0 Snippet3 Unavailable" (Carti), plus variant formats found across 400+
trackers: "3 of Leaks\n0 of Snippets" (Billie Eilish), "0 Streaming | 1
Off-Streaming" (Joji), "27 tracks" (Gucci Mane, Chief Keef), "0 Released | 1 Deleted
| 5 Lost" (XXXTENTACION), "5 Leaks\n2 Snippets" (common template variant).
Copy and outtake counts ("1 Album Copy", "2 Copies 1 Outtake") are deliberately not
in it. Era names and notes use the same words ("2019 Outtakes", "21 Outtakes", "only 2
copies exist"), and one pair anywhere in cell 0 would turn those rows into empty era
headers. The cost: Korn's first two era headers, whose stats cell holds only these
words, stay eras named after the stats cell.

## parser.py::_DISCOGRAPHY_STATS_PATTERN — discography stats need two pairs

Two unrelated vocabularies appear in the era-stats cell, and a tracker uses one or the
other: leak-status (`45 Full / 3 Partial / 70 Unavailable`) and discography
(`18 Total / 4 Singles / 7 Album Track(s)`). With only the first recognised, every
discography-style era header failed `_is_era_header` and the era — cover art, timeline,
description — was dropped, its songs glued onto the previous era: 267 era headers
across 34 of 400 cached tabs.

They are not matched the same way. One leak-status pair identifies a stats cell ("5
Full" is never anything else). Discography words are ordinary English that appears in
era NAMES ("2009 Album", "1977 Sessions", "38 Special Sessions"); matching those on one
pair turned 86 Bonnie McKee song rows into empty eras. A real discography block always
states several counts, so it needs `_MIN_DISCOGRAPHY_PAIRS` (two).

`N Total Links` is the global tracker footer, not an era stat: matching it turns the footer row into a phantom
era at the bottom of every sheet. Visual-media counts (videos folded into an era block) are listed longer form
first so the label reads right in a match dump.

## parser.py::broken-stats-formula — spreadsheet errors are never content

A broken formula shows as `#REF!`, `#N/A` and the like. A `#REF!` in the era-stats
column hid every era header on the Future tracker (2026-08), collapsing it into one era
literally named "#REF!". `_is_era_header` therefore still accepts a stats cell holding
an error — it carries no evidence either way — when another cell supplies the era name
or art, and `_looks_like_era_name` rejects an error value as a name: as an era, the
abbreviated-era-name rule would absorb every later era into it.

## parser.py::is_song_tab — reject tabs on positive signatures only

Glossaries, artwork indexes, interview logs, setlists and BPM/key references are
ordinary tabs, and the song parser does not fail on them — it emits plausible junk. The
Car Seat Headrest interview tab produced 146 "songs" titled with interview headlines,
because no Name column was detected and `name` fell back to positional index 1.

Rejection needs a POSITIVE signature (artwork or interview columns, or a header that
resolves to exactly `{available_length, quality}`, the glossary every template ships).
Absence is not evidence: "no Name column" destroyed De La Soul (205 songs under an
unlabelled header) and Overlord's Lil Uzi Vert discography (283 songs under "Project &
Track Title"); "neither Name nor Era" then destroyed headerless tabs — BIG L (21) and
Labrinth (169) start with data at row 0, resolve to an empty map, and parse correctly
through the positional fallback. Artwork needs two column signs because a lone "Image"
column also appears on physical-release tabs, which are real song content.

## parser.py::digit-leading-era-names — stats vs. real era names

Digit-leading lines are only stat-like when a stats keyword follows or the line is a
bare number — era names DO start with digits ("38 Baby 2 [V1] / …", "808s &
Heartbreak"-era variants; 2026-07-20 review, NBA Youngboy). Without this exception, a
sparse header whose only text cell is such a name is rejected outright.

## parser.py::era-key-shadowing — fallback dict vs. authoritative dict

Comma-separated alias lists ("Mollyworld, Balaclava Era") register each alias in the
fallback dict only — same shadowing rationale as slash-separated parts: a genuine
standalone era declared elsewhere still claims the primary key.
Every era-header site (stats-bearing, stats-less, multi-line and name-column) follows the
same rule: it passes the fallback dict, so no header's slash or alias part claims a primary key.

## parser.py::name-cell-image — album art vs. image-based era name

If the name cell has usable text alongside an image, the image is album art. If the
cell has NO text (an image-based era name, like Carti's Narcissist logo), the image
IS the era name, not art.

## parser.py::derived-era-name — naming an era whose name is only an image

Some trackers put the era name only in title art, in the header and in every song
row's Era column (Deftones, Korn, Harry Styles, Conan Gray), so there is no text to
backfill from and the era used to become "Untitled Era N". `disambiguate_era_names`
now asks `_derived_era_name` first. It takes the era's own text, in this order:

1. The description's subject, when the description opens "<Name> is/was the|an|a …"
   and names a record (album, EP, mixtape, working title …) within 40 characters.
2. The last "<Name> is (officially) released" / "<Name> (officially) releases" event in
   the era's timeline. The last one, because a timeline often opens with the previous
   release.

Neither may be a pronoun ("It is released") or an article or possessive before a
lowercase word ("The album", "The debut album"); "The Neon Years" passes. Both patterns
are strict on purpose. A looser subject rule named Justin Bieber eras "A week after the
compilation album My Worlds" and "While working on Believe"; a wrong name misleads more
than "Untitled Era N".

A derived name never takes a name a named era already has, and when two nameless eras
derive the same name only the last keeps it: a scrapped era's range usually ends with
the next album's release ("(2021) (Neon Nights is released)"), and renaming the real
"Neon Nights" to "Neon Nights (2)" would move its cover-art key and its favourites.

The description patterns (`<Name> is the fifth album …`, `<Name> was the working title …`, `<Name> is
(officially) released`) use bounded quantifiers so they stay linear on hostile cells.

## parser.py::backfill-era-priority — image-only header backfill ordering

When the current era needs a name backfill (image-only header), a song row is
assigned to it *before* the normal lookup — otherwise fuzzy matching can steal it for
a similarly-named era (e.g. WLR [V3] swallowing WLR [V4] songs because version tags
are stripped).

## parser.py::abbreviated-era-names — song rows using different era abbreviations

If a song row has actual metadata (links, quality, etc.), it's assigned to
`current_era` over creating a new one — this handles trackers where song rows use
different era abbreviations than the header (e.g. Pop Smoke, Jay-Z). The row's era
name variant is registered into the fallback dict, not the authoritative one, so a
genuine era header with the same name declared later still claims the primary key —
otherwise this speculative mapping would starve that real era.

## parser.py::sub-era-header — sub-era header vs. section label

Detected when `era_col` is empty but `name_col` has text, with very few filled
cells. In Yung Lean, "Before Unknown Death" appears in the name column as an era
header; in other trackers the same shape is a section label. Travis Scott's era
header rows have the era name on line 1 and a year range on line 2 via a `<br>` tag
(`"The Graduates\n(2007 - 2009)"`); sub-section rows ("Other Media", "Production")
only ever have a single-line label with no embedded newline — that's the
disambiguator.
The one single-line exception is a version-tagged heading its rows name:
`tagged-name-row-era`.

## parser.py::sub-era-heading-range — a label beside a '(date) (event)' range

Ken Carson splits an era into sub-eras with rows that leave Era and Name empty: the
Notes cell holds `XTENDED Sessions\nTHROWAWAYS` and the next cell (Track Length) holds
the sub-era's range, `(Jul 8, 2022) (X is released)\n(Oct 31, 2022) (XTENDED is
released)`. As a two-cell multi-line row it matched no rule, so the throwaways landed
in the previous section (one "UNAVAILABLE" section held 54 songs from two sub-eras).

`_sub_era_heading` takes a row of exactly two text cells, one of which is all timeline
lines, the other a label of exactly two short lines outside the data columns. The first
line becomes an empty section, which `_consolidate_group_labels` turns into the group
of the sections below it; the second becomes a section whose `notes` keep the range.
Not a heading:

- a one-line label: no tracker uses that form, and its section would inherit the
  group of an earlier two-line heading;
- a label whose second line is parenthesised: `Name\n(alias)` names a record;
- any such row in a tab without stats era headers (`flat_era_mode`): there it heads an
  era that the following rows name in their Era column (Childish Gambino's release
  tab), and as a section it would split the previous era.

## parser.py::tagged-name-row-era — a tagged heading that its own rows name

Some trackers head every version of an album with a single-line Name-column row
(`Album [V6]` alone, its rows below carrying `Album [V6]` in the Era column). As a
section label that heading left the run's rows in whichever era came before it, and
each later heading chained into that same era. `_heads_tagged_era` starts an era when:

1. the label carries version tags and is a single line,
2. the first Era-column value below it (within `_TAGGED_HEADING_LOOKAHEAD` rows; blank
   rows, separators and other label rows skipped) carries the same tags, and
3. no declared era already owns that tag, and the label is not a version group of the
   era above: an untagged era with the label's stripped key. A stats header `Album` with
   `Album [V1]`/`[V2]` groups beneath it is one album; splitting it cut a 225-version era
   into pieces. A repeated `Album [V1]` heading under another era is a section, and rule 3
   above routes its rows to the first `Album [V1]` era instead of a `(2)` duplicate.

The new era registers its stripped key in `era_by_key_fallback` only, like a section
label, so a later untagged `Album` era keeps the primary key and its bare rows
(era-key-shadowing). The era keeps its tag through `_era_own_keys`.

Left as sections on purpose. A tagged label no later row names: it is a version group
and its rows keep naming the album (dropping condition 2 moved 25 more tabs, several of
them wrongly). Untagged labels the next row names: the same evidence applies, but it
reaches ~380 tabs and a few lose rows to the wrong era; it needs its own review.

## parser.py::section-label-alias — registering a section label as an era alias

Song rows that reference a section label in their era column should route to that
section instead of fuzzy-matching an unrelated era (e.g. "Drake vs. Kendrick Lamar"
fuzzy-matching to "The Kendrick Lamar EP" due to shared words). Registered into the
fallback dict — consulted before fuzzy matching but after the authoritative
`era_by_key` — so a real era header sharing this name (declared later) still wins the
primary key. A section label must never starve a genuine era (e.g. the "War" label
inside DONDA 2 vs. the standalone WAR era).

## parser.py::positional-fallback — blank era column, current era exists

Many trackers (Glaive, etc.) leave the era column blank for song rows and only fill
it for era headers. If the row has enough filled cells to look like a song, it's
parsed and assigned positionally to whatever era is currently open.

## parser.py::merge-stub-eras — merging 0-song stub eras

Handles trackers like Travis Scott 2.0, where full era names in header rows differ
from the abbreviated era names used in song rows (e.g. "Birds In The Trap Sing
McKnight" vs. "Birds") — a name-column era header creates a 0-song stub era that then
gets merged into its adjacent songs-bearing era.

## parser.py::_STATS_LIKE_ERA_RE — shape-based stats cell recognition

Matches "1 Mixtape Tracks", "0 Project(s)", "99 tracks" — counted-stats cells whose
vocabulary a fixed keyword list doesn't carry. Recognised by shape (`^\d+\s+\S`) so
the parser doesn't need every tracker's noun. Only ever used together with "the title
names a known era", which is what keeps real era names starting with a digit ("50
Cent Presents…") from matching as stats.

## parser.py::grails-wanted-separator — combined-tab section separator

Combined "Grails / Wanted" tabs use a lone non-empty cell to divide the two halves.
The column varies (Notes on Steve Lacy/MAVI, Title on Travis), so the match is on
"exactly one non-empty cell in the row" rather than a fixed column.

## parser.py::badge-tab-structural-rows — real row vs. structural row in badge tabs

Per-track data is what separates a real row from a structural one (section header,
bare label). Two fields are deliberately excluded from that check: `notes`, because
era headers carry prose too and some tabs (Fakes) have notes as their only field; and
`entry_type`, because Baby Keem's Released header row puts era prose in its Type
column.

Two more era-header shapes the primary stats check can't see: an EMPTY era cell with
the era name in the title (Travis "Released"), or a counted-stats cell whose
vocabulary isn't in the fixed list ("1 Mixtape Tracks", Baby Keem). Both share one
shape — the title names an era that OTHER rows in this tab put in their era column,
while this row does not carry that era itself.

The extra safety condition: "Purple Swag (Chopped Not Slopped)" keys to its own era
once `era_match_key` drops the parenthetical, so it needs either no track data at
all, or an era cell that is visibly a stats block rather than an era name — otherwise
a real song could be misread as a header. Header rows sometimes spill their prose
into a mapped column (Baby Keem's lands in Leak Date), which is why the stats shape
is checked structurally and not against a keyword list.

Bare label rows with nothing at all ("Projects" and "Features" between Travis's
release groups, "Music Videos" atop Chief Keef's) are judged on MAPPED fields — these
rows often do have text, but in columns this tab doesn't read. `entry_type` counts as
content here even though the header test above ignores it — a row whose only field is
"Freestyle" is still an entry, not a structural row.

## streaming.py::imgur-cdnurl-guard — the cdnUrl field is not trustworthy

imgur.gg returns a `cdnUrl` in its file-metadata JSON that is then fetched
server-side. That value is attacker-influenceable if the imgur API is ever
compromised or cache-poisoned, so it can't be trusted blindly: a crafted `cdnUrl`
pointing at a cloud metadata endpoint (169.254.169.254) or an internal service would
turn this proxy into an SSRF pivot. HTTPS is required and any destination resolving
to a non-public address is rejected. (The krakenfiles path is already constrained by
`_KRAKEN_CDN_AUDIO_PATTERN`.)

## streaming.py::scraper-read-cap — gzip-bomb protection

Scraped HTML pages (krakenfiles view page, gdrive interstitial) only ever carry the
CDN URL / confirm form near the top. httpx transparently decompresses response
bodies, so an uncapped read of a gzip-bombed page could unpack to hundreds of MB and
OOM the worker — reads are capped at 512 KiB decompressed.

## streaming.py::gdrive-url-forms — id extraction strategy

`drive.google.com/file/d/{id}/...` has the id captured directly; the `open?id=...`
and `uc?id=...` forms are handled via query-string parsing in `_extract_gdrive_id`
instead, since the id can appear alongside other params in any order there.
Both forms are covered by `streaming.py::id-terminator`.

## streaming.py::url-pattern-case — links match in any case

Hosts and path keywords (`/f/`, `/song/`, `/view/…/file.html`, `/u/`, `/file/d/`, drive
`/open` and `/uc`) match case-insensitively, so a tracker's `HTTPS://Pillows.SU/F/x` plays.
File ids keep their case: the providers' ids are case-sensitive.
Drive's `/open` and `/uc` forms compare the netloc, not the hostname, so a port or
userinfo is refused there exactly as in the regex forms.

Folding is ASCII-only (`re.ASCII`). Under Unicode ignore-case `ſ` and the Kelvin sign
would pass for `s` and `k` in a host. Foundation does fold them, so Swift's
`StreamResolver` refuses a non-ASCII authority. `tests/parse/test_link_rule_contract.py`
pins the Python and Swift rules together.

## streaming.py::id-terminator — an id is the leading run of id characters

`/f/abc.mp3`, `/f/abc123)` and `/u/a-b` resolve to `abc`, `abc123` and `a`: the regexes
take the leading run and ignore what follows. Swift's resolver reads the same rule
(`StreamResolver.idPrefix`) off the percent-encoded path, so a literal `%61`, `%2F` or `%6F`
never decodes into a match, and a tab, newline or space ends the id as any other character.

Measured over the 112,088 host links in the local parsed corpus (2026-10-17): 64 (0.06%)
have anything glued after the id. 47 are a first link followed by whitespace or `)`/`.`
(the right file), 17 are two links glued together (`abc123https://…`, a wrong id on either
side). Whole-segment matching would hide Play on the 47 and rescue the 17 from a file-level
404; the prefix rule needs no change in Python and was kept. The parser could split
multi-link cells, which would shrink both groups.

The Drive `/open` and `/uc` forms are different: `id` is a whole query value
(`fullmatch`), and a tab, CR or LF anywhere in the link refuses it, because `urlparse` would
drop the character silently. Their scheme must be http or https, as in the regex forms.

## streaming.py::no-metadata-hosts — kraken and gdrive have no metadata API

krakenfiles has no metadata API (the view page only yields a filename); clients fall
back to player-derived format info for kraken links. drive.google.com has no
metadata provider either (Drive exposes no public file-metadata API without auth).

## streaming.py::gdrive-interstitial-bypass — virus-scan interstitial retry

Large or unscanned files served from `drive.google.com/uc?export=download` return an
HTML "Google Drive can't scan this file for viruses" confirmation page instead of the
file bytes. The page contains a hidden-input form that posts (as a GET) to
`drive.usercontent.google.com/download` with fields `id`/`export`/`confirm`/`uuid`;
retrying against that URL once yields the real file. If the retry *also* comes back
as HTML, the code gives up rather than ever proxying HTML bytes to the client as if
they were audio.

Redirects are constrained to a fixed, literal two-host allowlist — the same
defense-in-depth spirit as the imgur cdnUrl guard, but here the hosts are hardcoded
(never attacker-influenceable) so a simple membership check on the final resolved URL
is sufficient. Large public files are frequently served from Google's storage CDN
(`*.googleusercontent.com`); still Google-controlled, so redirects there are
accepted, anything else stays rejected.

The dedicated gdrive path also allows `video/*` and `application/octet-stream`
(Drive's generic type for many audio files) in addition to `audio/*`, and lets 403
(permission required) pass straight through instead of becoming a generic 502.

## config.py::COLUMN_ALIASES — dedicated credit columns

User-confirmed mappings from the 2026-07-20 tracker sweep: a dedicated `producer`
column fills `SongVersion.producers` only when the name-cell `(prod. …)` credit
didn't already set it (the name-cell credit wins on conflict). Dedicated `artist`
columns land in the additive `credited_artists` field — the row's performer, not a
feature — so they never overwrite the primary artist.

## config.py::COLUMN_ALIASES — unmapped headers

Headers seen in the 2026-08-26 corpus sweep and deliberately left unmapped, recorded so
the next sweep does not re-litigate them (counts are workbooks):

- `Image`, `Project Type`, `Art Type`, `Use`, `Designer`, `Cover Art` — art-tab
  headers. `is_song_tab` already rejects those tabs; they show up only because the tab
  is scanned before it is rejected.
- `Engineer` (6), `Recording Location` (4), `Creator` (5), `Platform` (3),
  `File Type` (3), `Origin` (2), `Price` (2) — real data with no field to hold it. Each
  costs a model field plus a decode on every client for a handful of workbooks; revisit
  if a sweep shows them spreading.
- `#` (3), `#:` (3) — track-number columns. Binding one to `name` is how Overlord's Lil
  Uzi Vert tracker came to have 281 songs called "1", "2", "3" (see
  `parser._infer_name_column`).
- `Tracklist` (12), `Album` (5), `Release` (5), `Category` (8) — ambiguous. "Album" is
  an era on a discography tracker and a track's parent release elsewhere, and binding
  `era` wrongly is expensive; unmapped until one meaning is shown to dominate.

## config.py::TRACKER_HOST_REFRESH_INTERVAL — a miss refreshes the feed at most every 15 minutes

A request for an unknown tracker host may trigger one ArtistGrid refresh; the interval
keeps a stream of unknown hosts from becoming an amplification vector against the feed.

## config.py::_IMAGE_ALLOWED_DOMAINS — what the image proxy reaches

Besides Google's image CDNs, the proxy fetches Misc-tab YouTube thumbnails
(`img.youtube.com`, `i.ytimg.com`: the client routes every thumbnail through it) and the
image hosts that serve files for evidence screenshots shown inline (`i.imgur.com`,
`i.ibb.co`, `i.postimg.cc`). Subdomains of the parent-domain set are allowed too.
`upload.wikimedia.org` and `thumb.wikimedia.org` serve the artist photos: Commons answers
with the first for an original and with the second for a scaled copy. Wikimedia refuses the plain
browser name the proxy sends elsewhere, so `covers._image_request_headers` names LeakSheet
for these hosts.

## models.py::extract_samples — one search per title, not per lead-in

Each "Samples" used to search the rest of its line for a quoted title, so a line with
thousands of them and no title took quadratic time (131k characters: 187 ms). The next title
found from one lead-in is also the next one for every lead-in before it, so it is kept until
a lead-in passes it. The timing test uses 32k and 128k characters: at 8k and 16k the fixed
allowance hid the growth.

## artist_photos.py::PHOTOS — a checked list, not a lookup at request time

`artist_photos.json` is built by `tests/tools/artist_photos.py` and looked through by a
person. An artist name alone is not enough to find a photo: "Foxes" is a singer and an
animal, "Dream" and "Lawson" are several people, and a wrong face is worse than initials.
A name with the value `null` was looked at and has no usable photo (none on Commons, a
drawing, a signature or a logo, no author for a licence that asks for one, or a picture
that shows someone else), so the tool leaves it alone. A name that is missing was never
looked at; `--check` counts those, and the weekly check reports them.

Trackers of one artist (`Name`, `Name [Alt #2]`) share a photo: the key drops the bracketed
parts. The photo and its credit are one object on the wire, so a photo cannot arrive
without the author and licence that Creative Commons asks us to show.

Wikimedia answers a burst of about 300 photos with 429 for part of them. There is no
limiter for that: a photo is fetched once per width, then the disk cache serves it for a
week, and the app shows initials until then.

## config.py::_url_host — a port that cannot connect

`urlparse(...).hostname` ignores the port, so a link with a port that is not a connectable
number would pass the allowlist and fail only at connect time. `_url_host` returns `None`
for port 0, a non-numeric or out-of-range port, and an unclosed `[` in the host.

## config.py::VERSION — one source, read at import

`VERSION` is read from `pyproject.toml` at import, so the version has one source. The image
copies `pyproject.toml` next to `leaksheet/` for that reason: without it the API fails at import.

## config.py::COLUMN_ALIASES — header spellings and date meanings

- Keys reproduce the sheets' own spelling, typos included (`availablity`, `lenght`,
  `"avaliability!"` with its quotes and bang). `дата cлива` has a Latin `c`, as the 9mice
  sheet does. `available type` is listed in full because a space after "available" blocks
  the prefix rule, and prefix matching only fires on glued header text, so real
  `date`-prefixed headers are listed explicitly too.
- Carti's Released tab ships both `rel. era` and `rec. era`: the first in header order
  wins, which is the release era and leads on the sheet.
- A bare `Date` means the surfaced or leaked date in most trackers; `surface date`,
  `surfaced date` and `og file leak date` mean when it got out, like a leak date
  (user-confirmed).
- `first preview`, `preview date` and `previewed` map to `preview_date`, not `leak_date`: a
  preview predates a leak and often never becomes one (user-confirmed).
- `shoot date` (music-video tabs) and `date recorded` are recording dates, not leak dates.
- The normaliser strips only a trailing colon, so `alt. links` needs its own entry.
- Dedicated original-filename columns fill `og_filenames`, merged with the
  `OG Filename:` notes convention.

---

## parser.py::art-cover-column — the cover test reads the Project Type column

Tracker Notes prose mentions "cover" constantly (626 rows on the Ye art tab), so
matching `\bcover\b` against the whole row fired almost everywhere and the era's
*first* row won regardless of what it depicted. The test reads the Project Type
column only.

## parser.py::art-type-column-priority — "Project Type" beats "Art Type"

`_ART_TYPE_HEADERS` is an ordered tuple, not a set, and the header scan takes the
best-ranked match rather than the leftmost one.

An art tab can carry two type columns: **Art Type** holds the medium (Digital /
Scan / Photo / Recreation) and **Project Type** holds the role (Front Cover /
Back Cover / Promo Art / Booklet / Concept Art). Only the role column can
identify a cover. On the Ye tab the medium column comes first, so first-match-wins
bound `type_idx` to it, `_COVER_RE` never matched a single row, and the cover
preference documented above was dead for **every era on every tracker with both
columns** — each era silently fell back to whichever artwork happened to be
listed first. Found 2026-08-26 by comparing rendered era art against the tab.

## parser.py::art-version-keys — art keys keep [V1] and (2018)

`era_match_key(..., keep_discriminators=True)` preserves a version tag and a
parenthetical; the default still strips both, because song rows reference their
era without them.

An Art tab names each sibling's cover explicitly — `Donda [V1]`, `Donda [V2]`,
`Donda [V3]`, `Good Ass Job (2018)` — but the stripped key collapsed all of them
onto one entry, first-wins, so every version wore the first version's artwork.
On Ye that was 6 eras (Donda V2/V3, Yandhi V2, DONDA 2 V2, BULLY V2, Good Ass Job
2018); Donda V3's real cover is the plain black sleeve, and it was showing V1's
orange artwork instead.

`parse_art_tab` files every entry under BOTH the discriminating key and the
stripped one (first versioned entry wins the stripped slot), and `_era_art_candidate`
tries the discriminating key first, then the stripped one, for the era name and
then each alt name. That keeps two older shapes working: an Art tab that tags its
rows serving an era that doesn't (`Donda` → V1's cover), and an era that tags
itself against an Art tab that doesn't. A stripped key standing in for a sibling
version is never a candidate for a versioned era. Every candidate is still only
adopted when it is the same picture as the main-tab cover
(fetcher.py::art-tab-identity).

---

## fetcher.py::cache-collapse-guard — a partial parse must not replace a good one

`_set_cached_parsed` refuses to overwrite a cached parse when the new one
carries less than `CACHE_COLLAPSE_RATIO` (0.8) of its tracks. The result is
still returned to the caller; only the write is skipped.

A partial fetch — some tabs short, or a sibling hub workbook that failed to
load — parses cleanly and is indistinguishable from a healthy result, so it was
cached like any other and then kept alive by stale-while-revalidate. Production
served the Ye tracker at **5,817 tracks across 36 eras** for exactly that
reason, with era order scrambled because the partial merge appends sibling
tabs in completion order, while a fresh parse of the same URL on the same code
gave **9,382 across 44** in sheet order. Nothing surfaced it: the counts looked
plausible, no error was raised, and only a forced refresh cleared it.

The guard is deliberately one-sided. Growth always writes, a modest shrink
always writes (trackers do lose tracks — DMCA, restructures), and the old copy
wins only while it is still inside `COLLAPSE_GUARD_TTL` (24 h, deliberately shorter
than the 7-day serve window, see `sheet_routes.py::serve-stale-window`); past that a
genuinely shrunken tracker recovers on its own instead of being frozen for days.
The refusal is logged at WARNING so a systematically broken tab is visible rather
than silent — which was the real defect here.

A parse is compared with the peak, not the last write: `peak_versions` and `peak_tab_entries`
in the meta hold the most of each written since the window last expired. Each peak lasts as
long as the refusal it feeds, so the tab-entry peak lasts `COLLAPSE_GUARD_TTL` even when tab loads
fail; otherwise a tracker with a permanently broken tab would wait a day for every edit. Compared with the last
write, partials each 80 % of the one before ratcheted a good entry down (100, 81, 66, 53). The
cost: real shrinks that add up to more than 20 % within one window also wait for it to expire.
The check runs under `_entry_lock`, so it compares with a better parse another worker wrote while
this one was serializing.

A parse that recorded failed tab loads is also refused when its content-tab entries fall
under the same ratio of the stored count, even with the songs intact: a revalidation that
lost its Misc or Stems tabs otherwise replaced a complete entry for an hour. This clause
holds only for `COLLAPSE_GUARD_TTL`, not the serve window: "failed tabs" counts every tab
that answered without a table, so a tracker with one permanently broken tab reports them
on each parse, and a week-long refusal would freeze a real edit to its content tabs.

An empty parse (zero versions) is refused before the no-entry early return, so the
discovery fallback and the base-page branch are covered with the rest: cached, an
empty result was served as a hit for an hour and then cached again by the app. It is
refused even over an entry past `COLLAPSE_GUARD_TTL`.

`/sheet` answers an empty parse with 404 "No songs found in this tracker.", like
`NoTablesError`, on the JSON and the NDJSON response alike: a 200 put an empty tracker in
the app's cache and Recents, while the app caches no error. A parse that also recorded
failed tab loads is a 503 instead: it is likely transient, and on a 5xx the app falls back
to its own copy, which a 4xx forbids. An empty entry already on disk (`total_versions` 0 in its meta) is neither served
nor 304'd. The base-page branch, like the gid path, returns only a parse with songs; a
hub table on the base page falls through to discovery.

A partial load alone is never refused: a tab that is permanently missing would
otherwise keep its tracker out of the cache for good, and a large drop is the ratio's
job. It does widen the ratio's window: a parse that recorded failed tab loads and shrank
past the ratio is refused over any entry younger than `SERVE_STALE_TTL`, because those
entries are served and a partial revalidation of a 1-7 day old copy would replace a good
one. Past the serve window the entry is no longer served, so the partial parse is written
and a tab that fails for good cannot freeze its tracker. `PhaseTimer.tabs` records each tab page by gid (gid, secondary and hub fetches) and
the last fetch of a gid wins: a hub sibling is fetched by the discovery probe and again by
the merge, and the merge's page is the one whose songs are kept. `_parse_once` copies the
shared parse timer's `tabs` into each caller's timer, as it does the phases. One WARNING
per parse (also before the fallback parse) and the `failed_tabs=failed/total` field on
`sheet_timing` report it.

## sheet_routes.py::payload-duplication — measured, kept on purpose (2026-08-26)

A full Ye response is **11.56 MB raw / 1.86 MB gzipped**. Two parts of it are
duplication, and the deep review measured both before deciding to keep them.

`Artist.misc_entries` (0.36 MB, **3.13%**) repeats the Misc and Music Videos
entries that are already inside `tabs`. It exists so a client that predates
`tabs` still finds those entries, and iOS still falls back to it when `tabs`
is empty. Removing it needs either a request flag or a client-version signal,
and the `/sheet` warm path serves the parsed-cache file's raw bytes verbatim —
so a per-request variant means either a second cache entry or post-processing
the payload on every hit. Three percent does not buy that, and it breaks
anyone on an older build.

`Song.dict`'s convenience fields — `available_length`, `quality`,
`track_length`, `leak_date`, `file_date` lifted from the primary version
(0.50 MB, **4.34%** across 4,117 songs) — are read by exactly one place:
`web/FavouritesPanel.vue` reads `song.quality`, and falls back to
`versions[0].quality` when it is absent. Dropping the four nobody reads is
worth ~3.5% raw / ~2.9% gzip.

Both removed together: 11.56 -> 10.68 MB raw (-7.6%), 1.86 -> 1.74 MB gzip
(-6.2%).

Rejected at that price. The review's own rule was "under ~3% is not worth a
back-compat cost", and neither piece clears it on its own. Revisit if a client
ever needs to fetch a tracker on a metered connection, where the honest fix is
a slimmer *shape* — versions without their notes prose, which is 1.47 MB by
itself — rather than shaving duplicates.

## models.py::EraStats — parsed, served, and not yet shown (2026-08-26)

`Era.stats` (the maintainer's own per-era counts), `Era.stats_raw`,
`Era.highlighted_producers` and `MiscEntry.section` are parsed and sent, and no
client decodes them. That is a gap, not a defect: displaying an era's stated
counts beside the app's derived ones is a design question, not a fix, and
`MiscEntry.section` has no display site at all today because badge tabs are
annotation sources rather than pages.

They stay on the wire regardless — `Era.dict` already documents why: the
`/sheet` warm path serves the parsed-cache bytes as the response, so excluding
a field from the response also strips it from the cache round-trip and blinds
the starved-era health check.

## Backend language — staying on Python

Assessed 2026-07 against Rust and Bun. The numbers that decided it: a Ye-sized parse
(11.7 MB HTML) takes about 0.9 s through lxml, whose table extraction is already C; a
warm cache hit is about 2 ms; and a cold request is dominated by downloading Google's
HTML, which no runtime shortens. A rewrite would trade a network-bound problem for the
loss of a mature parser and its ~800-test suite. Revisit only if parse time, not fetch
time, becomes the measured bottleneck.

Re-assessed 2026-09-13 against production: a cold Ye request took 15.3 s, of which about
5.4 s was CPU (parse, merge, three serializations) and the rest was downloading tabs. The
fix was in the request plan, not the language — fetching the Unreleased tab first and
skipping tabs it already covers took Ye from 20 requests (31.8 MB) to 11 (21.2 MB) with
byte-identical output, and serializing once per miss removed two of the three
serializations. The remaining wait is now shown rather than hidden: `/sheet` streams
NDJSON progress lines to clients that ask for `application/x-ndjson`.

**Re-assessed 2026-10-16 (ADR, accepted): stay on Python 3 + FastAPI + gunicorn/uvicorn-worker
+ lxml.** Measured on ten trackers loaded cold one at a time: wall time 1.6-11.8 s, of which
parsing (`parse` + `misc_parse` + `art_parse` + `hub_parse`) was 0.05-1.5 s. Production app cold
opens took 7.8-20.5 s with parse at 59-403 ms. On the 20 largest corpus tabs, `extract_table`
is 55 % of parse time, mostly building one `Cell` per `<td>` (~1.1 M per pass). Python 3.14
parsed them 5 % faster than 3.11, which is inside run-to-run noise.

| Option | Cold-load gain | Cost |
|---|---|---|
| Keep Python/FastAPI | none | none |
| Litestar, plain Starlette, Granian | none measurable at ~50 loads/day | migration churn |
| Go, ASP.NET Core, TypeScript, Rust | at most the parse share (≤1.5 s of 12 s) | port ~3,000 lines of heuristics and ~1,200 tests; per-worker state redesign |
| selectolax instead of lxml | only part of the 55 % in `extract_table` | 1.0 API break (2026-10); parity risk |

Cold loads wait on Google, so the levers are the request plan and the data source (see
fetcher.py::data-source), not the runtime. Revisit a port when `sheet_timing` shows parse
above half of cold time, or the Python runtime itself becomes the operational problem.

## fetcher.py::data-source — Sheets API v4 for content tabs, htmlview for covers (ADR, adopted)

Measured 2026-10-16 on three public workbooks, per path, against the htmlview HTML:

| | htmlview (today) | XLSX export | Sheets API v4 `spreadsheets.get` |
|---|---|---|---|
| Requests, time | 12-22, 12-24 s sequential | 2, 10-14 s | 1, 1.3-4.2 s |
| Bytes on the wire | 0.75-1.3 MB | 83-108 MB (embeds media) | 0.7-1.2 MB gzip (13-34 MB JSON) |
| Hyperlinks | baseline | loses secondary links in multi-link cells | all on 2 of 3; 5 URLs missing on the third |
| Era covers (in-cell images) | 47 / 262 / 382 | 0 / 262 / 381 | none: v4 has no image field |
| Notes, conditional colours | no | notes yes, conditional colours no | both |
| Refusals | none | 401 when the owner disabled downloads | none |

XLSX is rejected: too large, refused by download-disabled sheets, and it drops links. The API
is the fastest and richest path for cell data, but it cannot see covers. It needs an API key
(anonymous calls get 403) with quotas of 300 reads/min per project and 60 per user, no daily
cap. Mirror domains (yetracker.net, `*tracker.net`) are not Google URLs, so the API cannot read
them. The decision is a hybrid behind the existing cell
model: the API for every tab's cells and links, htmlview only for tabs that carry covers. That
cuts a cold load from 8-16 Google page fetches to one API call plus one or two pages. `sheets_api.py`
has run it since 2026-10; any API failure falls back to htmlview.

## fetcher.py::cache-entry-locks — files shared by three workers

Every cache file is read without a lock while a background revalidation may rewrite it, so
writes go through `atomic_write_bytes` (a same-directory temp file, then `os.replace`). `.html`
and `.parsed.json` share one meta file but have independent lifecycles: `_write_meta` merges,
so the parse's freshness and `content_hash` survive an HTML write. `parsed_timestamp` is the
parse's own freshness; `force_refresh` skips `_set_cache`, so without it a refreshed parse
would inherit the HTML's timestamp or have none. The collapse guard's counts live in the small
meta sidecar, so a write does not `json.loads` a multi-MB parse.

`_entry_lock` is a flock, exclusive across workers, held around every meta read-modify-write and
around a parsed body plus the `content_hash` describing it. A reader of that pair holds it
shared: a writer between the meta read and the body read would pair new bytes with the old
hash, a 304 for bytes the client never got (`docs/invariants.md` #4a). It is not re-entrant:
flock on a second fd of the same file blocks even in one process. Eviction may unlink a lock
file while a caller waits, so the lock re-checks that it holds the live file.

The eviction and `clear_cache` scans skip `.tmp` files and `.lock` files that are young:
unlinking another thread's in-flight write makes its `os.replace` raise, and a held `.lock`
stops locking. A live atomic write lasts milliseconds, so an old orphan is a killed worker's.
`mkstemp(prefix=f"{name}.tmp")` makes `abc.html.tmpQ7z1zK`, which must never group into entry
`abc`. Dropping an entry removes the meta first: every reader needs it, so none sees a
half-deleted entry.

## fetcher.py::_get_capped — the body cap applies after decoding

A feed-listed host is third-party and could stream or gzip-bomb a worker out of memory, so
`_MAX_SHEET_BYTES` bounds the decoded body. `ResponseTooLarge` is an httpx error, so a tab loop
skips the one oversized tab instead of failing the parse. The returned response drops the
encoding headers, which no longer describe the decoded body, and carries the final request so
`.url` says where a redirect chain ended.

## fetcher.py::fetch-concurrency — one bound for every fan-out

A fetched page holds a body of up to about 12 MB, so one semaphore in `_fetch_gid_page` bounds
every fan-out site across all callers. It is per event loop: a second `asyncio.run` must not
reuse the first's. Hub-workbook tabs are fetched and parsed, so they get a tighter bound
around fetch plus parse; it is always acquired outside the page semaphore, so the two cannot
deadlock. `scripts/tools/local_trackers.py::fetch_and_parse` closes the pooled client inside its
own loop, as the client is loop-bound once used.

## fetcher.py::normalize_url — one key per resource

`/htmlview` is the one endpoint that returns lightweight HTML and exposes every tab's gid in
the page source; an `/edit` URL returns the default tab's HTML directly, bypassing gid
discovery and the main tab. Userinfo, a default port, host case, a trailing slash and the
fragment do not change what is fetched, so they must not mint separate cache or single-flight
keys. `urlparse` and `.port` raise `ValueError` on an unclosed `[` or an out-of-range port; that
is an invalid URL, not a crash. `page_paths` come from the fetched page's own JS, so an
absolute entry is untrusted: only allow-listed hosts or the sheet's own site are followed.

## fetcher.py::_decode_js_string — tab names arrive escaped

htmlview's switcher JS escapes tab names (`\/`, `\x26`, `🏆` surrogate pairs), and a
name that is not decoded matches no keyword set. A lone (truncated) surrogate cannot round-trip,
so the raw string is kept rather than aborting tab discovery for the tracker. Switcher entries
without a `gid:` key still name their tab and are merged in, so art, content and unreleased
detection work for those hosts too.

## fetcher.py::_refresh_tracker_hosts — feed trouble never fails a request

One refresh runs at a time: the throttle is stamped when a fetch finishes, so concurrent
unknown-host requests share the one task. A failed attempt stamps the throttle too, or every
request would retry the feed. A valid tracker URL never becomes a hard error earlier than it
already would.

## fetcher.py::hub-merge-invariants — what a sibling merge must keep

`_merge_parse_metadata` keeps total == song + skipped + footer + other true across tabs, which
the skipped-ratio health check relies on; `unmatched_rows` is a capped sample, so the merge
keeps the same cap. `_add_tab_section` reuses a same-named section: the iOS row id is
era + group + name, so a duplicate name silently drops rows from the list. A hub sibling is
fetched twice (probe, then merge) and the merge's page is the one kept, so `PhaseTimer.tabs`
records the last result per gid.

## fetcher.py::async_fetch_and_parse — flags, fallbacks and optional tabs

`use_cache` gates cache reads and `write_cache` (default `use_cache`) gates writes: a force
refresh reads nothing but still repopulates the cache. A requested gid is tried first, and a
miss falls through to discovery, except that "this tracker is private" is an answer, so the
API's dedicated 403 is let through. A gid whose tab is a content or excluded tab is never the
tracker: its parse would be cached under the gid-less URL every user reads. Eras without songs
are a hub, which discovery may improve, so they are not accepted as the main tab. A workbook of
content tabs only (Misc, Music Videos) has no song tab to win discovery and uses the fallback.
The Art and content tabs are optional: a failure logs a WARNING (so a systematically broken
tab shows at default level) and never fails the request; a failed tab's content counts as
missing for the collapse guard. A cover warm or an unreadable image keeps the token URL.
`_fetch_base_html` never reads the HTML cache: the entry under the normalized URL holds the
winning tab's page, which has no tab switcher. A tab that never answered may hold the table,
so an outage is not an empty sheet.

## fetcher.py::cover-slots — how covers are keyed and chosen

Covers are keyed by the stable (cover namespace, era name), with an alias per token URL, because
Google re-signs token URLs on every fetch. The namespace is the tracker's URL, or `<url>#gid=<gid>`
for a tab cached apart (`fetcher.py::gid-cache-entries`); the version segment retires slots filled under older
adoption rules. A picture wider than any real cover (photo covers reach 3:2, a title logo
banner is 4:1) is a logo. The Sheets API rows carry no images, so only the tabs whose header
names a title era without a cover are reread from htmlview; the tab's content already came from
the API, so a failed reread does not mark it failed. Decoded pixels are checked from the image
header before any decode, since a small PNG can decode to hundreds of MB, far below Pillow's own
bomb limit; the limit is shared with the image proxy.

## fetcher.py::PhaseTimer — timing and progress ride one object

The timer already reaches every stage of the pipeline, so progress events for a client waiting
on a cold parse (NDJSON `/sheet`) go through it; they are emitted only from the event loop,
as listeners are not thread-safe. Its phases accumulate and reach clients as `Server-Timing`,
so slow requests can be diagnosed without server logs. The Sheets API counters show a key that
silently stops working as 0/N in the timing log.

## http_helpers.py::upstream-503 — proxy failures answer 503, not 502

Cloudflare replaces an origin's 502 (and 504) with its own HTML error page, so a
proxy's JSON `detail` never reached a client: `/stream` for a pillows outage arrived
as Cloudflare's page. `/sheet` already answered 503 for this reason; `/stream`,
`/image-proxy` and `/metadata` now do too. The relayed 404, 409 and 429 stay.

An upstream 4xx is the host answering about one file (451 takedown, 401, 403), not a
proxy failure: `/stream` relays it as the same code, and only 5xx and transport errors
are 503. A 503 says "try again later" about a file the host refused for good, and hides
the code from the client.

## stream_proxy.py::non-media-415 — /stream refuses a body that is plainly not media

Tracker links sometimes point at a PDF, an archive or an image. Drive labels them
`application/octet-stream`, which passes the content-type gate, and the sniff then
fell back to `audio/mpeg`: production relayed a PDF as `206 audio/mpeg`. When the
first chunk matches no audio or video signature but does match a known document,
archive, image or HTML one, `/stream` answers 415 instead.

## host_health.py — per-provider stream health, shared through one file

A provider that is down (froste on 2026-10-10) made every play attempt wait out a
connect timeout before failing, and AVPlayer makes several attempts per track. Each
/stream outcome now feeds a per-provider state in `CACHE_DIR/host_health.json`,
written under a flock so all gunicorn workers share it. A connect-level failure marks
a provider down at once; a 5xx or read timeout needs 3 failures within 120 s across
2 links, so one broken file never takes a host down. A down provider gets an instant
503 with `Retry-After: 60`. One worker (non-blocking probe lock) re-probes every 60 s
with the recent failing links (`bytes=0-0`); any answer, a 404 included, means up.

Only /stream feeds it: on that day pillows' metadata API was healthy while its stream
endpoint returned 500, so metadata outcomes would mislabel the stream path. Links are
never crawled: tens of thousands of probes would invite rate limits and bans.

Probe links can be permanently broken files, so the down state also expires: 300 s
after it was set (`HALF_OPEN_AFTER_S`, `retry_at` in the shared file, so all workers
agree), `/stream` lets requests through. A success marks the provider up; a failure that
`record_failure` records restarts the 300 s. `/hosts` says "down" until a success.
A body that is not media (`NonMediaError`, the 415 sniff) is the host answering with a
bad file: it counts as a success, never toward down, in `/stream` and in the probe.
That includes the resolver steps: a kraken page with no audio URL and an imgur API
answer without `cdnUrl`. A 4xx from the kraken page or from every imgur host is an
`UpstreamStatusError` like one from the file itself. A bare ValueError from a resolver
still counts as a soft failure: those wrap transport errors, upstream 5xx and the SSRF
pre-flight.

## parser.py::_split_links — one wire link per URL

A cell href or text can hold several URLs (newline, space, `%20`, or glued: `…/f/abc123https://…`).
The backend resolves by id prefix, so a glued tail was dropped or produced a bogus id.
A scheme after `/ = ? # : & @ % +` is a wrapper payload (web.archive.org, href.li, `?url=`) and
stays whole; a same-host scheme after `/` is a restarted paste. A glued piece that prefixes the
next one is an abandoned paste and is dropped. Whitespace inside a URL with no second scheme
(`genius.com/search?q=A B`) is kept. Notice and source links stay single-valued (`_clean_link`).
Before unwrapping, a Google wrapper is split only at raw whitespace or a new wrapper: htmlview keeps
the scheme unencoded inside `q=`, so splitting there would strand the `&sa=…&ust=…` tail on the second
link. The grid path (`%0A`-encoded `q=`) and htmlview give the same links. List punctuation (`, ; |`)
is trimmed off the earlier link.

A scheme right after `web.archive.org/web/<ts>/` or `href.li/?` (raw or percent-encoded) is the wrapper's
payload, not a second link. A same-host scheme after `/` is a paste restarted. A glued piece that is a prefix of
the next one is an abandoned paste and is dropped.

## sheets_api.py — content tabs through the Sheets API, the rest on htmlview

Cold loads are network-bound: 8–16 htmlview pages per workbook. One `spreadsheets.get`
with `includeGridData` and a `ranges=` entry per content tab returns all those tabs at
once. It is used only for content tabs (Misc, Released, Best Of, Grails, Stems, …).
The API has no in-cell images, so the main tab (era covers, and `_is_era_header`
reads images), the Art tab and hub sibling tabs stay on htmlview. The main tab's
htmlview is needed for covers in any case, so moving it to the API would not shorten
the critical path. The call starts right after tab discovery, so it overlaps the main
tab's fetch.

Measured 2026-10-16 on 9 workbooks: the API cells match htmlview's on 1,132,135 cells.
The exceptions are one cell edited between the two fetches and one trailing empty row.
All 79 content tabs parse identically. The live cold A/B ran both orders on the same 9
workbooks. All 18 parses were byte-identical to htmlview-only. Google requests fell from
8–16 (median 12) to 3–6 (median 4). Median wall time went from 6.1 s to 3.2 s, comparing
each mode's first run. With the warm upstream cache handed to htmlview, the speedup is
still 1.36×.
Google APIs gzip only when the User-Agent contains "gzip"; without it, the full workbook
was up to 42 MB on the wire.

htmlview's tab listing trims names, so a title with edge spaces is not a valid `ranges=`
entry and the call returns 400 `Unable to parse range`. Only that 400 triggers one metadata
call for the exact titles by sheet id, then one retry. Another 400 is the document's own (an
Office file answers `FAILED_PRECONDITION`) and falls back to htmlview at once. The pause is per
worker and stops the API for every tracker, so only the key or the quota sets it, never one
document's error.

The key travels only in `X-Goog-Api-Key`, and redirects are not followed, so it cannot
reach another host. Quota is 60 reads/min per user and 300 per project. A 429 (or a 403
`rateLimitExceeded`) pauses the API for that worker for Retry-After, or 60 s. Any failure,
or a tab missing from the response, falls back to that tab's htmlview page.

## sheets_api.py::request-limits — payload, size, deadline and redirects

`_FIELDS` asks only for what the parser reads: colours and notes would multiply the
payload. A body over `MAX_BODY_BYTES` falls back to htmlview, because decoded JSON takes
several times its size in memory. `TIMEOUT_S` bounds the whole call so a slow API cannot
delay every tab's htmlview fallback. `_get` never follows a redirect: the API key header
would go with it. `_error_reasons` reads the error `reason` rather than the message,
because a message can echo a tab title. A tab whose grid cannot be read falls back to
htmlview alone, without failing the others.

## tracker_seed.py — the last-resort tracker list

`SEED_TRACKERS` is served by `tracker_feed.list_trackers` when ArtistGrid is unreachable and no live
payload has ever succeeded. It is a snapshot of a community-reposted "all trackers" list,
minus rows flagged broken; regenerate it by running fresh source HTML through
`parser.extract_table`.

## parser.py::extract_grid — htmlview quirks the API rows reproduce

Each rule was found by diffing API cells against `extract_table` on real workbooks.
- Hidden rows/columns are absent from htmlview. Hidden sheets are absent from its tab list.
- An empty "freezebar" row follows the frozen rows, unless every column is hidden: htmlview drops
  a `<tr>` with no cells, and so does `extract_grid`.
- htmlview renders the grid to `rowCount` and `columnCount`, including empty or
  formula-padded rows. The one exception seen: a trailing row with nothing in it at all.
- Merges: colspan leaves empty cells. A rowspan's covered `<td>`s are omitted from later
  rows, so their cells shift left.
- `\r\n` and lone `\r` render as line breaks. C0/C1 control characters render as U+FFFD.
- A cell with `hyperlink` renders as one anchor around all its text, whatever its runs say.
  Otherwise each link run (and smart chip) is an anchor. Run offsets are UTF-16 units.
- Every href comes wrapped in `google.com/url?q=`, and `_clean_link` unwraps wrappers until
  none is left (at most 4). API links are wrapped the same way, so both sources give the same
  link, including a pasted Google redirect stored in the sheet, which would otherwise keep
  its wrapper and lose the playable URL inside.
- Frozen columns: htmlview puts an empty freezebar `<td>` after the frozen columns of every
  row (the horizontal freezebar row gets one too).
- A checkbox renders no text in htmlview; the API's `formattedValue` is TRUE/FALSE, so cells
  with a BOOLEAN `dataValidation` are blanked.
- The API trims empty rows but reports the full grid size: a grid over 2,000,000 cells raises,
  and that tab alone reads from htmlview. Merge extents are clamped to the grid.

`sheets_api.py` limits: the whole call has a 15 s deadline (`TIMEOUT_S`), so a slow API
cannot delay every tab's fallback. A body naming `SERVICE_DISABLED` or `API_KEY_*` (API not
enabled, restricted or invalid key) pauses the API for 60 s; a plain 403 does not, since it is
one private workbook.

The row body is trimmed, but the declared grid size is not: an empty tab can declare millions of cells, so the
`_MAX_GRID_CELLS` cap checks the declared size and a grid over it raises `ValueError` before any row is built.

## covers.py::_evict_image_cache — era originals have their own budget

Era originals (`img_*.bin` with `"original": true` in the meta, written by `warm_era_art` and the
slot fill in `/image-proxy`) are the only copy of a cover once its Google token dies, about 30-40
minutes after a parse. Evicting one for a tracker nobody re-parses loses the cover for good. They
were evicted oldest-first with every resized variant under 200 MB, and since full-size storage 354 of
them took 142 MB of that. Variants stay under `_IMAGE_CACHE_MAX_BYTES`; originals are only evicted,
oldest first, past `_IMAGE_ORIGINALS_MAX_BYTES` (2 GB, so images are bounded at 2.2 GB). The limit was
600 MB until `prewarm.py::claim_due`: 150 trackers hold about 1.2 GB of originals (7.7 MB each over a
sample of 8), and a smaller budget would evict the covers of the trackers in use.
Originals are capped to 1600 px and 3 MB (`_IMAGE_ORIGINAL_MAX_BYTES`); a heavier image is
re-encoded, then narrowed bucket by bucket until it fits, because a dropped cover was downloaded and
dropped again on every refresh. 1600 px is the widest bucket the app requests (Now Playing), before they are
stored, so a sheet of huge images cannot fill the budget; the cap is applied before the re-warm
comparison so an unchanged picture stays byte-equal. An original expires like any entry: after
`_IMAGE_CACHE_TTL` (7 days) `_read_image_cache` misses it, and the eviction scan deletes it. One written
before the flag existed counts as a variant until its tracker is re-warmed, and that exposure lasts a
week at most. Eviction skips a victim whose mtime changed since the scan.

## streaming.py::PublicOnlyAsyncTransport — DNS rebinding is not closed

The transport resolves a host, vets every address, then lets httpx resolve it again to
connect: a name that answers with a public address first and a private one second passes.
Connecting to the vetted address (with the original host in SNI and `Host`) would close it;
deferred, because the allowlists bound what hostnames reach this path at all.
Lookups run on their own thread pool (`_DNS_EXECUTOR`) so a resolver stall cannot starve
`asyncio.to_thread` callers.

## streaming.py::_ip_is_public — is_global, plus embedded IPv4

`_ip_is_public` uses `is_global` rather than a deny-list, so shared address space
(100.64.0.0/10: CGNAT, Tailscale, some cloud metadata endpoints) is rejected too. IPv6
forms that carry an IPv4 address (IPv4-mapped, the deprecated IPv4-compatible `::a.b.c.d`
and NAT64 `64:ff9b::/96`) are judged by the embedded IPv4, which the IPv6 flags do not
do. Site-local `fec0::/10` is refused explicitly because `is_global` lets it through.
Both the transport and the imgur `cdnUrl` guard use it.

## streaming.py::redirect-vetting — every hop and the final URL

`PublicOnlyAsyncTransport` refuses every non-public hop at connect, so
`assert_public_redirect_target` only requires the final URL of a followed redirect to be
https: it adds no DNS check, and closes the response before raising. Google Drive follows
redirects by hand (`_gdrive_get`), so each hop is checked against the fixed host
allowlist before it is requested, up to `_GDRIVE_MAX_REDIRECTS` hops.

## streaming.py::transport-details — lookups, error mapping and limits

`_getaddrinfo` retries once on `EAI_AGAIN`: a resolver hiccup (they cluster after a host
reboot) is not a name that does not exist. The transport turns `OSError` (the
`socket.gaierror` from a lookup) and `ValueError` into `httpx.ConnectError`; unwrapped, a
`gaierror` slips past every `except httpx.HTTPError` and a DNS blip becomes a 500. In
`new_stream_client` the connection limits sit on the transport, because a custom transport
bypasses the client-level `limits`, and connect stays at 10 s so a dead host fails in
seconds.

## streaming.py::resolve-coalescing — one shared resolve per key

Resolved CDN URLs (imgur.gg, krakenfiles.com) are cached because AVPlayer sends many range
requests per track and each uncached resolve costs an API round-trip plus DNS lookups.
`_cached_resolve` runs one task per key, awaited through `asyncio.shield`, so a caller that
disconnects (routine for AVPlayer) does not cancel work the others share. The task runs in
a copy of the context with `client_override` cleared: it is shared, so it must not use one
caller's private client. The done-callback pops the in-flight entry and fills the cache in
one step, so no key is ever in neither; it also reads the exception, so a resolve whose
callers all disconnected does not warn "exception was never retrieved". The dicts are
process-local: a cold key resolves once per gunicorn worker.

## streaming.py::ALLOWED_STREAM_HOSTS — resolver and allowlist cannot drift

`ALLOWED_STREAM_HOSTS` is every host `resolve_stream_url` can emit, and the API's
stream-proxy allowlist is this set. `imgur.gg` is the primary API host and `temp.imgur.gg`
the resolver's fallback. The kraken entry is the canonical view URL (a `www.` host is off
the allowlist); its CDN URL is resolved lazily in `stream_audio` and validated by
`_KRAKEN_CDN_AUDIO_PATTERN`, which is also the SSRF gate on the scraped URL. Drive's entry
is the `uc?export=download` form; the usercontent confirm retry is validated inside
`_fetch_gdrive`. The froste pattern ends in a lookahead so a non-hex id does not resolve
to its hex prefix, while `&sa=…` tracking glued onto the path still matches.

## streaming.py::stream-response-rules — encoding, types and statuses

`_stream_headers` sends `Accept-Encoding: identity`: the body is relayed byte-for-byte
with the upstream's `Content-Length` / `Content-Range` (gdrive included), so it must not
arrive content-encoded, which httpx would decode. `_AUDIO_MIMES` accepts `video/` because
some hosts (imgur.gg) label audio in an mp4/webm container as video; the gate rejects HTML
error pages and does not police containers. `UpstreamStatusError` carries only the status
code and no upstream text, because messages on this path can name internal hosts.

## streaming.py::resolve_imgur_cdn_url — fallback and status

A `ValueError` from the SSRF pre-flight (even for a transient DNS failure) still moves on
to the `temp.imgur.gg` fallback. When every host answered 4xx, that is the answer and not
an outage: the raised `UpstreamStatusError` prefers a relayed status (404, 410, 429) over
any other 4xx, and among those the larger one (429 "try later" over 410 over 404).

## covers.py::proxy_image — a dead Google cover token is 404

`docs.google.com/sheets-images-rt/` URLs stop working within minutes. When no stored copy
exists, the proxy answers 404 (and logs at INFO), not 503, which reads as an outage. An
alias outlives its parse for `_IMAGE_ALIAS_TTL`; URLs a client stored from an older payload
miss once their token left the sheet and the alias aged out.

## app_logging.py::logging-setup — INFO lines need an explicit config

gunicorn's UvicornWorker installs no logging config, so the root logger stays at WARNING
and every INFO line (`sheet_timing`, cover matching) would be dropped; the module sets the
format and the `LEAKSHEET_LOG_LEVEL` level itself. `httpx`, `httpcore` and `uvicorn.access`
stay at WARNING: one line per upstream or client request drowns the rest, and nginx logs
requests. Worker boot, recycle and shutdown lines stay on stdout, not in GlitchTip.

## app_logging.py::_sentry_options — what reaches GlitchTip

No HTTP status is an issue by itself: 5xx answers here are upstream outages, logged where
they happen, and an unhandled exception still reaches GlitchTip as one. `send_default_pii=False`
scrubs X-Forwarded-For but not Cloudflare's IP headers, so those, the admin token and the
Google key header sit on the denylist. Frame locals are scrubbed only by variable name, so
`_scrub_secrets` also replaces the values of `_SECRET_ENV` wherever they appear in an event
or log line; values under 8 characters are skipped because they would blank unrelated text.

## media_types.py::fix_audio_mime — Safari validates Content-Type against the data

Hosts send `audio/m4a` and `audio/x-m4a` (not registered types) or a generic binary type,
and Safari rejects those as "source not supported"; m4a served as `audio/mpeg` fails too.
The explicit corrections win. For a generic type the order is the `Content-Disposition`
filename extension (hosts such as api.pillows.su carry the real name there when the URL
path has none), then the URL path extension (a redirect to a CDN URL keeps it), then
`audio/mpeg`.

## media_types.py::sniff_audio_format — short reads are matched as prefixes

A short read (Safari's `bytes=0-1` probe) counts as Ogg only when it is a genuine prefix of
`OggS`, not any body starting with `O`, which would misclassify tiny bodies. FLAC and
ID3-tagged MP3 get the same treatment from two bytes up: `f` or `I` alone says nothing.
`SNIFF_BYTES` is enough for every signature (WAVE needs 12) and the head of an HTML page.

## api.py — one module per endpoint, split on 2026-12-24

`api.py` held 2,073 lines and every endpoint. It now builds the app and includes one router per
module. Three rules keep it that way. `app_logging` is imported first, because Sentry has to be
set up before the first route exists. No module uses another's `_private` name
(`tests/unit/test_module_boundaries.py`): a name two modules need is public. A value that a module
rebinds with `global` stays in that module and is reached through a function, since an imported
copy would go stale.

Each module logs under its own name, so a line that said `leaksheet.api` before the split says
`leaksheet.stream_proxy` or `leaksheet.sheet_routes` now. Search older logs by message, not by name.

## api.py::_StreamSafeGZipMiddleware — no gzip on /stream or /image-proxy

Gzip drops Content-Length on a streaming body, which breaks audio duration and Range
seeking on iOS Safari (Range offsets refer to the raw bytes). `/image-proxy` is skipped
too: image bytes are already compressed, so gzip only burns CPU and delays time-to-first-byte.
Everything else is compressed at level 6, which gets about level 9's ratio on JSON for a
fraction of the CPU. The OpenAPI schema route is off (`openapi_url=None`): nginx serves the
API under `/api/`, so the default docs UI never loaded its schema.

## covers.py::_get_proxy_client — the image-proxy client refuses non-public hosts

The client runs on `PublicOnlyAsyncTransport`, which refuses non-public addresses on every
hop, so an allow-listed image URL that redirects to an internal address fails at connect.
Its User-Agent is browser-like on purpose, not the shared LeakSheet one: Google image CDNs
vary caching and format by UA.

## rate_limit.py::RateLimitMiddleware — buckets, ceilings and what counts

Only the expensive endpoints are throttled (cold sheet fetches and the upstream proxies);
cheap cached ones such as `/trackers` are not. `/image-proxy` has its own bucket at a
higher ceiling because one artist screen bursts 40-120 image requests and the endpoint is
disk-cached and size-capped. The limiter is off unless `LEAKSHEET_RATE_LIMIT_PER_MIN` is a
positive integer, read per request. Counters are per worker, so the effective limit is up
to workers x the setting; Cloudflare's rate rule on `/api/sheet` is the real limit.

The admin ceiling is fixed and independent of that setting, and is checked first, so token
brute force is throttled even with the limit unset. Only wrong tokens count, so guessing
cannot lock the operator out. A hit is appended before old ones are pruned: pruning first
would pop the entry `setdefault` just created and leave the request uncounted. The
middleware is pure ASGI so it never buffers the streaming response body.

## sheet_routes.py::_parses — one parse per tracker per worker

`_parse_once` joins the parse already running for the same `request_key`; the first caller's
cache flags decide, and the task is shielded so a caller that goes away never cancels a
parse others await. A whole cold parse, every tab included, is bounded so a slow-drip host
cannot hold it and every joiner forever, and the bound stays under Cloudflare's 125 s edge
timeout. The parse never receives an artist name: it is cached by URL alone and shared, so
a request field reaching it would rename the tracker for everyone; `_parse_for_response`
applies the override to its own response only. The cover warm runs detached, so covers
download while the response is already on its way (see `warm_era_art` for why now).

## sheet_routes.py::_background_revalidate — one refresh per stale entry, backed off after failure

Each worker schedules a revalidation for the same stale entry; the first to finish
refreshes it. A revalidation already running for the URL is joined, and one that failed,
or whose result the cache refused, is not retried for `_REVALIDATE_BACKOFF_S`. The backoff
map is per worker, like `_parses`, keyed by `request_key`. A source that is gone or
signed-out drops the cached copy so a stale tracker cannot outlive it
(`serve-stale-window`); a plain 403 may be a challenge page or a blip, so it keeps the copy.

## prewarm.py::claim_due — popular trackers are refreshed daily, one at a time

An entry is served for 7 days (`sheet_routes.py::serve-stale-window`), so a tracker refreshed once a day
does not cost a user a cold open, unless its refreshes keep failing for the whole week. Every 5 minutes one worker claims the popular tracker whose
last refresh or attempt is oldest, and refreshes it like a stale hit. `prewarm.json`, written
under a lock shared by the workers, holds the attempts: it spaces the claims, and it makes a
tracker that never loads wait a whole round instead of being picked every time. Attempts are
forgotten by age, never because a tracker is missing from the list: a worker that could not reach
the registry knows only the seeds. One stamped in the future, by a clock that was wrong, is ignored.

`popular` takes at most 150 of the roughly 600 listed trackers; popular artists only, and the cap,
are an owner decision (2026-12-15). The registry's `best` ones come first, then the seed list
(together about 120), then those someone opened here, so that a crawl of `/sheet` cannot push the
popular ones out. Opened means a cached entry of the current `WIRE_VERSION` exists; prewarm keeps
such an entry alive, so it stays until the registry drops it or the wire version changes. A round costs about 1,200 page requests to Google
plus the covers. The whole catalogue would cost four times that and need about 5 GB of covers.

One at a time needs no request cap: it is far under the Sheets API quota, and parses and cover
downloads never pile up beside a user's. An hourly refresh would need change detection first.
Google refuses our key for the Drive API, and the bytes of a page differ on every download.

The refresh age is 20 hours, not 24, so a refresh that follows a successful one lands inside the collapse guard
(`fetcher.py::cache-collapse-guard`): a suspiciously small parse is refused the first day and
accepted the next day if it is still small. A refresh that failed, or died with its worker, is not
retried before the next round, since retries would give a dead tracker the slots of live ones; the
round after it is past the guard.

Prewarm is opt-in (`LEAKSHEET_PREWARM=1`), or every laptop running the API would download 150
trackers a day.

## http_helpers.py::parse_if_none_match — only the first entry is read

An ETag in `If-None-Match` may be strong or weak (`W/"abc"`, RFC 7232 section 2.3), and the
header may carry several entries or `*`. The API only ever emits one strong-shaped tag, so
the first entry is unwrapped and compared as an opaque tag, and an empty string means no
usable tag.

## sheet_routes.py::parse_sheet — request flow

The URL is normalized up front because every path below does it: an invalid one must be a
400, not a 500 out of the cache lookups. A cache hit, a stale hit and a 304 are instant and
stay plain JSON; only a cold parse honours `Accept: application/x-ndjson` and streams
progress. A force-refresh skips cache reads but still repopulates the cache, or the next
normal request would pay another full cold fetch. A loaded content tab cannot vouch for
song tabs that did not load, and a result that fails `cache-collapse-guard` is never
cached (a 200 would put an empty tracker in the app). The bytes the cache write already
serialized are served as they are; serialization (off the event loop) happens only when
there are none: `use_cache` off, or the guard refused the write.

## sheet_routes.py::_with_display_name — the name is spliced, not re-encoded

The shared cache always holds the page-inferred name, so cold, warm and 304 paths apply a
caller's override the same way and derive the same ETag; the slug (iOS favourites key
material) stays unchanged. A payload opens with `name` then `slug` (Artist field order),
so those two values are spliced instead of round-tripping a multi-MB document through
`json` on every warm hit; `_leading_name_and_slug` raises `ValueError` unless the object
opens with exactly those keys.

## sheet_routes.py::_sheet_http_error — generic messages, 503 for upstream failures

Several of these exceptions carry internal detail (resolved addresses, tried GIDs) that
must stay in the log, so messages are generic and never interpolate the exception:
`NetworkError` wraps the SSRF guard's message, which names the resolved address. `/stream`
and `/image-proxy` follow the same rule. A provider's own wording ("401 Unauthorized",
"410 Gone") means nothing to a user staring at a tracker that used to work. Upstream
failures answer 503, not 502 (`upstream-503`).

## sheet_routes.py::_stream_sheet — the NDJSON cold path

Every line is a JSON object except the last on success:

    {"type": "progress", "stage": "fetching", "message": "Found 19 tabs — downloading Unreleased"}
    {"type": "progress", "stage": "tabs", "message": "Read Misc", "done": 4, "total": 10}
    {"type": "artist", "etag": "…", "bytes": 11333206, "timing": "…"}
    <the artist JSON, exactly as POST /sheet returns it, on one line>

On failure the last line is `{"type": "error", "status": 403, "detail": "…"}` with the
status and message the JSON response would carry. The artist follows its header as raw
bytes instead of nested in it, so an 11 MB payload is never re-escaped; `json.dumps` never
emits a literal newline, so it is exactly one line, and the newline is queued separately
because `body + b"\n"` would copy the payload. GZipMiddleware sync-flushes each chunk of a
streaming body, so every line still arrives as it happens, and it compresses chunks of
128 KiB and up (the artist line) off the event loop. The parse is detached from the
response: if the client disconnects it still finishes and fills the cache. The response
sends `X-Accel-Buffering: no` because nginx otherwise buffers upstream responses and
holds every progress line until the buffer fills.

## sheet_routes.py::clear_fetch_cache — fail closed, constant-time compare

With `LEAKSHEET_ADMIN_TOKEN` unset the endpoint is disabled rather than open: behind a
reverse proxy the client IP is the proxy, so loopback checks cannot be trusted. The token
is compared as bytes because `hmac.compare_digest` raises `TypeError` on a non-ASCII `str`,
and the sweep runs off the event loop because it unlinks thousands of files on a busy box.

## covers.py::image-limits — memory and cache bounds of /image-proxy

Width buckets bound the cache cardinality (clients snap to the next bucket). Resized
results are valid for a week; an alias outlives its thumbnails because an offline client
can hold a weeks-old payload. Era originals have their own budget since the token URL
that made one is dead within the hour. Decodes are limited by a semaphore (each can hold a
15 MB input plus a 20 MP decode, about 80 MB as RGBA); it holds at least 1, since a
`Semaphore(0)` would hang every resize, and `_resize_slot` creates it lazily so it binds
to the running loop. The download cap is checked while streaming and sits above the decode
cap, so a large source fails in the resize path with a clear error. Compressed size says
nothing about decoded size, so decoded pixels are capped too, from the header before the
full-frame `load()`. Only lh3-lh6 accept arbitrary `=sNNN` sizing; lh7-rt answers 403, so
the rest take the Pillow path (era covers are fetched full size at warm time, see
`_full_size_cover_url`). Only raster types are served: `image/svg+xml` is a document that
can carry script, and the proxy serves inline from the app's origin with ACAO `*`.

## covers.py::_read_image_alias — alias files and eviction

An alias is only ever written by `_write_image_alias`; its value becomes a cache key, so a
truncated write must not collide with a real entry and is rejected. Every warm re-writes
the alias of each URL still in the sheet and cover tokens rotate, so `_evict_image_cache`
also sweeps aliases not re-written within `_IMAGE_ALIAS_TTL`, or the directory would gain a
file per era per re-parse. The eviction scan stats every `img_*.bin`, so
`_maybe_evict_image_cache` throttles it to once a minute, like `_maybe_evict_sheet_cache`.
An entry whose metadata is unreadable counts as a live variant, and an entry is unlinked
only if no worker rewrote it since the scan stat it.

## covers.py::_resize_image_bytes — undecodable sources are served as they are

A resize returns the input when the image already fits (a header-only check, cheap enough
for the event loop), is too large to decode safely, or does not decode; the last case logs,
because a systematically undecodable source would otherwise be invisible. `_cap_original`
returns empty bytes only for an original over its size limit that cannot be decoded, and
callers then keep the cover already stored.

## covers.py::_image_base_headers — cover responses are readable and inert

`Access-Control-Allow-Origin: *` lets any web page read a cover through a canvas
(`crossorigin="anonymous"`); reach is bounded by `image_host_allowed`. The response
carries a CSP so an image served from the app's own origin can never run script.
`_image_request_headers` decides the Google Referer on the parsed hostname, not as a
substring: `https://attacker.tld/?x=google.com` must not get a docs.google.com Referer.

## http_helpers.py::log_upstream_failure — unreachable upstreams are warnings

A host timing out or failing DNS is not ours to fix, and at ERROR the GlitchTip logging
integration files it as an issue. `NetworkError` is the fetcher's wrapper for an upstream
non-200 or transport failure; `TimeoutError` is a deadline of ours (`asyncio.timeout`)
that a slow upstream hit. Anything else is a bug and logs as one.

## covers.py::_fingerprint — shape matters as much as the hash

dHash squashes every image to 17x16, so a 4:1 title logo and a square cover can hash alike
(`fetcher.py::_is_title_art`); the aspect ratio is compared too. The tolerance
(`_SAME_ART_MAX_ASPECT_DRIFT`) admits a 4:5 re-export of a square, while logos start at 2:1
and covers end at 3:2. Fingerprints are decoded once per era and
compared many times.

## covers.py::_EraArtWarm — keep the best copy, never downgrade

The download is capped before any comparison, so a re-warm of an unchanged picture is
byte-equal. The copy is keyed on (tracker, era), not the URL (`era_art_base`), and the
alias lets `/image-proxy` find it under whatever token URL a client's payload holds. A URL
already dead here (yetracker.net serves Cloudflare copies up to an hour old) keeps the
era's last good cover. A larger copy of the same picture already stored (an Art-tab image,
or a full-size download that failed this time) is never downgraded. A sharper copy is a new
version too, or clients would keep the thumbnail they hold; a warm that finished
meanwhile and stored a sharper original is kept. One cover is never worth the parse's
outcome, so a failed warm is swallowed; a failed thumbnail fill only costs the next width
an upstream fetch.

## covers.py::_get_image_capped — redirects re-checked, bodies capped

The transport refuses private addresses on every hop; the allowlist is re-checked on the
URL the request landed on before any body is read. A body is consumed only for a 200
`image/*`; anything else is abandoned unread, so an error page or a huge non-image never
lands in memory. The allowlist admits `drive.usercontent.google.com`, so a plain `.get()`
of a huge user upload could OOM the worker before any check; this mirrors the
stream-and-stop shape of `streaming._get_text_capped`.

## covers.py::_original_image — the stored original serves every width

A cold slot keeps its original so other widths need no upstream request, and the capping
decode runs after the response, not before it. `_resize_image_bytes` returns its input
untouched when it refuses to decode, so only a real resize, or an original that already
fits, is filed under the width. A cover `warm_era_art` downloaded while its token worked
is read before any upstream request, but after the thumbnail hit, which never needs the
original. Only "gone" and "slow down" upstream statuses relay; anything else, a non-image
200 included, is 503 (Cloudflare masks a 502).

## http_helpers.py::ascii_int — digit runs are bounded

`int()` also accepts a sign, `_` and other scripts' digits, and `isdigit()` passes `²`,
which `int()` refuses, so only 1-19 ASCII digits parse. An unreadable upstream
Content-Length only means the client gets no Content-Length; httpx joins repeated headers
with ", ", so "123, 123" is one length and conflicting ones are not.

## metadata.py::_pillows_stream_head_fallback — metadata when the .txt has no entry

pillows' metadata `.txt` endpoint 404s for some files, notably videos, while the CDN's
Content-Type on the stream URL is accurate, so a HEAD probe supplies mime and size
before giving up. It asks for the original first: its type is the more exact one (a JPEG that the stream
address calls `application/octet-stream`), and it is what the app plays by default. The stream address is the
second try. `410` means that both said the file is gone, `None` that nothing was proved; a probe that got no
answer logs, so a persistent provider outage is distinguishable from a genuinely missing file. A non-JSON or oddly shaped 200
(a challenge page, a null field) is the provider's outage, not a bug of ours; a 404 or
410 is the host answering about this file, and a 503 would invite a useless retry. Field
names are matched longest first (`CODEC PROFILE` before `CODEC`) to avoid partial matches,
and the text may be newline-separated or one continuous string, so it is split on the
known names.

## metadata.py::_fetch_metadata — 410 needs proof, `not_media` a named type

The app skips a file for the rest of the session on either answer, so neither may be a guess.
`410` means deleted: imgur and pixeldrain said so about the file itself, or pillows answered 404
or 410 on the info text, on the original and on the stream. The info text alone proves nothing: in a sample of 70
pillows files it was missing for 6 that still play or download, all zips or untyped files. froste's
analysis endpoint says nothing about the file, so it stays a 404. `media_kind: "not_media"` comes
from a type that names an archive, a document or a picture. `text/html` and `application/octet-stream`
stay `unknown`: the first is often an error page of the host, the second is any file.

## metadata.py::_derive_media_kind — the only video signal

The pillows stream endpoint reports `audio/mp4` regardless of content, so metadata
strings are the only video signal clients get for opaque stream-host URLs.

## tracker_feed.py::list_trackers — an outage is not amplified

The endpoint is outside the rate limiter, so retrying ArtistGrid on every request during
an outage would hammer a third party: after a failure it backs off, and serves the last
successful payload (kept indefinitely), else the built-in seed list, so `/trackers` never
hard-fails. Simultaneous cold fetches of the registry coalesce, per worker. Every listed
tracker's host is also registered, which is the warm path for the `/sheet` allowlist
(`config.sheet_host_allowed`). `/health` does no I/O and answers compact JSON, because
uptime monitors match the keyword `"status":"ok"` in the body.

## stream_proxy.py::_plan_synthesized_range — Range when upstream ignores it

Only single-part byte ranges are synthesised. Malformed or multi-part headers are ignored
(a 200 with the full body) rather than rejected, since a server MAY ignore Range
(RFC 7233). Suffix ranges (`bytes=-N`, which AVPlayer uses for trailing MP4 metadata)
resolve against the total size when it is known; with an unknown total there is no valid
Content-Range, so the full body is served, as for an open-ended or ranged request with an
unknown total (`range-fallback`). Digit runs are bounded because Python caps str-to-int
at 4300 digits and these `int()` calls sit outside `/stream`'s `try` block; 19 digits
covers any int64 offset. Discarding more than `_DISCARD_WARN_BYTES` to reach a 206
logs a line.

## stream_proxy.py::_record_stream_outcome — what counts as a host verdict

A host that answered counts, whatever it answered. Our own pool being saturated says
nothing, since the host was never asked; no connection at all means the host is
unreachable; a bug of ours says nothing about the host. A provider known to be down is
refused at once until a retry is due (`host_health.py`).

A 200, or a 206 from byte 0, counts as a success only once its first bytes arrive, because a host that
sends headers and then stalls used to mark itself up on every attempt. A mid-file range is not sniffed, so
its headers are the verdict. `host_health.py::_answers` reads one chunk for the same reason: a probe that
trusted headers would undo the failure 60 seconds later.

## stream_proxy.py::_open_stream — failures a client can act on

Only the status code of an upstream 4xx crosses over (`UpstreamStatusError`), and never
403, which is our own "Domain not allowed", so a client can tell them apart. Messages that
can name internal hosts or SSRF-check internals are logged and answered generically.
Permission-required or private gdrive files come back from `stream_audio` as a real 403
response, not raised; an upstream 416 means it judged a valid range unsatisfiable, and is
relayed rather than collapsed into a 503.

## stream_proxy.py::_client_range — malformed ranges are never forwarded

Malformed or multi-part Range headers are ignored per RFC 7233 (a 200 with the full body)
instead of forwarded, since upstreams turn garbage Range values into hard errors.

## stream_proxy.py::_UpstreamBody — the sniff must not leak the connection

The sniffed first chunk is put back in front of the body, and every stream handed out
closes the upstream response when done. A read error while sniffing would leak the pooled
connection, so it is closed and surfaces as a 503. The slice for a synthesised range runs
over the full byte-offset stream, with the sniffed chunk prepended first. Content-Length is
derived from Content-Range because some upstreams (pillows.su) send the total size even on
a 206, which breaks iOS Safari.

## stream_proxy.py::proxy_stream — when the first byte is file byte 0

The range shape is parsed early because the MIME sniffing decision needs it. The first
body byte is file byte 0 on a 200, or on a 206 whose range starts at 0; a 206 for a suffix
range (`bytes=-N`) starts at the file tail and is never sniffed. A failure after headers
arrived and before the body did means the success recorded on the headers was premature.
An upstream that handled Range is passed through as is.

## http_helpers.py::cache-control-policies — Cache-Control per endpoint family

`/sheet` is short because stale-while-revalidate handles freshness (every `/sheet` response
also carries `Vary: Accept`, as it is JSON or NDJSON by Accept). `/image-proxy` serves
immutable art for a day. `/metadata` and `/trackers` are hourly TTL caches, and the
`/trackers` stale fallback is shorter so clients retry sooner.

## host_health.py — pool saturation is not a host failure; the prober has its own pool

`httpx.PoolTimeout` is our own pool running dry, not the provider failing, so it is never
recorded. Recovery probes run on a small private client, or a saturated shared pool would
keep failing them and the host would stay down.

## host_health.py::shared-state — re-reads and the half-open lease

`_cache` holds `(path, inode, mtime_ns, state)` and `_read` parses the file again only when
that triple changes, which means another worker wrote it: every write goes through
`os.replace`, so the inode changes even within one mtime tick. `refusing` admits exactly
one request once a down provider is due a retry, across workers: it sets `retry_at` to
`_PROBE_LEASE_S` ahead under the lock, and the others keep being refused until that request
reports or the lease runs out. Every distinct failing link is stored as a probe candidate,
so one broken file cannot keep a recovered host down.

## web/nginx.conf — the tunnel peer is trusted by subnet

`$leak_xff` keeps the incoming X-Forwarded-For only from 172.16.0.0/12 (the docker bridge
the tunnel arrives on). If Docker's 172 pool runs out and the network lands in 192.168.x,
every tunnel request gets a one-entry chain and the API buckets them under the nginx peer:
pin the network's subnet in ops/casaos/leaksheet.yml before that happens.

## Sonar suppressions — `# NOSONAR(rule)` in leaksheet/

- **S7483** on `timeout` parameters: they are httpx request timeouts passed through to
  the client, not asyncio waits a `timeout()` context manager could replace.
- **S5869** on emoji classes: the analyzer splits astral ranges (`\U0001f300-\U0001f9ff`)
  into surrogate halves and reports the halves as duplicates.
- **S6019** on `models.py` sample-count pattern: the reluctant group grows whenever the
  lookahead fails, so it does match more than zero repetitions.
- **S8786** on lookbehind-guarded or anchored regexes: they are linear in practice, and
  `tests/unit/test_regex_linear.py` times every compiled regex in `leaksheet/` on
  adversarial input.
- **S5332** on `"http://"` literals: they match link text and normalise URLs; no request
  is made over plain HTTP.

## leaksheet/ — the package name

The package was a top-level directory named `src`, imported as `src.parser`. mutmut 3
assumes `src/` is a source root holding packages: it strips a `src.` prefix from module
names and asserts at runtime that none starts with `src.` (upstream issue #585, closed as
intended). Mutation testing needs a real package name, so the code lives in `leaksheet/`.
Logger names follow the module (`leaksheet.api`), so log filters and GlitchTip issue
groups keyed on `src.*` start over once.

## pyproject.toml::tool.mutmut — the knobs

The test selection leaves out `tests/unit/test_ops_config.py`: it reads web/ and ops/ files and
exercises no package code, and copying web/ into `mutants/` would drag in a large stale
`node_modules`. `tests/api/test_schema_fuzz.py` is left out too: Schemathesis builds its items
at run time, so mutmut cannot re-select them by node id, and fuzzing does not kill mutants.
`also_copy` covers `scripts` and the Swift contract fixtures that tests read.
The property and proof suites are selected too: they kill mutants the example tests miss, such
as a digit cap's boundary. `mutate_only_covered_lines` skips lines no test reaches, which would only survive. Log calls
are not mutated: a changed message or level has no behaviour to kill, and the few tests that
read log fields (`failed_tabs`, `sheet_timing`) cover the surrounding code anyway. Tests
compare `coro.__name__`, not `cr_code.co_name`, because mutmut's trampoline renames the code
object.

## tests/tools/mutation_diff.py — only the changed functions

A full run takes over 10 minutes, so before a commit only the functions changed since
`merge-base(main, HEAD)` are mutated, the way a `--since` run works in other tools. mutmut's
own incremental rerun cannot stand in for it: with `mutate_only_covered_lines` it measures
coverage on the stale mutated copy in a warm `mutants/`, so a changed file keeps mutants for only
a few functions and drops every other verdict. The script therefore starts from an empty
`mutants/`. The bar is the module's baseline score: changed code must be tested at least as well as
the module around it. Module-level code (constants, compiled regexes) is never mutated, and the
script lists those changed lines instead. A pure deletion counts as a change to the
function the removed line sat in. The nightly full run still catches eroded tests.

## tests/tools/mutation_gate.py — scores and the ratchet

Caught is killed, timeout, segfault or caught by type check; not checked, skipped and
interrupted mutants are unscored. A module fails when its score drops more than 0.5 points
below `tests/mutation_baseline.json`: timeouts depend on machine load, so one or two flip
between runs. With `mutate_only_covered_lines`, deleting tests shrinks both sides of the
ratio, so a module also fails when its scored or caught count drops by more than max(10, 1%
of the baseline); after a deliberate code removal, run `--update`. Refresh the baseline only
from a clean full run (`rm -rf mutants && uv run mutmut run`), since a partial `mutants/`
scores stale metadata. Equivalent mutants stay unmarked: add `# pragma: no mutate` only
where one line yields 4 or more of them. A survivor that exposes a real bug is reported and
fixed, never tested around.

## tests/unit/test_regex_linear.py::ANCHORED — match, not search, for two patterns

`_OG_QUOTED_NAME_PATTERN` and `_SAMPLE_POSSESSIVE_PATTERN` are only used with `.match()` at a known position. Timing them with `.search()` would measure a call the code never makes. The module skips under mutmut (`MUTANT_UNDER_TEST`) because mutmut routes every call through a trampoline, so the timing would measure the instrumentation.

## tests/unit/test_song_identity.py::test_placeholder_set_is_pinned — the set has an iOS twin

`parser._PLACEHOLDER_BASE_NAMES` is mirrored by `Song.placeholderBaseNames` in `LeakSheet-iOS/Shared/Models/Models.swift`. Change both together.

## tests/unit/test_cache_meta.py::test_clear_cache_keeps_the_cross_worker_lock_files — lock files outlive a clear

Unlinking a held `*.meta.lock` lets another worker flock a fresh file and interleave a parsed body with the other's content hash. `clear_cache` removes the entry's html and leaves the lock file.

## tests/api/test_sheet_endpoint.py::_populate_cache — aged entries age both timestamps

An old entry is old in both `timestamp` (the HTML) and `parsed_timestamp` (the parse). Ageing only `timestamp` leaves the parse fresh, so the endpoint answers "hit" and not "stale".

## tests/api/test_host_health_endpoint.py::clock — the clock patch is scoped to host_health

The fixture replaces `time` inside `host_health` only: a module-level `time.time` patch would reach the whole app.

## tests/api/test_era_art_warm.py::_drawn — one distinct picture per seed

Solid colours all hash alike under the cover dHash, so a fixture picture is drawn per seed. A thumbnail test writes its thumbnail by hand: a solid-colour fixture does not get smaller when resized, and the proxy caches only a resize that shrank.

## tests/api/test_image_proxy.py::FakeResponse — url is the final url

`url` models the address after redirects, which the proxy's post-redirect host check reads. It defaults to the requested url (no redirect); a redirect test sets it to the target. `aiter_bytes` yields two chunks so a cap mid-body sees a partial read, as a real stream gives.

## tests/api/test_stream_endpoint.py::_TrickleThenHang — a real httpx.Response

The upstream is a real `httpx.Response` over a stream that yields its chunks and then blocks. A fixed `aiter_bytes(chunk_size=...)` would hold the first bytes back until a full chunk arrived, which a stalled download never delivers.

## tests/parse/test_link_rule_contract.py::KNOWN_DIFFERENCES — where the two resolvers still disagree

`KNOWN_DIFFERENCES` and `KNOWN_URL_DIFFERENCES` record the links and URLs on which the Swift resolver and normalizer still answer differently from the Python rules, with the Swift answer pinned by hand; Swift may only be the stricter side. A change on either side fails a test until the entry is re-recorded, or the difference is closed and the case moves into the shared vectors.

## tests/property/ — when a property replaces an example test

A property covers an input only when it draws it. Three example tests looked redundant under mutation
testing, yet their mutants survived some random runs (the one-hop client IP, where a cell's link run
ends, the image-proxy ceiling), because Hypothesis rarely draws that case. So delete an example only if
its mutants die in every one of several runs with `database=None` (the example database replays earlier
failures and hides the flakiness), and under `HYPOTHESIS_PROFILE=ci`, whose fixed seed misses cases too.
Otherwise keep the example or pin its input with `@example`. The pinned pair on
`test_limiter_admits_exactly_the_budget_per_bucket` also catches `/image-proxy` sharing the `/sheet`
budget, which neither the old example nor the fixed seed did.

mutmut does not mutate module constants, or functions with a decorator other than `@staticmethod` and
`@classmethod`, so its score says nothing about them. A property or model that reads a constant follows any
value of it: the host-health model takes its waits from `_SOFT_WINDOW_S`, and only the literal 121 in
`test_old_soft_failures_expire` holds the window at 120 s. So also keep an example whose literal pins such a
constant. The 4000 px cover pinned on `test_the_stored_cover_is_never_narrower_than_the_widest_seen` keeps
`_IMAGE_MAX_DECODE_PIXELS` from shrinking below 16 million.

## tests/property/test_parser_bug_properties.py::_chain — what the link strategies model

`_chain` builds 1-4 wrappers around one target, each level raw or percent-encoded. The raw levels cannot hold "&" or "#" (the tail would end the `q=` value), so a target with either is always encoded. In `_cell_urls` a plain URL after a wrapper splits only at raw whitespace: an encoded or glued separator there is the wrapper's own tail by design, and a glued URL the next one extends is an abandoned paste, dropped by design.

## tests/property/test_parser_bug_properties.py::_tagged_tables — stats eras keep distinct names

Two real stats blocks with one name are two eras by design, so the generated stats eras are distinct. Input names carry no parentheses, so a "(n)" suffix on an era can only come from a duplicate era.

## tests/property/test_grid_parity.py — what the grid model leaves out

The generated grid excludes what the API lacks or is documented to differ on: in-cell images, `\r` line breaks, control characters, merges that touch hidden rows or columns or cross a freezebar, overlapping merges, and trailing rows the API trims.

## tests/property/test_models_properties.py::test_credits_never_raise_and_invent_no_text — output is a subsequence of the input

Each credit field is a subsequence of the input's letters and digits, case-insensitively, not a substring: stripped credit groups glue their neighbours ("0(feat. [V1]0" gives "00") and credits are re-joined with ", ".
## tests/tools/corpus_sweep.py — what each metric measures

The sweep scores one main tab per workbook, picked by the fetcher's own ranking tuple
`(has songs, songs, eras)`: a sweep of every tab counts badge sub-tabs, glossaries and artwork
indexes as trackers and drags every ratio toward their content (`--all-tabs` is for debugging
only). A workbook is its Google spreadsheet id, or the host for a self-hosted tracker whose tabs
each live on their own path. `--limit` cuts whole workbooks because cache filenames are URL
hashes, so a flat slice can drop a workbook's main tab. The per-tab detail is keyed by URL, not
title: titles repeat across tabs, and a title-keyed diff compares unrelated tabs.

A metric has to be quiet on healthy trackers, or nobody watches it:

- A bare number is not a junk song name: real titles are numbers.
- Unknown-duration placeholders (`?:??`, `tba`) and annotated durations (`~2:00`, `2:44*`,
  `03:12\n(Open Vrs)`) are content; only header words, dates and malformed values count.
- Unmatched era stats headers mirror the parser's `era_stats_match`, and skip the global stats
  footer, which is stats-shaped and rejected on purpose.
- An era's stats block counts versions, one line per link, so the shortfall compares against
  versions, not songs.
- Only an empty era whose own stats claim songs is a defect (`eras_starved`); placeholder eras
  are empty in the source, so `pct_era_zero_song` is informational like the other corpus-shape
  counts, which move when rows are reclassified.
- A version field's population rate is not a bug when low (many trackers lack the column), but
  a rate that drops between runs is.
- Every parse passes the tab URL, as production does; without it relative art URLs never resolve
  and `art_relative` measures nothing.

## tests/tools/census.py — fixture slugs and snapshots

`_slugify` is not `leaksheet.models.slugify`: they differ on symbols (`A$AP Rocky` becomes
`a-ap-rocky` here), and swapping them renames the committed `fixture-*` baselines. A live
snapshot is written only from a cache entry newer than the census run's start, so a stale entry
is never pinned as a fresh fixture.

## tests/tools/golden.py — what the oracle pins

A page that raises is a result too: its exception name is pinned. The replay key drops the Sheets
API `key` parameter, so a recording replays under any key. The Sheets API pause is process-wide
state, so replay turns it into a no-op and one tracker's refusal does not change how the next
ones load.

## tests/tools/yetracker_diff.py — comparing with the oracle

yetracker.cc orders bracket tags differently (`Song [V5] [Clean]` against our
`Song [Clean] [V5]`), so titles match on a sorted tag list. Our parse runs against a temporary
cache directory because every parse writes cover pointers.

## tests/quality/invariants.py — properties of any correct parse

The checks hold for a correct parse of any sheet, so they need no baseline and cannot be
re-pinned to hide a regression. Each returns human-readable violations; an empty list is clean.
The non-obvious ones:

- Row accounting: every row lands in exactly one bucket, so drift means silent data loss.
- Unknown durations (`?:??`, `N/A`) are content, not parse failures.
- A leftover star in availability means a rating was not split off. The pattern is end-anchored
  and applies to short values only: a star inside a description paragraph is source content.
- Era names must be unique because the iOS client keys `Era` by name, and SwiftUI silently drops
  the second row of a duplicate id.
- An empty era is a defect only when its own stats claim songs; placeholder and future eras are
  empty in the source.
- Tab entries must be distinguishable from their siblings: clients key rows on entry identity,
  `ForEach` keeps only the first row per duplicate id, and content alone does not identify rows
  (a Stems tab can list several entries with the same title under one era and no date).
- Fields the Swift models declare non-optional are checked on the serialized payload, since one
  null for a non-optional fails the whole payload.
- A date needs only a digit: the iOS client parses more formats than the check could list.

## tests/quality/test_invariants.py — two tiers, a lazy corpus

Synthetic fixtures are committed and gate CI; they are invented but use the real grammar. The
captured corpus (`.cache/`) is real HTML, never committed, and runs the same invariants across
every workbook when present locally (marker `accuracy`). Neither tier pins a number. `corpus_tabs`
is a generator called lazily because a list built at import held the whole corpus in memory on
every bare `pytest` run, as collection imports the module. `parsed_corpus` is cached so the
corpus parses once, not once per test, and the presence check only stats the directory so the
`skipif` can run at collection time.

## tests/quality/test_labelled.py and make_label.py — labels are verified by hand

The labels hold values a human read off the rendered sheet: the one thing that catches a parser
that is confidently and consistently wrong. They carry no tracker content beyond the era and song
names that identify a row, and record the sha256 of the tab they were read from; the test finds
that tab in the local cache. An accuracy run with an empty corpus fails, and a label whose tab
is missing from a populated corpus skips. `make_label` writes a draft from current parser output
with `unverified` set: a draft committed unread is a snapshot of the parser, which passes through
a regression. Verify era names, order, cover art, per-era song counts and every spot check
against the sheet, then drop the flag. The label filename slug is `make_label._slug`, not
`leaksheet.models.slugify`: `slugify` renames `A$AP Rocky` and `Beyoncé`, which would write a
second label beside the committed one. Spot checks cover the fields a mislabelled column corrupts
silently, drafted from the songs with the most populated fields.

## tests/proofs/ — how the contracts and model checks are shaped

`crosshair_checks.py` is read with `--analysis_kind=asserts`: leading asserts are preconditions,
asserts after the first other statement are postconditions, since a check made only of asserts
proves nothing. `_TB` (2**40) bounds integers so int-to-float products stay exact; no real file or
tracker is that large. Ages are whole seconds because `_refuses_collapse` compares an age only with
two integer TTLs. `test_crosshair.py` runs each contract as a Hypothesis test in the offline gate,
discarding a draw that fails a precondition as CrossHair does, so the contracts cannot rot between
the nightly proofs.

The model checks run the real functions over every sequence of a finite event alphabet up to
`DEPTH`. `test_host_health_model.py` picks its clock steps to straddle every threshold (the soft
window, the half-open delay and the probe lease). The eviction test protects every other file
name a module writes into `CACHE_DIR`. An idle lock with no entry may be evicted because
`_entry_lock` re-checks the inode, so two holders never coexist. Readers share the entry lock:
warm hits on a hot tracker must not queue behind each other, only a writer excludes them. The
Sheets API pause is per worker, so only the key or the quota may set it, never one document.

## tests/live/ and tests/load/seed_cache.py — what the network suites tolerate

The live tests assert the `_health.live_violations` invariants: ratios and accounting identities,
never exact counts, so a normal daily edit of a tracker does not fail CI. A fetch failure skips
the tracker, since availability is not the parser's fault; only a parse break fails.
`test_most_trackers_were_reachable` runs after the parametrized fetches and fails when more than
half of them skipped, because a blocked runner must not pass as green. `test_mass_validation.py`
is `live` and `slow`, fetches the ArtistGrid registry inside the test (never at collection time, so
offline runs stay offline) and is for deliberate local sweeps. `test_feed_hosts_curated.py`
exists because the image proxy trusts only the curated seed (plus `LEAKSHEET_EXTRA_SHEET_HOSTS`),
not the third-party feed: a self-hosted tracker the feed lists and the seed does not opens, but
every era cover 403s. The test fails when the feed gains one, so the seed gets reviewed.

`seed_cache.py` stores its synthetic tracker under a `docs.google.com` URL because that passes
the `/sheet` host allowlist, and the cache answers before any fetch. The main tab is repeated into
a few hundred eras so the warm `/sheet` path is measured on a mid-size payload.

## tests/conftest.py — isolation and offline guards

`_isolate_cache` points `fetcher.CACHE_DIR` and the name `covers` imports (image cache) at a
directory from `tmp_path_factory`, not the per-test `tmp_path`: tests that glob their own
`tmp_path` for leftovers must not find the cache inside it. It also resets every process-global
the app keeps between requests, here and only here, because a test that leaves one behind changes
the outcome of whichever test runs next, and it drops `LEAKSHEET_GOOGLE_API_KEY` so a developer's
real key never turns an offline test into an API call. `_no_network` records attempts as well as
refusing them: app code often catches the error and falls back quietly, which would hide the leak.
`_fresh_shared_clients` resets the module-global `httpx.AsyncClient`s before every test:
pytest-asyncio gives each coroutine a fresh event loop, and a client bound to an earlier loop dies
with "Event loop is closed". The workbook fixtures mirror the real base page, which has no
`<table>` but a JS tab listing, so `_discover_gids`, `_discover_named_tabs` and `_prioritize_gids`
run their real paths. Tab names in that listing are JS-escaped, not HTML-escaped: inside a
`<script>` browsers do not decode entities, and Google emits the name raw (`Rare & Lost`).
`workbook_client` drops its client without closing it: the loop is gone by teardown and the
`MockTransport` holds no sockets.

## tests/_health.py — one definition of a healthy parse

Every check derives from the parser's own `ParseMetadata` accounting and the model fields, never
from a re-implemented heuristic, so the live suite and ad-hoc validation share one definition. The
row-accounting identity is delegated to `tests/quality/invariants.py`: a second copy here would
start the divergence again. Thresholds are ratios, never exact counts, so they hold on trackers
that change daily; `LIVE` is looser than `DEFAULT` and runs without the advisory checks (unmapped
columns, empty eras, duplicate era names, fuzzy ratio), so only a parse break fails CI. Synthetic
fixtures run strict. `allow_empty_eras` whitelists eras the source leaves empty. Template
scaffolding eras (`TBA`, `Album Name 4`, `Ongoing`) carry dummy stats blocks, so a faithful parse
has stats and no songs; live checks skip them as starved eras and strict checks still flag them.
A tracker with fewer than 5% of versions linked most likely lost its link column (a "Source"
column read as evidence, a foreign header dropped); links on hosts `/stream` cannot play are a
host gap, not a parse break. The module name starts with an underscore so pytest does not collect it.

## scripts/tools/ — one-off inspection scripts

`diff_trackers.py` prints the detected column mappings for every tracker file and highlights where
they differ (`uv run python scripts/tools/diff_trackers.py`). `verify_live.py` checks live trackers
for era stats against parsed song counts, global stats, and era art URLs. Both `verify_live.py` and
`trackerhub_sweep.py` fetch into a scratch cache: `.cache` is also the accuracy corpus whose
labels pin tab hashes, and a live fetch there would overwrite them.

`trackerhub_sweep.py` classifies a tracker's date cells with `_DATE_CLASSES`, which mirror what
the iOS client parses: `ArtistViewModel` tries `MM/dd/yyyy`, `yyyy-MM-dd`, `MMMM yyyy`, then a bare
four-digit-year regex, and anything else sorts as year-only or zero. `FilterPipeline.parseLeakDate`
uses non-lenient formatters (`Sep`, not `Sept`, no trailing dot, the comma where the format has
one), with a `normalizedDate` retry for month-name variants. The htmlview parse unsets the API key
process-wide, so the `--parity` runs must not overlap, and `harvest_art` swaps `covers.CACHE_DIR`, so
only one may run at a time.

## tests/unit/test_comment_ban.py — no comments, and where a why goes

A comment drifts from the code it describes, and an agent reads a stale one as truth.
So code carries no comments or docstrings: a name, a type or a test says it, and a why
with no other home lives here, keyed `file::symbol`, where a search finds it. What
stays: tool directives without prose (their tools read them), one-line docstrings on
FastAPI routes and public pydantic models (they become the OpenAPI text), and a
`# See docs/decisions.md::<key>` pointer on `POINTER_SPOTS`: code dangerous to
simplify, as in caching, concurrency, SSRF and regex. A pointer must name a heading
here. Swift has the same rule in SwiftLint's
`no_comments` (`MARK:` and `swiftlint:` stay), with no pointers.

## tests/conftest.py — Hypothesis profiles

`dev` (100 examples, the default), Hypothesis's built-in `ci` (picked when `CI` is set) and
`nightly` (2,000). Choose one with `HYPOTHESIS_PROFILE`. The Schemathesis fuzz in
`tests/api/test_schema_fuzz.py` takes its example count from the active profile, so the
`nightly-hardening` CI job deepens it as well.

## parser.py::_MISC_COLUMN_ALIASES — link, availability and date headers

Content tabs read the headers the main tab already knows (`Main Links`, `Availability`,
`Availablity`, `Surface Date`, `Released / Unreleased`, `Streaming?`) plus sic spellings.
A header outside the table drops its whole column silently, so the sweep that found the
gap is `tests/unit/test_column_alias_census.py`: every spelling maps or is listed as ignored.
Content tabs have no `alt_links` field: every link-like column (`Links`, `Sources`, `Main Links`,
`Streaming Links`, `Alt Links`, `Mirror Link`...) is read in sheet order, the first as `links`, the
rest as `alt_links.N`, and `_misc_links` merges them with dedupe (not first-wins).
`_is_availability` keeps an era banner's blurb out of `available`: a value that is long, a URL or
"(" plus a date is never availability. Other short text counts only when it names the vocabulary
or the row has other track data. A banner row with no other data stays a header; a row kept by a
date or length keeps the text in `notes`.
`Status` stays unmapped on content tabs: it names release status as often as availability.

The map is separate so these tabs' quirks (`Media Length`, `Streaming`) never perturb main-tab detection.
Carti's Released tab has both `Rel. Era` and `Rec. Era`: the first in header order (release era) wins.
BPM, Key and Made By / Creator have no `MiscEntry` field and are dropped on purpose.

## parser.py::is_placeholder_name — unknown tracks never group by title

A title is a placeholder once decoration is gone: leading symbols, a trailing `*`, the
surrounding `[]`, an `Artist - ` prefix, or a missing title (`Artist -`). The set is
`_PLACEHOLDER_BASE_NAMES`, any run of `?`, and the `Unknown [X Collaborations]` label form
(one track per row, so two rows with one label stay two songs). Without this test
`Artist - ???` keyed to `artist -` and fused distinct songs. A placeholder gets an empty
`song_key`, or the key of a usable alt title: not a credit (`prod. X`, `engineer. X`), not
itself a placeholder, a key of 3+ characters. The Song is indexed under that real key too, so
`??? (Alt)` and a titled `Alt` row end as one Song in either order, and the titled row names it.
A title made only of symbols (`☤`, `⁉️`) is a real title, not a placeholder: it keys by those symbols with
variation selectors removed (U+200D stays inside a sequence). Known limits: `Title - Unknown` and `Title - TBA` count as
placeholders (the part after the last ` - ` is tested); two placeholders with different artist
prefixes and one alt list are one Song (the alt is the identity).

## models.py::extract_badge — a leading symbol run is decoration

The whole leading run of emoji and other symbols (Unicode So/Sk above U+2000, plus U+FE0F,
U+200D and whitespace) leaves the title and the key, so no new symbol reopens the split from
a bare sibling. 🥈 and 🎖️ are Wanted: the trackers' legends say so. The trailing `*` stays
in the key: a starred title marks a different song with the same title.

## parser.py::_song_title — bracket-only lines are tags

A line under the title made only of bracket tags (`[Song 2]`, `[Freestyle]`,
`[Unfinished] [Jersey Club]`) is more version tags, not an alias; `[Unfinished]` and
`(unfinished)` add the tag `Unfinished` even when the row has another tag. Carti marks a second,
different song with `*` and `[Song 2]`: the `*` stays in the key, so it never merges with
`[Song 1]`. Bracketed text that is no tag (`[Mixed: …]`) stays an alt title.

## parser.py::_join_aliased_songs — "Title (Alias)" joins the song "Alias"

Within one era a song named `Title (Alias)` (also a paren-only name) joins the song whose key
or alt title is `Alias` and whose own name or alt titles include `Title` (an `artist - ` prefix
and a placeholder `???` head are ignored); the paren text moves to the version's `alt_titles`.
Without that, `X (Intro)` would join any generic `Intro` song. Other `X (Y)` names
stay (remixes, live versions): a tag-like or remix-like paren (`Instrumental`, `Nova Remix`)
never counts, and when several different titles share one alias it is a descriptor, so none
joins. The 2026-12 corpus joins 109 songs. A pair whose alias only the paren side records
(`Glass House (Vex)` beside `Vex`) stays split: shared producers could tell it from a generic
`Intro`, as `_join_prefixed_songs` does, but no rule uses them here yet.

## parser.py::_join_prefixed_songs — "artist - title" joins "title"

Owner decision, 2026-12: within one era a song keyed `artist - title` joins the song keyed
`title` only when both exist there and share at least one producer. Features with no bare
twin stay as they are, and groups with different producers stay split (19 in the 2026-11
corpus census, a few of them one song with a typo'd producer). Intra-word hyphens fold to a
space in the key (`sci-fi` = `sci fi`); ` - ` stays the prefix separator. Known limits: a real
title holding ` - ` (`Intro - Part 2` beside `Part 2` with a shared producer) can join; producers
split on `, & ;` only; both sides need producer data, so empty producers never join. A join also
widens the song family the alias checks of `_reconcile_title_misreads` read, which is intended.
A twin a placeholder row opened (`???` with an alt title) is renamed to the joined title, the way
`_add_version_to_era` renames it.

## parser.py::_ZERO_WIDTH — invisible format characters in cell text

`Cell` removes U+200B, U+200C, U+200E, U+200F, U+2060 and U+FEFF from its text, so the
htmlview and the Sheets API paths agree. They split one producer page in two on iOS
(`CreditNames.key` keeps U+200B: about 145 strings, `​starboy` 28 versions vs `starboy` 55).
U+200D stays: it joins emoji (`👩‍👩‍👧`).

## models.py::extract_badge — the AI marker wins a stacked badge

A stacked run such as `⭐🤖 Song` or `🏆🤖 Song` yields `Badge.AI`, not the better-ranked
Special or Grail badge. Owner decision (commit 90bc2a2, pinned by
`test_ai_marker_survives_a_stacked_better_badge`, `test_ai_marker_wins_over_grail_when_stacked`
and the grouped-version test in `test_song_row_edge.py`): an AI version must never look
genuine, and a badge a tracker stacks on top is decoration. Every other stack keeps the
highest-priority badge.

## models.py::_BADGE_PRIORITY — display precedence

`_BADGE_PRIORITY` ranks the badges of a song's versions; the lowest number wins. iOS
`Badge.displayPriority` (`TrackerContent.swift`) repeats the same order, so a change to
one needs the other.

## models.py::EraStats.total — a computed field, not a dict() override

`total` is a `computed_field` because pydantic-core serialises nested models without
calling Python-level overrides: a `dict()` override on `EraStats` would drop it from
every era. "Total Full" (Carti-style) already contains the OG files, unlike plain "Full",
so `og_files` is added only in the latter case. A stated total wins when present.
Discography-style counts (`4 Singles / 7 Album Track(s)`) do not map onto the leak-status
fields, so `release_types` keeps them verbatim as `{label: count}`.

## models.py::dict-overrides — Era and Artist serialise their children by hand

`Era.dict` and `Artist.dict` exclude `sections` / `eras` from the native `model_dump()` and
rebuild them through the children's own `dict()`: the native pass would serialise that
subtree a second time, and does not call the children's overrides. The cached bytes are
the wire bytes (see `models.py — fields kept on the wire with no client reader`).

## models.py::Artist — private cache fields

`_wire` holds the (JSON bytes, ETag) written to the parse cache so the API serves them
without re-serialising. `model_copy` carries it along, so a copy that is then mutated must
not reuse it. `_art_sources`, `_art_candidates`, `_tab_art` and `_art_namespace` carry the
cover slots of one parse to the cover warm in `covers.py`; the namespace is the tracker URL,
or a gid's own tab URL.

## models.py::Era._credit_names — header credit lines

A header credit line (`Collaboration with X`) gives the era no alt name, but a song row
may name the era by that credit, so the parser keeps the names to match rows against.

## models.py::version_sort_key — unrecognised tags

Untagged and unrecognised tags sort after every recognised family, in sheet order.
Inventing an order for them would be worse than leaving the sheet's.

## models.py::linear-regex-guards — scans that must not go quadratic

- `_ARTIST_TRAILING_AND_RE` and `_ARTIST_NOISE_RES` start with `(?<!\s)`, so a long
  whitespace run is scanned once from its first character, not once from every character.
  The noise patterns use `DOTALL` because a `.+$` that stops at a newline rescans the line
  from every start.
- The possessive samples pattern (`Samples Rufus & Chaka Khan's 'Ain't Nobody'`) is
  matched at its own lead-in over a window of `_POSSESSIVE_MAX_CHARS`, so a line of many
  `Samples` leads is not rescanned. Its closing quote must sit on a word boundary so
  apostrophes inside the title survive.
- `_quoted_samples` reads titles lazily with one title of lookahead: materialising every
  later title would make a line of many `Samples` quadratic.

## parser.py::_add_version_to_era — a later version stays in the song's first section

`_add_version_to_era` appends a version to the song with its key wherever that song sits, so a
row the sheet files under a later label (`OG / Uncut Files`, `Features`) joins the song listed
first, in an earlier section. The review corpus holds 2,215 such versions (Ye and Travis most),
nearly all later versions of a song whose first row is in the era's default section. Splitting
the song per section would show one song several times in the era and break the version picker,
so the rule stays. Consequences: a label whose rows are all such versions ends up songless (see
`_consolidate_group_labels`), and `V._sec` of a row is its song's first section, not the label
above it.

A name of pure punctuation has an empty key; it falls back to the exact text rather than lumping every such
row into one song.

## parser.py::_era_header_names — credit lines and paren groups

Lines under an era name in the header cell are alt names, with two exceptions. A line that opens
with `℗`, `©`, `exec. prod`/`executive prod`, `Collaboration with` or `Album by`, or a
parenthesised `(with X)`, is a credit and leaves the displayed `alt_names` (86 values in the review corpus), but stays a
match key (`Era._credit_names`): Young Thug's song rows name `Collaboration with X` in their Era cell, and
without the key they fell to a prefix sibling. Fuzzy era matching ignores a leading credit prefix
(`_CREDIT_PREFIX_RE`), so two eras sharing only `Collaboration with` / `Album by` / `exec. prod.` never match each other. Comma alt names stay one value: clients join `alt_names` for display and matching
already splits commas into fallback keys. A line made only of paren groups, `(A) (B)` or
`(A), (B)`, holds one alt name per group (`paren_groups`), where cutting the outer parens used
to leave `A) (B`. A parenthesised line that is not a clean run of groups keeps the old reading
(outer parens off). `prod.`, `feat.` and `executive produced` lines (about 300 values) leave too, like `exec. prod.`.

## parser.py::_sub_heading_of_current — an era-less header inside the open era

A name-column row with several lines and an empty Era cell opened an era when it sat below a
populated one (an artist's `Paper Moon\n(with …)`, `Night Walk`, `Pine Cabin 4`), leaving an
empty era card while its songs stayed in the era above. The row is a sub-heading when all four
hold: the open era was opened by a header row (an era created from a song's Era cell has no header
to sit under: the `Sub-Era` template tabs name a placeholder there), it has songs, the heading
carries no version tag (`Moon Tape [V2]` heads a sibling era), and the first Era-column value
below it names the open era. It becomes a named section of that era with the row's timeline as
`notes`, and a later label turns it into a group. An era a tracker lists itself with zero songs
(stats `0 Full`, a "cannot be placed" note) is still an era: it comes from a stats header, which
this rule never touches. A header whose rows name a different era (Travis's stub eras) still opens one.
The names compare exactly (case, spacing and punctuation folded; a parenthetical, tag or number is part of the
name): `X (Vol. 2)` under `X (Vol. 1)`, `X` under `X (Deluxe)` and `X (Y)` under `X` are sibling eras, and so is a
bare `Name V2` heading. Only rows naming the open era's exact name, and not the heading's, make a sub-heading.

## parser.py::_is_known_label — an era-cell row that only repeats a label row

A row with an Era cell is a section label when it repeats an era-less single-line label row of the
tab: the same name, the same notes, nothing else on the row (no type, dates, links, quality). Travis
repeats `OG / Uncut Files` with its parenthesised description once without an Era cell and again with
one, and the second form became a song. A row with notes or a type of its own is a song whatever its
name (a first version also let real album tracks and `Demos` rows with notes vanish).

## parser.py::_consolidate_group_labels — fed labels, and the label's notes

A songless non-standard section is a group label, except when rows were filed under it that
only joined songs listed above it (`fed_sections`, recorded in `_SheetWalk._add`): that label has
songs, held in the first section by the rule above, so it is a section and is dropped when empty
like any standard label. Travis's `OG / Uncut Files` grouped `Production`, `Other Media` and the
rest by mistake. A tab-wide list of section names was tried first and cost real groups (a name
that is a section in one era and a group in another). The label's own `notes` (its sub-era
timeline) go to the first section of its group, ahead of that section's own notes: `Section`
has no field for group notes and the wire only grows through existing fields. A label that a
second label replaces before any section follows loses its notes.

## parser.py::_meta_banner — a lone linked cell above the first era

A row of one filled cell with a link, before any era exists, is a notice (kind `info`, the first
link on it), not an era. An artist's `New Lounge - Old Room Closed` became a zero-song era, and
`Want to contribute? …` hit a footer keyword and swallowed every row of its tab (0 eras). A lone
unlinked cell is still the banner only when it says `last updated`, `hover over` or `how to use`.
Nothing above the first era is a footer (`_banner_footer`): a row there holding a footer keyword (one
cell or several, linked or not) becomes notices and the walk goes on, unless a cell reads as stats.

## parser.py::_is_header_contact_line — contact sub-lines of a header cell

A line under a column label made only of contact hosts (a known contact TLD), invite links
(`discord.gg/abc`) and social words (`socials`, `twitter`, `instagram`…), joined by `+ | , & ()`, says where
links live: no notice. `(pillows.su) + socials`, `(pillows.su + socials)`, `pillows.su | instagram` qualify.
Any other word keeps the line a notice, as does a host with a file path. It applies in
`_extract_header_notices` only: `_is_contact_line` stays as it was, so `B.M.W`, `Moon.Tape`, `1.5` are names.

## parser.py::extract_table — lxml only

lxml rejects a `str` that starts with an XML declaration (`<?xml …?>`, which some mirrored
exports carry), so the declaration is stripped first. It raises `ParserError` only for a
document with no elements, which holds no rows. The stdlib `HTMLParser` fallback went: it
disagreed with lxml on malformed markup, and lxml is a hard dependency.

## parser.py::_match_column_alias — prefix matching only on glued text

A prefix alias match fires only when the extra text is glued on (`noteswelcome to the tracker` → notes). After a
space the header is another column: `Project Type` is not Era, `Dates Added` is not Date.

## parser.py::_ALERT_KEYWORDS — pairs are checked from the first X

An `X … Y` alert pair must share a line and is checked from the first `X` only, since a later `X` has less of
the line after it for `Y` to match.

## parser.py::_STAT_PAIR_RE — lookbehind keeps digit runs linear

The pattern counts `<int> <word>` pairs in a cell. Its lookbehind starts each attempt at a digit run's first
digit, so a long run of digits does not retry from every position. `_STATS_LIKE_ERA_RE` does the same.

## parser.py::_transfer_era_metadata — the fuller name wins, unless versions differ

A stub's name replaces the target's when it is longer, except when the two name different versions
(`[V1]` against `[V10]`): then the target keeps its own.

## parser.py::_normalize_unicode — Latin diacritics only

NFKD splits `ë` into `e` plus a combining mark, and only marks on Latin bases are dropped. Marks carry meaning
outside Latin (か/が, и/й), so those scripts keep them.

## parser.py::era_match_key — what the key drops

The key cuts at the first `(` glued to the previous word, drops `[V1]` tags, a trailing `*` (Travis Scott's
features sub-section: `Rodeo*` is `Rodeo`), diacritics and punctuation (`Meet The Woo, Vol. 2` equals
`Meet The Woo Vol 2`, `AT.LONG.LAST.A$AP` equals `AT LONG LAST A$AP`). A name that is only a parenthetical uses
the text inside. `song_match_key` runs the same recipe, except that a title of only symbols is keyed by
them: NFKD would turn `⁉` into `!?`.

## parser.py::_fuzzy_era_match — shared credit prefix and the cache

The `Collaboration with X` / `exec. prod. X` prefix every such era shares names no era, so overlap scoring
ignores it. The two scoring helpers run once per era key for every unmatched row, which is millions of calls
on a big tracker over heavily repeating keys, so they are cached.

Above `_MAX_FUZZY_ERAS` (500) distinct eras only exact names match, because each unmatched row compares
against every era. The largest saved tracker has 88. `_MAX_ALIAS_PIECES` (10) bounds
`_rejoin_split_aliases` in the same way: a real alias was split into at most 4 pieces, and 800 aliases in
one cell took 25 seconds without the limit.

## parser.py::_register_era_keys — comma and slash aliases

An era name with a comma (`Glass Hour, Neon City`) is one alias, not two. Slash parts go to the fallback
dict, so a genuine `Ay Ay` era declared later beats the slash part of `38 Baby / Ay Ay`.

## parser.py::_SheetWalk — flat-era mode and era-column counts

A tab without era header rows takes the Era column as the only era signal, so it is authoritative and the
abbreviated-era heuristic is off (it would collapse the tab into one era). The walk counts how often each
era-column value occurs: a one-character value seen once is a typo (Ye's `x` on a sub-era label), seen
repeatedly it is an era the sheet declares only in cells. An era-less single-line label row repeated with the
same notes is the same label, not new content.

## parser.py::_TagIndex — newest era wins

Pending eras are indexed in era order, so a newer era overwrites an older one for the same tag key. An era
is indexed once a backfilled name gives it keys: an empty key set is never cached, so a rename
by `_backfill_era_name` is seen.

## parser.py::parse_sheet — empty metadata and the row-accounting identity

A tab with no rows returns an empty `ParseMetadata`, not `None`: it zeroes state that nothing was read and
keeps the row-accounting identity true on every path. Unmatched rows log at DEBUG because the walk runs per
candidate tab and `parse_metadata` already carries them.

## parser.py::disambiguate_era_names — names are identity keys

The era name is every client's identity key (iOS `Era.id`, `EraRow.id`, expand state), and SwiftUI keeps only
the first row per duplicate id. Renaming on the server fixes every client at once. A generated `Foo (2)`
skips a real `Foo (2)` seen earlier.

## parser.py::_find_global_stats — content, not column index

Trackers place the four stats cells in different columns because of colspan differences, so cells are
matched by the labels they carry. One cell may hold several stat lines, so a footer row counts parsed fields:
an era header or a note that mentions a total yields at most one.

## parser.py::_trailing_star_rating — scanned from the end

Travis-style trackers fold a fan star rating into the availability cell, with stars separated by spaces or
newlines. The run is found by scanning from the end because an end-anchored regex is quadratic. U+FE0F often
follows `⭐` and would break the run, so selectors are removed first. The compound-availability pattern has no
leading `\s*` for the same reason: the caller strips.

## parser.py::_add_placeholder_version — alt titles bridge renames

Any shared alt title joins the group, so a row listing several alts bridges renames (`???. Bon Iver` later known as
`Time2Time`). The real key comes first, so `??? (Alt)` and a titled `Alt` row end as one song in either order.
A placeholder with no fan-made alt title leaves `song_key` empty: there is no cross-era link.

## parser.py::parse_misc_tab — era banners are not track data

Some era header rows put the era description in the `date`, Full Length or Availability column. A date or
length cell is short and carries a digit (or is a placeholder like `?:??`, `N/A`); an availability is a short
non-URL vocabulary value, so a long blurb, a URL or `(` plus a date reads as the banner. A header row with no image
records `""` in `era_art`, so an API row is worth one htmlview reread.

## parser.py::art-tab-layout — own header detection and carried era

The Art tab has no Name or Links columns, so it gets its own header detection instead of `COLUMN_ALIASES`. It
leaves the era cell blank on an era's continuation rows, so the last seen era carries forward. A tab with no
header row scans the first non-empty text cell instead. The first versioned key filed under a stripped
key wins, so an era spelled without a version tag still resolves.

## scripts/tools/local_trackers.py::parse_file — cp1252 fallback

Some exports arrive cp1252-encoded (smart quotes), so a UTF-8 decode failure retries as cp1252.

## parser.py::parse_artistgrid_csv — sheet ids against domains

`url` is a bare Google Sheets file id for almost every row and a bare domain for the few non-Google trackers
(`franktracker.net`); sheet ids never contain a dot, which tells the two apart. `links_work` is tri-state:
`2` means partially working and reads as unknown, like any value other than `1` and `0`.

## models.py::parse_timeline — open-ended and grouped events

A last line `(Ongoing)` (any case) is an event with date `Ongoing` and an empty `event`, so a
client can show the era as still running; mid-text it stays dropped. A line made only of an
even run of four or more paren groups is split into `(date) (event)` pairs; an odd run keeps
the old reading (the rest is one event). `parse_era_stats` maps `N Partials` and
`N Partials / Cut` like the singular forms.

## evolution.py::link_evolutions — version numbers decide, titles only suggest

A tracker numbers the versions of a song from its first idea to its release, across titles and eras. So
two songs that share a title or an alt title are one song when their numbers do not overlap, and
different songs when they do. On 12 trackers (14,969 songs) this joined none of 349 pairs of different
tracks from one album. Titles alone cannot do that: alt titles often name a song that was merged in later.

A one-sided link (only one song lists the other) must also fill a gap or continue the numbers without leaving one. A wrong
join shows two songs as one, a missed link leaves the song under "Related", so a doubtful link is refused.
For the same reason a note that disowns a song "of the same name" blocks the match. A note that names
another song does not: such notes are often about samples or files.

A song that shares its title but was kept apart gets an id of its own. Without it the app would fall back
to its same-title lookup and join the two again.

Ids have meaning inside one response only. `WIRE_VERSION` did not change, because an added field is
optional to every app and entries already in the cache are replaced at their next refresh.

## evolution.py::_in_order — the leak date never moves a version out of its era

A version without a number is placed by its file date, then its leak date, then its row. Compared with the
version numbers of neighbouring versions, file dates are out of order 2% of the time and leak dates 34%:
early demos often leak last. So the leak date only orders versions inside one era.

`read_date` takes `3/14/20` and `3-14-20` as month first: in 855 cached tabs the second number was above 12
in 2,324 dashed dates and the first number in one. Two digits below 70 are 20xx. A first number above 12
leaves only the year.

## evolution.py::_with_demos_in_song_order — a demo's own number beats its date

"Demo 1" and "Demo 2" have no version number, so dates place them. Trackers often date only some demos,
which put them in an order like 4, 1, 3, 2. The dates still choose the places; the demos of one song fill
those places in their own order.

## evolution.py::MAX_SONGS_PER_TITLE — a title on every row links nothing

Every pair of songs with one title is compared, so a sheet with one title on thousands of rows would cost
millions of comparisons. The most songs that shared a title in 12 trackers was 18. `_NUMBER_RE` reads at
most three digits for a similar reason: `V1-V999999999` must not build a set of a billion numbers. The
highest real number was 395.

## evolution.py::link_tab_entries — a title decides, the era only breaks a tie

Stems, videos, releases, edits and remixes get the evolution number of their song, so the apps can show
them on the song's page. An entry whose title only one song has belongs to that song in any era: on 12
trackers a quarter of all matches sit in another era, mostly because a release or a video is listed under
the final album and its demos under an earlier one. When several songs have the title, the entry needs
the one among them that passed through its era, under any title, or it stays without a song.

The part after "Artist - " always needs the era. It is often a common word such as "Intro", which
matched tracks of other artists. Alt titles do not count, because they often name a different song. An
entry that finds its title but no clear song does not try a looser reading of its name.

Fakes and AI tabs are left out on purpose (owner's decision): a fake on a song's page would look like a
version of it. The rule has its own `try` in `_finalize`, so a failure cannot take the evolutions with it.

A song that stands alone gets a number here when it has several versions, for their order, or when an
entry belongs to it. Its number is its position after the highest evolution, so numbers have gaps.

## models.py::Song.evolution_order — the order is on the song, not on the version

The apps compare whole versions to find the playing track again after a refresh. On the version, one new
leak would shift the order of every later version and none of them would match.

## .gitlab-ci.yml::dependency-audit — one skipped CVE until Pillow 13.1.0

CVE-2026-137940 is a crash in Pillow's `ImageMath` integer division. Every release up to 13.0.0 has it, so no
update clears it, and a job that is always red hides the next real finding. The API never uses `ImageMath`, and
`tests/unit/test_audit_skip.py` fails if that changes. Drop `--ignore-vuln` when Pillow 13.1.0 is locked.

## fetcher.py::_survives_a_full_disk — a full cache disk costs speed, not the answer

The parse is already in memory when the cache write fails, so the request is served and the failure is
logged with the tracker. The wrapper covers all of `_route_gid`, because a read-only disk refuses the unlink
there as well. The server's disk was full for half an hour on 2026-12-19.

## app_logging.py::_OneLineFormatter — a request cannot write its own log line

URLs from requests go into the log. A line break in one would start a line that looks like the API's own,
so control characters are escaped in the message. Tracebacks are added afterwards and keep their lines.
