# uber-root-cause-pager
Root cause pager: routes one page to the team whose service failed first (Zero DevOps scenario)

## Setup
python3 -m venv .venv && source .venv/bin/activate

## Summarise an outage
python summarize.py data/uber_replayed_outage_error_logs.csv --outage OUT-01

Writes `data/OUT-01_error_summary.csv`: one row per service with outage_id, city, service,
error_count, first_error_timestamp, last_error_timestamp, top_error_code (most frequent; ties go
to the alphabetically first) and upstream_services (distinct, `;`-separated, empty if none),
ordered by first_error_timestamp. Only ERROR and FATAL rows count (added together); WARN and
INFO rows are ignored even when they carry an error code.

Ordered by first error time so the service that failed first sits at the top, not the noisiest victim.

## Find each outage's cause
python find_causes.py data/uber_replayed_outage_error_logs.csv

Sends each outage's log lines to the free OpenRouter model named by the `OPENROUTER_MODEL` setting
(environment variable or `.env`; the id must end in `:free`, and there is no built-in default), using
the key in `OPENROUTER_API_KEY`. Each model call, retries included, must finish within
`PAGER_DEADLINE_SECONDS` (default 45). Writes `data/cause_picks.csv`:
outage_id, city, cause_service and a one-line reason. Cause rule: the earliest failing upstream
service beats the loudest one. Follow upstream_service back to a service with no upstream, and
count early WARN lines as failure. The script also applies the rule itself and warns if the
model disagrees.

## Page each outage's on-call team
python page_outages.py data/uber_replayed_outage_error_logs.csv [--outage OUT-01]

For each outage, gets the cause from the free model (or from a cause picks file with `--picks`), checks
it against the cause rule, looks up the team in `data/team_map.csv` (service `*` is the fallback for
unknown services) and prints a page with seven fields: outage_id, city, causing_service, owning_team,
on_call_contact, first_error_timestamp and error_count. The last two come from the causing service's
ERROR and FATAL lines. If the model's cause differs from the rule, the rule's
service is paged and the page asks a human to check. Nothing is sent anywhere. Each page is appended
to `data/pages.csv` with `elapsed_ms`: the time from loaded logs to printed page, model call included.

## Prompts and saved pages
`PROMPT.md` quotes, word for word, the prompts Claude Code was given to build `page_outages.py`.
`data/pages.csv` holds six real pager runs with `meta/muse-ember-1.1:free` and the reference team map,
one row per outage per run, with the model used and `elapsed_ms` (6.5 to 7.9 seconds, all under 60).
Every row pages Maps & ETA, Mei Chen. Earlier rows made with the old placeholder team map were replaced
when the map changed; they remain in git history.
The logs file only holds outage OUT-01, so `data/pages.csv` has OUT-01 rows only, one per run, each with that run's `elapsed_ms`.

## Web page
From a fresh clone (Python 3.11; standard library only, so requirements.txt installs nothing):

    python3 -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    export OPENROUTER_API_KEY=...            # your own key; never commit it
    export OPENROUTER_MODEL=meta/muse-ember-1.1:free   # any free model id ending in :free
    python web_pager.py                      # prints: Serving on http://127.0.0.1:8000

Open http://127.0.0.1:8000, pick an outage and click Run. Each Run calls `page_outages.page_one()`,
the same code as the command line, with a fresh model call; nothing is cached. The page shows the
seven fields, the reason, any note, and the time from click to visible page. Each run is appended to
`data/pages.csv`. One run at a time; `GET /health` answers `ok`. Stop it with Ctrl+C. If the port is
taken, use `--port`. The server refuses to start, with a one-line reason, if the key or model
setting is missing. In Claude Code, `.claude/launch.json` starts it as `web-pager`.

`data/OUT-01_page.png` is a screenshot of a real OUT-01 run on this page (7,047 ms from click to
visible page). `PROMPT.md` quotes the prompts the page was built from.

## Rule override demo
python demo_override.py [--outage OUT-01] [--claim dispatch-matching]

Shows the cause-rule override catching a wrong cause. A real model can't be made to get a cause wrong
on demand, so this replaces the model call with a scripted answer, by default naming the loudest
service (`dispatch-matching` in OUT-01, 46 ERROR/FATAL lines), and runs the same `page_one()` code as
the command line and web page on the real logs. The page goes to the rule's team (Maps & ETA for
`maps-geocode`) with a `CHECK: the model said dispatch-matching, but the cause rule gives
maps-geocode` note. It calls no model and writes nothing to `data/pages.csv`.
