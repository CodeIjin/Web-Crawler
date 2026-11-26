"""
Dual-Engine Integration: Official Deque axe-core and IBM Equal Access Accessibility Checker.
Executes both industry-standard engines side-by-side across WCAG 2.0 / 2.1 / 2.2 Level A,
Level AA, and Level AAA standards on discovered pages using Playwright and records
comprehensive comparison reports and SQLite database entries.

Engines:
  1. Deque axe-core (https://github.com/dequelabs/axe-core)
  2. IBM Equal Access Accessibility Checker (https://github.com/IBMa/equal-access)

Outputs:
  - wcag_page_comparison.csv       : Side-by-side page compliance matrix (Axe vs IBM agreement)
  - wcag_comparison_report.csv    : Side-by-side detailed criteria/rule comparison by page
  - wcag_comparison_summary.csv   : Executive site-wide comparison metrics between both engines
  - wcag_compliance_report.csv    : Hierarchical detailed CSV report (Axe-core, backwards compatible)
  - wcag_page_compliance.csv      : Executive page compliance matrix (Axe-core, backwards compatible)
  - wcag_summary.csv              : Standard violation summary
  - wcag_axe_compliance_report.csv: Explicit Deque axe-core detailed compliance report
  - wcag_ibm_compliance_report.csv: Explicit IBM Equal Access detailed compliance report
  - wcag_ibm_page_compliance.csv  : Explicit IBM Equal Access page-level compliance matrix
  - wcag_results.json             : Full dual-engine JSON with DOM snippets, selectors, and comparison metrics
  - SQLite database               : Fully logged into crawl_runs, crawled_pages, wcag_violations, wcag_comparisons
"""
import argparse
import csv
import json
import os
import shutil
import sys
import urllib.request
from datetime import datetime
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

from database import (
    DEFAULT_DB_PATH,
    finish_run,
    get_latest_run_id,
    record_page_comparison,
    record_wcag_page_results,
)

# ------------------------------------------------------------------------------
# Engine Asset Paths & URLs
# ------------------------------------------------------------------------------
AXE_CORE_CDN_URL = "https://cdn.jsdelivr.net/npm/axe-core@latest/axe.min.js"
AXE_CORE_FALLBACK_URL = "https://unpkg.com/axe-core/axe.min.js"
DEFAULT_AXE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "axe_core", "axe.min.js")

IBM_CDN_URL = "https://unpkg.com/accessibility-checker-engine@latest/ace.js"
DEFAULT_IBM_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ibm_equal_access", "ace.js")
IBM_ARCHIVE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "equal-access", "rule-server", "src", "static", "archives", "2025.06.26", "js", "ace.js"
)

# Complete WCAG standards tags for Axe-core
DEFAULT_WCAG_TAGS = [
    "wcag2a", "wcag2aa", "wcag2aaa",
    "wcag21a", "wcag21aa",
    "wcag22a", "wcag22aa", "wcag22aaa",
]

# IBM Equal Access policies
DEFAULT_IBM_POLICIES = ["IBM_Accessibility"]

LEVEL_ORDER = {
    "WCAG A": 1,
    "WCAG AA": 2,
    "WCAG AAA": 3,
    "Best Practice": 4,
}

IMPACT_ORDER = {
    "critical": 1,
    "serious": 2,
    "moderate": 3,
    "minor": 4,
}


# ------------------------------------------------------------------------------
# Engine Loaders & Downloader Functions
# ------------------------------------------------------------------------------
def download_official_axe(target_path=DEFAULT_AXE_PATH, force=False):
    """
    Downloads or updates the official axe-core JavaScript bundle directly from
    the Deque Systems distribution.
    """
    if os.path.exists(target_path) and not force:
        return target_path

    os.makedirs(os.path.dirname(target_path), exist_ok=True)
    print(f"[*] Downloading official Deque axe-core bundle to '{target_path}'...")
    urls = [AXE_CORE_CDN_URL, AXE_CORE_FALLBACK_URL]
    last_err = None

    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "SiteAuditCrawler/1.0"})
            with urllib.request.urlopen(req, timeout=20) as resp, open(target_path, "wb") as f:
                f.write(resp.read())
            size = os.path.getsize(target_path)
            print(f"[*] Successfully installed official axe-core ({size:,} bytes).")
            return target_path
        except Exception as e:
            last_err = e
            continue

    raise RuntimeError(f"Failed to download axe-core from CDNs: {last_err}")


def get_axe_script(script_path=DEFAULT_AXE_PATH):
    """
    Reads the official axe.min.js bundle. Downloads if not present.
    """
    if not os.path.exists(script_path):
        download_official_axe(script_path)

    with open(script_path, "r", encoding="utf-8") as f:
        content = f.read()

    if "axe" not in content:
        raise ValueError(f"Corrupt or invalid axe-core script in '{script_path}'")
    return content


def download_official_ibm(target_path=DEFAULT_IBM_PATH, force=False):
    """
    Sets up the official IBM Equal Access ace.js engine bundle.
    First copies from local equal-access repository clone if available,
    otherwise downloads from CDN.
    """
    if os.path.exists(target_path) and not force:
        return target_path

    os.makedirs(os.path.dirname(target_path), exist_ok=True)

    if os.path.exists(IBM_ARCHIVE_PATH):
        shutil.copyfile(IBM_ARCHIVE_PATH, target_path)
        size = os.path.getsize(target_path)
        print(f"[*] Installed official IBM Equal Access engine from local repo ({size:,} bytes).")
        return target_path

    print(f"[*] Downloading official IBM Equal Access engine bundle to '{target_path}'...")
    try:
        req = urllib.request.Request(IBM_CDN_URL, headers={"User-Agent": "SiteAuditCrawler/1.0"})
        with urllib.request.urlopen(req, timeout=25) as resp, open(target_path, "wb") as f:
            f.write(resp.read())
        size = os.path.getsize(target_path)
        print(f"[*] Successfully installed official IBM Equal Access bundle ({size:,} bytes).")
        return target_path
    except Exception as e:
        raise RuntimeError(f"Failed to retrieve IBM Equal Access bundle: {e}")


def get_ibm_script(script_path=DEFAULT_IBM_PATH):
    """
    Reads the official IBM Equal Access ace.js bundle. Installs if not present.
    """
    if not os.path.exists(script_path):
        download_official_ibm(script_path)

    with open(script_path, "r", encoding="utf-8") as f:
        content = f.read()

    if "ace" not in content:
        raise ValueError(f"Corrupt or invalid IBM Equal Access script in '{script_path}'")
    return content


# ------------------------------------------------------------------------------
# Normalization & Classification
# ------------------------------------------------------------------------------
def classify_wcag_level(tags):
    """
    Classifies an axe-core rule into 'WCAG A', 'WCAG AA', 'WCAG AAA', or 'Best Practice'.
    Precedence: AAA is highest requirement, AA is standard, A is baseline.
    """
    tag_set = set(tags)
    if tag_set & {"wcag2aaa", "wcag21aaa", "wcag22aaa"}:
        return "WCAG AAA"
    elif tag_set & {"wcag2aa", "wcag21aa", "wcag22aa"}:
        return "WCAG AA"
    elif tag_set & {"wcag2a", "wcag21a", "wcag22a"}:
        return "WCAG A"
    elif "best-practice" in tag_set:
        return "Best Practice"
    return "WCAG A"


def format_wcag_criteria(tags):
    """
    Extracts and formats criterion numbers (e.g. 'wcag143' -> '1.4.3', 'wcag1412' -> '1.4.12').
    """
    refs = []
    for t in tags:
        if t.startswith("wcag") and t[4:].isdigit():
            num = t[4:]
            if len(num) == 3:
                refs.append(f"{num[0]}.{num[1]}.{num[2]}")
            elif len(num) == 4:
                refs.append(f"{num[0]}.{num[1]}.{num[2:]}")
            else:
                refs.append(num)
    return ", ".join(sorted(set(refs))) if refs else "N/A"


def load_sitemap_data(path="site_map.json"):
    """Loads pages dictionary from site_map.json."""
    try:
        with open(path, encoding="utf-8") as f:
            pages = json.load(f)
    except FileNotFoundError:
        sys.exit(f"Error: '{path}' not found. Please run crawl_site.py first to generate the sitemap.")
    return pages


def load_playwright_cookies(cookie_str=None, cookies_file=None, default_url=None):
    """Parses cookies into Playwright-compatible cookie dictionaries."""
    cookies = []
    default_domain = urlparse(default_url).netloc.split(":")[0] if default_url else ""

    if cookie_str:
        for item in cookie_str.split(";"):
            item = item.strip()
            if "=" in item:
                k, v = item.split("=", 1)
                cookie_entry = {
                    "name": k.strip(),
                    "value": v.strip(),
                    "path": "/",
                }
                if default_domain:
                    cookie_entry["domain"] = default_domain
                elif default_url:
                    cookie_entry["url"] = default_url
                cookies.append(cookie_entry)

    if cookies_file:
        try:
            with open(cookies_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                for c in data:
                    if isinstance(c, dict) and "name" in c and "value" in c:
                        cookie_entry = {
                            "name": c["name"],
                            "value": c["value"],
                            "path": c.get("path", "/"),
                        }
                        if "domain" in c and c["domain"]:
                            cookie_entry["domain"] = c["domain"]
                        elif default_url:
                            cookie_entry["url"] = default_url
                        cookies.append(cookie_entry)
            elif isinstance(data, dict):
                if "cookies" in data and isinstance(data["cookies"], list):
                    for c in data["cookies"]:
                        if isinstance(c, dict) and "name" in c and "value" in c:
                            cookie_entry = {
                                "name": c["name"],
                                "value": c["value"],
                                "path": c.get("path", "/"),
                            }
                            if "domain" in c and c["domain"]:
                                cookie_entry["domain"] = c["domain"]
                            elif default_url:
                                cookie_entry["url"] = default_url
                            cookies.append(cookie_entry)
                else:
                    for k, v in data.items():
                        cookie_entry = {
                            "name": str(k),
                            "value": str(v),
                            "path": "/",
                        }
                        if default_domain:
                            cookie_entry["domain"] = default_domain
                        cookies.append(cookie_entry)
        except Exception as e:
            print(f"[!] Error reading cookies from {cookies_file}: {e}")

    return cookies


# ------------------------------------------------------------------------------
# DOM In-Browser Engine Runners
# ------------------------------------------------------------------------------
def execute_axe_core(page, axe_script, tags=None):
    """
    Injects the official axe-core script and executes axe.run() directly in the page DOM.
    Returns the parsed axe-core results dictionary (violations, incomplete, passes, inapplicable, version).
    """
    page.evaluate(axe_script)
    axe_version = page.evaluate("() => typeof axe !== 'undefined' ? axe.version : 'unknown'")

    axe_options = {}
    if tags:
        axe_options["runOnly"] = {"type": "tag", "values": tags}

    run_script = """(options) => {
        return new Promise((resolve, reject) => {
            if (typeof axe === 'undefined') {
                reject(new Error('axe-core is not defined on the window object'));
                return;
            }
            axe.run(document, options)
                .then(results => resolve(results))
                .catch(err => reject(err));
        });
    }"""
    results = page.evaluate(run_script, axe_options)
    results["axe_version"] = axe_version
    return results


def execute_ibm_equal_access(page, ibm_script, policies=None):
    """
    Injects the official IBM Equal Access ace.js script and executes checker.check().
    Returns raw results, rule-to-checkpoint mapping (WCAG level + criteria), and engine version.
    """
    if policies is None:
        policies = DEFAULT_IBM_POLICIES

    page.evaluate(ibm_script)

    run_script = """async (policies) => {
        if (typeof ace === 'undefined' || !ace.Checker) {
            throw new Error('IBM Equal Access ace.Checker is not defined on the window object');
        }
        const checker = new ace.Checker();
        const ruleMap = {};
        for (const rs of (checker.rulesets || [])) {
            for (const cp of (rs.checkpoints || [])) {
                for (const r of (cp.rules || [])) {
                    if (!ruleMap[r.id]) {
                        ruleMap[r.id] = {
                            wcagLevel: cp.wcagLevel ? ('WCAG ' + cp.wcagLevel) : 'Best Practice',
                            criteria: cp.num || 'N/A',
                            checkpointName: cp.name || '',
                            summary: cp.summary || '',
                            level: r.level
                        };
                    }
                }
            }
        }
        const report = await checker.check(document, policies);
        return {
            results: report.results || [],
            ruleMap: ruleMap,
            ibm_version: 'IBM Equal Access v3.0+'
        };
    }"""
    return page.evaluate(run_script, policies)


def safe_write_csv(filepath, fieldnames, data_rows):
    """Writes data rows to CSV, handling file locks gracefully."""
    def write_data(f):
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(data_rows)

    try:
        with open(filepath, "w", newline="", encoding="utf-8") as f:
            write_data(f)
        return filepath
    except PermissionError:
        base, ext = os.path.splitext(filepath)
        fallback = f"{base}_latest{ext}"
        print(f"[!] Warning: '{filepath}' is open in another program (e.g. Excel). Saving to '{fallback}'.")
        with open(fallback, "w", newline="", encoding="utf-8") as f:
            write_data(f)
        return fallback


# ------------------------------------------------------------------------------
# Main Dual-Engine Scan Runner
# ------------------------------------------------------------------------------
def run_scan(
    sitemap_path="site_map.json",
    run_id=None,
    db_path=DEFAULT_DB_PATH,
    cookie=None,
    cookies_file=None,
    storage_state=None,
    tags=None,
    engine="both",
    ibm_policies=None,
    headless=True,
    output_dir=None,
    pages_data=None,
    on_progress=None,
    cancel_event=None,
    final_status="completed",
):
    """
    Main runner: iterates through pages discovered in sitemap_path (or pages_data), executes
    Deque axe-core and/or IBM Equal Access side-by-side, classifies violations
    against WCAG standards, records to SQLite database, and outputs side-by-side
    comparison and individual compliance reports.
    """
    if tags is None:
        tags = DEFAULT_WCAG_TAGS
    if ibm_policies is None:
        ibm_policies = DEFAULT_IBM_POLICIES

    out_dir = output_dir or "."
    os.makedirs(out_dir, exist_ok=True)

    def emit(msg, **extra):
        if on_progress:
            try:
                on_progress({"message": msg, **extra})
            except Exception:
                pass

    if pages_data is None:
        pages_data = load_sitemap_data(sitemap_path)
    target_pages = [
        (url, meta) for url, meta in pages_data.items()
        if meta.get("status") == 200 and meta.get("title") is not None
    ]

    if not target_pages:
        print("[!] No crawled pages with HTTP 200 found to scan.")
        emit("No crawled HTML pages with HTTP 200 found to scan.", stage="scanning", pages_scanned=0, total_to_scan=0)
        if run_id:
            try:
                finish_run(run_id, db_path=db_path)
            except Exception:
                pass
        return {
            "mode": engine,
            "total_pages_scanned": 0,
            "axe_total_issues": 0,
            "ibm_total_issues": 0,
            "pages": {},
        }

    if not run_id:
        try:
            run_id = get_latest_run_id(db_path)
        except Exception:
            run_id = None

    if run_id:
        try:
            from database import update_run_status
            update_run_status(run_id, "scanning", report_dir=output_dir, db_path=db_path)
        except Exception:
            pass

    # Load engine scripts according to requested mode
    axe_script = None
    ibm_script = None

    if engine in ("both", "axe"):
        axe_script = get_axe_script()
    if engine in ("both", "ibm"):
        ibm_script = get_ibm_script()

    emit(
        f"Starting dual-engine WCAG scan ({engine}) across {len(target_pages)} pages",
        stage="scanning",
        pages_scanned=0,
        total_to_scan=len(target_pages),
    )

    print(f"[*] Starting WCAG compliance scan across {len(target_pages)} pages.")
    if engine == "both":
        print("    Mode: DUAL ENGINE SIDE-BY-SIDE COMPARISON")
        print("    Engine 1: Official Deque axe-core (https://github.com/dequelabs/axe-core)")
        print("    Engine 2: Official IBM Equal Access (https://github.com/IBMa/equal-access)")
    elif engine == "axe":
        print("    Engine: Official Deque axe-core (https://github.com/dequelabs/axe-core)")
    elif engine == "ibm":
        print("    Engine: Official IBM Equal Access (https://github.com/IBMa/equal-access)")
    print(f"    Target Standards: WCAG Level A, Level AA, Level AAA (2.0 / 2.1 / 2.2)")
    if run_id:
        print(f"    Recording to Database: {db_path} (Run: {run_id})\n")
    else:
        print(f"    Database: {db_path}\n")

    all_page_results = {}
    axe_detailed_rows = []
    axe_page_summary_rows = []
    ibm_detailed_rows = []
    ibm_page_summary_rows = []
    comparison_page_rows = []
    comparison_criteria_rows = []

    active_axe_version = "unknown"
    active_ibm_version = "unknown"

    with sync_playwright() as pw:
        browser = None
        for channel in [None, "chrome", "msedge"]:
            try:
                browser = pw.chromium.launch(headless=headless, channel=channel)
                break
            except Exception:
                continue
        if not browser:
            browser = pw.chromium.launch(headless=headless)

        context_kwargs = {}
        if storage_state:
            context_kwargs["storage_state"] = storage_state
        context = browser.new_context(**context_kwargs)

        cookie_list = load_playwright_cookies(
            cookie_str=cookie,
            cookies_file=cookies_file,
            default_url=target_pages[0][0] if target_pages else None
        )
        if cookie_list:
            try:
                context.add_cookies(cookie_list)
                print(f"[*] Injected {len(cookie_list)} session cookies into Playwright context.")
            except Exception as e:
                print(f"[!] Warning: failed to inject cookies: {e}")

        page = context.new_page()

        try:
            for i, (url, meta) in enumerate(target_pages, 1):
                if cancel_event and cancel_event.is_set():
                    print("\n[!] WCAG scan cancelled by user.")
                    emit("WCAG scan cancelled by user.", stage="cancelled", pages_scanned=i - 1, total_to_scan=len(target_pages))
                    break
                title = meta.get("title", "")
                depth = meta.get("depth", 0)
                print(f"[{i}/{len(target_pages)}] Scanning (depth {depth}): {url}")
                emit(
                    f"[{i}/{len(target_pages)}] Scanning {url} ({engine})",
                    stage="scanning",
                    pages_scanned=i - 1,
                    total_to_scan=len(target_pages),
                    current_url=url,
                )

                axe_raw = None
                ibm_raw = None
                scan_error = None

                try:
                    page.goto(url, wait_until="load", timeout=30000)
                    if axe_script:
                        axe_raw = execute_axe_core(page, axe_script, tags=tags)
                        active_axe_version = axe_raw.get("axe_version", active_axe_version)
                    if ibm_script:
                        ibm_raw = execute_ibm_equal_access(page, ibm_script, policies=ibm_policies)
                        active_ibm_version = ibm_raw.get("ibm_version", active_ibm_version)
                except Exception as e:
                    scan_error = str(e)
                    print(f"  [Error scanning {url}]: {scan_error}")

                # ------------------------------------------------------------------
                # 1. Process Axe-Core Results
                # ------------------------------------------------------------------
                axe_page_rows = []
                axe_compliance_str = "N/A"
                axe_level_counts = {"WCAG A": 0, "WCAG AA": 0, "WCAG AAA": 0, "Best Practice": 0}
                axe_impact_counts = {"critical": 0, "serious": 0, "moderate": 0, "minor": 0}
                axe_violations = []

                if axe_raw and not scan_error:
                    axe_violations = axe_raw.get("violations", [])
                    for v in axe_violations:
                        level = classify_wcag_level(v.get("tags", []))
                        criteria = format_wcag_criteria(v.get("tags", []))
                        impact = v.get("impact", "moderate")
                        nodes = v.get("nodes", [])

                        axe_level_counts[level] = axe_level_counts.get(level, 0) + 1
                        if impact in axe_impact_counts:
                            axe_impact_counts[impact] += 1

                        sample_selector = " ".join(nodes[0].get("target", [])) if nodes else ""
                        sample_html = (nodes[0].get("html") or "").replace("\n", " ").strip()[:150] if nodes else ""
                        failure_summary = (nodes[0].get("failureSummary") or "").replace("\n", " ").strip()[:200] if nodes else ""

                        row = {
                            "page_url": url,
                            "page_title": title,
                            "depth": depth,
                            "wcag_level": level,
                            "wcag_criteria": criteria,
                            "impact": impact,
                            "rule_id": v.get("id", ""),
                            "instances": len(nodes),
                            "description": v.get("help", ""),
                            "failing_selector_sample": sample_selector,
                            "failing_html_sample": sample_html,
                            "failure_summary": failure_summary,
                            "help_url": v.get("helpUrl", ""),
                            "engine": "axe-core"
                        }
                        axe_page_rows.append(row)
                        axe_detailed_rows.append(row)

                    a_fail = axe_level_counts["WCAG A"] > 0
                    aa_fail = axe_level_counts["WCAG AA"] > 0
                    aaa_fail = axe_level_counts["WCAG AAA"] > 0

                    if not (a_fail or aa_fail or aaa_fail):
                        axe_compliance_str = "WCAG AAA Compliant (Full Pass)"
                    elif not (a_fail or aa_fail) and aaa_fail:
                        axe_compliance_str = "WCAG AA Compliant (Failed AAA)"
                    elif not a_fail and aa_fail:
                        axe_compliance_str = "WCAG A Compliant (Failed AA & AAA)"
                    else:
                        axe_compliance_str = "Non-Compliant (Failed Level A Baseline)"

                    axe_page_summary_rows.append({
                        "page_url": url,
                        "page_title": title,
                        "depth": depth,
                        "wcag_a_status": "PASS" if not a_fail else f"FAIL ({axe_level_counts['WCAG A']} rules)",
                        "wcag_aa_status": "PASS" if not aa_fail else f"FAIL ({axe_level_counts['WCAG AA']} rules)",
                        "wcag_aaa_status": "PASS" if not aaa_fail else f"FAIL ({axe_level_counts['WCAG AAA']} rules)",
                        "overall_compliance": axe_compliance_str,
                        "total_violations": len(axe_violations),
                        "critical_count": axe_impact_counts["critical"],
                        "serious_count": axe_impact_counts["serious"],
                        "moderate_count": axe_impact_counts["moderate"],
                        "minor_count": axe_impact_counts["minor"],
                    })

                    if run_id:
                        try:
                            record_wcag_page_results(
                                run_id=run_id,
                                url=url,
                                title=title,
                                depth=depth,
                                compliance_summary={
                                    "level_a": "PASS" if not a_fail else "FAIL",
                                    "level_aa": "PASS" if not aa_fail else "FAIL",
                                    "level_aaa": "PASS" if not aaa_fail else "FAIL",
                                    "overall": axe_compliance_str,
                                },
                                violations=axe_violations,
                                engine="axe-core",
                                db_path=db_path
                            )
                        except Exception as dbe:
                            print(f"  [!] Note: could not write axe results to database: {dbe}")

                elif scan_error:
                    axe_page_summary_rows.append({
                        "page_url": url,
                        "page_title": title,
                        "depth": depth,
                        "wcag_a_status": "ERROR",
                        "wcag_aa_status": "ERROR",
                        "wcag_aaa_status": "ERROR",
                        "overall_compliance": f"Scan Error: {scan_error}",
                        "total_violations": 0,
                        "critical_count": 0,
                        "serious_count": 0,
                        "moderate_count": 0,
                        "minor_count": 0,
                    })

                # ------------------------------------------------------------------
                # 2. Process IBM Equal Access Results
                # ------------------------------------------------------------------
                ibm_page_rows = []
                ibm_compliance_str = "N/A"
                ibm_level_counts = {"WCAG A": 0, "WCAG AA": 0, "WCAG AAA": 0, "Best Practice": 0}
                ibm_impact_counts = {"violation": 0, "potential": 0, "recommendation": 0, "manual": 0}
                ibm_grouped_violations = {}

                if ibm_raw and not scan_error:
                    raw_items = ibm_raw.get("results", [])
                    rule_map = ibm_raw.get("ruleMap", {})

                    # Filter and group violations and recommendations by ruleId
                    for item in raw_items:
                        val = item.get("value", ["", ""])
                        val_type = val[0]   # VIOLATION / RECOMMENDATION / INFORMATION
                        val_status = val[1] # FAIL / POTENTIAL / PASS / MANUAL

                        if val_status == "PASS":
                            continue
                        elif val_status == "POTENTIAL":
                            ibm_impact_counts["potential"] += 1
                            continue
                        elif val_status == "MANUAL":
                            ibm_impact_counts["manual"] += 1
                            continue
                        elif val_status == "FAIL":
                            if val_type == "VIOLATION":
                                ibm_impact_counts["violation"] += 1
                            elif val_type == "RECOMMENDATION":
                                ibm_impact_counts["recommendation"] += 1
                                continue
                            else:
                                continue

                        rid = item.get("ruleId", "")
                        if rid not in ibm_grouped_violations:
                            meta = rule_map.get(rid, {})
                            ibm_grouped_violations[rid] = {
                                "rule_id": rid,
                                "wcag_level": meta.get("wcagLevel", "WCAG A"),
                                "wcag_criteria": meta.get("criteria", "N/A"),
                                "checkpoint_name": meta.get("checkpointName", ""),
                                "description": item.get("message", "") or meta.get("summary", ""),
                                "help_url": f"https://ibma.github.io/equal-access/rules/v4/help/{rid}.html",
                                "nodes": []
                            }

                        node_dom = item.get("path", {}).get("dom", "")
                        node_html = (item.get("snippet") or "").replace("\n", " ").strip()
                        ibm_grouped_violations[rid]["nodes"].append({
                            "target": [node_dom],
                            "html": node_html,
                            "failureSummary": item.get("message", "")
                        })

                    for rid, gv in ibm_grouped_violations.items():
                        lvl = gv["wcag_level"]
                        ibm_level_counts[lvl] = ibm_level_counts.get(lvl, 0) + 1

                        # Map impact severity for parity with axe-core
                        if lvl == "WCAG A":
                            impact = "critical"
                        elif lvl == "WCAG AA":
                            impact = "serious"
                        elif lvl == "WCAG AAA":
                            impact = "moderate"
                        else:
                            impact = "minor"

                        sample_sel = gv["nodes"][0]["target"][0] if gv["nodes"] else ""
                        sample_snip = gv["nodes"][0]["html"][:150] if gv["nodes"] else ""
                        fail_summary = gv["nodes"][0]["failureSummary"][:200] if gv["nodes"] else ""

                        row = {
                            "page_url": url,
                            "page_title": title,
                            "depth": depth,
                            "wcag_level": lvl,
                            "wcag_criteria": gv["wcag_criteria"],
                            "impact": impact,
                            "rule_id": rid,
                            "instances": len(gv["nodes"]),
                            "description": gv["description"],
                            "failing_selector_sample": sample_sel,
                            "failing_html_sample": sample_snip,
                            "failure_summary": fail_summary,
                            "help_url": gv["help_url"],
                            "engine": "ibm-equal-access"
                        }
                        ibm_page_rows.append(row)
                        ibm_detailed_rows.append(row)

                    ibm_a_fail = ibm_level_counts["WCAG A"] > 0
                    ibm_aa_fail = ibm_level_counts["WCAG AA"] > 0
                    ibm_aaa_fail = ibm_level_counts["WCAG AAA"] > 0

                    if not (ibm_a_fail or ibm_aa_fail or ibm_aaa_fail):
                        ibm_compliance_str = "WCAG AAA Compliant (Full Pass)"
                    elif not (ibm_a_fail or ibm_aa_fail) and ibm_aaa_fail:
                        ibm_compliance_str = "WCAG AA Compliant (Failed AAA)"
                    elif not ibm_a_fail and ibm_aa_fail:
                        ibm_compliance_str = "WCAG A Compliant (Failed AA & AAA)"
                    else:
                        ibm_compliance_str = "Non-Compliant (Failed Level A Baseline)"

                    ibm_page_summary_rows.append({
                        "page_url": url,
                        "page_title": title,
                        "depth": depth,
                        "wcag_a_status": "PASS" if not ibm_a_fail else f"FAIL ({ibm_level_counts['WCAG A']} rules)",
                        "wcag_aa_status": "PASS" if not ibm_aa_fail else f"FAIL ({ibm_level_counts['WCAG AA']} rules)",
                        "wcag_aaa_status": "PASS" if not ibm_aaa_fail else f"FAIL ({ibm_level_counts['WCAG AAA']} rules)",
                        "overall_compliance": ibm_compliance_str,
                        "total_violations": len(ibm_grouped_violations),
                        "violation_count": ibm_impact_counts["violation"],
                        "potential_count": ibm_impact_counts["potential"],
                        "recommendation_count": ibm_impact_counts["recommendation"],
                        "manual_count": ibm_impact_counts["manual"],
                    })

                    if run_id:
                        try:
                            record_wcag_page_results(
                                run_id=run_id,
                                url=url,
                                title=title,
                                depth=depth,
                                compliance_summary={
                                    "level_a": "PASS" if not ibm_a_fail else "FAIL",
                                    "level_aa": "PASS" if not ibm_aa_fail else "FAIL",
                                    "level_aaa": "PASS" if not ibm_aaa_fail else "FAIL",
                                    "overall": ibm_compliance_str,
                                },
                                violations=list(ibm_grouped_violations.values()),
                                engine="ibm-equal-access",
                                db_path=db_path
                            )
                        except Exception as dbe:
                            print(f"  [!] Note: could not write IBM results to database: {dbe}")

                elif scan_error:
                    ibm_page_summary_rows.append({
                        "page_url": url,
                        "page_title": title,
                        "depth": depth,
                        "wcag_a_status": "ERROR",
                        "wcag_aa_status": "ERROR",
                        "wcag_aaa_status": "ERROR",
                        "overall_compliance": f"Scan Error: {scan_error}",
                        "total_violations": 0,
                        "violation_count": 0,
                        "potential_count": 0,
                        "recommendation_count": 0,
                        "manual_count": 0,
                    })

                # ------------------------------------------------------------------
                # 3. Build Side-by-Side Comparison for this Page
                # ------------------------------------------------------------------
                if engine == "both" and not scan_error:
                    axe_tot = len(axe_violations)
                    ibm_tot = len(ibm_grouped_violations)

                    axe_a_pass = axe_level_counts["WCAG A"] == 0
                    ibm_a_pass = ibm_level_counts["WCAG A"] == 0
                    a_agree = "AGREE" if (axe_a_pass == ibm_a_pass) else "DIVERGE"

                    axe_aa_pass = axe_level_counts["WCAG AA"] == 0
                    ibm_aa_pass = ibm_level_counts["WCAG AA"] == 0
                    aa_agree = "AGREE" if (axe_aa_pass == ibm_aa_pass) else "DIVERGE"

                    axe_aaa_pass = axe_level_counts["WCAG AAA"] == 0
                    ibm_aaa_pass = ibm_level_counts["WCAG AAA"] == 0
                    aaa_agree = "AGREE" if (axe_aaa_pass == ibm_aaa_pass) else "DIVERGE"

                    overall_agree = "AGREE" if (a_agree == "AGREE" and aa_agree == "AGREE") else "DIVERGE"

                    # Criteria sets comparison
                    axe_crit_set = set()
                    for r in axe_page_rows:
                        if r["wcag_criteria"] and r["wcag_criteria"] != "N/A":
                            for c in r["wcag_criteria"].split(","):
                                axe_crit_set.add(c.strip())

                    ibm_crit_set = set()
                    for r in ibm_page_rows:
                        if r["wcag_criteria"] and r["wcag_criteria"] != "N/A":
                            for c in r["wcag_criteria"].split(","):
                                ibm_crit_set.add(c.strip())

                    common_crit = sorted(list(axe_crit_set & ibm_crit_set))
                    axe_only_crit = sorted(list(axe_crit_set - ibm_crit_set))
                    ibm_only_crit = sorted(list(ibm_crit_set - axe_crit_set))

                    comp_row = {
                        "page_url": url,
                        "page_title": title,
                        "depth": depth,
                        "axe_total_violations": axe_tot,
                        "ibm_total_violations": ibm_tot,
                        "violations_diff": axe_tot - ibm_tot,
                        "axe_a_status": "PASS" if axe_a_pass else f"FAIL ({axe_level_counts['WCAG A']})",
                        "ibm_a_status": "PASS" if ibm_a_pass else f"FAIL ({ibm_level_counts['WCAG A']})",
                        "a_agreement": a_agree,
                        "axe_aa_status": "PASS" if axe_aa_pass else f"FAIL ({axe_level_counts['WCAG AA']})",
                        "ibm_aa_status": "PASS" if ibm_aa_pass else f"FAIL ({ibm_level_counts['WCAG AA']})",
                        "aa_agreement": aa_agree,
                        "axe_aaa_status": "PASS" if axe_aaa_pass else f"FAIL ({axe_level_counts['WCAG AAA']})",
                        "ibm_aaa_status": "PASS" if ibm_aaa_pass else f"FAIL ({ibm_level_counts['WCAG AAA']})",
                        "aaa_agreement": aaa_agree,
                        "axe_overall_compliance": axe_compliance_str,
                        "ibm_overall_compliance": ibm_compliance_str,
                        "overall_agreement": overall_agree,
                        "axe_critical_count": axe_impact_counts["critical"],
                        "axe_serious_count": axe_impact_counts["serious"],
                        "axe_moderate_count": axe_impact_counts["moderate"],
                        "axe_minor_count": axe_impact_counts["minor"],
                        "ibm_violation_count": ibm_impact_counts["violation"],
                        "ibm_potential_count": ibm_impact_counts["potential"],
                        "ibm_recommendation_count": ibm_impact_counts["recommendation"],
                        "ibm_manual_count": ibm_impact_counts["manual"],
                        "common_criteria": ", ".join(common_crit),
                        "axe_only_criteria": ", ".join(axe_only_crit),
                        "ibm_only_criteria": ", ".join(ibm_only_crit),
                    }
                    comparison_page_rows.append(comp_row)

                    if run_id:
                        try:
                            record_page_comparison(
                                run_id=run_id,
                                url=url,
                                comparison_data=comp_row,
                                db_path=db_path
                            )
                        except Exception as dbe:
                            print(f"  [!] Note: could not write comparison to database: {dbe}")

                    # Build detailed criteria-level side-by-side rows
                    all_crit_on_page = sorted(list(axe_crit_set | ibm_crit_set))
                    for c in all_crit_on_page:
                        c_axe_rows = [r for r in axe_page_rows if c in [x.strip() for x in r["wcag_criteria"].split(",")]]
                        c_ibm_rows = [r for r in ibm_page_rows if c in [x.strip() for x in r["wcag_criteria"].split(",")]]

                        if c_axe_rows and c_ibm_rows:
                            status = "Both Engines (Consensus)"
                            lvl = c_axe_rows[0]["wcag_level"]
                        elif c_axe_rows:
                            status = "Deque axe-core Only"
                            lvl = c_axe_rows[0]["wcag_level"]
                        else:
                            status = "IBM Equal Access Only"
                            lvl = c_ibm_rows[0]["wcag_level"]

                        axe_r_str = "; ".join(sorted(set(r["rule_id"] for r in c_axe_rows))) if c_axe_rows else "None"
                        axe_imp = c_axe_rows[0]["impact"] if c_axe_rows else "N/A"
                        axe_inst = sum(r["instances"] for r in c_axe_rows)
                        axe_desc = c_axe_rows[0]["description"] if c_axe_rows else "Not flagged by axe-core"

                        ibm_r_str = "; ".join(sorted(set(r["rule_id"] for r in c_ibm_rows))) if c_ibm_rows else "None"
                        ibm_imp = c_ibm_rows[0]["impact"] if c_ibm_rows else "N/A"
                        ibm_inst = sum(r["instances"] for r in c_ibm_rows)
                        ibm_desc = c_ibm_rows[0]["description"] if c_ibm_rows else "Not flagged by IBM Equal Access"

                        sel_sample = (c_axe_rows[0]["failing_selector_sample"] if c_axe_rows and c_axe_rows[0]["failing_selector_sample"]
                                      else (c_ibm_rows[0]["failing_selector_sample"] if c_ibm_rows else ""))
                        html_sample = (c_axe_rows[0]["failing_html_sample"] if c_axe_rows and c_axe_rows[0]["failing_html_sample"]
                                       else (c_ibm_rows[0]["failing_html_sample"] if c_ibm_rows else ""))

                        comparison_criteria_rows.append({
                            "page_url": url,
                            "page_title": title,
                            "depth": depth,
                            "wcag_criteria": c,
                            "wcag_level": lvl,
                            "detection_status": status,
                            "axe_rule_id": axe_r_str,
                            "axe_impact": axe_imp,
                            "axe_instances": axe_inst,
                            "axe_description": axe_desc,
                            "ibm_rule_id": ibm_r_str,
                            "ibm_impact": ibm_imp,
                            "ibm_instances": ibm_inst,
                            "ibm_message": ibm_desc,
                            "sample_selector": sel_sample,
                            "sample_html": html_sample,
                        })

                    print(f"  -> Axe-Core: {axe_tot} violations ({axe_compliance_str})")
                    print(f"  -> IBM Equal Access: {ibm_tot} violations ({ibm_compliance_str})")
                    print(f"  -> Agreement: {overall_agree} (Common Criteria: {len(common_crit)})")

                all_page_results[url] = {
                    "title": title,
                    "depth": depth,
                    "scan_error": scan_error,
                    "axe_core": {
                        "version": active_axe_version,
                        "overall_compliance": axe_compliance_str,
                        "violations_count": len(axe_violations),
                        "violations": axe_page_rows
                    } if axe_raw else None,
                    "ibm_equal_access": {
                        "version": active_ibm_version,
                        "overall_compliance": ibm_compliance_str,
                        "violations_count": len(ibm_grouped_violations),
                        "violations": ibm_page_rows,
                        "potential_issues": ibm_impact_counts["potential"]
                    } if ibm_raw else None,
                    "side_by_side": comp_row if (engine == "both" and not scan_error) else None
                }

                emit(
                    f"Scanned [{i}/{len(target_pages)}] {url} (Axe: {len(axe_violations)}, IBM: {len(ibm_grouped_violations)})",
                    stage="scanning",
                    pages_scanned=i,
                    total_to_scan=len(target_pages),
                    violations_so_far=len(axe_detailed_rows),
                    current_url=url,
                )
        finally:
            browser.close()

    if run_id:
        try:
            finish_run(run_id, db_path=db_path, status=final_status)
            print(f"\n[*] Audit run '{run_id}' successfully finalized in database ({db_path}).")
        except Exception as dbe:
            print(f"[!] Warning: failed to finalize run in database: {dbe}")

    # --------------------------------------------------------------------------
    # Write Reports to CSV & JSON
    # --------------------------------------------------------------------------
    created_reports = []
    total_p = len(target_pages)
    agreed_p = sum(1 for r in comparison_page_rows if r["overall_agreement"] == "AGREE")
    both_crit = set()
    axe_only_all = set()
    ibm_only_all = set()

    # 1. Side-by-Side Page Comparison Matrix CSV
    if comparison_page_rows:
        comp_fields = [
            "page_url", "page_title", "depth",
            "axe_total_violations", "ibm_total_violations", "violations_diff",
            "axe_a_status", "ibm_a_status", "a_agreement",
            "axe_aa_status", "ibm_aa_status", "aa_agreement",
            "axe_aaa_status", "ibm_aaa_status", "aaa_agreement",
            "axe_overall_compliance", "ibm_overall_compliance", "overall_agreement",
            "axe_critical_count", "axe_serious_count", "axe_moderate_count", "axe_minor_count",
            "ibm_violation_count", "ibm_potential_count", "ibm_recommendation_count", "ibm_manual_count",
            "common_criteria", "axe_only_criteria", "ibm_only_criteria"
        ]
        safe_write_csv(os.path.join(out_dir, "wcag_page_comparison.csv"), comp_fields, comparison_page_rows)
        created_reports.append(("wcag_page_comparison.csv", "Side-by-side Page Matrix: Axe-Core vs IBM Equal Access"))

    # 2. Side-by-Side Detailed Criteria Comparison CSV
    if comparison_criteria_rows:
        criteria_fields = [
            "page_url", "page_title", "depth", "wcag_criteria", "wcag_level", "detection_status",
            "axe_rule_id", "axe_impact", "axe_instances", "axe_description",
            "ibm_rule_id", "ibm_impact", "ibm_instances", "ibm_message",
            "sample_selector", "sample_html"
        ]
        # Sort by URL -> Criteria
        comparison_criteria_rows.sort(key=lambda r: (r["page_url"], r["wcag_criteria"]))
        safe_write_csv(os.path.join(out_dir, "wcag_comparison_report.csv"), criteria_fields, comparison_criteria_rows)
        created_reports.append(("wcag_comparison_report.csv", "Side-by-side Detailed Criteria & Rule Comparison"))

        # 3. Side-by-Side Site Summary Comparison CSV
        total_p = len(target_pages)
        agreed_p = sum(1 for r in comparison_page_rows if r["overall_agreement"] == "AGREE")
        a_agreed_p = sum(1 for r in comparison_page_rows if r["a_agreement"] == "AGREE")
        aa_agreed_p = sum(1 for r in comparison_page_rows if r["aa_agreement"] == "AGREE")
        all_crit_flagged = set(r["wcag_criteria"] for r in comparison_criteria_rows)
        both_crit = set(r["wcag_criteria"] for r in comparison_criteria_rows if r["detection_status"] == "Both Engines (Consensus)")
        axe_only_all = set(r["wcag_criteria"] for r in comparison_criteria_rows if r["detection_status"] == "Deque axe-core Only") - both_crit
        ibm_only_all = set(r["wcag_criteria"] for r in comparison_criteria_rows if r["detection_status"] == "IBM Equal Access Only") - both_crit

        site_summary_rows = [
            {"metric": "Total Pages Audited", "axe_core": total_p, "ibm_equal_access": total_p, "comparison_agreement": "100%"},
            {"metric": "Total Violations Found", "axe_core": len(axe_detailed_rows), "ibm_equal_access": len(ibm_detailed_rows), "comparison_agreement": f"Diff: {len(axe_detailed_rows) - len(ibm_detailed_rows)}"},
            {"metric": "Pages with Consensus Overall Compliance", "axe_core": f"{agreed_p}/{total_p}", "ibm_equal_access": f"{agreed_p}/{total_p}", "comparison_agreement": f"{(agreed_p/total_p)*100:.1f}% Agreement"},
            {"metric": "Level A Pass/Fail Agreement", "axe_core": f"{a_agreed_p}/{total_p}", "ibm_equal_access": f"{a_agreed_p}/{total_p}", "comparison_agreement": f"{(a_agreed_p/total_p)*100:.1f}% Agreement"},
            {"metric": "Level AA Pass/Fail Agreement", "axe_core": f"{aa_agreed_p}/{total_p}", "ibm_equal_access": f"{aa_agreed_p}/{total_p}", "comparison_agreement": f"{(aa_agreed_p/total_p)*100:.1f}% Agreement"},
            {"metric": "Total Unique WCAG Criteria Flagged", "axe_core": len(set(r['wcag_criteria'] for r in axe_detailed_rows if r['wcag_criteria'] != 'N/A')), "ibm_equal_access": len(set(r['wcag_criteria'] for r in ibm_detailed_rows if r['wcag_criteria'] != 'N/A')), "comparison_agreement": f"{len(all_crit_flagged)} Combined"},
            {"metric": "Criteria Detected by Both Engines", "axe_core": len(both_crit), "ibm_equal_access": len(both_crit), "comparison_agreement": ", ".join(sorted(both_crit)) or "None"},
            {"metric": "Criteria Detected Exclusively by One Engine", "axe_core": f"Axe only: {len(axe_only_all)} ({', '.join(sorted(axe_only_all)) or 'None'})", "ibm_equal_access": f"IBM only: {len(ibm_only_all)} ({', '.join(sorted(ibm_only_all)) or 'None'})", "comparison_agreement": "Divergent Rules"},
        ]
        safe_write_csv(os.path.join(out_dir, "wcag_comparison_summary.csv"), ["metric", "axe_core", "ibm_equal_access", "comparison_agreement"], site_summary_rows)
        created_reports.append(("wcag_comparison_summary.csv", "Site-wide Side-by-side Executive Comparison Summary"))

    # 4. Standard Hierarchical Compliance Report CSV (Axe-Core, preserves existing contract)
    if axe_detailed_rows:
        axe_detailed_rows.sort(
            key=lambda r: (
                r["page_url"],
                LEVEL_ORDER.get(r["wcag_level"], 99),
                IMPACT_ORDER.get(r["impact"], 99),
                r["wcag_criteria"],
                r["rule_id"],
            )
        )
        compliance_fields = [
            "page_url", "page_title", "depth", "wcag_level", "wcag_criteria",
            "impact", "rule_id", "instances", "description",
            "failing_selector_sample", "failing_html_sample", "failure_summary", "help_url", "engine"
        ]
        safe_write_csv(os.path.join(out_dir, "wcag_compliance_report.csv"), compliance_fields, axe_detailed_rows)
        safe_write_csv(os.path.join(out_dir, "wcag_axe_compliance_report.csv"), compliance_fields, axe_detailed_rows)
        created_reports.append(("wcag_compliance_report.csv", "Hierarchical breakdown labeled WCAG A, AA, AAA (Axe-Core)"))

    # 5. Standard Page Compliance Matrix CSV (Axe-Core, preserves existing contract)
    if axe_page_summary_rows:
        page_fields = [
            "page_url", "page_title", "depth",
            "wcag_a_status", "wcag_aa_status", "wcag_aaa_status",
            "overall_compliance", "total_violations",
            "critical_count", "serious_count", "moderate_count", "minor_count"
        ]
        safe_write_csv(os.path.join(out_dir, "wcag_page_compliance.csv"), page_fields, axe_page_summary_rows)
        safe_write_csv(os.path.join(out_dir, "wcag_axe_page_compliance.csv"), page_fields, axe_page_summary_rows)
        created_reports.append(("wcag_page_compliance.csv", "Page-by-page A / AA / AAA pass/fail matrix (Axe-Core)"))

    # 6. Standard Summary CSV (backwards compatibility)
    if axe_detailed_rows:
        summary_fields = ["page", "wcag_level", "rule", "impact", "wcag_criteria", "description", "instances", "help_url"]
        legacy_rows = [{
            "page": r["page_url"],
            "wcag_level": r["wcag_level"],
            "rule": r["rule_id"],
            "impact": r["impact"],
            "wcag_criteria": r["wcag_criteria"],
            "description": r["description"],
            "instances": r["instances"],
            "help_url": r["help_url"],
        } for r in axe_detailed_rows]
        safe_write_csv(os.path.join(out_dir, "wcag_summary.csv"), summary_fields, legacy_rows)
        created_reports.append(("wcag_summary.csv", "Standard violation summary"))

    # 7. IBM Equal Access Individual Reports
    if ibm_detailed_rows:
        ibm_detailed_rows.sort(
            key=lambda r: (
                r["page_url"],
                LEVEL_ORDER.get(r["wcag_level"], 99),
                IMPACT_ORDER.get(r["impact"], 99),
                r["wcag_criteria"],
                r["rule_id"],
            )
        )
        compliance_fields = [
            "page_url", "page_title", "depth", "wcag_level", "wcag_criteria",
            "impact", "rule_id", "instances", "description",
            "failing_selector_sample", "failing_html_sample", "failure_summary", "help_url", "engine"
        ]
        safe_write_csv(os.path.join(out_dir, "wcag_ibm_compliance_report.csv"), compliance_fields, ibm_detailed_rows)
        created_reports.append(("wcag_ibm_compliance_report.csv", "Hierarchical breakdown labeled WCAG A, AA, AAA (IBM Equal Access)"))

    if ibm_page_summary_rows:
        ibm_page_fields = [
            "page_url", "page_title", "depth",
            "wcag_a_status", "wcag_aa_status", "wcag_aaa_status",
            "overall_compliance", "total_violations",
            "violation_count", "potential_count", "recommendation_count", "manual_count"
        ]
        safe_write_csv(os.path.join(out_dir, "wcag_ibm_page_compliance.csv"), ibm_page_fields, ibm_page_summary_rows)
        created_reports.append(("wcag_ibm_page_compliance.csv", "Page-by-page A / AA / AAA pass/fail matrix (IBM Equal Access)"))

    # 8. Unified Dual-Engine JSON Output
    output_json_payload = {
        "metadata": {
            "mode": engine,
            "engines": [
                {"name": "Deque axe-core", "version": active_axe_version, "url": "https://github.com/dequelabs/axe-core"},
                {"name": "IBM Equal Access", "version": active_ibm_version, "url": "https://github.com/IBMa/equal-access"}
            ] if engine == "both" else [{"name": "axe-core" if engine == "axe" else "IBM Equal Access"}],
            "scan_timestamp": datetime.utcnow().isoformat() + "Z",
            "standards_checked": tags,
            "total_pages_scanned": len(target_pages),
            "axe_total_issues": len(axe_detailed_rows),
            "ibm_total_issues": len(ibm_detailed_rows),
            "comparison_metrics": {
                "overall_agreement_pages": sum(1 for r in comparison_page_rows if r["overall_agreement"] == "AGREE"),
                "total_pages": len(comparison_page_rows),
                "criteria_overlap_count": len(both_crit) if comparison_criteria_rows else 0,
                "axe_only_criteria_count": len(axe_only_all) if comparison_criteria_rows else 0,
                "ibm_only_criteria_count": len(ibm_only_all) if comparison_criteria_rows else 0,
            } if comparison_page_rows else None,
            "run_id": run_id,
        },
        "pages": all_page_results,
    }

    with open(os.path.join(out_dir, "wcag_results.json"), "w", encoding="utf-8") as f:
        json.dump(output_json_payload, f, indent=2, ensure_ascii=False)
    created_reports.append(("wcag_results.json", "Comprehensive dual-engine JSON with DOM elements & comparison"))

    with open(os.path.join(out_dir, "wcag_comparison_results.json"), "w", encoding="utf-8") as f:
        json.dump(output_json_payload, f, indent=2, ensure_ascii=False)
    created_reports.append(("wcag_comparison_results.json", "Full comparison JSON report"))

    # Print executive conclusion
    print("\n" + "=" * 80)
    print("  DUAL-ENGINE WCAG ACCESSIBILITY SCAN & COMPARISON COMPLETED")
    print(f"  Engine 1: Deque axe-core v{active_axe_version}")
    print(f"  Engine 2: IBM Equal Access v{active_ibm_version}")
    print(f"  Pages Scanned: {len(target_pages)}")
    print(f"  Axe-Core Issues: {len(axe_detailed_rows)} | IBM Equal Access Issues: {len(ibm_detailed_rows)}")
    if comparison_page_rows:
        pct = (agreed_p / total_p) * 100 if total_p else 0
        print(f"  Overall Engine Agreement: {agreed_p}/{total_p} pages ({pct:.1f}%)")
    print("=" * 80)
    for fname, desc in created_reports:
        print(f"  -> {os.path.join(out_dir, fname):<30} ({desc})")
    print("=" * 80 + "\n")

    return output_json_payload["metadata"]


def parse_args():
    parser = argparse.ArgumentParser(
        description="Runs official Deque axe-core and IBM Equal Access accessibility audits side-by-side across WCAG standards on site_map.json."
    )
    parser.add_argument(
        "sitemap",
        nargs="?",
        default="site_map.json",
        help="Path to site_map.json (default: site_map.json)"
    )
    parser.add_argument(
        "--engine",
        choices=["both", "axe", "ibm"],
        default="both",
        help="Audit engine to execute: 'both' (Axe-Core & IBM Equal Access side by side), 'axe', or 'ibm' (default: both)"
    )
    parser.add_argument(
        "--tags",
        nargs="+",
        default=DEFAULT_WCAG_TAGS,
        help="Axe-core rule tags to run (default: WCAG 2.0 / 2.1 / 2.2 A, AA, AAA tags)"
    )
    parser.add_argument(
        "--ibm-policies",
        nargs="+",
        default=DEFAULT_IBM_POLICIES,
        help="IBM Equal Access policies to evaluate (default: IBM_Accessibility)"
    )
    parser.add_argument(
        "--cookie",
        help="Raw cookie string for authentication (e.g. 'sessionid=abc123; user_id=456')"
    )
    parser.add_argument(
        "--cookies-file",
        help="Path to a JSON cookies file exported from your browser"
    )
    parser.add_argument(
        "--storage-state",
        help="Path to Playwright storage_state.json authentication state"
    )
    parser.add_argument(
        "--db",
        default=DEFAULT_DB_PATH,
        help=f"Path to SQLite database (default: {DEFAULT_DB_PATH})"
    )
    parser.add_argument(
        "--run-id",
        help="Specific crawl run ID to associate results with (defaults to latest)"
    )
    parser.add_argument(
        "--update-axe",
        action="store_true",
        help="Force download and update the bundled axe.min.js to the latest release."
    )
    parser.add_argument(
        "--update-ibm",
        action="store_true",
        help="Force download/update the IBM Equal Access ace.js engine bundle."
    )
    parser.add_argument(
        "--no-headless",
        action="store_true",
        help="Launch the browser in visible mode (default: headless)"
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()

    if args.update_axe:
        download_official_axe(force=True)
        print("[*] Axe-core update completed.")
        sys.exit(0)

    if args.update_ibm:
        download_official_ibm(force=True)
        print("[*] IBM Equal Access update completed.")
        sys.exit(0)

    storage_state = args.storage_state
    cookies_file = args.cookies_file

    if not storage_state and not cookies_file and not args.cookie:
        if os.path.exists("storage_state.json"):
            storage_state = "storage_state.json"
            print("[*] Auto-detected 'storage_state.json' from previous login.")
        elif os.path.exists("cookies.json"):
            cookies_file = "cookies.json"
            print("[*] Auto-detected 'cookies.json' from previous login.")

    run_scan(
        sitemap_path=args.sitemap,
        run_id=args.run_id,
        db_path=args.db,
        cookie=args.cookie,
        cookies_file=cookies_file,
        storage_state=storage_state,
        tags=args.tags,
        engine=args.engine,
        ibm_policies=args.ibm_policies,
        headless=not args.no_headless
    )
