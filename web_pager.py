"""Local web page for running the outage pager: pick an outage, click Run, see its page.

    python web_pager.py [--port 8000]

Serves http://127.0.0.1:<port> only. All cause, routing and team logic stays in
page_outages.py and find_causes.py: each Run calls page_outages.page_one(), the same function
the command line uses, with a fresh model call every time and no cached results. Each run is
appended to data/pages.csv like a command-line run. One run at a time; a second request while
one is running gets a "busy" answer instead of a second page.

Settings come from the environment (or a local .env): OPENROUTER_API_KEY, OPENROUTER_MODEL (a
free model id ending in ":free") and optionally PAGER_DEADLINE_SECONDS (default 45).
"""
import argparse
import errno
import html
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import find_causes
import page_outages

BASE = Path(__file__).resolve().parent
LOGS = BASE / "data" / "uber_replayed_outage_error_logs.csv"
TEAM_MAP = BASE / "data" / "team_map.csv"
PAGES = BASE / "data" / "pages.csv"
ENV = BASE / ".env"

RUN_LOCK = threading.Lock()

PAGE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Outage pager</title>
<style>
  :root {{ color-scheme: light dark; --line: #8884; --muted: #888; --bad: #c0392b; }}
  body {{ font: 16px/1.45 system-ui, -apple-system, sans-serif; max-width: 44rem; margin: 2rem auto; padding: 0 1rem; }}
  h1 {{ font-size: 1.35rem; margin: 0 0 .25rem; }}
  p.sub {{ color: var(--muted); margin: 0 0 1.5rem; }}
  form {{ display: flex; gap: .5rem; align-items: center; margin-bottom: 1.5rem; }}
  select, button {{ font: inherit; padding: .45rem .7rem; border-radius: 6px; }}
  button {{ cursor: pointer; }}
  button:disabled {{ cursor: wait; opacity: .6; }}
  #status {{ min-height: 1.5rem; color: var(--muted); }}
  #status.error {{ color: var(--bad); }}
  table {{ border-collapse: collapse; width: 100%; margin: .5rem 0 1rem; }}
  th, td {{ text-align: left; padding: .4rem .6rem; border-bottom: 1px solid var(--line); vertical-align: top; }}
  th {{ font-weight: 600; white-space: nowrap; font-family: ui-monospace, monospace; font-size: .92rem; }}
  .reason, .note {{ margin: .4rem 0; }}
  .note {{ font-weight: 600; }}
  .timing {{ color: var(--muted); font-size: .92rem; }}
</style>
</head>
<body>
<h1>Outage pager</h1>
<p class="sub">Model: {model}. Each Run makes a fresh model call; nothing is cached.</p>
<form id="run-form">
  <label for="outage">Outage</label>
  <select id="outage" name="outage_id">{options}</select>
  <button id="run" type="submit">Run</button>
</form>
<div id="status" role="status"></div>
<div id="page" hidden>
  <table><tbody id="fields"></tbody></table>
  <p class="reason"><strong>reason:</strong> <span id="reason"></span></p>
  <div id="notes"></div>
  <p class="timing" id="timing"></p>
</div>
<script>
const FIELDS = {field_names};
const form = document.getElementById("run-form");
const button = document.getElementById("run");
const statusEl = document.getElementById("status");
const pageEl = document.getElementById("page");
let running = false;

function setStatus(text, isError) {{
  statusEl.textContent = text;
  statusEl.className = isError ? "error" : "";
}}

form.addEventListener("submit", async (event) => {{
  event.preventDefault();
  if (running) return;
  running = true;
  button.disabled = true;
  const outageId = document.getElementById("outage").value;
  pageEl.hidden = true;
  setStatus("Running " + outageId + "\\u2026", false);
  const clicked = performance.now();
  try {{
    const response = await fetch("/run", {{
      method: "POST",
      headers: {{"Content-Type": "application/json"}},
      body: JSON.stringify({{outage_id: outageId}}),
    }});
    const data = await response.json();
    if (!response.ok || data.error) {{
      setStatus(outageId + ": not paged. " + (data.error || ("HTTP " + response.status)), true);
      return;
    }}
    const body = document.getElementById("fields");
    body.replaceChildren();
    for (const name of FIELDS) {{
      const row = body.insertRow();
      const th = document.createElement("th");
      th.textContent = name;
      row.appendChild(th);
      row.insertCell().textContent = String(data.fields[name]);
    }}
    document.getElementById("reason").textContent = data.reason;
    const notes = document.getElementById("notes");
    notes.replaceChildren();
    for (const note of data.notes) {{
      const p = document.createElement("p");
      p.className = "note";
      p.textContent = note;
      notes.appendChild(p);
    }}
    pageEl.hidden = false;
    const shown = Math.round(performance.now() - clicked);
    document.getElementById("timing").textContent =
      "elapsed_ms (pager): " + data.elapsed_ms + " \\u00b7 click to page visible: " + shown + " ms";
    setStatus("", false);
  }} catch (err) {{
    setStatus(outageId + ": not paged. Could not reach the pager server (" + err.message + ").", true);
  }} finally {{
    running = false;
    button.disabled = false;
  }}
}});
</script>
</body>
</html>
"""


def outage_ids():
    return list(page_outages.load_outages(LOGS))


def run_outage(outage_id):
    """Page one outage with fresh settings, team map and logs. Returns (status, json-able dict)."""
    try:
        api_key, model = find_causes.check_settings(ENV)
        teams = page_outages.load_team_map(TEAM_MAP)
        outages = page_outages.load_outages(LOGS)
    except (find_causes.SettingsError, page_outages.PagerError) as e:
        return 500, {"error": str(e)}
    if outage_id not in outages:
        return 400, {"error": f"{outage_id!r} is not in the logs file"}

    record = page_outages.page_one(outage_id, outages[outage_id], teams, api_key=api_key, model=model)
    page_outages.append_pages(PAGES, [record])
    if record["error"]:
        return 502, {"error": record["error"], "elapsed_ms": record["elapsed_ms"]}
    return 200, {
        "fields": record["fields"], "reason": record["reason"], "notes": record["notes"],
        "elapsed_ms": record["elapsed_ms"], "model": model,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "OutagePager"

    def log_message(self, fmt, *args):
        sys.stderr.write(f"{time.strftime('%H:%M:%S')} {self.command} {self.path} {args[1] if len(args) > 1 else ''}\n")

    def send(self, status, body, content_type):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, status, payload):
        self.send(status, json.dumps(payload), "application/json; charset=utf-8")

    def do_GET(self):
        if self.path == "/health":
            return self.send(200, "ok", "text/plain; charset=utf-8")
        if self.path not in ("/", "/index.html"):
            return self.send(404, "not found", "text/plain; charset=utf-8")
        try:
            ids = outage_ids()
            _, model = find_causes.check_settings(ENV)
        except (find_causes.SettingsError, page_outages.PagerError) as e:
            return self.send(500, f"<p>Pager is not ready: {html.escape(str(e))}</p>", "text/html; charset=utf-8")
        options = "".join(f'<option value="{html.escape(i)}">{html.escape(i)}</option>' for i in ids)
        page = PAGE_HTML.format(model=html.escape(model), options=options,
                                field_names=json.dumps(page_outages.PAGE_FIELD_NAMES))
        self.send(200, page, "text/html; charset=utf-8")

    def do_POST(self):
        if self.path != "/run":
            return self.send_json(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            outage_id = str(json.loads(self.rfile.read(length) or b"{}").get("outage_id", "")).strip()
        except (ValueError, AttributeError):
            return self.send_json(400, {"error": "send JSON like {\"outage_id\": \"OUT-01\"}"})
        if not outage_id:
            return self.send_json(400, {"error": "no outage_id given"})
        if not RUN_LOCK.acquire(blocking=False):
            return self.send_json(409, {"error": "busy: another run is in progress; wait for it to finish"})
        try:
            status, payload = run_outage(outage_id)
        except Exception as e:  # keep serving; never show a stack trace on the page
            sys.stderr.write(f"run {outage_id} failed: {type(e).__name__}: {e}\n")
            status, payload = 500, {"error": f"internal error ({type(e).__name__}); see the server terminal"}
        finally:
            RUN_LOCK.release()
        self.send_json(status, payload)


def check_ready():
    """Fail fast before serving: settings, team map and logs must all be usable."""
    find_causes.check_settings(ENV)
    page_outages.load_team_map(TEAM_MAP)
    if not outage_ids():
        raise page_outages.PagerError(f"no outages in {LOGS}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)

    try:
        check_ready()
    except (find_causes.SettingsError, page_outages.PagerError) as e:
        sys.exit(f"not starting: {e}")
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError as e:
        if e.errno == errno.EADDRINUSE:
            sys.exit(f"port {args.port} is already in use; try: python web_pager.py --port {args.port + 1}")
        sys.exit(f"cannot listen on port {args.port}: {e.strerror}")
    print(f"Serving on http://127.0.0.1:{server.server_address[1]}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("stopped")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
