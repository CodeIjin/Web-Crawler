import React, { useEffect, useMemo, useState } from "react";
import { Download, ExternalLink, FolderArchive, Loader2 } from "lucide-react";
import { api } from "../lib/api";
import type { RunReportResponse } from "../types/audit";
import { Badge } from "./ui/badge";
import { Dialog, DialogContent } from "./ui/dialog";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "./ui/tabs";

interface ReportDialogProps {
  runId: string | null;
  onClose: () => void;
}

export const ReportDialog: React.FC<ReportDialogProps> = ({ runId, onClose }) => {
  const [data, setData] = useState<RunReportResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [levelFilter, setLevelFilter] = useState("");
  const [impactFilter, setImpactFilter] = useState("");
  const [engineFilter, setEngineFilter] = useState("");
  const [searchQuery, setSearchQuery] = useState("");

  useEffect(() => {
    if (!runId) {
      setData(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    api
      .getRunReport(runId)
      .then((res) => {
        if (!cancelled) setData(res);
      })
      .catch((err) => {
        if (!cancelled) setError((err as Error).message);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [runId]);

  const filteredViolations = useMemo(() => {
    if (!data) return [];
    const q = searchQuery.trim().toLowerCase();
    return data.violations.filter((v) => {
      if (levelFilter && v.wcag_level !== levelFilter) return false;
      if (impactFilter && v.impact !== impactFilter) return false;
      if (engineFilter && (v.engine || "axe-core") !== engineFilter) return false;
      if (q) {
        const hay = `${v.page_url} ${v.rule_id} ${v.description} ${v.failing_selector_sample} ${v.wcag_criteria}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [data, levelFilter, impactFilter, engineFilter, searchQuery]);

  const baseDl = runId ? `/api/runs/${encodeURIComponent(runId)}/download` : "";

  return (
    <Dialog open={Boolean(runId)} onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        {loading && !data ? (
          <div className="flex items-center justify-center py-16 text-sm text-zinc-500 gap-2">
            <Loader2 className="h-4 w-4 animate-spin" />
            Loading report...
          </div>
        ) : error ? (
          <div className="py-10 text-center text-sm text-rose-600">{error}</div>
        ) : data ? (
          <div className="space-y-5">
            <div className="pr-8">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-indigo-600 dark:text-indigo-400">
                Individual Website Report
              </div>
              <div className="mt-1 flex flex-wrap items-center gap-2.5">
                <h2 className="text-lg font-semibold break-all">{data.run.start_url}</h2>
                <Badge
                  variant={
                    data.run.compliance_grade.toLowerCase().includes("aaa compliant")
                      ? "success"
                      : data.run.compliance_grade.toLowerCase().includes("non-compliant")
                        ? "danger"
                        : "warning"
                  }
                >
                  {data.run.compliance_grade}
                </Badge>
              </div>
              <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
                Run ID: <span className="font-mono">{data.run.run_id}</span> &bull; Pages: {data.stats.total_pages} (Scanned:{" "}
                {data.stats.scanned_pages}) &bull; Avg Latency: {data.stats.avg_response_time_ms} ms
              </p>
            </div>

            {/* Download Toolbar */}
            <div className="flex flex-wrap items-center gap-2 rounded-lg border border-zinc-200 bg-zinc-50 p-3 dark:border-zinc-800 dark:bg-zinc-950">
              <span className="text-xs font-medium text-zinc-500 mr-1">Export Separate Report:</span>
              <a
                href={`${baseDl}/html`}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex h-7 items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900"
              >
                <ExternalLink className="h-3 w-3" />
                HTML Report
              </a>
              <a
                href={`${baseDl}/compliance_csv`}
                download
                className="inline-flex h-7 items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900"
              >
                <Download className="h-3 w-3" />
                Axe CSV
              </a>
              {data.comparisons.length > 0 && (
                <>
                  <a
                    href={`${baseDl}/ibm_csv`}
                    download
                    className="inline-flex h-7 items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900"
                  >
                    <Download className="h-3 w-3" />
                    IBM CSV
                  </a>
                  <a
                    href={`${baseDl}/comparison_csv`}
                    download
                    className="inline-flex h-7 items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900"
                  >
                    <Download className="h-3 w-3" />
                    Axe vs IBM CSV
                  </a>
                </>
              )}
              <a
                href={`${baseDl}/pages_csv`}
                download
                className="inline-flex h-7 items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900"
              >
                Page Matrix CSV
              </a>
              <a
                href={`${baseDl}/elements_csv`}
                download
                className="inline-flex h-7 items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900"
              >
                Elements CSV
              </a>
              <a
                href={`${baseDl}/json`}
                download
                className="inline-flex h-7 items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900"
              >
                JSON
              </a>
              <a
                href={`${baseDl}/zip`}
                download
                className="inline-flex h-7 items-center gap-1 rounded-md bg-indigo-600 px-2.5 text-xs font-medium text-white hover:bg-indigo-700 ml-auto"
              >
                <FolderArchive className="h-3 w-3" />
                Download ZIP
              </a>
            </div>

            <Tabs defaultValue="pages">
              <TabsList className="flex-wrap h-auto">
                <TabsTrigger value="pages">Page Matrix ({data.pages.length})</TabsTrigger>
                <TabsTrigger value="comparison">Axe vs IBM ({data.comparisons.length})</TabsTrigger>
                <TabsTrigger value="violations">Violations ({data.violations.length})</TabsTrigger>
                <TabsTrigger value="elements">Failing DOM Nodes ({data.element_nodes.length})</TabsTrigger>
                <TabsTrigger value="logs">Execution Logs</TabsTrigger>
              </TabsList>

              <TabsContent value="pages">
                <div className="max-h-96 overflow-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
                  <table className="w-full text-xs">
                    <thead className="bg-zinc-50 text-zinc-500 sticky top-0 dark:bg-zinc-950">
                      <tr>
                        <th className="px-3 py-2 text-left font-medium">Page URL</th>
                        <th className="px-3 py-2 text-left font-medium">HTTP</th>
                        <th className="px-3 py-2 text-left font-medium">Latency</th>
                        <th className="px-3 py-2 text-left font-medium">WCAG A</th>
                        <th className="px-3 py-2 text-left font-medium">WCAG AA</th>
                        <th className="px-3 py-2 text-left font-medium">WCAG AAA</th>
                        <th className="px-3 py-2 text-right font-medium">Issues</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-100 dark:divide-zinc-800">
                      {data.pages.map((p) => (
                        <tr key={p.page_id}>
                          <td className="px-3 py-2 font-mono break-all">{p.url}</td>
                          <td className="px-3 py-2 tabular-nums">{p.http_status}</td>
                          <td className="px-3 py-2 tabular-nums">{p.response_time_ms ?? 0} ms</td>
                          <td className="px-3 py-2">
                            <Badge variant={p.wcag_a_status === "PASS" ? "success" : "danger"}>{p.wcag_a_status}</Badge>
                          </td>
                          <td className="px-3 py-2">
                            <Badge variant={p.wcag_aa_status === "PASS" ? "success" : "danger"}>{p.wcag_aa_status}</Badge>
                          </td>
                          <td className="px-3 py-2">
                            <Badge variant={p.wcag_aaa_status === "PASS" ? "success" : "danger"}>{p.wcag_aaa_status}</Badge>
                          </td>
                          <td className="px-3 py-2 text-right font-semibold tabular-nums">{p.total_violations}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </TabsContent>

              <TabsContent value="comparison">
                <div className="max-h-96 overflow-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
                  <table className="w-full text-xs">
                    <thead className="bg-zinc-50 text-zinc-500 sticky top-0 dark:bg-zinc-950">
                      <tr>
                        <th className="px-3 py-2 text-left font-medium">Page URL</th>
                        <th className="px-3 py-2 text-right font-medium">Axe</th>
                        <th className="px-3 py-2 text-right font-medium">IBM</th>
                        <th className="px-3 py-2 text-left font-medium">Agreement</th>
                        <th className="px-3 py-2 text-left font-medium">Common Criteria</th>
                        <th className="px-3 py-2 text-left font-medium">Axe Only</th>
                        <th className="px-3 py-2 text-left font-medium">IBM Only</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-100 dark:divide-zinc-800">
                      {data.comparisons.length === 0 ? (
                        <tr>
                          <td colSpan={7} className="px-4 py-8 text-center text-zinc-500">
                            No dual-engine comparison data recorded for this run.
                          </td>
                        </tr>
                      ) : (
                        data.comparisons.map((c) => (
                          <tr key={c.page_url}>
                            <td className="px-3 py-2 font-mono break-all">{c.page_url}</td>
                            <td className="px-3 py-2 text-right font-semibold tabular-nums">{c.axe_total_violations}</td>
                            <td className="px-3 py-2 text-right font-semibold tabular-nums">{c.ibm_total_violations}</td>
                            <td className="px-3 py-2">
                              <Badge variant={c.overall_agreement === "AGREE" ? "success" : "warning"}>
                                {c.overall_agreement}
                              </Badge>
                            </td>
                            <td className="px-3 py-2 font-mono">{c.common_criteria || "—"}</td>
                            <td className="px-3 py-2 font-mono">{c.axe_only_criteria || "—"}</td>
                            <td className="px-3 py-2 font-mono">{c.ibm_only_criteria || "—"}</td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </TabsContent>

              <TabsContent value="violations" className="space-y-3">
                <div className="grid grid-cols-1 sm:grid-cols-4 gap-2">
                  <select
                    value={levelFilter}
                    onChange={(e) => setLevelFilter(e.target.value)}
                    className="h-8 rounded-md border border-zinc-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950"
                  >
                    <option value="">All Levels</option>
                    <option value="WCAG A">WCAG A</option>
                    <option value="WCAG AA">WCAG AA</option>
                    <option value="WCAG AAA">WCAG AAA</option>
                  </select>
                  <select
                    value={impactFilter}
                    onChange={(e) => setImpactFilter(e.target.value)}
                    className="h-8 rounded-md border border-zinc-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950"
                  >
                    <option value="">All Severities</option>
                    <option value="critical">Critical</option>
                    <option value="serious">Serious</option>
                    <option value="moderate">Moderate</option>
                    <option value="minor">Minor</option>
                  </select>
                  <select
                    value={engineFilter}
                    onChange={(e) => setEngineFilter(e.target.value)}
                    className="h-8 rounded-md border border-zinc-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950"
                  >
                    <option value="">All Engines</option>
                    <option value="axe-core">Deque axe-core</option>
                    <option value="ibm-equal-access">IBM Equal Access</option>
                  </select>
                  <input
                    type="search"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Filter rule, URL, selector..."
                    className="h-8 rounded-md border border-zinc-200 bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950"
                  />
                </div>

                <div className="max-h-80 overflow-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
                  <table className="w-full text-xs">
                    <thead className="bg-zinc-50 text-zinc-500 sticky top-0 dark:bg-zinc-950">
                      <tr>
                        <th className="px-3 py-2 text-left font-medium">Page</th>
                        <th className="px-3 py-2 text-left font-medium">Level</th>
                        <th className="px-3 py-2 text-left font-medium">Severity</th>
                        <th className="px-3 py-2 text-left font-medium">Rule / Engine</th>
                        <th className="px-3 py-2 text-right font-medium">Count</th>
                        <th className="px-3 py-2 text-left font-medium">Description</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-100 dark:divide-zinc-800">
                      {filteredViolations.map((v) => (
                        <tr key={v.violation_id}>
                          <td className="px-3 py-2 font-mono max-w-[180px] truncate">{v.page_url}</td>
                          <td className="px-3 py-2">{v.wcag_level}</td>
                          <td className="px-3 py-2">
                            <Badge variant={v.impact === "critical" || v.impact === "serious" ? "danger" : "warning"}>
                              {v.impact}
                            </Badge>
                          </td>
                          <td className="px-3 py-2 font-mono">
                            {v.rule_id} <span className="text-zinc-400">({v.engine || "axe-core"})</span>
                          </td>
                          <td className="px-3 py-2 text-right tabular-nums">{v.instances_count}</td>
                          <td className="px-3 py-2">{v.description}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </TabsContent>

              <TabsContent value="elements">
                <div className="max-h-96 overflow-auto rounded-lg border border-zinc-200 dark:border-zinc-800">
                  <table className="w-full text-xs">
                    <thead className="bg-zinc-50 text-zinc-500 sticky top-0 dark:bg-zinc-950">
                      <tr>
                        <th className="px-3 py-2 text-left font-medium">Page</th>
                        <th className="px-3 py-2 text-left font-medium">Rule</th>
                        <th className="px-3 py-2 text-left font-medium">Selector</th>
                        <th className="px-3 py-2 text-left font-medium">HTML Snippet</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-100 dark:divide-zinc-800">
                      {data.element_nodes.map((n) => (
                        <tr key={n.node_id}>
                          <td className="px-3 py-2 font-mono max-w-[170px] truncate">{n.page_url}</td>
                          <td className="px-3 py-2 font-mono">{n.rule_id}</td>
                          <td className="px-3 py-2 font-mono max-w-[200px] break-all">{n.target_selector}</td>
                          <td className="px-3 py-2 font-mono max-w-[260px] break-all">{n.html_snippet.slice(0, 140)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </TabsContent>

              <TabsContent value="logs">
                <pre className="max-h-80 overflow-auto rounded-lg bg-zinc-950 p-3 font-mono text-xs text-zinc-200 whitespace-pre-wrap">
                  {data.live?.logs?.length ? data.live.logs.join("\n") : "No live logs stored for this historical run."}
                </pre>
              </TabsContent>
            </Tabs>
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  );
};

