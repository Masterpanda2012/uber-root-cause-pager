"""Print one page per outage to the on-call team of its cause service, and save each timed page.

For each outage this finds the cause (from the free OpenRouter model via find_causes, or from a
cause picks file with --picks), checks it against the cause rule, looks up the cause service's
team in the team map, and prints a short page with seven fields: outage_id, city,
causing_service, owning_team, on_call_contact, first_error_timestamp and error_count (both from
the causing service's ERROR and FATAL lines). Nothing is sent anywhere: the only file written is
the pages log (data/pages.csv by default), which gets one row per page with the page text and how
long it took, in milliseconds, from loaded logs to printed page, model call included.

page_one() pages a single outage. The command line and web_pager.py both call it.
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
TEAM_FIELDS = ["service", "owning_team", "on_call_contact"]
PAGE_FIELD_NAMES = [
    "outage_id", "city", "causing_service", "owning_team", "on_call_contact",
    "first_error_timestamp", "error_count",
]
PAGE_FIELDS = [
    "run_at", "outage_id", "city", "cause_service", "oncall_team", "contact",
    "cause_source", "elapsed_ms", "model", "page_text", "error",
]


class PagerError(Exception):
    """A problem that stops paging, such as a bad team map, with a message for people."""


def load_team_map(path):
    """Return {service: row}; raise PagerError on missing columns, blanks, duplicates or no '*' row."""
    try:
        f = open(path, newline="", encoding="utf-8-sig")
    except OSError as e:
        raise PagerError(f"cannot read team map {path}: {e.strerror}")
    with f:
        reader = csv.DictReader(f)
        missing = set(TEAM_FIELDS) - set(reader.fieldnames or [])
        if missing:
            raise PagerError(f"team map {path} is missing column(s): {', '.join(sorted(missing))}")
        teams = {}
        for line_no, row in enumerate(reader, start=2):
            row = {k: (row.get(k) or "").strip() for k in TEAM_FIELDS}
            blank = [k for k, v in row.items() if not v]
            if blank:
                raise PagerError(f"team map {path} line {line_no} has blank {', '.join(blank)}")
            if row["service"] in teams:
                raise PagerError(f"team map {path} lists {row['service']} twice")
            teams[row["service"]] = row
    if FALLBACK not in teams:
        raise PagerError(f"team map {path} has no fallback row (service '{FALLBACK}') for unknown services")
    return teams


def load_outages(path):
    """Return {outage_id: rows}; raise PagerError if the logs file cannot be read."""
    try:
        return find_causes.read_outages(path)
    except OSError as e:
        raise PagerError(f"cannot read logs file {path}: {e.strerror}")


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


def error_evidence(outage_id, rows, service):
    """(first_error_timestamp, error_count) from the service's ERROR and FATAL lines in this outage."""
    stats = next((s for s in summarize.summarize(rows, outage_id) if s["service"] == service), None)
    if stats is None:
        return "none (no ERROR or FATAL lines)", 0
    return stats["first_error_timestamp"], stats["error_count"]


def render_page(fields, reason, notes):
    lines = [f"{name}: {fields[name]}" for name in PAGE_FIELD_NAMES]
    lines.append(f"reason: {reason}")
    lines += [f"note: {n}" for n in notes if n]
    return "\n".join(lines)


def page_one(outage_id, rows, teams, picks=None, api_key=None, model="", emit=None, run_at=None):
    """Page one outage whose log rows are already loaded, and return its record.

    The clock starts here and stops right after emit(page_text) returns, so the time covers
    the cause decision (model call included), the team lookup and showing the page. The
    record holds the pages-log columns plus "fields" (the seven page fields), "reason" and
    "notes". On failure, "error" is set, "page_text" is empty and nothing is emitted.
    """
    start = time.perf_counter()
    record = {
        "run_at": run_at or datetime.now().astimezone().isoformat(timespec="seconds"),
        "outage_id": outage_id, "model": model, "error": "", "page_text": "",
    }
    try:
        city = find_causes.outage_city(rows)
        record["city"] = city
        cause, reason, source, check_note = decide_cause(outage_id, rows, picks, api_key, model)
    except (RuntimeError, ValueError) as e:
        record.update(elapsed_ms=round((time.perf_counter() - start) * 1000), error=str(e))
        return record

    team = teams.get(cause)
    team_note = "" if team else f"Unmapped service: {cause} is not in the team map; routed to the fallback team."
    team = team or teams[FALLBACK]
    first_error, error_count = error_evidence(outage_id, rows, cause)
    fields = {
        "outage_id": outage_id, "city": city, "causing_service": cause,
        "owning_team": team["owning_team"], "on_call_contact": team["on_call_contact"],
        "first_error_timestamp": first_error, "error_count": error_count,
    }
    notes = [n for n in (team_note, check_note) if n]
    page = render_page(fields, reason, notes)
    if emit:
        emit(page)
    record.update(
        cause_service=cause, oncall_team=team["owning_team"], contact=team["on_call_contact"],
        cause_source=source, elapsed_ms=round((time.perf_counter() - start) * 1000),
        page_text=page, fields=fields, reason=reason, notes=notes,
    )
    return record


def append_pages(path, records):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists() or path.stat().st_size == 0
    with open(path, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=PAGE_FIELDS, extrasaction="ignore", lineterminator="\n")
        if new_file:
            writer.writeheader()
        writer.writerows(records)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("csv_path", nargs="?", default="data/uber_replayed_outage_error_logs.csv")
    parser.add_argument("--outage", help="page only this outage_id, e.g. OUT-01")
    parser.add_argument("--team-map", default="data/team_map.csv")
    parser.add_argument("--picks", nargs="?", const="data/cause_picks.csv", default=None,
                        help="read causes from this cause picks CSV instead of calling the model")
    parser.add_argument("--pages", default="data/pages.csv", help="pages log CSV to append to")
    parser.add_argument("--env", default=".env", help="file holding OPENROUTER_API_KEY")
    args = parser.parse_args(argv)

    try:
        teams = load_team_map(args.team_map)
    except PagerError as e:
        sys.exit(str(e))
    picks = load_picks(args.picks) if args.picks else None
    api_key, model = (None, "") if picks is not None else find_causes.model_settings(args.env)

    load_start = time.perf_counter()
    try:
        outages = load_outages(args.csv_path)
    except PagerError as e:
        sys.exit(str(e))
    load_ms = round((time.perf_counter() - load_start) * 1000)
    if args.outage:
        if args.outage not in outages:
            sys.exit(f"{args.outage} is not in {args.csv_path}; it has {', '.join(outages)}")
        outages = {args.outage: outages[args.outage]}

    run_at = datetime.now().astimezone().isoformat(timespec="seconds")
    emit = lambda page: print(page + "\n", flush=True)  # noqa: E731
    records = []
    for outage_id, rows in outages.items():
        record = page_one(outage_id, rows, teams, picks, api_key, model, emit=emit, run_at=run_at)
        if record["error"]:
            print(f"{outage_id}: NOT PAGED, {record['error']}\n", file=sys.stderr, flush=True)
        records.append(record)

    append_pages(args.pages, records)
    times = ", ".join(f"{r['outage_id']} {r['elapsed_ms']} ms" for r in records)
    print(f"loaded logs in {load_ms} ms; {times}; saved {len(records)} row(s) to {args.pages}")
    failures = sum(1 for r in records if r["error"])
    if failures:
        sys.exit(f"{failures} outage(s) were not paged")


if __name__ == "__main__":
    main()
