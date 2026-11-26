"""
Concurrent audit orchestrator for Single-URL and Multi-Website CSV batch scanning.
Executes crawl + WCAG axe-core scans simultaneously across websites using a thread pool
and isolates each URL's reports under reports/<run_id>/.
"""
import csv
import io
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.parse import urlparse

from crawl_site import crawl, extract_base_domain, normalize, save as save_crawl_outputs
from database import (
    DEFAULT_DB_PATH,
    create_batch,
    fail_run,
    finish_run,
    get_batch_details,
    init_db,
    start_run,
    update_batch_progress,
    update_run_status,
)
from report_generator import ensure_run_artifacts
from wcag_scan import run_scan

REPORTS_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports")


def normalize_input_url(raw):
    """Normalizes a user-supplied URL or domain string; returns None if invalid."""
    if not raw:
        return None
    val = str(raw).strip().strip('"').strip("'")
    if not val or val.startswith("#"):
        return None
    if not val.startswith(("http://", "https://")):
        val = "https://" + val
    parsed = urlparse(val)
    if not parsed.netloc or "." not in parsed.netloc and "localhost" not in parsed.netloc:
        return None
    return normalize(val)


def parse_urls_from_csv(csv_text):
    """
    Parses website URLs from an uploaded CSV string.
    Supports:
      - Headered CSV with a column named url / urls / website / site / domain / link / target
      - Headerless CSV (reads first column)
      - Optional per-row overrides: max_pages, delay, exact_domain, ignore_robots, label
    Returns a dict with parsed valid entries, invalid rows, and detected columns.
    """
    if not csv_text or not csv_text.strip():
        return {"entries": [], "invalid": [], "headers": []}

    # Strip UTF-8 BOM if present
    cleaned = csv_text.lstrip("\ufeff").strip()
    reader = csv.reader(io.StringIO(cleaned))
    rows = [r for r in reader if any(cell.strip() for cell in r)]
    if not rows:
        return {"entries": [], "invalid": [], "headers": []}

    url_header_names = {"url", "urls", "website", "websites", "site", "sites", "domain", "link", "target", "start_url"}
    first_row_lower = [c.strip().lower() for c in rows[0]]

    url_col_idx = 0
    has_header = False
    headers = []

    for idx, col in enumerate(first_row_lower):
        if col in url_header_names:
            url_col_idx = idx
            has_header = True
            headers = first_row_lower
            break

    # Also detect header if first cell clearly isn't a URL and looks like a label
    if not has_header and len(rows) > 1:
        first_cell = rows[0][0].strip()
        if first_cell.isalpha() and "." not in first_cell and "localhost" not in first_cell.lower():
            has_header = True
            headers = first_row_lower

    data_rows = rows[1:] if has_header else rows

    def col_val(row, names, default=None):
        if not headers:
            return default
        for name in names:
            if name in headers:
                i = headers.index(name)
                if i < len(row) and row[i].strip() != "":
                    return row[i].strip()
        return default

    seen_urls = set()
    entries = []
    invalid = []

    for row_num, row in enumerate(data_rows, start=2 if has_header else 1):
        raw_url = row[url_col_idx].strip() if url_col_idx < len(row) else ""
        if not raw_url:
            continue
        norm_url = normalize_input_url(raw_url)
        if not norm_url:
            invalid.append({"row": row_num, "raw": raw_url, "reason": "Invalid website URL or domain"})
            continue
        if norm_url in seen_urls:
            continue
        seen_urls.add(norm_url)

        entry = {"row": row_num, "url": norm_url, "raw_url": raw_url}
        label = col_val(row, ["label", "name", "title", "site_name"])
        if label:
            entry["label"] = label
        mp = col_val(row, ["max_pages", "pages", "limit"])
        if mp is not None:
            try:
                entry["max_pages"] = max(0, int(mp))
            except ValueError:
                pass
        dly = col_val(row, ["delay", "politeness_delay"])
        if dly is not None:
            try:
                entry["delay"] = max(0.0, float(dly))
            except ValueError:
                pass
        exact = col_val(row, ["exact_domain"])
        if exact is not None:
            entry["exact_domain"] = exact.lower() in ("1", "true", "yes")
        ign = col_val(row, ["ignore_robots"])
        if ign is not None:
            entry["ignore_robots"] = ign.lower() in ("1", "true", "yes")

        entries.append(entry)

    return {"entries": entries, "invalid": invalid, "headers": headers}


class AuditManager:
    """Manages simultaneous single-URL and multi-URL CSV scan batches."""

    def __init__(self, db_path=DEFAULT_DB_PATH, reports_root=REPORTS_ROOT):
        self.db_path = db_path
        self.reports_root = reports_root
        os.makedirs(self.reports_root, exist_ok=True)
        init_db(self.db_path)

        self._lock = threading.Lock()
        self._live_runs = {}      # run_id -> live state dict
        self._cancel_events = {}  # run_id -> threading.Event
        self._executors = []      # active ThreadPoolExecutors
        self._combined_logs = []  # chronological combined log records across runs

    def _append_combined_log(self, run_id, batch_id, url, stage, msg):
        domain = urlparse(url).netloc or url
        entry = {
            "ts": datetime.now().strftime("%H:%M:%S"),
            "run_id": run_id,
            "batch_id": batch_id,
            "url": url,
            "domain": domain,
            "stage": stage or "info",
            "message": msg,
        }
        self._combined_logs.append(entry)
        if len(self._combined_logs) > 800:
            self._combined_logs = self._combined_logs[-800:]

    def _init_live_state(self, run_id, batch_id, url, report_dir):
        with self._lock:
            self._live_runs[run_id] = {
                "run_id": run_id,
                "batch_id": batch_id,
                "url": url,
                "report_dir": report_dir,
                "stage": "queued",
                "pages_crawled": 0,
                "queued": 0,
                "pages_scanned": 0,
                "total_to_scan": 0,
                "violations_so_far": 0,
                "current_url": url,
                "started_at": datetime.now().isoformat(),
                "finished_at": None,
                "logs": [f"[{datetime.now().strftime('%H:%M:%S')}] Queued for execution..."],
            }
            self._cancel_events[run_id] = threading.Event()
            self._append_combined_log(run_id, batch_id, url, "queued", f"Queued {url} for execution")

    def _update_live_state(self, run_id, payload):
        with self._lock:
            state = self._live_runs.get(run_id)
            if not state:
                return
            msg = payload.pop("message", None)
            for k, v in payload.items():
                if v is not None:
                    state[k] = v
            if msg:
                ts = datetime.now().strftime("%H:%M:%S")
                state["logs"].append(f"[{ts}] {msg}")
                if len(state["logs"]) > 200:
                    state["logs"] = state["logs"][-200:]
                self._append_combined_log(
                    run_id,
                    state.get("batch_id"),
                    state.get("url"),
                    state.get("stage"),
                    msg,
                )

    def get_logs(self, run_id=None, batch_id=None, limit=300):
        with self._lock:
            items = self._combined_logs
            if run_id:
                items = [x for x in items if x["run_id"] == run_id]
            elif batch_id:
                items = [x for x in items if x["batch_id"] == batch_id]
            return list(items[-limit:])

    def get_live_run(self, run_id):
        with self._lock:
            state = self._live_runs.get(run_id)
            return dict(state, logs=list(state["logs"])) if state else None

    def get_all_live_runs(self):
        with self._lock:
            return {
                rid: dict(st, logs=list(st["logs"][-25:]))
                for rid, st in self._live_runs.items()
            }

    def cancel_run(self, run_id):
        with self._lock:
            ev = self._cancel_events.get(run_id)
            if ev:
                ev.set()
                return True
        return False

    def start_single_scan(self, url, options=None):
        """Starts a single website crawl + WCAG audit in a background worker."""
        norm_url = normalize_input_url(url)
        if not norm_url:
            raise ValueError(f"Invalid URL: {url}")

        options = options or {}
        batch_id = create_batch(
            mode="single",
            name=f"Single Audit: {urlparse(norm_url).netloc}",
            total_sites=1,
            db_path=self.db_path,
        )
        run_id = self._prepare_and_enqueue_runs(batch_id, [{"url": norm_url}], options, concurrency=1)[0]
        return {"batch_id": batch_id, "run_ids": [run_id]}

    def start_batch_scan(self, url_entries, options=None, batch_name=None, concurrency=None):
        """
        Starts simultaneous crawl + WCAG audit runs for multiple website URLs.
        Each URL runs concurrently and generates its own isolated report folder.
        """
        if not url_entries:
            raise ValueError("No valid URLs provided for batch scan.")

        options = options or {}
        clean_entries = []
        seen = set()
        for item in url_entries:
            raw = item.get("url") if isinstance(item, dict) else str(item)
            norm_url = normalize_input_url(raw)
            if not norm_url or norm_url in seen:
                continue
            seen.add(norm_url)
            clean_entries.append(item if isinstance(item, dict) else {"url": norm_url})
            clean_entries[-1]["url"] = norm_url

        if not clean_entries:
            raise ValueError("No valid URLs remained after validation.")

        workers = concurrency or options.get("concurrency") or min(len(clean_entries), 6)
        workers = max(1, min(int(workers), 16, len(clean_entries)))

        name = batch_name or f"Multi-Website CSV Audit ({len(clean_entries)} sites)"
        batch_id = create_batch(
            mode="multi",
            name=name,
            total_sites=len(clean_entries),
            db_path=self.db_path,
        )
        run_ids = self._prepare_and_enqueue_runs(batch_id, clean_entries, options, concurrency=workers)
        return {"batch_id": batch_id, "run_ids": run_ids, "total_sites": len(clean_entries), "concurrency": workers}

    def _prepare_and_enqueue_runs(self, batch_id, entries, global_options, concurrency):
        run_specs = []
        for entry in entries:
            url = entry["url"]
            parsed = urlparse(url)
            raw_host = parsed.netloc.lower()
            include_sub = not entry.get("exact_domain", global_options.get("exact_domain", False))
            base_domain = extract_base_domain(raw_host) if include_sub else (raw_host[4:] if raw_host.startswith("www.") else raw_host)

            run_id = f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
            report_dir = os.path.join(self.reports_root, run_id)
            os.makedirs(report_dir, exist_ok=True)

            start_run(
                start_url=url,
                base_domain=base_domain,
                db_path=self.db_path,
                batch_id=batch_id,
                report_dir=report_dir,
                run_id=run_id,
                status="queued",
            )
            self._init_live_state(run_id, batch_id, url, report_dir)
            run_specs.append((run_id, entry, report_dir))

        def run_batch_pool():
            with ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="audit_worker") as pool:
                futures = [
                    pool.submit(self._execute_single_site, run_id, batch_id, entry, report_dir, global_options)
                    for run_id, entry, report_dir in run_specs
                ]
                for fut in futures:
                    try:
                        fut.result()
                    except Exception:
                        pass
            update_batch_progress(batch_id, db_path=self.db_path)

        coordinator = threading.Thread(target=run_batch_pool, daemon=True)
        coordinator.start()
        return [spec[0] for spec in run_specs]

    def _execute_single_site(self, run_id, batch_id, entry, report_dir, global_options):
        url = entry["url"]
        cancel_ev = self._cancel_events.get(run_id)

        max_pages = entry.get("max_pages", global_options.get("max_pages", 25))
        if max_pages is not None and int(max_pages) <= 0:
            max_pages = None
        else:
            max_pages = int(max_pages) if max_pages is not None else 25

        delay = float(entry.get("delay", global_options.get("delay", 0.3)))
        include_sub = not bool(entry.get("exact_domain", global_options.get("exact_domain", False)))
        ignore_robots = bool(entry.get("ignore_robots", global_options.get("ignore_robots", False)))
        run_wcag = bool(global_options.get("run_wcag", True))
        engine = global_options.get("engine", "both")
        if engine not in ("both", "axe", "ibm"):
            engine = "both"
        cookie = global_options.get("cookie") or None

        def on_progress(payload):
            self._update_live_state(run_id, payload)

        try:
            self._update_live_state(run_id, {"stage": "crawling", "message": f"Starting crawl for {url}"})
            pages, _ = crawl(
                start_url=url,
                max_pages=max_pages,
                include_subdomains=include_sub,
                delay=delay,
                ignore_robots=ignore_robots,
                cookie=cookie,
                db_path=self.db_path,
                run_id=run_id,
                batch_id=batch_id,
                report_dir=report_dir,
                on_progress=on_progress,
                cancel_event=cancel_ev,
            )

            sitemap_path, _ = save_crawl_outputs(pages, output_dir=report_dir)
            self._update_live_state(run_id, {
                "pages_crawled": len(pages),
                "message": f"Crawl finished ({len(pages)} pages). Saved site_map.json & pages.csv.",
            })

            if cancel_ev and cancel_ev.is_set():
                finish_run(run_id, db_path=self.db_path, status="cancelled", grade_override="Cancelled")
                ensure_run_artifacts(run_id, report_dir=report_dir, db_path=self.db_path)
                self._update_live_state(run_id, {
                    "stage": "cancelled",
                    "finished_at": datetime.now().isoformat(),
                    "message": "Run cancelled by user.",
                })
                update_batch_progress(batch_id, db_path=self.db_path)
                return

            if run_wcag:
                self._update_live_state(run_id, {"stage": "scanning", "message": f"Launching Playwright dual-engine WCAG scan ({engine})..."})
                run_scan(
                    sitemap_path=sitemap_path,
                    run_id=run_id,
                    db_path=self.db_path,
                    cookie=cookie,
                    engine=engine,
                    headless=True,
                    output_dir=report_dir,
                    pages_data=pages,
                    on_progress=on_progress,
                    cancel_event=cancel_ev,
                    final_status="scanning",
                )
            else:
                finish_run(run_id, db_path=self.db_path, status="scanning")

            ensure_run_artifacts(run_id, report_dir=report_dir, db_path=self.db_path, force=True)
            update_run_status(run_id, "completed", report_dir=report_dir, db_path=self.db_path)

            self._update_live_state(run_id, {
                "stage": "completed",
                "finished_at": datetime.now().isoformat(),
                "message": "Audit complete. Separate reports generated successfully.",
            })
        except Exception as exc:
            fail_run(run_id, str(exc), db_path=self.db_path)
            try:
                ensure_run_artifacts(run_id, report_dir=report_dir, db_path=self.db_path)
            except Exception:
                pass
            self._update_live_state(run_id, {
                "stage": "failed",
                "finished_at": datetime.now().isoformat(),
                "message": f"Audit failed: {exc}",
            })
        finally:
            update_batch_progress(batch_id, db_path=self.db_path)
