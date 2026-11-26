# Full-Site Web Crawler & Dual-Engine WCAG Accessibility Audit Suite

A robust, two-stage Python pipeline that crawls an entire website (including all subdomains), maps its complete link structure, and executes automated **WCAG 2.0 / 2.1 / 2.2 (Level A, AA, and AAA)** accessibility scans using **Playwright** with **two industry-standard testing engines running side by side for direct result comparison**:
1. **Deque axe-core** ([https://github.com/dequelabs/axe-core](https://github.com/dequelabs/axe-core))
2. **IBM Equal Access Accessibility Checker** ([https://github.com/IBMa/equal-access](https://github.com/IBMa/equal-access))

---

## Architecture Overview

```
                      ┌─────────────────────────┐
                      │    Target Website URL   │
                      └────────────┬────────────┘
                                   │
                                   ▼
        ┌─────────────────────────────────────────────────────┐
        │               Stage 1: crawl_site.py                │
        │  - BFS queue with depth tracking                    │
        │  - Traverses homepage -> internal links -> subdomains│
        │  - RFC 9309 robots.txt cached per host              │
        │  - URL normalization (strips UTM/tracking params)    │
        │  - Sitemap.xml orphan page discovery                │
        └──────────────────────────┬──────────────────────────┘
                                   │
                     ┌─────────────┴─────────────┐
                     ▼                           ▼
             `site_map.json`                `pages.csv`
       (Full link graph & hierarchy)    (Spreadsheet report)
                     │
                     ▼
        ┌─────────────────────────────────────────────────────┐
        │      Stage 2: Side-by-Side Dual-Engine WCAG Audit   │
        │  - Evaluates live JS-rendered DOM in Playwright     │
        │  - Engine 1: Deque axe-core (official axe.min.js)   │
        │  - Engine 2: IBM Equal Access (official ace.js)     │
        │  - Audits WCAG 2.0 / 2.1 / 2.2: Levels A, AA, AAA   │
        └──────────────────────────┬──────────────────────────┘
                                   │
      ┌────────────────────────────┼────────────────────────────┐
      ▼                            ▼                            ▼
`wcag_page_comparison.csv` `wcag_comparison_report.csv` `wcag_comparison_summary.csv`
(Side-by-side Page Matrix) (Detailed Rule Comparison)  (Site-Wide Agreement Stats)
      │                            │                            │
      ▼                            ▼                            ▼
`wcag_compliance_report.csv` `wcag_ibm_compliance_report.csv` `wcag_results.json`
(Axe-Core Breakdown)       (IBM Equal Access Breakdown) (Dual-Engine Full JSON)
```

---

## Features

### Stage 1: Full-Site Crawler (`crawl_site.py`)
- **Complete Website Traversal**: Starts on the homepage, follows every internal link, and traverses all subdomains (e.g., `en.wikipedia.org`, `fr.wikipedia.org`, `blog.example.com`).
- **Base Domain Discovery**: Automatically detects root domains (handling two-part TLDs like `.co.uk`, `.org.in`, `.com.au`).
- **Automatic Audit Chain**: Once crawling finishes, the crawler automatically runs Stage 2 (WCAG compliance scan) on all discovered pages (bypassable via `--no-scan`).
- **RFC 9309 `robots.txt` Compliance & Bypass**: Caches `robots.txt` per host; provides `--ignore-robots` for crawling private authenticated routes (`/auth`, `/profile`, `/dashboard`).
- **Authenticated & Login-Protected Crawling**: Supports session cookies (`--cookie`, `--cookies-file`), custom auth headers (`--header`), or interactive one-time browser login (`--login`).
- **Session Logout Protection**: Automatically detects and skips `/logout`, `/signout`, and account deletion links so your authenticated crawl never terminates prematurely.
- **Automatic Session Persistence**: Captures sessions to `cookies.json` and `storage_state.json` and automatically reuses them on future crawl and audit runs.
- **URL Normalization**: Strips `#fragments` and tracking query parameters (`utm_source`, `utm_medium`, `fbclid`, `gclid`, etc.) to eliminate duplicate crawl loops.
- **Sitemap Support**: Automatically inspects `sitemap.xml` and sitemap indexes to find unlinked orphan pages.
- **Flexible Controls**: Configurable request delay, optional page limit caps, or `--unlimited` traversal mode.

### Stage 2: Dual-Engine WCAG Accessibility Scanner (`wcag_scan.py`)
- **Dual-Engine Side-by-Side Scanning**:
  - **Deque `axe-core`**: Injects official `axe.min.js` directly into the live page DOM.
  - **IBM Equal Access**: Injects official IBM Equal Access `ace.js` directly into the live page DOM.
  - Both engines audit the identical live DOM state in the same browser session.
- **Side-by-Side Comparison Reports**:
  - `wcag_page_comparison.csv`: Direct side-by-side page compliance comparison showing Axe violations vs. IBM violations, Level A agreement (AGREE/DIVERGE), Level AA agreement, Level AAA agreement, overall consensus, impact counts, and criteria overlap.
  - `wcag_comparison_report.csv`: Criterion-by-criterion side-by-side analysis for each page indicating whether an issue was flagged by **Both Engines (Consensus)**, **Deque axe-core Only**, or **IBM Equal Access Only**, with rule IDs, descriptions, and sample DOM selectors/HTML snippets.
  - `wcag_comparison_summary.csv`: Site-wide comparison metrics including overall agreement percentage, criteria overlap, and divergent rule sets.
- **Full Standard Coverage (A, AA, AAA)**: Audits against WCAG 2.0, 2.1, and 2.2 across **Level A**, **Level AA**, and **Level AAA** standards.
- **Standalone Individual Engine Reports**:
  - `wcag_compliance_report.csv` / `wcag_axe_compliance_report.csv`: Organized hierarchically by URL -> WCAG Standard -> Severity Impact -> Criterion.
  - `wcag_ibm_compliance_report.csv`: IBM Equal Access hierarchical compliance breakdown.
  - `wcag_page_compliance.csv` / `wcag_ibm_page_compliance.csv`: Executive page matrices.
- **Diagnostic JSON**: `wcag_results.json` and `wcag_comparison_results.json` contain complete structured results from both engines with full DOM selectors, HTML snippets, and consensus metrics.
- **Engine Selection**: Choose between `--engine both` (default), `--engine axe`, or `--engine ibm`.
- **Engine Auto-Update**: Run `python wcag_scan.py --update-axe` or `python wcag_scan.py --update-ibm` to refresh bundles to the latest releases.

---

## Quick Start & Installation

### Web UI, Visual Analytics & Console CLI (`server.py` / `cli.py`)

Launch the interactive browser dashboard for single-URL audits, simultaneous multi-website CSV uploads, live process logs, and post-scan visual charts:

```bash
python server.py --open
```

Then open `http://127.0.0.1:8000` in your browser:
- **Scan & Monitor**: Run a single website URL or upload a CSV file of multiple website URLs to crawl and WCAG-audit simultaneously (with Deque axe-core and IBM Equal Access), generating separate HTML, CSV, JSON, and ZIP reports per URL under `reports/<run_id>/`.
- **Visual Analytics**: View post-scan completion donuts, compliance tier distribution, per-website pages vs. violations comparison charts, severity & WCAG level breakdowns, top failing rules, and latency charts.
- **Console & Commands**: Execute console commands directly in the built-in terminal (`single`, `multi`, `list-runs`, `summary`, `help`), filter live simultaneous worker logs, or copy terminal commands.

You can also run single-URL and simultaneous multi-website CSV audits directly from the terminal via `cli.py`:
```bash
python cli.py single https://example.com --max-pages 25
python cli.py batch websites.csv --concurrency 6 --max-pages 15
python cli.py multi https://example.com https://quotes.toscrape.com --concurrency 2
python cli.py list
```

---

### 1. Prerequisites
- Python 3.10+ (compatible with Python 3.11, 3.12, 3.13, 3.14)
- Git

### 2. Clone the Repository
```bash
git clone https://github.com/angshumanroy20/Web-Crawler.git
cd Web-Crawler
```

### 3. Create and Activate Virtual Environment

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```
*(If PowerShell restricts scripts, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first).*

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 4. Install Dependencies & Playwright Browsers
```bash
pip install -r requirements.txt
playwright install chromium
```

---

## Step-by-Step Usage Guide

### Stage 1: Crawl the Website & Auto-Scan

#### Example 1: Crawl with Dual-Engine Scan (Recommended)
Traverse the site up to 50 pages and automatically run both Deque axe-core and IBM Equal Access side by side:
```bash
python crawl_site.py https://example.com 50
```

#### Example 2: Crawl the Entire Website Recursively (No Limit)
Traverse until every link on the site and all its subdomains is visited:
```bash
python crawl_site.py https://example.com --unlimited
```

#### Example 3: Select a Specific Accessibility Engine
Run only Axe-Core or only IBM Equal Access if desired:
```bash
python crawl_site.py https://example.com 50 --engine axe
python crawl_site.py https://example.com 50 --engine ibm
```

#### Example 4: Authenticated Crawling (Login-Protected Websites)
To crawl private sections of a site (e.g., user profiles, member areas, or `/auth` routes):

1. **Option A: Cookie String from Regular Browser (Recommended):**
   ```bash
   python crawl_site.py https://example.com 50 --cookie "session_token=abc123xyz..." --ignore-robots
   ```
2. **Option B: One-Time Interactive Browser Login (`--login`):**
   ```bash
   python crawl_site.py https://example.com 50 --login
   ```
   Credentials are saved to `cookies.json` and `storage_state.json` and reused automatically on all future runs.

---

### Stage 2: Run Standalone WCAG Accessibility Audit

Run the side-by-side audit on an existing `site_map.json`:

```bash
# Run both engines side by side (default)
python wcag_scan.py

# Run only Deque axe-core
python wcag_scan.py --engine axe

# Run only IBM Equal Access
python wcag_scan.py --engine ibm
```

---

## Side-by-Side Comparison Reports & Outputs

| Report File | Engine / Purpose | Description |
| :--- | :--- | :--- |
| **`wcag_page_comparison.csv`** | **Side-by-Side** | Executive page matrix comparing Axe vs IBM violations, Level A/AA/AAA agreements, overall consensus, impact counts, and common criteria. |
| **`wcag_comparison_report.csv`** | **Side-by-Side** | Detailed criteria breakdown showing whether each issue was detected by Both Engines (Consensus), Axe Only, or IBM Only. |
| **`wcag_comparison_summary.csv`** | **Side-by-Side** | Executive summary comparing total issues, agreement percentages, and divergent rule sets across the site. |
| **`wcag_page_compliance.csv`** | Deque axe-core | Page-level matrix indicating Pass/Fail status for Level A, AA, AAA. |
| **`wcag_compliance_report.csv`** | Deque axe-core | Hierarchical violation breakdown organized by URL -> WCAG Level -> Impact. |
| **`wcag_ibm_page_compliance.csv`** | IBM Equal Access | Page-level matrix for IBM Equal Access rules. |
| **`wcag_ibm_compliance_report.csv`** | IBM Equal Access | Hierarchical breakdown for IBM Equal Access rules. |
| **`wcag_results.json`** | **Unified Dual-Engine** | Complete structured JSON with engine metadata, DOM selectors, HTML snippets, and comparison metrics. |
| **`wcag_comparison_results.json`** | **Unified Dual-Engine** | Dedicated comparison JSON payload. |

---

## Persistent Database Storage & CSV Downloads (`database.py`)

All audit runs, page metrics, link graphs, dual-engine violations, and comparison matrices are recorded in an SQLite database (`audit_database.db`).

### Database CLI Commands

#### 1. Export Audit Data to Downloadable CSV Files Anytime
Export the latest audit run to fresh CSV files (including side-by-side comparison tables) without re-crawling:
```bash
python database.py --export-csv
```
*(Or through the crawler: `python crawl_site.py --export-csv`)*

To export a specific historical run:
```bash
python database.py --export-csv --run-id <run_id>
```

#### 2. Display Executive Run Summary
Get instant terminal compliance metrics for your latest audit:
```bash
python database.py --summary
```

#### 3. View All Historical Audit Runs
Inspect past audits stored in the database:
```bash
python database.py --list-runs
```

---

## Automated vs. Manual Testing Considerations

Automated tools catch approximately 30% to 50% of WCAG issues. Running **Deque axe-core and IBM Equal Access side by side maximizes coverage**:
- Issues flagged by **both engines** provide high-confidence, actionable violations.
- Issues flagged by **one engine exclusively** surface unique edge cases (e.g. landmark coverage, advanced ARIA checks, or nuanced color contrast calculations).

**Items Requiring Manual Verification:**
- Whether image alternative text is semantically meaningful.
- Keyboard navigation order and focus traps.
- Screen reader audio accuracy.
- Items tagged in `wcag_results.json` under `"needs_manual_review"` or IBM Equal Access `"potential_issues"`.

---

## License

MIT License. Free for personal and commercial audits.
