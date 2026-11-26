"""
Database layer for Web Crawler & WCAG Accessibility Audit Suite.
Inspired by Scrapy item pipelines, PySpider database backends, and Crawley ORM storage.

Stores:
  - Crawl runs and execution metadata
  - Discovered pages, response times, HTTP statuses, and content hashes (Nutch-style deduplication)
  - Page link graph (internal and external relationships)
  - Detailed WCAG Level A, Level AA, Level AAA violations and failing DOM elements

Includes automated CSV export functions to download results anytime.
"""
import argparse
import csv
import hashlib
import json
import os
import sqlite3
import time
import uuid
from datetime import datetime

DEFAULT_DB_PATH = "audit_database.db"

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


def get_connection(db_path=DEFAULT_DB_PATH):
    """Establishes SQLite connection with WAL mode, timeout, row factory, and foreign keys enabled."""
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def init_db(db_path=DEFAULT_DB_PATH):
    """Initializes tables and indexes in the SQLite database."""
    with get_connection(db_path) as conn:
        cursor = conn.cursor()

        # 0. Scan Batches table (for single & multi-website CSV simultaneous runs)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS scan_batches (
                batch_id TEXT PRIMARY KEY,
                mode TEXT NOT NULL DEFAULT 'single',
                name TEXT,
                created_at TEXT NOT NULL,
                finished_at TEXT,
                total_sites INTEGER DEFAULT 0,
                completed_sites INTEGER DEFAULT 0,
                failed_sites INTEGER DEFAULT 0,
                status TEXT DEFAULT 'running'
            )
        """)

        # 1. Crawl Runs table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS crawl_runs (
                run_id TEXT PRIMARY KEY,
                start_url TEXT NOT NULL,
                base_domain TEXT NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                total_pages_crawled INTEGER DEFAULT 0,
                total_violations_found INTEGER DEFAULT 0,
                compliance_grade TEXT DEFAULT 'Pending',
                batch_id TEXT,
                status TEXT DEFAULT 'completed',
                report_dir TEXT,
                error_message TEXT
            )
        """)

        cursor.execute("PRAGMA table_info(crawl_runs)")
        r_cols = {r["name"] for r in cursor.fetchall()}
        for col_name, col_def in (
            ("batch_id", "TEXT"),
            ("status", "TEXT DEFAULT 'completed'"),
            ("report_dir", "TEXT"),
            ("error_message", "TEXT"),
        ):
            if col_name not in r_cols:
                cursor.execute(f"ALTER TABLE crawl_runs ADD COLUMN {col_name} {col_def}")

        # 2. Crawled Pages table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS crawled_pages (
                page_id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                url TEXT NOT NULL,
                final_url TEXT,
                depth INTEGER DEFAULT 0,
                http_status TEXT,
                title TEXT,
                content_type TEXT,
                response_time_ms REAL,
                content_hash TEXT,
                found_on TEXT,
                internal_link_count INTEGER DEFAULT 0,
                external_link_count INTEGER DEFAULT 0,
                scanned_for_wcag BOOLEAN DEFAULT 0,
                wcag_a_status TEXT DEFAULT 'Untested',
                wcag_aa_status TEXT DEFAULT 'Untested',
                wcag_aaa_status TEXT DEFAULT 'Untested',
                overall_wcag_status TEXT DEFAULT 'Untested',
                total_violations INTEGER DEFAULT 0,
                FOREIGN KEY (run_id) REFERENCES crawl_runs(run_id) ON DELETE CASCADE,
                UNIQUE(run_id, url)
            )
        """)

        # 3. Page Link Graph table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS page_links (
                link_id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                source_url TEXT NOT NULL,
                target_url TEXT NOT NULL,
                link_type TEXT CHECK(link_type IN ('internal', 'external')),
                FOREIGN KEY (run_id) REFERENCES crawl_runs(run_id) ON DELETE CASCADE
            )
        """)

        # 4. WCAG Violations table (labeled by WCAG A, AA, AAA)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS wcag_violations (
                violation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                page_url TEXT NOT NULL,
                page_title TEXT,
                depth INTEGER DEFAULT 0,
                wcag_level TEXT NOT NULL,
                wcag_criteria TEXT NOT NULL,
                impact TEXT NOT NULL,
                rule_id TEXT NOT NULL,
                instances_count INTEGER DEFAULT 1,
                description TEXT,
                failing_selector_sample TEXT,
                failing_html_sample TEXT,
                help_url TEXT,
                engine TEXT DEFAULT 'axe-core',
                FOREIGN KEY (run_id) REFERENCES crawl_runs(run_id) ON DELETE CASCADE
            )
        """)

        # 5. WCAG Failing Element Nodes table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS wcag_element_nodes (
                node_id INTEGER PRIMARY KEY AUTOINCREMENT,
                violation_id INTEGER NOT NULL,
                run_id TEXT NOT NULL,
                page_url TEXT NOT NULL,
                target_selector TEXT,
                html_snippet TEXT,
                failure_summary TEXT,
                FOREIGN KEY (violation_id) REFERENCES wcag_violations(violation_id) ON DELETE CASCADE,
                FOREIGN KEY (run_id) REFERENCES crawl_runs(run_id) ON DELETE CASCADE
            )
        """)

        # 6. Side-by-Side Dual Engine Comparison table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS wcag_comparisons (
                comparison_id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                page_url TEXT NOT NULL,
                axe_total_violations INTEGER DEFAULT 0,
                ibm_total_violations INTEGER DEFAULT 0,
                violations_diff INTEGER DEFAULT 0,
                axe_overall_status TEXT,
                ibm_overall_status TEXT,
                overall_agreement TEXT,
                axe_a_status TEXT,
                ibm_a_status TEXT,
                axe_aa_status TEXT,
                ibm_aa_status TEXT,
                axe_aaa_status TEXT,
                ibm_aaa_status TEXT,
                common_criteria TEXT,
                axe_only_criteria TEXT,
                ibm_only_criteria TEXT,
                FOREIGN KEY (run_id) REFERENCES crawl_runs(run_id) ON DELETE CASCADE,
                UNIQUE(run_id, page_url)
            )
        """)

        # Schema migrations for existing databases (must run before indexes on new columns)
        cursor.execute("PRAGMA table_info(wcag_violations)")
        v_cols = [r["name"] for r in cursor.fetchall()]
        if "engine" not in v_cols:
            cursor.execute("ALTER TABLE wcag_violations ADD COLUMN engine TEXT DEFAULT 'axe-core'")

        cursor.execute("PRAGMA table_info(crawled_pages)")
        p_cols = [r["name"] for r in cursor.fetchall()]
        if "ibm_wcag_a_status" not in p_cols:
            cursor.execute("ALTER TABLE crawled_pages ADD COLUMN ibm_wcag_a_status TEXT DEFAULT 'Untested'")
            cursor.execute("ALTER TABLE crawled_pages ADD COLUMN ibm_wcag_aa_status TEXT DEFAULT 'Untested'")
            cursor.execute("ALTER TABLE crawled_pages ADD COLUMN ibm_wcag_aaa_status TEXT DEFAULT 'Untested'")
            cursor.execute("ALTER TABLE crawled_pages ADD COLUMN ibm_overall_wcag_status TEXT DEFAULT 'Untested'")
            cursor.execute("ALTER TABLE crawled_pages ADD COLUMN ibm_total_violations INTEGER DEFAULT 0")
            cursor.execute("ALTER TABLE crawled_pages ADD COLUMN comparison_agreement TEXT DEFAULT 'Untested'")

        # Performance Indexes
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_crawled_pages_url ON crawled_pages(run_id, url)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_wcag_violations_level ON wcag_violations(run_id, wcag_level)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_wcag_violations_page ON wcag_violations(run_id, page_url)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_wcag_violations_engine ON wcag_violations(run_id, engine)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_page_links_source ON page_links(run_id, source_url)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_crawl_runs_batch ON crawl_runs(batch_id)")

        conn.commit()


def create_batch(mode="single", name="", total_sites=1, db_path=DEFAULT_DB_PATH, batch_id=None):
    """Creates a scan batch record for single or multi-website simultaneous runs."""
    init_db(db_path)
    batch_id = batch_id or f"batch_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    created_at = datetime.now().isoformat()
    with get_connection(db_path) as conn:
        conn.execute("""
            INSERT INTO scan_batches (batch_id, mode, name, created_at, total_sites, status)
            VALUES (?, ?, ?, ?, ?, 'running')
        """, (batch_id, mode, name, created_at, total_sites))
        conn.commit()
    return batch_id


def update_batch_progress(batch_id, db_path=DEFAULT_DB_PATH):
    """Recomputes batch completion stats from its child crawl_runs."""
    if not batch_id:
        return
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed,
                SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed,
                SUM(CASE WHEN status IN ('queued', 'crawling', 'scanning', 'running') THEN 1 ELSE 0 END) AS active
            FROM crawl_runs
            WHERE batch_id = ?
        """, (batch_id,))
        row = cursor.fetchone()
        if not row:
            return
        total = row["total"] or 0
        completed = row["completed"] or 0
        failed = row["failed"] or 0
        active = row["active"] or 0

        if active > 0:
            status = "running"
            finished_at = None
        elif total == 0:
            status = "completed"
            finished_at = datetime.now().isoformat()
        elif failed == total:
            status = "failed"
            finished_at = datetime.now().isoformat()
        elif failed > 0:
            status = "partial"
            finished_at = datetime.now().isoformat()
        else:
            status = "completed"
            finished_at = datetime.now().isoformat()

        cursor.execute("""
            UPDATE scan_batches SET
                completed_sites = ?,
                failed_sites = ?,
                status = ?,
                finished_at = COALESCE(?, finished_at)
            WHERE batch_id = ?
        """, (completed, failed, status, finished_at, batch_id))
        conn.commit()


def start_run(start_url, base_domain, db_path=DEFAULT_DB_PATH, batch_id=None, report_dir=None, run_id=None, status="running"):
    """Registers a new crawl & audit run in the database."""
    init_db(db_path)
    run_id = run_id or f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    started_at = datetime.now().isoformat()

    with get_connection(db_path) as conn:
        conn.execute("""
            INSERT INTO crawl_runs (run_id, start_url, base_domain, started_at, batch_id, status, report_dir)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (run_id, start_url, base_domain, started_at, batch_id, status, report_dir))
        conn.commit()

    return run_id


def update_run_status(run_id, status, report_dir=None, error_message=None, db_path=DEFAULT_DB_PATH):
    """Updates the live execution status of a run."""
    with get_connection(db_path) as conn:
        conn.execute("""
            UPDATE crawl_runs SET
                status = ?,
                report_dir = COALESCE(?, report_dir),
                error_message = COALESCE(?, error_message)
            WHERE run_id = ?
        """, (status, report_dir, error_message, run_id))
        conn.commit()


def fail_run(run_id, error_message, db_path=DEFAULT_DB_PATH):
    """Marks a crawl/audit run as failed with an error message."""
    finished_at = datetime.now().isoformat()
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM crawled_pages WHERE run_id = ?", (run_id,))
        page_count = cursor.fetchone()[0]
        cursor.execute("""
            UPDATE crawl_runs SET
                finished_at = ?,
                total_pages_crawled = ?,
                status = 'failed',
                compliance_grade = 'Scan Failed',
                error_message = ?
            WHERE run_id = ?
        """, (finished_at, page_count, str(error_message)[:500], run_id))
        conn.commit()


def record_page(run_id, page_record, db_path=DEFAULT_DB_PATH):
    """
    Saves a crawled page and its link relationships into the database in real time.
    Computes a content hash for duplicate content identification.
    """
    url = page_record.get("url")
    final_url = page_record.get("final_url", url)
    depth = page_record.get("depth", 0)
    status = str(page_record.get("status", ""))
    title = page_record.get("title", "")
    ctype = page_record.get("content_type", "text/html")
    resp_time = page_record.get("response_time_ms", 0.0)
    found_on = page_record.get("found_on")
    internal_links = page_record.get("internal_links", [])
    external_links = page_record.get("external_links", [])

    raw_body = page_record.get("body_sample", "")
    content_hash = hashlib.sha256(raw_body.encode("utf-8")).hexdigest() if raw_body else None

    with get_connection(db_path) as conn:
        cursor = conn.cursor()

        cursor.execute("""
            INSERT INTO crawled_pages (
                run_id, url, final_url, depth, http_status, title,
                content_type, response_time_ms, content_hash, found_on,
                internal_link_count, external_link_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id, url) DO UPDATE SET
                final_url = excluded.final_url,
                http_status = excluded.http_status,
                title = excluded.title,
                content_hash = excluded.content_hash,
                internal_link_count = excluded.internal_link_count,
                external_link_count = excluded.external_link_count
        """, (
            run_id, url, final_url, depth, status, title,
            ctype, resp_time, content_hash, found_on,
            len(internal_links), len(external_links)
        ))

        # Record Link graph
        link_rows = [
            (run_id, url, target, "internal") for target in internal_links
        ] + [
            (run_id, url, target, "external") for target in external_links
        ]
        if link_rows:
            cursor.executemany("""
                INSERT INTO page_links (run_id, source_url, target_url, link_type)
                VALUES (?, ?, ?, ?)
            """, link_rows)

        conn.commit()


def record_wcag_page_results(
    run_id,
    url,
    title,
    depth,
    compliance_summary,
    violations,
    engine="axe-core",
    db_path=DEFAULT_DB_PATH
):
    """
    Stores WCAG evaluation results for a page:
      - Updates crawled_pages with Level A, AA, AAA pass/fail metrics
      - Inserts individual violations tagged with WCAG A, AA, AAA and engine identifier
      - Inserts individual failing DOM nodes
    """
    init_db(db_path)
    a_status = compliance_summary.get("level_a", "Untested")
    aa_status = compliance_summary.get("level_aa", "Untested")
    aaa_status = compliance_summary.get("level_aaa", "Untested")
    overall = compliance_summary.get("overall", "Non-Compliant")
    total_violations = len(violations)

    with get_connection(db_path) as conn:
        cursor = conn.cursor()

        if engine == "ibm-equal-access":
            cursor.execute("""
                UPDATE crawled_pages SET
                    scanned_for_wcag = 1,
                    ibm_wcag_a_status = ?,
                    ibm_wcag_aa_status = ?,
                    ibm_wcag_aaa_status = ?,
                    ibm_overall_wcag_status = ?,
                    ibm_total_violations = ?
                WHERE run_id = ? AND url = ?
            """, (a_status, aa_status, aaa_status, overall, total_violations, run_id, url))
        else:
            cursor.execute("""
                UPDATE crawled_pages SET
                    scanned_for_wcag = 1,
                    wcag_a_status = ?,
                    wcag_aa_status = ?,
                    wcag_aaa_status = ?,
                    overall_wcag_status = ?,
                    total_violations = ?
                WHERE run_id = ? AND url = ?
            """, (a_status, aa_status, aaa_status, overall, total_violations, run_id, url))

        for v in violations:
            # Support both raw axe-core violation and pre-normalized / IBM violation dicts
            level = v.get("wcag_level")
            criteria_str = v.get("wcag_criteria")

            if not level or not criteria_str:
                tags = v.get("tags", [])
                tag_set = set(tags)
                if tag_set & {"wcag2aaa", "wcag21aaa", "wcag22aaa"}:
                    level = "WCAG AAA"
                elif tag_set & {"wcag2aa", "wcag21aa", "wcag22aa"}:
                    level = "WCAG AA"
                elif tag_set & {"wcag2a", "wcag21a", "wcag22a"}:
                    level = "WCAG A"
                elif "best-practice" in tag_set:
                    level = "Best Practice"
                else:
                    level = "WCAG A"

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
                criteria_str = ", ".join(sorted(set(refs))) if refs else "N/A"

            impact = v.get("impact", "moderate")
            rule_id = v.get("rule_id") or v.get("id", "")
            description = v.get("description") or v.get("help") or v.get("message", "")
            help_url = v.get("help_url") or v.get("helpUrl", "")
            nodes = v.get("nodes", [])

            sample_selector = v.get("failing_selector_sample") or (" ".join(nodes[0].get("target", [])) if nodes else "")
            sample_html = v.get("failing_html_sample") or ((nodes[0].get("html") or "").replace("\n", " ").strip()[:150] if nodes else "")
            inst_count = v.get("instances") or v.get("instances_count") or (len(nodes) if nodes else 1)

            cursor.execute("""
                INSERT INTO wcag_violations (
                    run_id, page_url, page_title, depth, wcag_level,
                    wcag_criteria, impact, rule_id, instances_count,
                    description, failing_selector_sample, failing_html_sample, help_url, engine
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                run_id, url, title, depth, level,
                criteria_str, impact, rule_id, inst_count,
                description, sample_selector, sample_html, help_url, engine
            ))
            violation_id = cursor.lastrowid

            node_records = []
            for n in nodes:
                target_str = " ".join(n.get("target", [])) if isinstance(n.get("target"), list) else str(n.get("target", ""))
                html_str = (n.get("html") or "").replace("\n", " ").strip()
                summary_msgs = [m.get("message", "") for m in (n.get("all", []) + n.get("any", []) + n.get("none", []))]
                fail_summary = (n.get("failureSummary") or "; ".join([s for s in summary_msgs if s]))[:300]
                node_records.append((violation_id, run_id, url, target_str, html_str, fail_summary))

            if node_records:
                cursor.executemany("""
                    INSERT INTO wcag_element_nodes (
                        violation_id, run_id, page_url, target_selector, html_snippet, failure_summary
                    ) VALUES (?, ?, ?, ?, ?, ?)
                """, node_records)

        conn.commit()


def record_page_comparison(run_id, url, comparison_data, db_path=DEFAULT_DB_PATH):
    """
    Stores or updates side-by-side comparison between Deque axe-core and IBM Equal Access for a page.
    """
    init_db(db_path)
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        common_crit = comparison_data.get("common_criteria", [])
        axe_only_crit = comparison_data.get("axe_only_criteria", [])
        ibm_only_crit = comparison_data.get("ibm_only_criteria", [])

        cursor.execute("""
            INSERT INTO wcag_comparisons (
                run_id, page_url, axe_total_violations, ibm_total_violations, violations_diff,
                axe_overall_status, ibm_overall_status, overall_agreement,
                axe_a_status, ibm_a_status, axe_aa_status, ibm_aa_status,
                axe_aaa_status, ibm_aaa_status, common_criteria, axe_only_criteria, ibm_only_criteria
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id, page_url) DO UPDATE SET
                axe_total_violations = excluded.axe_total_violations,
                ibm_total_violations = excluded.ibm_total_violations,
                violations_diff = excluded.violations_diff,
                axe_overall_status = excluded.axe_overall_status,
                ibm_overall_status = excluded.ibm_overall_status,
                overall_agreement = excluded.overall_agreement,
                axe_a_status = excluded.axe_a_status,
                ibm_a_status = excluded.ibm_a_status,
                axe_aa_status = excluded.axe_aa_status,
                ibm_aa_status = excluded.ibm_aa_status,
                axe_aaa_status = excluded.axe_aaa_status,
                ibm_aaa_status = excluded.ibm_aaa_status,
                common_criteria = excluded.common_criteria,
                axe_only_criteria = excluded.axe_only_criteria,
                ibm_only_criteria = excluded.ibm_only_criteria
        """, (
            run_id,
            url,
            comparison_data.get("axe_total_violations", 0),
            comparison_data.get("ibm_total_violations", 0),
            comparison_data.get("violations_diff", 0),
            comparison_data.get("axe_overall_status", "Untested"),
            comparison_data.get("ibm_overall_status", "Untested"),
            comparison_data.get("overall_agreement", "N/A"),
            comparison_data.get("axe_a_status", "Untested"),
            comparison_data.get("ibm_a_status", "Untested"),
            comparison_data.get("axe_aa_status", "Untested"),
            comparison_data.get("ibm_aa_status", "Untested"),
            comparison_data.get("axe_aaa_status", "Untested"),
            comparison_data.get("ibm_aaa_status", "Untested"),
            ", ".join(common_crit) if isinstance(common_crit, list) else str(common_crit),
            ", ".join(axe_only_crit) if isinstance(axe_only_crit, list) else str(axe_only_crit),
            ", ".join(ibm_only_crit) if isinstance(ibm_only_crit, list) else str(ibm_only_crit),
        ))

        # Also update crawled_pages comparison_agreement
        cursor.execute("""
            UPDATE crawled_pages
            SET comparison_agreement = ?
            WHERE run_id = ? AND url = ?
        """, (comparison_data.get("overall_agreement", "N/A"), run_id, url))

        conn.commit()


def finish_run(run_id, db_path=DEFAULT_DB_PATH, status="completed", grade_override=None):
    """Finalizes run statistics and computes overall compliance grade."""
    finished_at = datetime.now().isoformat()

    with get_connection(db_path) as conn:
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(*) FROM crawled_pages WHERE run_id = ?", (run_id,))
        page_count = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM crawled_pages WHERE run_id = ? AND scanned_for_wcag = 1", (run_id,))
        scanned_count = cursor.fetchone()[0]

        # Count primary engine (axe-core / NULL), or fall back to all if only IBM was run
        cursor.execute("SELECT COUNT(*) FROM wcag_violations WHERE run_id = ? AND (engine = 'axe-core' OR engine IS NULL)", (run_id,))
        axe_count = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM wcag_violations WHERE run_id = ?", (run_id,))
        all_count = cursor.fetchone()[0]
        violation_count = axe_count if axe_count > 0 or all_count == 0 else all_count

        engine_clause = "AND (engine = 'axe-core' OR engine IS NULL)" if (axe_count > 0 or all_count == 0) else ""
        cursor.execute(f"""
            SELECT wcag_level, COUNT(*) FROM wcag_violations
            WHERE run_id = ? {engine_clause} GROUP BY wcag_level
        """, (run_id,))
        level_counts = dict(cursor.fetchall())

        if grade_override:
            grade = grade_override
        elif page_count == 0:
            grade = "No Pages Crawled"
        elif scanned_count == 0:
            grade = "Crawl Only (WCAG Not Scanned)"
        elif violation_count == 0:
            grade = "WCAG AAA Compliant (Full Pass)"
        elif "WCAG A" not in level_counts and "WCAG AA" not in level_counts:
            grade = "WCAG AA Compliant (Failed AAA)"
        elif "WCAG A" not in level_counts:
            grade = "WCAG A Compliant (Failed AA & AAA)"
        else:
            grade = f"Non-Compliant ({level_counts.get('WCAG A', 0)} Level A issues)"

        cursor.execute("""
            UPDATE crawl_runs SET
                finished_at = ?,
                total_pages_crawled = ?,
                total_violations_found = ?,
                compliance_grade = ?,
                status = ?
            WHERE run_id = ?
        """, (finished_at, page_count, violation_count, grade, status, run_id))

        conn.commit()


def get_latest_run_id(db_path=DEFAULT_DB_PATH):
    """Returns the most recent run_id in the database."""
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT run_id FROM crawl_runs ORDER BY started_at DESC LIMIT 1")
        row = cursor.fetchone()
        return row[0] if row else None


def list_runs(db_path=DEFAULT_DB_PATH, batch_id=None):
    """Returns all recorded crawl runs (optionally filtered by batch_id)."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        if batch_id:
            cursor.execute("""
                SELECT run_id, start_url, base_domain, started_at, finished_at,
                       total_pages_crawled, total_violations_found, compliance_grade,
                       batch_id, COALESCE(status, 'completed') AS status, report_dir, error_message
                FROM crawl_runs WHERE batch_id = ? ORDER BY started_at ASC
            """, (batch_id,))
        else:
            cursor.execute("""
                SELECT run_id, start_url, base_domain, started_at, finished_at,
                       total_pages_crawled, total_violations_found, compliance_grade,
                       batch_id, COALESCE(status, 'completed') AS status, report_dir, error_message
                FROM crawl_runs ORDER BY started_at DESC
            """)
        return [dict(r) for r in cursor.fetchall()]


def list_batches(db_path=DEFAULT_DB_PATH):
    """Returns all recorded scan batches ordered newest first."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT batch_id, mode, name, created_at, finished_at,
                   total_sites, completed_sites, failed_sites, status
            FROM scan_batches ORDER BY created_at DESC
        """)
        return [dict(r) for r in cursor.fetchall()]


def get_batch_details(batch_id, db_path=DEFAULT_DB_PATH):
    """Returns batch metadata and all child runs for the batch."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM scan_batches WHERE batch_id = ?", (batch_id,))
        batch = cursor.fetchone()
        if not batch:
            return None
        batch_dict = dict(batch)
        batch_dict["runs"] = list_runs(db_path=db_path, batch_id=batch_id)
        return batch_dict


def get_run_report_data(run_id, db_path=DEFAULT_DB_PATH):
    """Returns comprehensive structured report data (including dual-engine comparisons) for a single website run."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT run_id, start_url, base_domain, started_at, finished_at,
                   total_pages_crawled, total_violations_found, compliance_grade,
                   batch_id, COALESCE(status, 'completed') AS status, report_dir, error_message
            FROM crawl_runs WHERE run_id = ?
        """, (run_id,))
        run_row = cursor.fetchone()
        if not run_row:
            return None
        run_info = dict(run_row)

        cursor.execute("""
            SELECT p.page_id, p.url, p.final_url, p.depth, p.http_status, p.title,
                   p.content_type, p.response_time_ms, p.found_on,
                   p.internal_link_count, p.external_link_count,
                   p.scanned_for_wcag, p.wcag_a_status, p.wcag_aa_status,
                   p.wcag_aaa_status, p.overall_wcag_status, p.total_violations,
                   p.ibm_wcag_a_status, p.ibm_wcag_aa_status, p.ibm_wcag_aaa_status,
                   p.ibm_overall_wcag_status, p.ibm_total_violations, p.comparison_agreement,
                   COALESCE(SUM(CASE WHEN v.impact = 'critical' THEN 1 ELSE 0 END), 0) AS critical_count,
                   COALESCE(SUM(CASE WHEN v.impact = 'serious' THEN 1 ELSE 0 END), 0) AS serious_count,
                   COALESCE(SUM(CASE WHEN v.impact = 'moderate' THEN 1 ELSE 0 END), 0) AS moderate_count,
                   COALESCE(SUM(CASE WHEN v.impact = 'minor' THEN 1 ELSE 0 END), 0) AS minor_count
            FROM crawled_pages p
            LEFT JOIN wcag_violations v ON p.run_id = v.run_id AND p.url = v.page_url AND (v.engine = 'axe-core' OR v.engine IS NULL)
            WHERE p.run_id = ?
            GROUP BY p.page_id
            ORDER BY p.depth, p.url
        """, (run_id,))
        pages = [dict(r) for r in cursor.fetchall()]

        cursor.execute("""
            SELECT violation_id, page_url, page_title, depth, wcag_level, wcag_criteria,
                   impact, rule_id, instances_count, description,
                   failing_selector_sample, failing_html_sample, help_url,
                   COALESCE(engine, 'axe-core') AS engine
            FROM wcag_violations
            WHERE run_id = ?
            ORDER BY COALESCE(engine, 'axe-core'),
                     CASE wcag_level
                         WHEN 'WCAG A' THEN 1
                         WHEN 'WCAG AA' THEN 2
                         WHEN 'WCAG AAA' THEN 3
                         ELSE 4
                     END,
                     CASE impact
                         WHEN 'critical' THEN 1
                         WHEN 'serious' THEN 2
                         WHEN 'moderate' THEN 3
                         WHEN 'minor' THEN 4
                         ELSE 5
                     END,
                     page_url, wcag_criteria, rule_id
        """, (run_id,))
        violations = [dict(r) for r in cursor.fetchall()]

        cursor.execute("""
            SELECT e.node_id, e.violation_id, e.page_url, v.wcag_level, v.wcag_criteria,
                   v.impact, v.rule_id, COALESCE(v.engine, 'axe-core') AS engine,
                   e.target_selector, e.html_snippet, e.failure_summary
            FROM wcag_element_nodes e
            JOIN wcag_violations v ON e.violation_id = v.violation_id
            WHERE e.run_id = ?
            ORDER BY CASE v.impact
                         WHEN 'critical' THEN 1
                         WHEN 'serious' THEN 2
                         WHEN 'moderate' THEN 3
                         WHEN 'minor' THEN 4
                         ELSE 5
                     END,
                     e.page_url
            LIMIT 1000
        """, (run_id,))
        element_nodes = [dict(r) for r in cursor.fetchall()]

        cursor.execute("""
            SELECT * FROM wcag_comparisons WHERE run_id = ? ORDER BY page_url
        """, (run_id,))
        comparisons = [dict(r) for r in cursor.fetchall()]

        cursor.execute("""
            SELECT wcag_level, COUNT(*) AS rule_count, COALESCE(SUM(instances_count), 0) AS instance_count
            FROM wcag_violations WHERE run_id = ? AND (engine = 'axe-core' OR engine IS NULL)
            GROUP BY wcag_level
        """, (run_id,))
        level_breakdown = {r["wcag_level"]: {"rules": r["rule_count"], "instances": r["instance_count"]} for r in cursor.fetchall()}

        cursor.execute("""
            SELECT impact, COUNT(*) AS rule_count, COALESCE(SUM(instances_count), 0) AS instance_count
            FROM wcag_violations WHERE run_id = ? AND (engine = 'axe-core' OR engine IS NULL)
            GROUP BY impact
        """, (run_id,))
        severity_breakdown = {r["impact"]: {"rules": r["rule_count"], "instances": r["instance_count"]} for r in cursor.fetchall()}

        cursor.execute("""
            SELECT rule_id, wcag_level, wcag_criteria, impact, description, help_url,
                   COALESCE(engine, 'axe-core') AS engine,
                   COUNT(*) AS affected_pages, COALESCE(SUM(instances_count), 0) AS total_instances
            FROM wcag_violations WHERE run_id = ?
            GROUP BY rule_id, wcag_level, impact, engine
            ORDER BY total_instances DESC, affected_pages DESC
            LIMIT 15
        """, (run_id,))
        top_rules = [dict(r) for r in cursor.fetchall()]

        return {
            "run": run_info,
            "pages": pages,
            "violations": violations,
            "element_nodes": element_nodes,
            "comparisons": comparisons,
            "level_breakdown": level_breakdown,
            "severity_breakdown": severity_breakdown,
            "top_rules": top_rules,
            "stats": {
                "total_pages": len(pages),
                "scanned_pages": sum(1 for p in pages if p["scanned_for_wcag"]),
                "total_violations": len(violations),
                "total_element_instances": sum(v["instances_count"] for v in violations),
                "avg_response_time_ms": round(
                    sum(p["response_time_ms"] or 0 for p in pages) / len(pages), 1
                ) if pages else 0.0,
            },
        }


def get_analytics_summary(db_path=DEFAULT_DB_PATH, batch_id=None):
    """Aggregates visual analytics chart data across all runs or a specific batch_id."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        cursor = conn.cursor()

        where_runs = "WHERE r.batch_id = ?" if batch_id else ""
        params = (batch_id,) if batch_id else ()

        cursor.execute(f"""
            SELECT r.run_id, r.start_url, r.base_domain, r.started_at, r.finished_at,
                   COALESCE(r.status, 'completed') AS status,
                   r.total_pages_crawled, r.total_violations_found, r.compliance_grade,
                   COALESCE((SELECT AVG(p.response_time_ms) FROM crawled_pages p WHERE p.run_id = r.run_id), 0) AS avg_latency_ms,
                   COALESCE((SELECT SUM(CASE WHEN v.wcag_level = 'WCAG A' THEN 1 ELSE 0 END) FROM wcag_violations v WHERE v.run_id = r.run_id AND (v.engine = 'axe-core' OR v.engine IS NULL)), 0) AS wcag_a_rules,
                   COALESCE((SELECT SUM(CASE WHEN v.wcag_level = 'WCAG AA' THEN 1 ELSE 0 END) FROM wcag_violations v WHERE v.run_id = r.run_id AND (v.engine = 'axe-core' OR v.engine IS NULL)), 0) AS wcag_aa_rules,
                   COALESCE((SELECT SUM(CASE WHEN v.wcag_level = 'WCAG AAA' THEN 1 ELSE 0 END) FROM wcag_violations v WHERE v.run_id = r.run_id AND (v.engine = 'axe-core' OR v.engine IS NULL)), 0) AS wcag_aaa_rules,
                   COALESCE((SELECT SUM(CASE WHEN v.impact = 'critical' THEN 1 ELSE 0 END) FROM wcag_violations v WHERE v.run_id = r.run_id), 0) AS critical_rules,
                   COALESCE((SELECT SUM(CASE WHEN v.impact = 'serious' THEN 1 ELSE 0 END) FROM wcag_violations v WHERE v.run_id = r.run_id), 0) AS serious_rules,
                   COALESCE((SELECT SUM(CASE WHEN v.impact = 'moderate' THEN 1 ELSE 0 END) FROM wcag_violations v WHERE v.run_id = r.run_id), 0) AS moderate_rules,
                   COALESCE((SELECT SUM(CASE WHEN v.impact = 'minor' THEN 1 ELSE 0 END) FROM wcag_violations v WHERE v.run_id = r.run_id), 0) AS minor_rules
            FROM crawl_runs r
            {where_runs}
            ORDER BY r.started_at DESC
            LIMIT 30
        """, params)
        per_run_metrics = [
            {
                **dict(row),
                "avg_latency_ms": round(row["avg_latency_ms"] or 0.0, 1),
            }
            for row in cursor.fetchall()
        ]

        grade_distribution = {
            "WCAG AAA": 0,
            "WCAG AA": 0,
            "WCAG A": 0,
            "Non-Compliant": 0,
            "Other / Running": 0,
        }
        status_distribution = {
            "completed": 0,
            "running": 0,
            "queued": 0,
            "failed": 0,
            "cancelled": 0,
        }
        for r in per_run_metrics:
            st = (r["status"] or "completed").lower()
            if st in ("crawling", "scanning", "running"):
                status_distribution["running"] += 1
            elif st in status_distribution:
                status_distribution[st] += 1
            else:
                status_distribution["completed"] += 1

            g = (r["compliance_grade"] or "").lower()
            if "aaa compliant" in g:
                grade_distribution["WCAG AAA"] += 1
            elif "aa compliant" in g:
                grade_distribution["WCAG AA"] += 1
            elif "a compliant" in g:
                grade_distribution["WCAG A"] += 1
            elif "non-compliant" in g or "failed" in g:
                grade_distribution["Non-Compliant"] += 1
            else:
                grade_distribution["Other / Running"] += 1

        if batch_id:
            cursor.execute("""
                SELECT v.wcag_level, COUNT(*) AS rules, COALESCE(SUM(v.instances_count), 0) AS instances
                FROM wcag_violations v
                JOIN crawl_runs r ON v.run_id = r.run_id
                WHERE r.batch_id = ? AND (v.engine = 'axe-core' OR v.engine IS NULL)
                GROUP BY v.wcag_level
            """, (batch_id,))
        else:
            cursor.execute("""
                SELECT wcag_level, COUNT(*) AS rules, COALESCE(SUM(instances_count), 0) AS instances
                FROM wcag_violations
                WHERE engine = 'axe-core' OR engine IS NULL
                GROUP BY wcag_level
            """)
        level_totals = {r["wcag_level"]: {"rules": r["rules"], "instances": r["instances"]} for r in cursor.fetchall()}

        if batch_id:
            cursor.execute("""
                SELECT v.impact, COUNT(*) AS rules, COALESCE(SUM(v.instances_count), 0) AS instances
                FROM wcag_violations v
                JOIN crawl_runs r ON v.run_id = r.run_id
                WHERE r.batch_id = ?
                GROUP BY v.impact
            """, (batch_id,))
        else:
            cursor.execute("""
                SELECT impact, COUNT(*) AS rules, COALESCE(SUM(instances_count), 0) AS instances
                FROM wcag_violations
                GROUP BY impact
            """)
        severity_totals = {r["impact"]: {"rules": r["rules"], "instances": r["instances"]} for r in cursor.fetchall()}

        if batch_id:
            cursor.execute("""
                SELECT v.rule_id, v.wcag_level, v.impact, v.description,
                       COUNT(DISTINCT v.page_url) AS affected_pages,
                       COALESCE(SUM(v.instances_count), 0) AS total_instances
                FROM wcag_violations v
                JOIN crawl_runs r ON v.run_id = r.run_id
                WHERE r.batch_id = ?
                GROUP BY v.rule_id, v.wcag_level, v.impact
                ORDER BY total_instances DESC
                LIMIT 10
            """, (batch_id,))
        else:
            cursor.execute("""
                SELECT rule_id, wcag_level, impact, description,
                       COUNT(DISTINCT page_url) AS affected_pages,
                       COALESCE(SUM(instances_count), 0) AS total_instances
                FROM wcag_violations
                GROUP BY rule_id, wcag_level, impact
                ORDER BY total_instances DESC
                LIMIT 10
            """)
        top_rules = [dict(r) for r in cursor.fetchall()]

        return {
            "batch_id": batch_id,
            "grade_distribution": grade_distribution,
            "status_distribution": status_distribution,
            "level_totals": level_totals,
            "severity_totals": severity_totals,
            "per_run_metrics": per_run_metrics,
            "top_rules": top_rules,
        }


def export_to_csv(
    db_path=DEFAULT_DB_PATH,
    run_id=None,
    out_compliance="wcag_compliance_report.csv",
    out_pages="wcag_page_compliance.csv",
    out_elements="wcag_failing_elements.csv",
    out_page_comparison="wcag_page_comparison.csv",
    out_comparison_report="wcag_comparison_report.csv",
    out_ibm_compliance="wcag_ibm_compliance_report.csv",
    output_dir=None,
):
    """
    Downloads/exports full audit data from the SQLite database into downloadable CSV files.
    If run_id is None, exports the most recent run.
    """
    init_db(db_path)
    if not run_id:
        run_id = get_latest_run_id(db_path)
        if not run_id:
            print("[!] No runs found in database to export.")
            return

    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
        out_compliance = os.path.join(output_dir, os.path.basename(out_compliance))
        out_pages = os.path.join(output_dir, os.path.basename(out_pages))
        out_elements = os.path.join(output_dir, os.path.basename(out_elements))
        out_page_comparison = os.path.join(output_dir, os.path.basename(out_page_comparison))
        out_comparison_report = os.path.join(output_dir, os.path.basename(out_comparison_report))
        out_ibm_compliance = os.path.join(output_dir, os.path.basename(out_ibm_compliance))

    with get_connection(db_path) as conn:
        cursor = conn.cursor()

        def safe_write(filepath, fieldnames, rows):
            try:
                with open(filepath, "w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=fieldnames)
                    writer.writeheader()
                    writer.writerows(rows)
                return filepath
            except PermissionError:
                base, ext = os.path.splitext(filepath)
                fallback = f"{base}_latest{ext}"
                print(f"[!] Warning: '{filepath}' is open in another program. Saving to '{fallback}'.")
                with open(fallback, "w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=fieldnames)
                    writer.writeheader()
                    writer.writerows(rows)
                return fallback

        # 1. Export Hierarchical WCAG Compliance Report CSV (Axe-Core / Primary)
        cursor.execute("""
            SELECT page_url, page_title, depth, wcag_level, wcag_criteria,
                   impact, rule_id, instances_count AS instances, description,
                   failing_selector_sample, failing_html_sample, help_url
            FROM wcag_violations
            WHERE run_id = ? AND (engine = 'axe-core' OR engine IS NULL)
            ORDER BY page_url,
                     CASE wcag_level
                         WHEN 'WCAG A' THEN 1
                         WHEN 'WCAG AA' THEN 2
                         WHEN 'WCAG AAA' THEN 3
                         ELSE 4
                     END,
                     CASE impact
                         WHEN 'critical' THEN 1
                         WHEN 'serious' THEN 2
                         WHEN 'moderate' THEN 3
                         WHEN 'minor' THEN 4
                         ELSE 5
                     END,
                     wcag_criteria, rule_id
        """, (run_id,))
        violations = [dict(r) for r in cursor.fetchall()]

        comp_fields = [
            "page_url", "page_title", "depth", "wcag_level", "wcag_criteria",
            "impact", "rule_id", "instances", "description",
            "failing_selector_sample", "failing_html_sample", "help_url"
        ]
        f1 = safe_write(out_compliance, comp_fields, violations)

        # 2. Export Page Compliance Matrix CSV (Axe-Core / Primary)
        cursor.execute("""
            SELECT p.url AS page_url, p.title AS page_title, p.depth,
                   p.wcag_a_status, p.wcag_aa_status, p.wcag_aaa_status,
                   p.overall_wcag_status AS overall_compliance,
                   p.total_violations,
                   COALESCE(SUM(CASE WHEN v.impact = 'critical' THEN 1 ELSE 0 END), 0) AS critical_count,
                   COALESCE(SUM(CASE WHEN v.impact = 'serious' THEN 1 ELSE 0 END), 0) AS serious_count,
                   COALESCE(SUM(CASE WHEN v.impact = 'moderate' THEN 1 ELSE 0 END), 0) AS moderate_count,
                   COALESCE(SUM(CASE WHEN v.impact = 'minor' THEN 1 ELSE 0 END), 0) AS minor_count
            FROM crawled_pages p
            LEFT JOIN wcag_violations v ON p.run_id = v.run_id AND p.url = v.page_url AND (v.engine = 'axe-core' OR v.engine IS NULL)
            WHERE p.run_id = ?
            GROUP BY p.url
            ORDER BY p.depth, p.url
        """, (run_id,))
        page_rows = [dict(r) for r in cursor.fetchall()]

        page_fields = [
            "page_url", "page_title", "depth",
            "wcag_a_status", "wcag_aa_status", "wcag_aaa_status",
            "overall_compliance", "total_violations",
            "critical_count", "serious_count", "moderate_count", "minor_count"
        ]
        f2 = safe_write(out_pages, page_fields, page_rows)

        # 3. Export Detailed Element Nodes CSV
        cursor.execute("""
            SELECT e.page_url, v.wcag_level, v.wcag_criteria, v.impact, v.rule_id,
                   e.target_selector, e.html_snippet, e.failure_summary
            FROM wcag_element_nodes e
            JOIN wcag_violations v ON e.violation_id = v.violation_id
            WHERE e.run_id = ?
            ORDER BY e.page_url, v.wcag_level, v.impact
        """, (run_id,))
        element_rows = [dict(r) for r in cursor.fetchall()]

        elem_fields = [
            "page_url", "wcag_level", "wcag_criteria", "impact", "rule_id",
            "target_selector", "html_snippet", "failure_summary"
        ]
        f3 = safe_write(out_elements, elem_fields, element_rows)

        # 4. Export IBM Equal Access Compliance Report CSV (if IBM scan was run)
        cursor.execute("""
            SELECT page_url, page_title, depth, wcag_level, wcag_criteria,
                   impact, rule_id, instances_count AS instances, description,
                   failing_selector_sample, failing_html_sample, help_url
            FROM wcag_violations
            WHERE run_id = ? AND engine = 'ibm-equal-access'
            ORDER BY page_url,
                     CASE wcag_level
                         WHEN 'WCAG A' THEN 1
                         WHEN 'WCAG AA' THEN 2
                         WHEN 'WCAG AAA' THEN 3
                         ELSE 4
                     END,
                     wcag_criteria, rule_id
        """, (run_id,))
        ibm_violations = [dict(r) for r in cursor.fetchall()]
        f4 = None
        if ibm_violations:
            f4 = safe_write(out_ibm_compliance, comp_fields, ibm_violations)

        # 5. Export Side-by-Side Page Comparison Matrix CSV
        cursor.execute("""
            SELECT c.page_url, p.title AS page_title, p.depth,
                   c.axe_total_violations, c.ibm_total_violations, c.violations_diff,
                   c.axe_a_status, c.ibm_a_status,
                   CASE WHEN c.axe_a_status = c.ibm_a_status THEN 'AGREE' ELSE 'DIVERGE' END AS a_agreement,
                   c.axe_aa_status, c.ibm_aa_status,
                   CASE WHEN c.axe_aa_status = c.ibm_aa_status THEN 'AGREE' ELSE 'DIVERGE' END AS aa_agreement,
                   c.axe_aaa_status, c.ibm_aaa_status,
                   CASE WHEN c.axe_aaa_status = c.ibm_aaa_status THEN 'AGREE' ELSE 'DIVERGE' END AS aaa_agreement,
                   c.axe_overall_status, c.ibm_overall_status, c.overall_agreement,
                   c.common_criteria, c.axe_only_criteria, c.ibm_only_criteria
            FROM wcag_comparisons c
            LEFT JOIN crawled_pages p ON c.run_id = p.run_id AND c.page_url = p.url
            WHERE c.run_id = ?
            ORDER BY p.depth, c.page_url
        """, (run_id,))
        comp_rows = [dict(r) for r in cursor.fetchall()]
        f5 = None
        if comp_rows:
            comp_page_fields = [
                "page_url", "page_title", "depth",
                "axe_total_violations", "ibm_total_violations", "violations_diff",
                "axe_a_status", "ibm_a_status", "a_agreement",
                "axe_aa_status", "ibm_aa_status", "aa_agreement",
                "axe_aaa_status", "ibm_aaa_status", "aaa_agreement",
                "axe_overall_status", "ibm_overall_status", "overall_agreement",
                "common_criteria", "axe_only_criteria", "ibm_only_criteria"
            ]
            f5 = safe_write(out_page_comparison, comp_page_fields, comp_rows)

        print("\n" + "=" * 70)
        print(f"  EXPORT COMPLETED FOR RUN: {run_id}")
        print("=" * 70)
        print(f"  -> {f1} (Hierarchical breakdown labeled WCAG A, AA, AAA)")
        print(f"  -> {f2} (Page-by-page compliance matrix)")
        print(f"  -> {f3} (Developer element-level selector/HTML remediation list)")
        if f4:
            print(f"  -> {f4} (IBM Equal Access hierarchical compliance breakdown)")
        if f5:
            print(f"  -> {f5} (Side-by-side Page Comparison Matrix: Axe-Core vs IBM)")
        print("=" * 70 + "\n")


def print_summary(run_id=None, db_path=DEFAULT_DB_PATH):
    """Displays an executive summary of an audit run."""
    init_db(db_path)
    if not run_id:
        run_id = get_latest_run_id(db_path)
        if not run_id:
            print("[!] No runs recorded in database.")
            return

    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM crawl_runs WHERE run_id = ?", (run_id,))
        run = cursor.fetchone()
        if not run:
            print(f"[!] Run '{run_id}' not found.")
            return

        cursor.execute("""
            SELECT wcag_level, COUNT(*), SUM(instances_count)
            FROM wcag_violations WHERE run_id = ?
            GROUP BY wcag_level
            ORDER BY CASE wcag_level WHEN 'WCAG A' THEN 1 WHEN 'WCAG AA' THEN 2 ELSE 3 END
        """, (run_id,))
        level_stats = cursor.fetchall()

        cursor.execute("""
            SELECT rule_id, wcag_level, impact, COUNT(*), SUM(instances_count)
            FROM wcag_violations WHERE run_id = ?
            GROUP BY rule_id ORDER BY SUM(instances_count) DESC LIMIT 5
        """, (run_id,))
        top_violations = cursor.fetchall()

        print("\n" + "=" * 70)
        print(f"  AUDIT RUN SUMMARY: {run['run_id']}")
        print(f"  Target Website: {run['start_url']} ({run['base_domain']})")
        print(f"  Started: {run['started_at']} | Finished: {run['finished_at']}")
        print(f"  Overall Grade: {run['compliance_grade']}")
        print(f"  Total Pages Crawled: {run['total_pages_crawled']}")
        print(f"  Total Violations Logged: {run['total_violations_found']}")
        print("-" * 70)
        print("  WCAG Standards Breakdown:")
        for lvl, rule_cnt, inst_cnt in level_stats:
            print(f"    - {lvl:<10}: {rule_cnt} failing rule(s), {inst_cnt} element instance(s)")
        print("-" * 70)
        print("  Top 5 Most Frequent Violations:")
        for rule, lvl, imp, r_cnt, i_cnt in top_violations:
            print(f"    * [{lvl}] [{imp.upper():<8}] {rule:<25}: {i_cnt} instance(s)")
        print("=" * 70 + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Database manager and CSV exporter for Web Crawler & WCAG Audit Suite.")
    parser.add_argument("--db", default=DEFAULT_DB_PATH, help=f"Path to SQLite database (default: {DEFAULT_DB_PATH})")
    parser.add_argument("--export-csv", action="store_true", help="Export audit results to downloadable CSV files.")
    parser.add_argument("--list-runs", action="store_true", help="List all audit runs stored in the database.")
    parser.add_argument("--summary", nargs="?", const="", help="Show summary for a run (defaults to latest).")
    parser.add_argument("--run-id", help="Specify a specific run_id to export or inspect.")
    args = parser.parse_args()

    if args.list_runs:
        runs = list_runs(args.db)
        print("\n" + "=" * 80)
        print("  RECORDED AUDIT RUNS IN DATABASE")
        print("=" * 80)
        for r in runs:
            print(f"  ID: {r['run_id']:<24} | Pages: {r['total_pages_crawled']:<4} | Issues: {r['total_violations_found']:<5} | Grade: {r['compliance_grade']}")
            print(f"      URL: {r['start_url']} ({r['started_at']})")
        print("=" * 80 + "\n")
    elif args.summary is not None:
        target_run = args.run_id or (args.summary if args.summary else None)
        print_summary(target_run, db_path=args.db)
    elif args.export_csv:
        export_to_csv(db_path=args.db, run_id=args.run_id)
    else:
        export_to_csv(db_path=args.db, run_id=args.run_id)
