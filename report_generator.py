"""
Per-URL standalone report generator for Web Crawler & WCAG Accessibility Audit Suite.
Generates an interactive, self-contained HTML report for each individual website URL,
ensures CSV/JSON exports exist in the URL's dedicated report directory, and builds ZIP bundles.
"""
import html
import io
import json
import os
import re
import zipfile
from datetime import datetime

from database import DEFAULT_DB_PATH, export_to_csv, get_batch_details, get_run_report_data


def safe_folder_slug(url, run_id):
    """Creates a filesystem-safe folder name for a website URL + run_id."""
    cleaned = re.sub(r"^https?://", "", url or "site", flags=re.IGNORECASE)
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", cleaned).strip("_")[:50] or "site"
    return f"{cleaned}__{run_id}"


def ensure_run_artifacts(run_id, report_dir=None, db_path=DEFAULT_DB_PATH, force=False):
    """
    Ensures per-URL CSV exports and standalone HTML report exist in report_dir.
    Works for both new runs and historical runs created prior to the dashboard.
    """
    data = get_run_report_data(run_id, db_path=db_path)
    if not data:
        return None

    run = data["run"]
    target_dir = report_dir or run.get("report_dir") or os.path.join("reports", run_id)
    os.makedirs(target_dir, exist_ok=True)

    required = (
        "audit_report.html",
        "wcag_compliance_report.csv",
        "wcag_page_compliance.csv",
        "wcag_failing_elements.csv",
        "wcag_results.json",
    )
    if not force and run.get("status") in ("completed", "failed", "cancelled") and all(
        os.path.exists(os.path.join(target_dir, fname)) for fname in required
    ):
        return target_dir

    # Export the 3 WCAG CSV files into the run's isolated folder
    export_to_csv(db_path=db_path, run_id=run_id, output_dir=target_dir)

    # Generate pages.csv if not already written by crawler
    pages_csv_path = os.path.join(target_dir, "pages.csv")
    if not os.path.exists(pages_csv_path):
        import csv
        with open(pages_csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "url", "depth", "status", "title", "response_time_ms",
                "found_on", "internal_link_count", "external_link_count",
                "wcag_a_status", "wcag_aa_status", "wcag_aaa_status", "overall_wcag_status",
            ])
            for p in data["pages"]:
                writer.writerow([
                    p["url"], p["depth"], p["http_status"], p["title"], p["response_time_ms"],
                    p["found_on"] or "", p["internal_link_count"], p["external_link_count"],
                    p["wcag_a_status"], p["wcag_aa_status"], p["wcag_aaa_status"], p["overall_wcag_status"],
                ])

    # Generate standalone wcag_results.json if missing (e.g. legacy runs)
    results_json_path = os.path.join(target_dir, "wcag_results.json")
    if not os.path.exists(results_json_path):
        with open(results_json_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    # Generate standalone HTML report for this URL
    html_path = os.path.join(target_dir, "audit_report.html")
    html_content = render_html_report(data)
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html_content)

    return target_dir


def _esc(val):
    return html.escape(str(val if val is not None else ""))


def _grade_badge_class(grade):
    g = (grade or "").lower()
    if "aaa compliant" in g:
        return "badge-pass"
    if "aa compliant" in g or "a compliant" in g:
        return "badge-warn"
    if "fail" in g or "non-compliant" in g:
        return "badge-fail"
    return "badge-neutral"


def render_html_report(data):
    """Renders a complete, self-contained HTML accessibility & crawl report for one website URL."""
    run = data["run"]
    stats = data["stats"]
    pages = data["pages"]
    violations = data["violations"]
    level_breakdown = data["level_breakdown"]
    severity_breakdown = data["severity_breakdown"]
    top_rules = data["top_rules"]

    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    grade_cls = _grade_badge_class(run.get("compliance_grade", ""))

    # Build level cards
    level_cards = []
    for lvl in ("WCAG A", "WCAG AA", "WCAG AAA"):
        info = level_breakdown.get(lvl, {"rules": 0, "instances": 0})
        status_cls = "ok" if info["rules"] == 0 else "bad"
        level_cards.append(
            f'<div class="mini-card {status_cls}">'
            f'<div class="mini-label">{_esc(lvl)}</div>'
            f'<div class="mini-val">{info["rules"]} rules</div>'
            f'<div class="mini-sub">{info["instances"]} element instances</div>'
            f'</div>'
        )

    # Build severity cards
    sev_cards = []
    for sev in ("critical", "serious", "moderate", "minor"):
        info = severity_breakdown.get(sev, {"rules": 0, "instances": 0})
        sev_cards.append(
            f'<div class="mini-card sev-{sev}">'
            f'<div class="mini-label">{_esc(sev.upper())}</div>'
            f'<div class="mini-val">{info["rules"]} rules</div>'
            f'<div class="mini-sub">{info["instances"]} instances</div>'
            f'</div>'
        )

    # Page matrix rows
    page_rows_html = []
    for p in pages:
        page_rows_html.append(
            "<tr>"
            f'<td class="mono"><a href="{_esc(p["url"])}" target="_blank" rel="noopener">{_esc(p["url"])}</a></td>'
            f'<td>{_esc(p["title"] or "—")}</td>'
            f'<td>{_esc(p["http_status"])}</td>'
            f'<td>{_esc(p["depth"])}</td>'
            f'<td>{_esc(p["response_time_ms"] or 0)} ms</td>'
            f'<td><span class="pill {"pill-ok" if p["wcag_a_status"] == "PASS" else "pill-bad"}">{_esc(p["wcag_a_status"])}</span></td>'
            f'<td><span class="pill {"pill-ok" if p["wcag_aa_status"] == "PASS" else "pill-bad"}">{_esc(p["wcag_aa_status"])}</span></td>'
            f'<td><span class="pill {"pill-ok" if p["wcag_aaa_status"] == "PASS" else "pill-bad"}">{_esc(p["wcag_aaa_status"])}</span></td>'
            f'<td><strong>{_esc(p["total_violations"])}</strong></td>'
            "</tr>"
        )

    # Top rules rows
    top_rules_html = []
    for r in top_rules:
        top_rules_html.append(
            "<tr>"
            f'<td class="mono">{_esc(r["rule_id"])}</td>'
            f'<td>{_esc(r["wcag_level"])}</td>'
            f'<td>{_esc(r["wcag_criteria"])}</td>'
            f'<td><span class="pill sev-pill-{_esc(r["impact"])}">{_esc(r["impact"])}</span></td>'
            f'<td>{_esc(r["affected_pages"])}</td>'
            f'<td><strong>{_esc(r["total_instances"])}</strong></td>'
            f'<td>{_esc(r["description"])}</td>'
            "</tr>"
        )

    # Violation details rows (cap at 500 for HTML responsiveness)
    viol_rows_html = []
    for v in violations[:500]:
        help_link = (
            f'<a href="{_esc(v["help_url"])}" target="_blank" rel="noopener">Docs</a>'
            if v.get("help_url")
            else "—"
        )
        viol_rows_html.append(
            "<tr>"
            f'<td class="mono">{_esc(v["page_url"])}</td>'
            f'<td>{_esc(v["wcag_level"])}</td>'
            f'<td>{_esc(v["wcag_criteria"])}</td>'
            f'<td><span class="pill sev-pill-{_esc(v["impact"])}">{_esc(v["impact"])}</span></td>'
            f'<td class="mono">{_esc(v["rule_id"])} <small>({_esc(v.get("engine", "axe-core"))})</small></td>'
            f'<td>{_esc(v["instances_count"])}</td>'
            f'<td>{_esc(v["description"])}</td>'
            f'<td class="mono code-cell">{_esc(v["failing_selector_sample"] or "—")}</td>'
            f'<td class="mono code-cell">{_esc(v["failing_html_sample"] or "—")}</td>'
            f'<td>{help_link}</td>'
            "</tr>"
        )

    error_banner = ""
    if run.get("error_message"):
        error_banner = f'<div class="alert-error"><strong>Run Error:</strong> {_esc(run["error_message"])}</div>'

    comparisons = data.get("comparisons") or []
    comparison_section = ""
    if comparisons:
        comp_rows_html = []
        for c in comparisons:
            comp_rows_html.append(
                "<tr>"
                f'<td class="mono">{_esc(c["page_url"])}</td>'
                f'<td><strong>{_esc(c["axe_total_violations"])}</strong></td>'
                f'<td><strong>{_esc(c["ibm_total_violations"])}</strong></td>'
                f'<td>{_esc(c["violations_diff"])}</td>'
                f'<td>{_esc(c["axe_overall_status"])}</td>'
                f'<td>{_esc(c["ibm_overall_status"])}</td>'
                f'<td><span class="pill {"pill-ok" if c["overall_agreement"] == "AGREE" else "pill-bad"}">{_esc(c["overall_agreement"])}</span></td>'
                f'<td class="mono">{_esc(c["common_criteria"] or "—")}</td>'
                f'<td class="mono">{_esc(c["axe_only_criteria"] or "—")}</td>'
                f'<td class="mono">{_esc(c["ibm_only_criteria"] or "—")}</td>'
                "</tr>"
            )
        comparison_section = f"""
  <section>
    <h2>Dual-Engine Comparison (Deque axe-core vs IBM Equal Access)</h2>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Page URL</th><th>Axe Issues</th><th>IBM Issues</th><th>Diff</th>
            <th>Axe Status</th><th>IBM Status</th><th>Agreement</th>
            <th>Common Criteria</th><th>Axe Only</th><th>IBM Only</th>
          </tr>
        </thead>
        <tbody>{"".join(comp_rows_html)}</tbody>
      </table>
    </div>
  </section>"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>WCAG &amp; Crawl Audit Report — {_esc(run["base_domain"])}</title>
<style>
  :root {{
    --bg: #0b1020; --surface: #12192d; --surface-2: #19233d; --border: #283558;
    --text: #e6ecf8; --muted: #9aa7c7; --accent: #4f8cff;
    --ok: #22c55e; --warn: #f59e0b; --bad: #ef4444;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 32px; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg); color: var(--text); line-height: 1.5;
  }}
  .container {{ max-width: 1320px; margin: 0 auto; }}
  header {{
    background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
    padding: 24px 28px; margin-bottom: 24px; display: flex; flex-wrap: wrap;
    justify-content: space-between; align-items: center; gap: 16px;
  }}
  h1 {{ margin: 0 0 6px 0; font-size: 22px; }}
  .meta {{ color: var(--muted); font-size: 13px; }}
  .badge {{
    padding: 8px 14px; border-radius: 999px; font-weight: 600; font-size: 13px;
    border: 1px solid transparent;
  }}
  .badge-pass {{ background: rgba(34,197,94,.15); color: #86efac; border-color: rgba(34,197,94,.4); }}
  .badge-warn {{ background: rgba(245,158,11,.15); color: #fcd34d; border-color: rgba(245,158,11,.4); }}
  .badge-fail {{ background: rgba(239,68,68,.15); color: #fca5a5; border-color: rgba(239,68,68,.4); }}
  .badge-neutral {{ background: rgba(148,163,184,.15); color: #cbd5e1; border-color: rgba(148,163,184,.4); }}
  .kpi-grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 14px; margin-bottom: 24px;
  }}
  .kpi {{
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 16px 18px;
  }}
  .kpi-label {{ color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: .04em; }}
  .kpi-val {{ font-size: 26px; font-weight: 700; margin-top: 6px; }}
  section {{
    background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
    padding: 20px 24px; margin-bottom: 22px;
  }}
  h2 {{ margin: 0 0 14px 0; font-size: 17px; }}
  .mini-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; }}
  .mini-card {{
    background: var(--surface-2); border: 1px solid var(--border); border-radius: 10px; padding: 14px;
  }}
  .mini-card.ok {{ border-left: 4px solid var(--ok); }}
  .mini-card.bad {{ border-left: 4px solid var(--bad); }}
  .mini-card.sev-critical {{ border-left: 4px solid #ef4444; }}
  .mini-card.sev-serious {{ border-left: 4px solid #f97316; }}
  .mini-card.sev-moderate {{ border-left: 4px solid #eab308; }}
  .mini-card.sev-minor {{ border-left: 4px solid #38bdf8; }}
  .mini-label {{ font-size: 12px; color: var(--muted); font-weight: 600; }}
  .mini-val {{ font-size: 20px; font-weight: 700; margin: 4px 0; }}
  .mini-sub {{ font-size: 12px; color: var(--muted); }}
  .table-wrap {{ overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--border); vertical-align: top; }}
  th {{ color: var(--muted); font-weight: 600; background: var(--surface-2); position: sticky; top: 0; }}
  .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; word-break: break-word; }}
  .code-cell {{ max-width: 260px; }}
  a {{ color: #7cb0ff; text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  .pill {{
    display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; white-space: nowrap;
  }}
  .pill-ok {{ background: rgba(34,197,94,.16); color: #86efac; }}
  .pill-bad {{ background: rgba(239,68,68,.16); color: #fca5a5; }}
  .sev-pill-critical {{ background: rgba(239,68,68,.2); color: #fca5a5; }}
  .sev-pill-serious {{ background: rgba(249,115,22,.2); color: #fdba74; }}
  .sev-pill-moderate {{ background: rgba(234,179,8,.2); color: #fde047; }}
  .sev-pill-minor {{ background: rgba(56,189,248,.2); color: #7dd3fc; }}
  .alert-error {{
    background: rgba(239,68,68,.15); border: 1px solid rgba(239,68,68,.4);
    color: #fecaca; padding: 14px 18px; border-radius: 10px; margin-bottom: 20px;
  }}
  @media print {{
    body {{ background: #fff; color: #111; padding: 12px; }}
    header, section, .kpi, .mini-card {{ background: #fff; border-color: #ddd; }}
  }}
</style>
</head>
<body>
<div class="container">
  <header>
    <div>
      <h1>Website Audit Report: {_esc(run["start_url"])}</h1>
      <div class="meta">
        Run ID: <span class="mono">{_esc(run["run_id"])}</span> &bull;
        Domain: <span class="mono">{_esc(run["base_domain"])}</span> &bull;
        Started: {_esc(run["started_at"])} &bull;
        Generated: {_esc(generated_at)}
      </div>
    </div>
    <div class="badge {grade_cls}">{_esc(run["compliance_grade"])}</div>
  </header>

  {error_banner}

  <div class="kpi-grid">
    <div class="kpi"><div class="kpi-label">Pages Crawled</div><div class="kpi-val">{stats["total_pages"]}</div></div>
    <div class="kpi"><div class="kpi-label">Pages WCAG Scanned</div><div class="kpi-val">{stats["scanned_pages"]}</div></div>
    <div class="kpi"><div class="kpi-label">Total Violation Rules</div><div class="kpi-val">{stats["total_violations"]}</div></div>
    <div class="kpi"><div class="kpi-label">Failing DOM Elements</div><div class="kpi-val">{stats["total_element_instances"]}</div></div>
    <div class="kpi"><div class="kpi-label">Avg Response Latency</div><div class="kpi-val">{stats["avg_response_time_ms"]} ms</div></div>
  </div>

  <section>
    <h2>WCAG Standards Breakdown (2.0 / 2.1 / 2.2)</h2>
    <div class="mini-grid">{"".join(level_cards)}</div>
  </section>

  <section>
    <h2>Severity Impact Distribution</h2>
    <div class="mini-grid">{"".join(sev_cards)}</div>
  </section>

  <section>
    <h2>Page Compliance Matrix ({len(pages)} pages)</h2>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Page URL</th><th>Title</th><th>HTTP</th><th>Depth</th><th>Latency</th>
            <th>WCAG A</th><th>WCAG AA</th><th>WCAG AAA</th><th>Violations</th>
          </tr>
        </thead>
        <tbody>{"".join(page_rows_html) or '<tr><td colspan="9">No pages recorded.</td></tr>'}</tbody>
      </table>
    </div>
  </section>

  {comparison_section}

  <section>
    <h2>Top Violated Rules</h2>
    <div class="table-wrap">
      <table>
        <thead>
          <tr><th>Rule ID</th><th>Level</th><th>Criteria</th><th>Impact</th><th>Pages</th><th>Instances</th><th>Description</th></tr>
        </thead>
        <tbody>{"".join(top_rules_html) or '<tr><td colspan="7">No WCAG violations detected.</td></tr>'}</tbody>
      </table>
    </div>
  </section>

  <section>
    <h2>Detailed WCAG Violations ({len(violations)} total{", showing first 500" if len(violations) > 500 else ""})</h2>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Page URL</th><th>Level</th><th>Criteria</th><th>Impact</th><th>Rule</th>
            <th>Instances</th><th>Description</th><th>Sample Selector</th><th>Sample HTML</th><th>Help</th>
          </tr>
        </thead>
        <tbody>{"".join(viol_rows_html) or '<tr><td colspan="10">No WCAG violations detected.</td></tr>'}</tbody>
      </table>
    </div>
  </section>
</div>
</body>
</html>
"""


def build_run_zip_bytes(run_id, report_dir=None, db_path=DEFAULT_DB_PATH):
    """Creates an in-memory ZIP archive containing all separate report files for one website run."""
    target_dir = ensure_run_artifacts(run_id, report_dir=report_dir, db_path=db_path)
    if not target_dir or not os.path.isdir(target_dir):
        return None

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for fname in sorted(os.listdir(target_dir)):
            fpath = os.path.join(target_dir, fname)
            if os.path.isfile(fpath):
                zf.write(fpath, arcname=fname)
    buf.seek(0)
    return buf.getvalue()


def build_batch_zip_bytes(batch_id, db_path=DEFAULT_DB_PATH):
    """
    Creates an in-memory ZIP archive containing a separate subfolder for each URL
    in a multi-website batch, plus a batch_summary.csv index.
    """
    batch = get_batch_details(batch_id, db_path=db_path)
    if not batch:
        return None

    import csv
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        summary_io = io.StringIO()
        writer = csv.writer(summary_io)
        writer.writerow([
            "run_id", "start_url", "base_domain", "status",
            "total_pages_crawled", "total_violations_found", "compliance_grade", "report_folder"
        ])
        for run in batch["runs"]:
            folder_name = safe_folder_slug(run["start_url"], run["run_id"])
            target_dir = ensure_run_artifacts(run["run_id"], report_dir=run.get("report_dir"), db_path=db_path)
            writer.writerow([
                run["run_id"], run["start_url"], run["base_domain"], run.get("status", ""),
                run["total_pages_crawled"], run["total_violations_found"], run["compliance_grade"], folder_name
            ])
            if target_dir and os.path.isdir(target_dir):
                for fname in sorted(os.listdir(target_dir)):
                    fpath = os.path.join(target_dir, fname)
                    if os.path.isfile(fpath):
                        zf.write(fpath, arcname=f"{folder_name}/{fname}")

        zf.writestr("batch_summary.csv", summary_io.getvalue())

    buf.seek(0)
    return buf.getvalue()
