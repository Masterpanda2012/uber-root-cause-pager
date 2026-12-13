"""Summarise an outage's error log CSV: one row per service, ordered by first error.

Only rows with severity ERROR or FATAL count. WARN and INFO rows are ignored,
even when they carry an error_code. Rows are grouped by (outage_id, service);
ERROR and FATAL rows add up to a single error_count. The last error time, top
error code and upstream services are taken from the same ERROR and FATAL rows.
"""
import argparse
import csv
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ERROR_SEVERITIES = {"ERROR", "FATAL"}
SUMMARY_FIELDS = [
    "outage_id",
    "city",
    "service",
    "error_count",
    "first_error_timestamp",
    "last_error_timestamp",
    "top_error_code",
    "upstream_services",
]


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
            group = groups[key] = {
                "city": city,
                "error_count": 0,
                "first": ts,
                "last": ts,
                "codes": Counter(),
                "upstreams": set(),
            }
        elif group["city"] != city:
            raise ValueError(f"{key[0]} {key[1]} has error rows in both {group['city']} and {city}")
        group["error_count"] += 1
        group["first"] = min(group["first"], ts)
        group["last"] = max(group["last"], ts)
        code = row["error_code"].strip()
        if code:
            group["codes"][code] += 1
        upstream = row["upstream_service"].strip()
        if upstream:
            group["upstreams"].add(upstream)

    ordered = sorted(groups.items(), key=lambda item: (item[1]["first"], item[0]))
    return [
        {
            "outage_id": outage,
            "city": group["city"],
            "service": service,
            "error_count": group["error_count"],
            "first_error_timestamp": group["first"].isoformat(),
            "last_error_timestamp": group["last"].isoformat(),
            "top_error_code": top_code(group["codes"]),
            "upstream_services": ";".join(sorted(group["upstreams"])),
        }
        for (outage, service), group in ordered
    ]


def top_code(codes):
    """Most frequent error code; a tie goes to the alphabetically first code."""
    if not codes:
        return ""
    return min(codes.items(), key=lambda item: (-item[1], item[0]))[0]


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
