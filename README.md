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
