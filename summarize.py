"""Summarise an outage's error log CSV: one row per service, ordered by first error.

Only rows with severity ERROR or FATAL count. WARN and INFO rows are ignored,
even when they carry an error_code. Rows are grouped by (outage_id, service);
ERROR and FATAL rows add up to a single error_count.
"""
import argparse
import csv
import sys
from datetime import datetime
from pathlib import Path

ERROR_SEVERITIES = {"ERROR", "FATAL"}
SUMMARY_FIELDS = ["outage_id", "city", "service", "error_count", "first_error_timestamp"]


def read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def is_error(row):
    return row["severity"].strip().upper() in ERROR_SEVERITIES


def summarize(rows, outage_id=None):
    """Return one dict per (outage_id, service), earliest first error first."""
    groups = {}
    for row in rows:
        if outage_id is not None and row["outage_id"].strip() != outage_id:
            continue
        if not is_error(row):
            continue
        key = (row["outage_id"].strip(), row["service"].strip())
        city = row["city"].strip()
        ts = datetime.fromisoformat(row["timestamp"].strip())
        group = groups.get(key)
        if group is None:
            groups[key] = {"city": city, "error_count": 1, "first": ts}
            continue
        if group["city"] != city:
            raise ValueError(f"{key[0]} {key[1]} has error rows in both {group['city']} and {city}")
        group["error_count"] += 1
        group["first"] = min(group["first"], ts)

    ordered = sorted(groups.items(), key=lambda item: (item[1]["first"], item[0]))
    return [
        {
            "outage_id": outage,
            "city": group["city"],
            "service": service,
            "error_count": group["error_count"],
            "first_error_timestamp": group["first"].isoformat(),
        }
        for (outage, service), group in ordered
    ]


def write_summary(summary, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=SUMMARY_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(summary)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("csv_path", help="error log CSV, e.g. data/uber_replayed_outage_error_logs.csv")
    parser.add_argument("--outage", help="only summarise this outage_id, e.g. OUT-01")
    parser.add_argument(
        "--out",
        help="summary CSV to write (default: <outage or all>_error_summary.csv next to the input)",
    )
    args = parser.parse_args(argv)

    rows = read_rows(args.csv_path)
    summary = summarize(rows, args.outage)
    if not summary:
        scope = f" for outage {args.outage}" if args.outage else ""
        sys.exit(f"no ERROR or FATAL rows found{scope} in {args.csv_path}")

    out = Path(args.out) if args.out else Path(args.csv_path).with_name(f"{args.outage or 'all'}_error_summary.csv")
    write_summary(summary, out)
    print(f"read {len(rows)} rows, wrote {len(summary)} service rows to {out}")


if __name__ == "__main__":
    main()
