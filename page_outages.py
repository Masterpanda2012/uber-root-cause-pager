"""Print one page per outage to the on-call team of its cause service, and save each timed page.

For each outage this finds the cause (from the free OpenRouter model via find_causes, or from a
cause picks file with --picks), checks it against the cause rule, looks up the cause service's
team in the team map, and prints a short page. Nothing is sent anywhere: the only file written is
the pages log (data/pages.csv by default), which gets one row per outage with the page text and
how long it took, in milliseconds, from loaded logs to printed page, model call included.
"""
import argparse
import csv
import sys
import time
from datetime import datetime
from pathlib import Path

import find_causes
import summarize

FALLBACK = "*"
TEAM_FIELDS = ["service", "oncall_team", "contact"]
PAGE_FIELDS = [
    "run_at", "outage_id", "city", "cause_service", "oncall_team", "contact",
    "cause_source", "elapsed_ms", "model", "page_text", "error",
]


def load_team_map(path):
    """Return {service: row}; stop on missing columns, blank cells, duplicates or no '*' row."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = set(TEAM_FIELDS) - set(reader.fieldnames or [])
        if missing:
            sys.exit(f"team map {path} is missing column(s): {', '.join(sorted(missing))}")
        teams = {}
        for line_no, row in enumerate(reader, start=2):
            row = {k: (row.get(k) or "").strip() for k in TEAM_FIELDS}
            blank = [k for k, v in row.items() if not v]
            if blank:
                sys.exit(f"team map {path} line {line_no} has blank {', '.join(blank)}")
            if row["service"] in teams:
                sys.exit(f"team map {path} lists {row['service']} twice")
            teams[row["service"]] = row
    if FALLBACK not in teams:
        sys.exit(f"team map {path} has no fallback row (service '{FALLBACK}') for unknown services")
    return teams


def load_picks(path):
    """Return {outage_id: {"cause_service", "reason"}} from a cause picks CSV."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        return {
            row["outage_id"].strip(): {
                "cause_service": row["cause_service"].strip(),
                "reason": " ".join(row["reason"].split()),
            }
            for row in csv.DictReader(f)
        }


def decide_cause(outage_id, rows, picks, api_key, model):
    """Return (cause_service, reason, cause_source, check_note). Raises RuntimeError if no cause."""
    if picks is not None:
        if outage_id not in picks:
            raise RuntimeError(f"{outage_id}: no row in the cause picks file")
        answer, source = picks[outage_id], "picks"
    else:
        answer = find_causes.ask_model(api_key, model, outage_id, find_causes.outage_city(rows), rows)
        source = "model"

    expected = find_causes.rule_pick(rows)
    if expected is None or answer["cause_service"] == expected:
        note = "" if expected else "Rule check found no failing root service; using the answer as given."
        return answer["cause_service"], answer["reason"], source, note

    ts, severity = find_causes.first_failures(rows)[expected]
    reason = f"{expected} has no upstream service and failed first, at {ts} ({severity})."
    note = (f"CHECK: the {source} said {answer['cause_service']}, but the cause rule gives {expected}. "
            f"Paging {expected}'s team. A human should check.")
    return expected, reason, "rule_override", note


def render_page(outage_id, city, cause, reason, team, team_note, check_note, rows):
    ts, severity = find_causes.first_failures(rows).get(cause, ("none", ""))
    stats = next((s for s in summarize.summarize(rows, outage_id) if s["service"] == cause), None)
    errors = (f"{stats['error_count']} ERROR/FATAL, top {stats['top_error_code'] or 'no code'}"
              if stats else "0 ERROR/FATAL")
    lines = [
        f"PAGE {outage_id} {city}",
        f"To:    {team['oncall_team']} ({team['contact']})",
        f"Cause: {cause}",
        f"Why:   {reason}",
        f"First failure: {ts}{f' ({severity})' if severity else ''}",
        f"Errors: {errors}",
    ]
    lines += [n for n in (team_note, check_note) if n]
    return "\n".join(lines)


def append_pages(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists() or path.stat().st_size == 0
    with open(path, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=PAGE_FIELDS, lineterminator="\n")
        if new_file:
            writer.writeheader()
        writer.writerows(records)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("csv_path", nargs="?", default="data/uber_replayed_outage_error_logs.csv")
    parser.add_argument("--team-map", default="data/team_map.csv")
    parser.add_argument("--picks", nargs="?", const="data/cause_picks.csv", default=None,
                        help="read causes from this cause picks CSV instead of calling the model")
    parser.add_argument("--pages", default="data/pages.csv", help="pages log CSV to append to")
    parser.add_argument("--env", default=".env", help="file holding OPENROUTER_API_KEY")
    args = parser.parse_args(argv)

    teams = load_team_map(args.team_map)
    picks = load_picks(args.picks) if args.picks else None
    api_key, model = (None, "") if picks is not None else find_causes.model_settings(args.env)

    load_start = time.perf_counter()
    outages = find_causes.read_outages(args.csv_path)
    load_ms = round((time.perf_counter() - load_start) * 1000)

    run_at = datetime.now().astimezone().isoformat(timespec="seconds")
    records, failures = [], 0
    for outage_id, rows in outages.items():
        start = time.perf_counter()
        city = find_causes.outage_city(rows)
        record = {"run_at": run_at, "outage_id": outage_id, "city": city, "model": model}
        try:
            cause, reason, source, check_note = decide_cause(outage_id, rows, picks, api_key, model)
        except RuntimeError as e:
            print(f"PAGE {outage_id} {city}: NOT SENT, {e}\n", file=sys.stderr, flush=True)
            record.update(elapsed_ms=round((time.perf_counter() - start) * 1000), error=str(e))
            records.append(record)
            failures += 1
            continue
        team = teams.get(cause)
        team_note = "" if team else f"No team map row for {cause}; using the fallback team."
        team = team or teams[FALLBACK]
        page = render_page(outage_id, city, cause, reason, team, team_note, check_note, rows)
        print(page + "\n", flush=True)
        elapsed_ms = round((time.perf_counter() - start) * 1000)
        record.update(cause_service=cause, oncall_team=team["oncall_team"], contact=team["contact"],
                      cause_source=source, elapsed_ms=elapsed_ms, page_text=page)
        records.append(record)

    append_pages(Path(args.pages), records)
    times = ", ".join(f"{r['outage_id']} {r['elapsed_ms']} ms" for r in records)
    print(f"loaded logs in {load_ms} ms; {times}; saved {len(records)} row(s) to {args.pages}")
    if failures:
        sys.exit(f"{failures} outage(s) were not paged")


if __name__ == "__main__":
    main()
