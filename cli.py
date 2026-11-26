"""
Console-based CLI runner for the Web Crawler & WCAG Accessibility Audit Suite.
Supports:
  - Single website URL crawl & WCAG audit
  - Multi-website simultaneous execution from a CSV file
  - Multi-website simultaneous execution from inline URL arguments
  - Database run inspection, summaries, and per-run CSV/HTML exports

Examples:
  python cli.py single https://example.com --max-pages 25
  python cli.py batch websites.csv --concurrency 4 --max-pages 10
  python cli.py multi https://example.com https://quotes.toscrape.com --concurrency 2
  python cli.py list
  python cli.py summary <run_id>
  python cli.py export <run_id>
"""
import argparse
import os
import sys
import time

from audit_runner import AuditManager, REPORTS_ROOT, parse_urls_from_csv
from database import DEFAULT_DB_PATH, get_batch_details, list_batches, list_runs, print_summary
from report_generator import ensure_run_artifacts


def _monitor_batch_console(manager: AuditManager, batch_id: str, db_path: str):
    """Streams live per-URL progress logs to the terminal until the batch finishes."""
    printed_counts = {}
    print("\n" + "=" * 78)
    print(f"  LIVE CONSOLE EXECUTION LOG  (Batch: {batch_id})")
    print("=" * 78)

    while True:
        details = get_batch_details(batch_id, db_path=db_path)
        if not details:
            break

        for r in details["runs"]:
            rid = r["run_id"]
            live = manager.get_live_run(rid)
            if live:
                logs = live.get("logs", [])
                already = printed_counts.get(rid, 0)
                if len(logs) > already:
                    domain = r["base_domain"]
                    for line in logs[already:]:
                        print(f"[{domain}] {line}", flush=True)
                    printed_counts[rid] = len(logs)

        if details["status"] in ("completed", "failed", "partial"):
            break
        time.sleep(0.5)

    # Flush any final log lines
    details = get_batch_details(batch_id, db_path=db_path)
    if details:
        for r in details["runs"]:
            rid = r["run_id"]
            live = manager.get_live_run(rid)
            if live:
                logs = live.get("logs", [])
                already = printed_counts.get(rid, 0)
                for line in logs[already:]:
                    print(f"[{r['base_domain']}] {line}", flush=True)

        print("\n" + "=" * 78)
        print(f"  BATCH COMPLETED: {details['name']}  |  Status: {details['status'].upper()}")
        print("=" * 78)
        for r in details["runs"]:
            print(
                f"  - {r['start_url']}\n"
                f"      Run ID     : {r['run_id']}\n"
                f"      Status     : {r['status']} | Pages: {r['total_pages_crawled']} | Issues: {r['total_violations_found']}\n"
                f"      Compliance : {r['compliance_grade']}\n"
                f"      Reports    : {r.get('report_dir') or os.path.join(REPORTS_ROOT, r['run_id'])}"
            )
        print("=" * 78 + "\n")
    return details


def _common_scan_options(args):
    return {
        "max_pages": 0 if getattr(args, "unlimited", False) else args.max_pages,
        "delay": args.delay,
        "exact_domain": args.exact_domain,
        "ignore_robots": args.ignore_robots,
        "run_wcag": not args.no_scan,
        "engine": getattr(args, "engine", "both"),
        "cookie": getattr(args, "cookie", None),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="cli.py",
        description="Console-based runner for single-URL and simultaneous multi-website WCAG audits.",
    )
    parser.add_argument("--db", default=DEFAULT_DB_PATH, help=f"SQLite database path (default: {DEFAULT_DB_PATH})")
    parser.add_argument("--reports-dir", default=REPORTS_ROOT, help=f"Directory for separate per-URL reports (default: {REPORTS_ROOT})")
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_shared_flags(p):
        p.add_argument("--max-pages", type=int, default=25, help="Max pages per website (0 = unlimited, default: 25)")
        p.add_argument("--unlimited", action="store_true", help="Crawl unlimited pages per website")
        p.add_argument("--delay", type=float, default=0.3, help="Delay between requests in seconds (default: 0.3)")
        p.add_argument("--exact-domain", action="store_true", help="Restrict crawl to exact host (exclude subdomains)")
        p.add_argument("--ignore-robots", action="store_true", help="Bypass robots.txt checks")
        p.add_argument("--no-scan", action="store_true", help="Crawl only; skip WCAG audit")
        p.add_argument("--engine", choices=["both", "axe", "ibm"], default="both", help="WCAG engine: both (Axe + IBM), axe, or ibm (default: both)")
        p.add_argument("--cookie", help="Optional raw cookie string")

    # 1. Single URL
    p_single = subparsers.add_parser("single", help="Crawl & scan a single website URL")
    p_single.add_argument("url", help="Target website URL (e.g. https://example.com)")
    add_shared_flags(p_single)

    # 2. CSV Batch
    p_batch = subparsers.add_parser("batch", help="Upload/read a CSV of URLs and scan all websites simultaneously")
    p_batch.add_argument("csv_file", help="Path to CSV file containing website URLs")
    p_batch.add_argument("--concurrency", type=int, default=4, help="Simultaneous worker threads (default: 4)")
    p_batch.add_argument("--name", help="Optional batch name")
    add_shared_flags(p_batch)

    # 3. Inline multi-URL
    p_multi = subparsers.add_parser("multi", help="Scan multiple inline website URLs simultaneously")
    p_multi.add_argument("urls", nargs="+", help="Two or more website URLs separated by spaces")
    p_multi.add_argument("--concurrency", type=int, default=4, help="Simultaneous worker threads (default: 4)")
    p_multi.add_argument("--name", help="Optional batch name")
    add_shared_flags(p_multi)

    # 4. List runs / batches
    subparsers.add_parser("list", help="List recorded scan batches and individual runs")

    # 5. Summary
    p_sum = subparsers.add_parser("summary", help="Print executive WCAG audit summary for a run")
    p_sum.add_argument("run_id", nargs="?", help="Run ID (defaults to latest run)")

    # 6. Export
    p_exp = subparsers.add_parser("export", help="Generate/export separate HTML, CSV, and JSON reports for a run")
    p_exp.add_argument("run_id", help="Run ID to export")

    args = parser.parse_args(argv)

    if args.command == "list":
        batches = list_batches(args.db)
        runs = list_runs(args.db)
        print("\n=== RECENT BATCHES ===")
        for b in batches[:15]:
            print(f"  {b['batch_id']} | {b['mode']:<6} | {b['status']:<9} | {b['completed_sites']}/{b['total_sites']} | {b['name']}")
        print("\n=== RECENT WEBSITE RUNS ===")
        for r in runs[:25]:
            print(f"  {r['run_id']} | {r.get('status','completed'):<9} | Pages: {r['total_pages_crawled']:<4} | Issues: {r['total_violations_found']:<4} | {r['start_url']}")
        print()
        return 0

    if args.command == "summary":
        print_summary(args.run_id, db_path=args.db)
        return 0

    if args.command == "export":
        out_dir = ensure_run_artifacts(args.run_id, db_path=args.db, force=True)
        if not out_dir:
            print(f"[!] Run '{args.run_id}' not found.")
            return 1
        print(f"[*] Exported separate HTML, CSV, and JSON reports to: {out_dir}")
        return 0

    manager = AuditManager(db_path=args.db, reports_root=args.reports_dir)
    opts = _common_scan_options(args)

    if args.command == "single":
        res = manager.start_single_scan(args.url, options=opts)
        _monitor_batch_console(manager, res["batch_id"], args.db)
        return 0

    if args.command == "batch":
        if not os.path.exists(args.csv_file):
            print(f"[!] CSV file not found: {args.csv_file}")
            return 1
        with open(args.csv_file, "r", encoding="utf-8") as f:
            parsed = parse_urls_from_csv(f.read())
        entries = parsed["entries"]
        if not entries:
            print(f"[!] No valid URLs found in '{args.csv_file}'.")
            return 1
        print(f"[*] Parsed {len(entries)} valid website URLs from '{args.csv_file}'. Starting {args.concurrency} simultaneous workers...")
        res = manager.start_batch_scan(
            entries,
            options=opts,
            batch_name=args.name or f"CLI CSV Batch: {os.path.basename(args.csv_file)}",
            concurrency=args.concurrency,
        )
        _monitor_batch_console(manager, res["batch_id"], args.db)
        return 0

    if args.command == "multi":
        entries = [{"url": u} for u in args.urls]
        res = manager.start_batch_scan(
            entries,
            options=opts,
            batch_name=args.name or f"CLI Multi-URL ({len(entries)} sites)",
            concurrency=args.concurrency,
        )
        _monitor_batch_console(manager, res["batch_id"], args.db)
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
