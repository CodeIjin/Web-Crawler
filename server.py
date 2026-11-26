"""
Web UI & REST API server for the Web Crawler & WCAG Accessibility Audit Suite.
Supports:
  - Single website URL crawl + WCAG compliance scan
  - Multi-website CSV file upload + simultaneous concurrent execution
  - Live progress monitoring & separate per-URL report viewing & downloads
"""
import argparse
import json
import mimetypes
import os
import re
import shlex
import webbrowser
from email.parser import BytesParser
from email.policy import default as email_default
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from audit_runner import AuditManager, parse_urls_from_csv
from database import (
    DEFAULT_DB_PATH,
    get_analytics_summary,
    get_batch_details,
    get_run_report_data,
    list_batches,
    list_runs,
)
from report_generator import build_batch_zip_bytes, build_run_zip_bytes, ensure_run_artifacts, safe_folder_slug

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

SAMPLE_CSV_CONTENT = """url,label,max_pages
https://example.com,Example Domain,5
https://quotes.toscrape.com,Quotes Sandbox,10
https://books.toscrape.com,Books Sandbox,10
"""


def execute_console_command(manager: AuditManager, raw_cmd: str):
    """
    Safely parses and executes supported audit console commands without shelling out.
    Supported commands:
      help
      single <url> [--max-pages N] [--unlimited] [--delay S] [--exact-domain] [--ignore-robots] [--no-scan]
      scan <url> ... (alias for single)
      multi <url1> <url2> ... [--concurrency N] [--max-pages N] [--delay S] [--exact-domain] [--ignore-robots] [--no-scan]
      list | list-runs | list-batches
      summary [run_id]
      cancel <run_id>
    """
    cmd_text = (raw_cmd or "").strip()
    if not cmd_text:
        return {"output": "Empty command. Type 'help' to see available console commands.", "ok": True}

    try:
        tokens = shlex.split(cmd_text)
    except ValueError as e:
        return {"output": f"[Syntax Error] {e}", "ok": False}

    # Allow optional leading 'python cli.py' or 'python crawl_site.py'
    if len(tokens) >= 2 and tokens[0].lower() in ("python", "python3", "py"):
        script = os.path.basename(tokens[1]).lower()
        if script == "cli.py":
            tokens = tokens[2:]
        elif script == "crawl_site.py":
            tokens = ["single"] + tokens[2:]

    if not tokens:
        return {"output": "Type 'help' to see available console commands.", "ok": True}

    action = tokens[0].lower()
    args = tokens[1:]

    if action in ("help", "?"):
        help_text = "\n".join([
            "Available Web Console Commands:",
            "  single <url> [flags]          Crawl & WCAG-audit a single website URL",
            "  scan <url> [flags]            Alias for 'single'",
            "  multi <url1> <url2> [flags]   Crawl & scan multiple websites simultaneously",
            "  list-runs                     List recent individual website audit runs",
            "  list-batches                  List recent single & multi-CSV batches",
            "  summary [run_id]              Show executive compliance breakdown for a run",
            "  cancel <run_id>               Cancel an active running scan",
            "",
            "Flags for single / scan / multi:",
            "  --max-pages <N>               Max pages per website (default: 25, 0 = unlimited)",
            "  --unlimited                   Crawl unlimited pages",
            "  --delay <seconds>             Politeness delay between requests (default: 0.3)",
            "  --concurrency <N>             Parallel workers for multi-URL runs (default: auto)",
            "  --exact-domain                Exclude subdomains",
            "  --ignore-robots               Bypass robots.txt restrictions",
            "  --no-scan                     Crawl only; skip WCAG scan",
            "  --engine <both|axe|ibm>       WCAG engine mode (default: both)",
        ])
        return {"output": help_text, "ok": True}

    if action in ("list", "list-runs"):
        runs = list_runs(manager.db_path)[:20]
        if not runs:
            return {"output": "No runs recorded in database yet.", "ok": True}
        lines = ["RUN_ID                      | STATUS    | PAGES | ISSUES | URL"]
        lines.append("-" * 88)
        for r in runs:
            lines.append(
                f"{r['run_id']:<27} | {str(r.get('status','completed')):<9} | "
                f"{str(r['total_pages_crawled']):<5} | {str(r['total_violations_found']):<6} | {r['start_url']}"
            )
        return {"output": "\n".join(lines), "ok": True}

    if action == "list-batches":
        batches = list_batches(manager.db_path)[:20]
        if not batches:
            return {"output": "No batches recorded yet.", "ok": True}
        lines = ["BATCH_ID                      | MODE   | STATUS    | SITES | NAME"]
        lines.append("-" * 88)
        for b in batches:
            lines.append(
                f"{b['batch_id']:<29} | {b['mode']:<6} | {b['status']:<9} | "
                f"{b['completed_sites']}/{b['total_sites']:<3} | {b['name']}"
            )
        return {"output": "\n".join(lines), "ok": True}

    if action == "summary":
        runs = list_runs(manager.db_path)
        target_id = args[0] if args else (runs[0]["run_id"] if runs else None)
        if not target_id:
            return {"output": "No runs found in database.", "ok": False}
        rep = get_run_report_data(target_id, db_path=manager.db_path)
        if not rep:
            return {"output": f"Run '{target_id}' not found.", "ok": False}
        r = rep["run"]
        st = rep["stats"]
        lines = [
            f"Summary for {r['run_id']} ({r['start_url']}):",
            f"  Status           : {r['status']}",
            f"  Compliance Grade : {r['compliance_grade']}",
            f"  Pages Crawled    : {st['total_pages']} (WCAG scanned: {st['scanned_pages']})",
            f"  Violations Found : {st['total_violations']} rules ({st['total_element_instances']} DOM elements)",
            f"  Avg Latency      : {st['avg_response_time_ms']} ms",
        ]
        return {"output": "\n".join(lines), "ok": True, "run_id": target_id}

    if action == "cancel":
        if not args:
            return {"output": "Usage: cancel <run_id>", "ok": False}
        ok = manager.cancel_run(args[0])
        return {
            "output": f"Cancellation signal sent to {args[0]}." if ok else f"Run {args[0]} is not currently active.",
            "ok": ok,
        }

    if action in ("single", "scan", "multi"):
        positional = []
        options = {"max_pages": 25, "delay": 0.3, "run_wcag": True, "engine": "both", "exact_domain": False, "ignore_robots": False}
        concurrency = None
        i = 0
        while i < len(args):
            tok = args[i]
            if tok == "--unlimited":
                options["max_pages"] = 0
            elif tok == "--exact-domain":
                options["exact_domain"] = True
            elif tok == "--ignore-robots":
                options["ignore_robots"] = True
            elif tok == "--no-scan":
                options["run_wcag"] = False
            elif tok == "--engine" and i + 1 < len(args):
                i += 1
                eng = args[i].lower()
                if eng not in ("both", "axe", "ibm"):
                    return {"output": f"Invalid --engine '{eng}'. Use: both, axe, or ibm.", "ok": False}
                options["engine"] = eng
            elif tok == "--max-pages" and i + 1 < len(args):
                i += 1
                options["max_pages"] = int(args[i])
            elif tok == "--delay" and i + 1 < len(args):
                i += 1
                options["delay"] = float(args[i])
            elif tok == "--concurrency" and i + 1 < len(args):
                i += 1
                concurrency = int(args[i])
            elif tok.startswith("--"):
                return {"output": f"Unknown flag: {tok}", "ok": False}
            else:
                positional.append(tok)
            i += 1

        if not positional:
            return {"output": f"Usage: {action} <url> [options]", "ok": False}

        if action in ("single", "scan") and len(positional) == 1:
            res = manager.start_single_scan(positional[0], options=options)
            return {
                "output": f"[+] Started single-site scan\n    Batch ID : {res['batch_id']}\n    Run ID   : {res['run_ids'][0]}\n    Target   : {positional[0]}",
                "ok": True,
                "batch_id": res["batch_id"],
                "run_ids": res["run_ids"],
            }

        # Handle multi-URL or positional numeric max_pages (e.g., crawl_site.py url 25)
        if action in ("single", "scan") and len(positional) == 2 and positional[1].isdigit():
            options["max_pages"] = int(positional[1])
            res = manager.start_single_scan(positional[0], options=options)
            return {
                "output": f"[+] Started single-site scan\n    Batch ID : {res['batch_id']}\n    Run ID   : {res['run_ids'][0]}\n    Target   : {positional[0]}",
                "ok": True,
                "batch_id": res["batch_id"],
                "run_ids": res["run_ids"],
            }

        res = manager.start_batch_scan(
            [{"url": u} for u in positional],
            options=options,
            batch_name=f"Console Multi-URL ({len(positional)} sites)",
            concurrency=concurrency,
        )
        return {
            "output": (
                f"[+] Started simultaneous multi-URL scan ({res['total_sites']} sites, {res['concurrency']} workers)\n"
                f"    Batch ID : {res['batch_id']}\n"
                f"    Run IDs  : {', '.join(res['run_ids'])}"
            ),
            "ok": True,
            "batch_id": res["batch_id"],
            "run_ids": res["run_ids"],
        }

    return {"output": f"Unknown command '{action}'. Type 'help' for supported console commands.", "ok": False}


def parse_multipart_form(content_type, body_bytes):
    """Parses multipart/form-data request body using Python stdlib email parser."""
    raw_msg = b"Content-Type: " + content_type.encode("latin-1") + b"\r\nMIME-Version: 1.0\r\n\r\n" + body_bytes
    msg = BytesParser(policy=email_default).parsebytes(raw_msg)
    fields = {}
    files = {}
    if msg.is_multipart():
        for part in msg.iter_parts():
            disp = part.get("Content-Disposition", "")
            if not disp:
                continue
            name_match = re.search(r'name="([^"]+)"', disp)
            if not name_match:
                continue
            field_name = name_match.group(1)
            filename_match = re.search(r'filename="([^"]*)"', disp)
            payload = part.get_payload(decode=True) or b""
            if filename_match:
                files[field_name] = {
                    "filename": filename_match.group(1),
                    "content": payload,
                }
            else:
                fields[field_name] = payload.decode("utf-8", errors="replace")
    return fields, files


def create_handler(manager: AuditManager):
    class DashboardHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            # Keep server stdout concise
            return

        def _send_bytes(self, status, data, content_type, extra_headers=None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _send_json(self, status, payload):
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status, raw, "application/json; charset=utf-8")

        def _read_body(self):
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0:
                return b""
            return self.rfile.read(length)

        def _read_json_body(self):
            raw = self._read_body()
            if not raw:
                return {}
            return json.loads(raw.decode("utf-8"))

        def do_GET(self):
            parsed = urlparse(self.path)
            path = unquote(parsed.path)

            # API routes
            if path == "/api/health":
                return self._send_json(HTTPStatus.OK, {"ok": True})

            if path == "/api/overview":
                batches = list_batches(manager.db_path)
                runs = list_runs(manager.db_path)
                live = manager.get_all_live_runs()
                logs = manager.get_logs(limit=250)
                return self._send_json(HTTPStatus.OK, {
                    "batches": batches,
                    "runs": runs,
                    "live": live,
                    "logs": logs,
                })

            if path == "/api/logs":
                qs = parse_qs(parsed.query)
                run_id = qs.get("run_id", [None])[0]
                batch_id = qs.get("batch_id", [None])[0]
                limit = int(qs.get("limit", ["300"])[0] or 300)
                return self._send_json(HTTPStatus.OK, {
                    "logs": manager.get_logs(run_id=run_id, batch_id=batch_id, limit=limit),
                })

            if path == "/api/analytics":
                qs = parse_qs(parsed.query)
                batch_id = qs.get("batch_id", [None])[0] or None
                return self._send_json(HTTPStatus.OK, get_analytics_summary(manager.db_path, batch_id=batch_id))

            if path == "/api/sample-csv":
                return self._send_bytes(
                    HTTPStatus.OK,
                    SAMPLE_CSV_CONTENT.encode("utf-8"),
                    "text/csv; charset=utf-8",
                    {"Content-Disposition": 'attachment; filename="sample_websites.csv"'},
                )

            if path == "/api/batches":
                return self._send_json(HTTPStatus.OK, {"batches": list_batches(manager.db_path)})

            m_batch = re.fullmatch(r"/api/batches/([^/]+)", path)
            if m_batch:
                batch_id = m_batch.group(1)
                details = get_batch_details(batch_id, manager.db_path)
                if not details:
                    return self._send_json(HTTPStatus.NOT_FOUND, {"error": "Batch not found"})
                live = manager.get_all_live_runs()
                for r in details["runs"]:
                    if r["run_id"] in live:
                        r["live"] = live[r["run_id"]]
                return self._send_json(HTTPStatus.OK, details)

            m_batch_zip = re.fullmatch(r"/api/batches/([^/]+)/download-zip", path)
            if m_batch_zip:
                batch_id = m_batch_zip.group(1)
                zip_bytes = build_batch_zip_bytes(batch_id, db_path=manager.db_path)
                if zip_bytes is None:
                    return self._send_json(HTTPStatus.NOT_FOUND, {"error": "Batch not found"})
                return self._send_bytes(
                    HTTPStatus.OK,
                    zip_bytes,
                    "application/zip",
                    {"Content-Disposition": f'attachment; filename="{batch_id}_all_reports.zip"'},
                )

            if path == "/api/runs":
                return self._send_json(HTTPStatus.OK, {"runs": list_runs(manager.db_path)})

            m_run_report = re.fullmatch(r"/api/runs/([^/]+)/report", path)
            if m_run_report:
                run_id = m_run_report.group(1)
                data = get_run_report_data(run_id, db_path=manager.db_path)
                if not data:
                    return self._send_json(HTTPStatus.NOT_FOUND, {"error": "Run not found"})
                live = manager.get_live_run(run_id)
                if live:
                    data["live"] = live
                return self._send_json(HTTPStatus.OK, data)

            m_run_dl = re.fullmatch(r"/api/runs/([^/]+)/download/([^/]+)", path)
            if m_run_dl:
                run_id, artifact = m_run_dl.group(1), m_run_dl.group(2)
                report_data = get_run_report_data(run_id, db_path=manager.db_path)
                if not report_data:
                    return self._send_json(HTTPStatus.NOT_FOUND, {"error": "Run not found"})

                slug = safe_folder_slug(report_data["run"]["start_url"], run_id)
                if artifact == "zip":
                    zip_bytes = build_run_zip_bytes(
                        run_id,
                        report_dir=report_data["run"].get("report_dir"),
                        db_path=manager.db_path,
                    )
                    return self._send_bytes(
                        HTTPStatus.OK,
                        zip_bytes,
                        "application/zip",
                        {"Content-Disposition": f'attachment; filename="{slug}_reports.zip"'},
                    )

                target_dir = ensure_run_artifacts(
                    run_id,
                    report_dir=report_data["run"].get("report_dir"),
                    db_path=manager.db_path,
                )
                file_map = {
                    "html": ("audit_report.html", "text/html; charset=utf-8", False),
                    "compliance_csv": ("wcag_compliance_report.csv", "text/csv; charset=utf-8", True),
                    "pages_csv": ("wcag_page_compliance.csv", "text/csv; charset=utf-8", True),
                    "elements_csv": ("wcag_failing_elements.csv", "text/csv; charset=utf-8", True),
                    "ibm_csv": ("wcag_ibm_compliance_report.csv", "text/csv; charset=utf-8", True),
                    "comparison_csv": ("wcag_page_comparison.csv", "text/csv; charset=utf-8", True),
                    "comparison_detail_csv": ("wcag_comparison_report.csv", "text/csv; charset=utf-8", True),
                    "crawled_csv": ("pages.csv", "text/csv; charset=utf-8", True),
                    "json": ("wcag_results.json", "application/json; charset=utf-8", True),
                    "sitemap_json": ("site_map.json", "application/json; charset=utf-8", True),
                }
                if artifact not in file_map:
                    return self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Unknown artifact: {artifact}"})

                fname, ctype, as_attachment = file_map[artifact]
                fpath = os.path.join(target_dir, fname)
                if not os.path.exists(fpath):
                    return self._send_json(HTTPStatus.NOT_FOUND, {"error": f"{fname} is not available for this run."})

                with open(fpath, "rb") as f:
                    raw = f.read()
                disp_type = "attachment" if as_attachment else "inline"
                return self._send_bytes(
                    HTTPStatus.OK,
                    raw,
                    ctype,
                    {"Content-Disposition": f'{disp_type}; filename="{slug}_{fname}"'},
                )

            # Static UI files
            rel_path = "index.html" if path in ("/", "") else path.lstrip("/")
            safe_path = os.path.normpath(os.path.join(STATIC_DIR, rel_path))
            if not safe_path.startswith(os.path.normpath(STATIC_DIR)) or not os.path.isfile(safe_path):
                return self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

            ctype, _ = mimetypes.guess_type(safe_path)
            if safe_path.endswith(".js") or safe_path.endswith(".mjs"):
                ctype = "application/javascript; charset=utf-8"
            elif safe_path.endswith(".css"):
                ctype = "text/css; charset=utf-8"
            elif safe_path.endswith(".svg"):
                ctype = "image/svg+xml"
            elif safe_path.endswith(".html"):
                ctype = "text/html; charset=utf-8"
            with open(safe_path, "rb") as f:
                raw = f.read()
            return self._send_bytes(HTTPStatus.OK, raw, ctype or "application/octet-stream")

        def do_POST(self):
            parsed = urlparse(self.path)
            path = unquote(parsed.path)

            try:
                if path == "/api/parse-csv":
                    ctype = self.headers.get("Content-Type", "")
                    body = self._read_body()
                    if "multipart/form-data" in ctype:
                        _, files = parse_multipart_form(ctype, body)
                        file_obj = files.get("file") or next(iter(files.values()), None)
                        if not file_obj:
                            return self._send_json(HTTPStatus.BAD_REQUEST, {"error": "No CSV file uploaded."})
                        csv_text = file_obj["content"].decode("utf-8", errors="replace")
                        filename = file_obj.get("filename", "upload.csv")
                    elif "application/json" in ctype:
                        data = json.loads(body.decode("utf-8"))
                        csv_text = data.get("csv_text", "")
                        filename = data.get("filename", "urls.csv")
                    else:
                        csv_text = body.decode("utf-8", errors="replace")
                        filename = "upload.csv"

                    parsed_csv = parse_urls_from_csv(csv_text)
                    parsed_csv["filename"] = filename
                    return self._send_json(HTTPStatus.OK, parsed_csv)

                if path == "/api/scans/single":
                    payload = self._read_json_body()
                    url = payload.get("url", "")
                    options = payload.get("options", {})
                    result = manager.start_single_scan(url, options=options)
                    return self._send_json(HTTPStatus.ACCEPTED, result)

                if path == "/api/scans/batch":
                    ctype = self.headers.get("Content-Type", "")
                    body = self._read_body()

                    if "multipart/form-data" in ctype:
                        fields, files = parse_multipart_form(ctype, body)
                        file_obj = files.get("file") or next(iter(files.values()), None)
                        if not file_obj:
                            return self._send_json(HTTPStatus.BAD_REQUEST, {"error": "No CSV file provided."})
                        csv_text = file_obj["content"].decode("utf-8", errors="replace")
                        parsed_csv = parse_urls_from_csv(csv_text)
                        entries = parsed_csv["entries"]
                        options = json.loads(fields.get("options", "{}") or "{}")
                        batch_name = fields.get("batch_name") or f"CSV Upload: {file_obj.get('filename', 'websites.csv')}"
                        concurrency = options.get("concurrency")
                    else:
                        payload = json.loads(body.decode("utf-8") or "{}")
                        entries = payload.get("urls") or []
                        if not entries and payload.get("csv_text"):
                            entries = parse_urls_from_csv(payload["csv_text"])["entries"]
                        options = payload.get("options", {})
                        batch_name = payload.get("batch_name")
                        concurrency = payload.get("concurrency") or options.get("concurrency")

                    result = manager.start_batch_scan(
                        entries,
                        options=options,
                        batch_name=batch_name,
                        concurrency=concurrency,
                    )
                    return self._send_json(HTTPStatus.ACCEPTED, result)

                if path == "/api/console/exec":
                    payload = self._read_json_body()
                    res = execute_console_command(manager, payload.get("command", ""))
                    return self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST, res)

                m_cancel = re.fullmatch(r"/api/runs/([^/]+)/cancel", path)
                if m_cancel:
                    run_id = m_cancel.group(1)
                    ok = manager.cancel_run(run_id)
                    return self._send_json(HTTPStatus.OK, {"cancelled": ok, "run_id": run_id})

                return self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown API endpoint"})
            except ValueError as ve:
                return self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(ve)})
            except Exception as exc:
                return self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    return DashboardHandler


def run_server(host="127.0.0.1", port=8000, db_path=DEFAULT_DB_PATH, open_browser=False):
    manager = AuditManager(db_path=db_path)
    handler = create_handler(manager)
    httpd = ThreadingHTTPServer((host, port), handler)
    url = f"http://{host}:{port}"
    print("=" * 70)
    print("  Web Crawler & WCAG Audit Dashboard Server")
    print(f"  Dashboard URL : {url}")
    print(f"  Database      : {db_path}")
    print(f"  Reports Dir   : {manager.reports_root}")
    print("=" * 70)
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[*] Shutting down dashboard server...")
        httpd.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Start the Web Crawler & WCAG Audit Dashboard UI server.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Port number (default: 8000)")
    parser.add_argument("--db", default=DEFAULT_DB_PATH, help=f"SQLite database path (default: {DEFAULT_DB_PATH})")
    parser.add_argument("--open", action="store_true", help="Open dashboard automatically in default browser")
    args = parser.parse_args()
    run_server(host=args.host, port=args.port, db_path=args.db, open_browser=args.open)

