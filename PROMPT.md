# Prompts used to build the outage pager

Every prompt below is quoted word for word.

- **Command-line pager** (`page_outages.py`): the build prompt and its timing addition.
- **Web page** (`web_pager.py`): the build prompt and its "start and open" addition. The same
  session also made the `page_one()` refactor, the seven-field page, the 45-second deadline and the
  removal of the hardcoded model that the web prompt asks for.
- **Team map**: the instruction that replaced `data/team_map.csv` with the review brief's
  reference map.

A screenshot of a real OUT-01 run on the web page is in `data/OUT-01_page.png`.

# Command-line pager (page_outages.py)

## Build prompt

```
In ~/uber-root-cause-pager, build page_outages.py: an outage pager that prints one page per outage
to the terminal. It must reuse the existing code by importing it, not copying it or shelling out.
Work on a new branch off cause-finder (call it outage-pager). Standard library only.

Existing pieces to import:
- summarize.py: read_rows(path) and summarize(rows, outage_id) give per-service error_count,
  first/last error time and top_error_code. These count ERROR and FATAL only.
- find_causes.py: load_env, read_outages, outage_city, rule_pick and ask_model. ask_model sends an
  outage's log lines to the free OpenRouter model in .env and returns {cause_service, reason}.
  rule_pick applies the cause rule locally: follow upstream_service back to a service with no
  upstream, count WARN/ERROR/FATAL as failure, and take the earliest-failing root.
- data/team_map.csv: columns service, oncall_team, contact. A row with service "*" is the fallback
  for any service not listed.

Behaviour:
1. Usage: python page_outages.py [logs_csv] [--team-map data/team_map.csv] [--picks data/cause_picks.csv]
   The logs file defaults to data/uber_replayed_outage_error_logs.csv.
1. Cause for each outage: by default, call ask_model and rule_pick. With --picks, read the cause and
   reason from that CSV instead and make no API calls, but still run rule_pick.
1. If the model's (or picks file's) cause differs from rule_pick, don't silently pick one. Page the
   rule_pick service's team, and add a line saying the model said X and a human should check.
1. Look up the cause service in the team map. If it isn't there, use the "*" row and say so on the
   page. If the map has no "*" row or has blank cells, stop with a clear error.
1. Each page should print: outage id, city, cause service, on-call team, contact, the one-line
   reason, the cause service's first failure time counting WARN, and its ERROR/FATAL count and top
   error code from summarize. Keep it short enough to read on a phone.
1. Only print. Don't send anything to Slack, a pager or any other service. The contacts in the team
   map are made up.
1. Never print, log or hardcode OPENROUTER_API_KEY. Read it only through find_causes.load_env or
   the environment.
1. If an outage can't be paged (the model call fails and there's no picks row), print an error for
   that outage, carry on with the rest, and exit non-zero at the end.

If find_causes.py needs a small refactor to expose something (for example each service's first
failure time), keep its command-line behaviour and data/cause_picks.csv output the same.

Testing, all offline with no real API calls:
- --picks with the current data should give one page for OUT-01: maps-geocode, Maps Platform,
  #oncall-maps-platform, first failure 2026-08-17T17:52:04.
- A stubbed ask_model that returns dispatch-matching should trigger the "human should check" line
  and page Maps Platform.
- A team map without maps-geocode should fall back to the "*" row. A map with a blank cell, or
  with no "*" row, should stop with an error.
- A failed model call should skip that outage and exit non-zero.
Then do one real run without --picks and show me the output.

Add a short README section. Commit on outage-pager and show me the diff, but don't push or open a PR
until I say so.
```

## Timing addition

```
1. Time each outage and save that time with its page.
- Use time.perf_counter(). Start the clock for an outage once its log rows are loaded (after
     read_outages returns), and stop it right after that outage's page is printed. Everything in
     between counts: summarize, rule_pick, the ask_model call with any retries and backoff waits,
     the team lookup and the printing.
- Time the shared file load separately, once per run, and don't add it to each outage.
- Append one row per page to data/pages.csv with these columns: run_at (ISO time), outage_id,
     city, cause_service, oncall_team, contact, cause_source (model, picks or rule_override),
     elapsed_ms, model (blank with --picks), and page_text (the exact page as printed, newlines
     kept). Write that file and nothing else. Still send nothing anywhere.
- An outage that couldn't be paged still gets a row: elapsed_ms set, page_text empty, plus an
     error column.
- Don't print the time on the page itself, since the clock stops after printing. Print one
     summary line at the end: load time, plus elapsed_ms for each outage.
```

# Web page (web_pager.py)

## Build prompt

```
In ~/uber-root-cause-pager, build web_pager.py: a local web page for running the outage pager
live at a review. Work on a new branch off main called web-pager. Standard library only
(http.server, html, json); no Flask, no JavaScript frameworks, no CDN files. The reviewer clones
the repo fresh onto a different laptop, so nothing may depend on files outside the repo.

Read page_outages.py, find_causes.py, summarize.py and data/team_map.csv first.

The web page must call the same pager code, not a copy of it:
- Refactor page_outages.py so one outage can be paged by a function, for example
  page_one(outage_id, logs_path, team_map_path) -> dict holding the page fields, page text,
  elapsed_ms and error. page_outages.main() and web_pager.py must both call it. Keep the
  command line working, and add --outage OUT-0X to page just one outage.
- web_pager.py only handles HTTP and HTML. All routing, cause and team logic stays in
  page_outages.py and find_causes.py.

The page:
1. python web_pager.py serves http://127.0.0.1:8000 (bind to 127.0.0.1 only; --port to change it).
2. It shows a dropdown of every outage_id in the logs file (read from the file, not hardcoded), in
   file order, plus one Run button. The reviewer picks the outage, not the presenter.
3. Clicking Run pages only the chosen outage, with a fresh model call every time. No caching, no
   saved results, no reading data/pages.csv or data/cause_picks.csv to answer faster.
4. While a run is in progress, disable the Run button and show "Running OUT-0X…". A double click
   or a second request must never produce a second page for the same run. On the server, allow
   one run at a time.
5. When it finishes, show exactly these seven fields, labelled with exactly these names:
   outage_id, city, causing_service, owning_team, on_call_contact, first_error_timestamp,
   error_count. Below them, show the one-line reason, any "human should check" or
   "unmapped service" note, and elapsed_ms. Never show raw log lines.
6. HTML-escape everything that came from the model or the logs.
7. Any failure (model timeout, bad answer, HTTP error) must show a readable message on the page,
   never a stack trace or a blank page, and the server must keep running.
8. Append each run to data/pages.csv exactly as the command line does.

Time budget (the reviewer stopwatches from clicking Run until the page is visible, and each
outage must finish in under 60 seconds):
- Give find_causes.ask_model one overall deadline of 45 seconds, covering every retry and
  backoff wait, with each request's timeout cut to fit what remains. Expose it as a setting
  (PAGER_DEADLINE_SECONDS, default 45). Don't sleep past the deadline.

Key and model:
- The API key comes only from the OPENROUTER_API_KEY environment variable (a local .env may
  still be read, as now). Never put the key in HTML, logs, responses or any committed file.
- The model id comes only from the OPENROUTER_MODEL setting. Remove the hardcoded
  DEFAULT_MODEL fallback in find_causes.py. If OPENROUTER_MODEL is missing or doesn't end in
  ":free", the page shows that error instead of running.

Testing, offline with ask_model stubbed and no real API calls:
- Start the server on a free port and POST a run for OUT-01: the response has all seven fields
  filled, and data/pages.csv gains exactly one row.
- Two simultaneous requests: only one runs, and the other gets a "busy" message, not a second
  page.
- A stub that sleeps past the deadline: the page shows a timeout message within the budget, and
  the server keeps serving.
- A stub whose reason contains <script>: it shows as text.
- A missing OPENROUTER_MODEL: a clear error on the page, no crash.
- page_outages.py --outage OUT-01 still works from the command line.
Then do one real run through the web page for OUT-01 and show me the timing.

Add a README section for a fresh clone: create the venv, pip install -r requirements.txt, export
OPENROUTER_API_KEY and OPENROUTER_MODEL, run python web_pager.py, open the URL. Commit on
web-pager and show me the diff. Don't push or open a PR until I say so.
```

## Start-and-open addition

```
To start and open it:
- python web_pager.py prints "Serving on http://127.0.0.1:<port>" once it is ready, and nothing
  else is needed to start it.
- Before serving, check OPENROUTER_API_KEY and OPENROUTER_MODEL (environment or .env), and that the
  model ends in ":free". If anything is missing or wrong, print a one-line error naming the setting
  and exit non-zero. Never print the key.
- If the port is in use, print a one-line error suggesting --port and exit. No stack trace.
- Add GET /health returning "ok".
- Add .claude/launch.json with a configuration named "web-pager" that runs python3 web_pager.py on
  port 8000. Put no key or other secret in it.
- In your final message, tell me the exact start command, the URL, how to stop it, and the
  output of one real start plus a /health check.
```

# Team map (data/team_map.csv)

```
Open the brief I sent earlier and copy that table into your team map file.
```
