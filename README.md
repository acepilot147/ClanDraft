# ClanDraft

Two self-contained static pages for browsing clan/player draft data.

- `index.html` - Clan Draft roster roller, plus the Gauntlet: a 30-day scrim/raid calendar simulated against your locked roster.
- `list.html` - Player rankings, sourced from `CombinedLists.csv`.
- `ratings.html` - redirects to the STATS ELO tab of index.html (the data-only ratings used to live here).

Both pages embed their data inline, so no build step or server-side code is required.

## Data generation

`CombinedLists.csv` lives in the repo root and is deployed with the site, so other tools can
fetch the source sheet directly. After editing it, run `node generate.js` to regenerate
the embedded `PLAYERS`/`ROWS` arrays in both pages, then commit the updated HTML. The CSV's
`Leader` column feeds the leadership classes (Elite/Experienced/Good/No Mic/Negative) used by
the Gauntlet; players without a Leader value lead as Raw +0.

## Roblox name history

`node check-roblox-names.js` checks every username in `CombinedLists.csv` against Roblox and prints
the ones carrying alternate handles - accounts with past usernames, and accounts since renamed away
from the name the CSV uses. It also flags when one player's alternate handle is another player's name
in the CSV, which usually means two sets of rows are the same person.

Results land in `RobloxNames.csv`, which doubles as the lookup cache: names already recorded there
are never re-fetched, so routine re-runs only hit the API for names added since the last run, and an
interrupted run resumes where it stopped. Pass `--refresh` to re-check everything, `--max-age 90` to
re-check entries older than 90 days, or `--offline` to re-print the flags with no API calls.

The two endpoints it calls are throttled so differently that each uses its own host. Name history
(one call per username) goes through [RoProxy](https://roproxy.com/), which sustains ~1 call per
10.8s where Roblox's own host manages ~1 per 2 minutes for the same traffic. The batch name-to-id
resolve goes to Roblox directly, because that endpoint is metered by usernames requested and
RoProxy's shared quota rejects 100-name batches outright. `--host <host>` forces a single host for
both.

Both limiters punish haste rather than queueing behind it, so the script paces itself and treats a
429 as a signal to back off rather than poll. The pacing is deliberately tuned: at 9s apart the
history calls sustain indefinitely, but at 6s the limiter stops handing out slots and real
throughput collapses by an order of magnitude. That puts a cold pass over the whole CSV at roughly
two hours, which is the reason results are cached rather than re-fetched - and why it saves progress
continuously and resumes where it left off. Set `DEBUG_HTTP=1` to trace every request and status.

Treat the output as leads, not conclusions, and record confirmed aliases by hand in `ALIASES.md`.

## Visit counts

Each page pings a free anonymous hit counter ([hits.sh](https://hits.sh), no account) on load, keyed by the
deployed host and page name. Open the stats page to read the totals:

- index: <https://hits.sh/clandraft.onrender.com/index/>
- list: <https://hits.sh/clandraft.onrender.com/list/>
- ratings: <https://hits.sh/clandraft.onrender.com/ratings/>

The badge form (`.svg` instead of the trailing `/`) shows the number inline and accepts `?view=today-total`.
Counts are per page load. The previous counter (counterapi.dev v1) was shut down with HTTP 410 in October 2026
and its v2 requires an account and an API key on every request, so the earlier totals were not carried over.

## Deploy on Render

This repo includes a `render.yaml` blueprint for a static site with no build command, publishing the repo root.

1. On [Render](https://dashboard.render.com/), choose **New > Blueprint** and point it at this repo, or
2. Choose **New > Static Site**, set the build command to empty, and the publish directory to `.`.

## Rating source: Hand list or Stats ELO (Draft, Team Builder)

The Draft header has a Hand list / Stats ELO switch and the Team Builder has a source select (Hand list, or Stats ELO for
one era). Both are remembered in the browser; the Tier List always shows the hand list.

- Draft on Stats ELO: one card per player per calendar year with 10+ scored games that year, the rating rounded to a
  whole number and the tier taken from that number, so the Gauntlet maths is unchanged. Leader class, cheater, RCL and
  one-trick flags are carried over from the hand-list entry of the same name. Switching starts a new run.
- Team Builder on Stats ELO: every rated player of the chosen era, to one decimal (rows under 5 scored games are dimmed).
  Switching keeps the picked names and re-rates them; a name the source does not rate stays as unrated and is left out
  of the team power.

The pools are built in the page from the STATS ELO data block, so `python raid_ratings_page.py` refreshes them.

The Tier List and Stats ELO tables render their first 200 rows and load more as the table is scrolled (or from the
button in the last row), so a sort click redraws in about 40 ms whatever the row count. On phones the tabs take their
own row, wide tables scroll inside their shell with the Name column pinned, and the profile and board open full screen.

## Addresses

Each tab has its own path on the site: `/draft`, `/tierlist`, `/teambuilder`, `/statelo`, `/howitworks`. The bare root
opens the Draft. index.html opens the tab named by the last path segment (else by the hash, else the Draft), pushes the
tab's path when a tab is clicked and follows back / forward. A local `file://` copy uses the hash instead
(`index.html#statelo`; the older `#stats` and `#how` still work), and `ratings.html` lands on `/statelo`.

The host serves the page for those five paths through the rewrite routes in `render.yaml` (checked live on 2026-12-04:
each path and its trailing-slash form return the page, an unknown path is a 404). The host matches case exactly, so
`/StatElo` is a 404 even though the page itself would accept it. `stats_detail.js` and `explainer.mp4` are loaded from
the site root, so a tab path cannot misplace them.

## STATS ELO tab (index.html)

The STATS ELO tab on index.html is the data-only rating (raid_score.py over raids.sqlite) plus an event counter. Its eras are each calendar year plus all-years: after a rebuild run `python raid_score.py --label all-years`, then `python raid_score.py --since Y-01-01 --until Y-12-31 --label Y` for every year (the Avian bot defaults to the newest year). The scale is 80 + 6.53 per between-player spread (set so the best single-year rating reads 98.0), capped at 99.
`python raid_ratings_page.py` writes its data: two marked blocks in index.html (`var STATS_ELO = ...; /* /STATS_ELO */`
and `var STATS_META = ...; /* /STATS_META */`, which generate.js leaves alone), `stats_detail.js` (every scored game and
every board, loaded by the tab the first time a profile is opened), `predict_data.json` for the Avian bot, and the
`ratings.html` redirect. Click a row for the player's profile (games on the rating scale, per-map lanes, the game list),
then any game for its full board. Events count every board a player stands on in the era, scored or not, by type
(Defense, Raid, Scrimmage, Defense Training, other); W-L is their record on two-sided boards that carry both scores;
Led counts the events they hosted. There is no screenshot reader on the site; the Avian bot's `!predict` is the only one.

## HOW IT WORKS tab (explainer.mp4)

The film on the HOW IT WORKS tab is rendered from the database by `raid_explain_anim.py` (matplotlib + ffmpeg, H.264):

    python -I raid_explain_anim.py magnetpilot147 --game <game_id> --mode site --out explainer.mp4

(game ids change whenever `build-games` runs; the example is magnetpilot147's Skydock board of 2026-08-21.)

`--mode site` keeps the rating chain (one game, every game, room strength, OVR, how a rating settles over games, the
chain) and leaves out the win-probability and score scenes. It writes `explainer.json` (chapters) beside the film;
`python raid_ratings_page.py` copies that into index.html's `EXPLAINER` block so the tab shows chapter buttons. Re-render
after a rescore if the worked example should match the live numbers.

## New Sol source: #events (channel 1485005321230483638)

Every event screenshot, wins and losses, no text. Export + download with `sources/discord_fetch.py` (a_cemaster's own
token, read-only), then `python -I raid_db.py import-discord-manifest --source sol_events --manifest
sources/sol_events/images/manifest.csv --channel 1485005321230483638 --map board --result ""` (the board layout decides
the map; hardpoint boards are Warehouse; no result is assumed), then `python -I raid_transcribe.py --source sol_events`,
`python -I raid_db.py build-games`, the two scoring runs and `python raid_ratings_page.py`. The post author is recorded
as the event host (games.leader); Discord names that are not Roblox names resolve through DiscordHosts.csv.
