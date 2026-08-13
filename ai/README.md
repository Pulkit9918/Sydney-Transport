# AI layer

Two separate things live here, and they use the model very differently.

## 1. Network briefing (`briefing_prompt.md`)

Served live by `backend/briefing.js`. The function computes aggregate statistics
from the current feed — vehicle counts, active routes, bunching pairs, share of
stationary vehicles — and sends *only those numbers* to the model. The raw feed
never goes to the API.

The prompt's job is mostly restraint. A language model handed transit statistics
will happily invent congestion, roadworks and delays it cannot possibly know
about, so most of the prompt is a list of things not to say. The rule that does
the heavy lifting is "never explain why".

If `ANTHROPIC_API_KEY` is absent, or the API call fails, the endpoint falls back
to a rule-based sentence. A visitor should never see an empty panel because an
optional service is down.

## 2. Natural-language querying (`ask.py`)

Claude writes DuckDB SQL against the warehouse; DuckDB runs it.

The model is not trusted. Generated SQL is validated before execution: single
statement, must begin with SELECT or WITH, must reference the `positions` view,
and must not contain any write, attach or file-reading keyword. The view is
created inside a throwaway in-memory connection, so `positions` is the entire
surface area the query can reach.

That validation is the actual engineering here. A prompt asking for read-only
SQL will usually produce read-only SQL, and "usually" is not a security
boundary.

## What this deliberately is not

There is no delay-prediction model yet. Training one needs weeks of collected
history and a real backtest against the published timetable, which is the next
milestone rather than something to fake with two hours of data.