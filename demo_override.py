"""Show the cause-rule override catching a wrong cause, using real logs and a scripted wrong answer.

    python demo_override.py [--outage OUT-01] [--claim dispatch-matching]

A real model can't be made to get a cause wrong on demand, so this stands in for a model mistake:
it replaces the model call with a scripted answer naming --claim as the cause (by default the
loudest service in the outage), then runs page_outages.page_one(), the same code the command line
and web page use. If the cause rule gives a different service, the page goes to the rule's team
and carries the CHECK note asking a human to look. Nothing calls OpenRouter, and nothing is written to data/pages.csv, because this is not a real
page.
"""
import argparse
import sys
from collections import Counter

import find_causes
import page_outages

LOGS = "data/uber_replayed_outage_error_logs.csv"
TEAM_MAP = "data/team_map.csv"


def loudest_service(rows):
    counts = Counter(r["service"] for r in rows if r["severity"].upper() in ("ERROR", "FATAL"))
    service, count = counts.most_common(1)[0]
    return service, count


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--outage", default="OUT-01")
    parser.add_argument("--claim", help="the wrong cause to script (default: the loudest service)")
    args = parser.parse_args(argv)

    try:
        teams = page_outages.load_team_map(TEAM_MAP)
        outages = page_outages.load_outages(LOGS)
    except page_outages.PagerError as e:
        sys.exit(str(e))
    if args.outage not in outages:
        sys.exit(f"{args.outage} is not in {LOGS}; it has {', '.join(outages)}")
    rows = outages[args.outage]

    loud, loud_count = loudest_service(rows)
    claim = args.claim or loud
    expected = find_causes.rule_pick(rows)
    print(f"DEMO, not a real page: the model's answer is scripted to name {claim}.")
    print(f"Loudest service in {args.outage}: {loud} ({loud_count} ERROR/FATAL lines). "
          f"Cause rule gives: {expected}.\n")

    # Stand in for the model call: same code path as a live run, no network.
    find_causes.ask_model = lambda *a, **k: {"cause_service": claim,
                                             "reason": f"{claim} logged the most errors."}
    record = page_outages.page_one(args.outage, rows, teams, api_key="unused", model="scripted",
                                   emit=lambda page: print(page + "\n"))
    if record["error"]:
        sys.exit(record["error"])
    if record["cause_source"] == "rule_override":
        print(f"Override worked: paged {record['oncall_team']} for {record['cause_service']}, "
              f"not {teams.get(claim, teams[page_outages.FALLBACK])['owning_team']} for {claim}.")
    else:
        print(f"No override: {claim} is what the cause rule gives too, so the page stands.")


if __name__ == "__main__":
    main()
