# Sydney, moving

A live map of Sydney's public transport fleet, built on the Transport for NSW
GTFS-Realtime feed, with a data pipeline behind it and a language model writing
the network briefing.

**Live:** _add your Netlify URL here_

![Screenshot](docs/screenshot.png)

## What it does

Every fifteen seconds the site reads the current position of every reporting
vehicle in the network and draws it, pointed in its direction of travel. A panel
shows the fleet count, how stale the upstream feed is, and a two-sentence
briefing generated from live aggregates.

Separately, a collector archives the same feed continuously. Those archives are
rebuilt into a queryable warehouse that you can ask questions of in English.

## The four folders

| Folder | What lives there |
|---|---|
| `frontend/` | Single-page map. MapLibre GL, no framework, no build step. |
| `backend/` | Two Netlify functions. Decode the protobuf feed, keep the API key server-side, cache at the edge. |
| `data/` | Collector, transform, and quality suite. Raw protobuf in, partitioned Parquet out. |
| `ai/` | The briefing prompt, and a natural-language query tool over the warehouse. |

## Decisions worth explaining

**The raw layer is immutable.** `collect.py` writes the exact bytes the API
returned and never touches them again. Every table is rebuilt from those files,
so a bug in the transform costs a rerun rather than lost history. Real-time
feeds cannot be backfilled — data you did not capture is gone.

**The transform is idempotent.** `build.py` skips snapshots it has already
built. Running it twice produces exactly the same warehouse as running it once,
which is what makes it safe to schedule and safe to interrupt.

**Feed health is shown, not hidden.** The panel displays how far behind the
upstream feed is, and turns amber then red as it ages. A dashboard that looks
identical whether or not its data source is alive is worse than no dashboard.

**The language model is not trusted.** `ai/ask.py` validates generated SQL
before executing it: single statement, read-only, and restricted to one view in
a throwaway in-memory connection.

**The AI degrades gracefully.** No API key, or a failed call, falls back to a
rule-based sentence.

## What this is not, yet

There is no delay-prediction model. Doing it honestly needs weeks of collected
history and a backtest against the published timetable — which is the natural
next milestone.

## Data

Vehicle position data © Transport for NSW, used under the
[Open Data Hub](https://opendata.transport.nsw.gov.au/) terms. Basemap tiles
© CARTO and OpenStreetMap contributors.