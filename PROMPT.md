# Prompts used to build the outage pager

`page_outages.py` was built by Claude Code from the two prompts below, quoted word for word. The
first is the main build prompt. The second was added to it to time each page and save it to
`data/pages.csv`.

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
