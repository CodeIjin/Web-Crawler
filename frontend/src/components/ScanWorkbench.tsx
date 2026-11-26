import React, { useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  ExternalLink,
  FileSpreadsheet,
  FolderArchive,
  Globe,
  Loader2,
  Play,
  Square,
  Terminal,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { api } from "../lib/api";
import { cn, formatDateTime } from "../lib/utils";
import type {
  BatchRecord,
  CombinedLogEntry,
  CsvEntry,
  EngineMode,
  LiveRunState,
  RunRecord,
  ScanOptions,
} from "../types/audit";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "./ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "./ui/tabs";

interface ScanWorkbenchProps {
  batches: BatchRecord[];
  runs: RunRecord[];
  live: Record<string, LiveRunState>;
  logs: CombinedLogEntry[];
  selectedBatchId: string | null;
  onSelectBatch: (batchId: string | null) => void;
  onRefresh: () => Promise<void>;
  onOpenReport: (runId: string) => void;
  onOpenConsoleForRun: (runId: string) => void;
  onOpenAnalytics: () => void;
}

function statusBadgeVariant(status: string): "success" | "active" | "warning" | "danger" | "neutral" {
  const s = status.toLowerCase();
  if (s === "completed") return "success";
  if (s === "crawling" || s === "scanning" || s === "running") return "active";
  if (s === "queued" || s === "partial") return "warning";
  if (s === "failed" || s === "cancelled") return "danger";
  return "neutral";
}

function gradeBadgeVariant(grade: string): "success" | "warning" | "danger" | "neutral" {
  const g = grade.toLowerCase();
  if (g.includes("aaa compliant")) return "success";
  if (g.includes("aa compliant") || g.includes("a compliant")) return "warning";
  if (g.includes("non-compliant") || g.includes("failed")) return "danger";
  return "neutral";
}

export const ScanWorkbench: React.FC<ScanWorkbenchProps> = ({
  batches,
  runs,
  live,
  logs,
  selectedBatchId,
  onSelectBatch,
  onRefresh,
  onOpenReport,
  onOpenConsoleForRun,
  onOpenAnalytics,
}) => {
  const [launcherMode, setLauncherMode] = useState<"single" | "multi">("single");

  // Single URL state
  const [singleUrl, setSingleUrl] = useState("");
  const [singleMaxPages, setSingleMaxPages] = useState(25);
  const [singleDelay, setSingleDelay] = useState(0.3);
  const [singleEngine, setSingleEngine] = useState<EngineMode>("both");
  const [singleRunWcag, setSingleRunWcag] = useState(true);
  const [singleSubdomains, setSingleSubdomains] = useState(true);
  const [singleIgnoreRobots, setSingleIgnoreRobots] = useState(false);

  // Multi-CSV state
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [csvEntries, setCsvEntries] = useState<CsvEntry[]>([]);
  const [invalidRows, setInvalidRows] = useState<Array<{ row: number; raw: string; reason: string }>>([]);
  const [csvFileLabel, setCsvFileLabel] = useState("");
  const [showPaste, setShowPaste] = useState(false);
  const [pasteText, setPasteText] = useState("");
  const [batchName, setBatchName] = useState("");
  const [concurrency, setConcurrency] = useState(0);
  const [multiMaxPages, setMultiMaxPages] = useState(10);
  const [multiDelay, setMultiDelay] = useState(0.3);
  const [multiEngine, setMultiEngine] = useState<EngineMode>("both");
  const [multiRunWcag, setMultiRunWcag] = useState(true);
  const [multiSubdomains, setMultiSubdomains] = useState(true);
  const [multiIgnoreRobots, setMultiIgnoreRobots] = useState(false);

  // Feedback & busy
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);
  const [logRunFilter, setLogRunFilter] = useState("");

  const scopedRuns = useMemo(
    () => (selectedBatchId ? runs.filter((r) => r.batch_id === selectedBatchId) : runs),
    [runs, selectedBatchId]
  );

  const selectedBatch = useMemo(
    () => batches.find((b) => b.batch_id === selectedBatchId) || null,
    [batches, selectedBatchId]
  );

  const metrics = useMemo(() => {
    const activeCount = scopedRuns.filter((r) => {
      const st = live[r.run_id]?.stage || r.status;
      return ["queued", "crawling", "scanning", "running"].includes(st);
    }).length;
    const totalPages = scopedRuns.reduce(
      (sum, r) => sum + Math.max(r.total_pages_crawled || 0, live[r.run_id]?.pages_crawled || 0),
      0
    );
    const totalViolations = scopedRuns.reduce((sum, r) => sum + (r.total_violations_found || 0), 0);
    const completed = scopedRuns.filter((r) => (r.status || "").toLowerCase() === "completed");
    const passed = completed.filter((r) => {
      const g = (r.compliance_grade || "").toLowerCase();
      return g.includes("aaa compliant") || g.includes("aa compliant") || g.includes("a compliant");
    });
    const passRate = completed.length ? `${Math.round((passed.length / completed.length) * 100)}%` : "—";
    return { totalSites: scopedRuns.length, activeCount, totalPages, totalViolations, passRate };
  }, [scopedRuns, live]);

  async function handleCsvFile(file: File) {
    setFeedback(null);
    try {
      const parsed = await api.parseCsvFile(file);
      setCsvEntries(parsed.entries || []);
      setInvalidRows(parsed.invalid || []);
      setCsvFileLabel(file.name);
      if (!batchName.trim()) {
        setBatchName(`CSV Batch: ${file.name}`);
      }
    } catch (err) {
      setFeedback({ ok: false, text: (err as Error).message });
    }
  }

  async function handleParsePaste() {
    if (!pasteText.trim()) return;
    setFeedback(null);
    try {
      const parsed = await api.parseCsvText(pasteText);
      setCsvEntries(parsed.entries || []);
      setInvalidRows(parsed.invalid || []);
      setCsvFileLabel("Pasted CSV list");
    } catch (err) {
      setFeedback({ ok: false, text: (err as Error).message });
    }
  }

  async function handleSingleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!singleUrl.trim()) return;
    setSubmitting(true);
    setFeedback(null);
    try {
      const options: ScanOptions = {
        max_pages: singleMaxPages,
        delay: singleDelay,
        run_wcag: singleRunWcag,
        engine: singleEngine,
        exact_domain: !singleSubdomains,
        ignore_robots: singleIgnoreRobots,
      };
      const res = await api.startSingleScan(singleUrl.trim(), options);
      onSelectBatch(res.batch_id);
      setFeedback({ ok: true, text: `Started single-website audit (${res.run_ids[0]}).` });
      await onRefresh();
    } catch (err) {
      setFeedback({ ok: false, text: (err as Error).message });
    } finally {
      setSubmitting(false);
    }
  }

  async function handleMultiSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!csvEntries.length) return;
    setSubmitting(true);
    setFeedback(null);
    try {
      const options: ScanOptions = {
        max_pages: multiMaxPages,
        delay: multiDelay,
        run_wcag: multiRunWcag,
        engine: multiEngine,
        exact_domain: !multiSubdomains,
        ignore_robots: multiIgnoreRobots,
      };
      const res = await api.startBatchScan(csvEntries, options, batchName.trim(), concurrency);
      onSelectBatch(res.batch_id);
      setFeedback({
        ok: true,
        text: `Launched ${res.total_sites} websites simultaneously (${res.concurrency} workers). Separate reports are generating for each URL.`,
      });
      await onRefresh();
    } catch (err) {
      setFeedback({ ok: false, text: (err as Error).message });
    } finally {
      setSubmitting(false);
    }
  }

  const visibleLogs = useMemo(() => {
    const filtered = logRunFilter ? logs.filter((l) => l.run_id === logRunFilter) : logs;
    return filtered.slice(-45);
  }, [logs, logRunFilter]);

  return (
    <div className="space-y-6">
      {/* Dual-Mode Scan Launcher */}
      <Card>
        <CardHeader>
          <div>
            <CardTitle>Launch Website Audit</CardTitle>
            <CardDescription>
              Run a single website URL or upload a CSV of multiple websites to crawl and WCAG-audit simultaneously.
            </CardDescription>
          </div>
          <Tabs value={launcherMode} onValueChange={(v) => setLauncherMode(v as "single" | "multi")}>
            <TabsList>
              <TabsTrigger value="single">
                <Globe className="h-3.5 w-3.5" />
                Single Website URL
              </TabsTrigger>
              <TabsTrigger value="multi">
                <FileSpreadsheet className="h-3.5 w-3.5" />
                Multi-Website CSV Upload
              </TabsTrigger>
            </TabsList>
          </Tabs>
        </CardHeader>

        <CardContent>
          <Tabs value={launcherMode} onValueChange={(v) => setLauncherMode(v as "single" | "multi")}>
            {/* Single Website Form */}
            <TabsContent value="single" className="mt-0">
              <form onSubmit={handleSingleSubmit} className="space-y-4">
                <div className="flex flex-col sm:flex-row gap-3">
                  <div className="flex-1">
                    <label htmlFor="single-url" className="block text-xs font-medium text-zinc-600 dark:text-zinc-400 mb-1.5">
                      Website URL
                    </label>
                    <input
                      id="single-url"
                      type="text"
                      value={singleUrl}
                      onChange={(e) => setSingleUrl(e.target.value)}
                      placeholder="https://example.com"
                      required
                      className="h-10 w-full rounded-lg border border-zinc-200 bg-white px-3 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 dark:border-zinc-700 dark:bg-zinc-950"
                    />
                  </div>
                  <div className="sm:self-end">
                    <Button type="submit" size="lg" disabled={submitting} className="w-full sm:w-auto">
                      {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
                      Start Audit
                    </Button>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 lg:grid-cols-4 gap-3 pt-1">
                  <div>
                    <label className="block text-xs font-medium text-zinc-600 dark:text-zinc-400 mb-1">Max Pages</label>
                    <select
                      value={singleMaxPages}
                      onChange={(e) => setSingleMaxPages(Number(e.target.value))}
                      className="h-9 w-full rounded-lg border border-zinc-200 bg-white px-2.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                    >
                      <option value={1}>1 page (Homepage)</option>
                      <option value={10}>Up to 10 pages</option>
                      <option value={25}>Up to 25 pages</option>
                      <option value={50}>Up to 50 pages</option>
                      <option value={100}>Up to 100 pages</option>
                      <option value={0}>Unlimited</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-zinc-600 dark:text-zinc-400 mb-1">Delay (seconds)</label>
                    <input
                      type="number"
                      min={0}
                      max={10}
                      step={0.1}
                      value={singleDelay}
                      onChange={(e) => setSingleDelay(Number(e.target.value))}
                      className="h-9 w-full rounded-lg border border-zinc-200 bg-white px-2.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <label className="block text-xs font-medium text-zinc-600 dark:text-zinc-400 mb-1">WCAG Engine</label>
                    <select
                      value={singleEngine}
                      onChange={(e) => setSingleEngine(e.target.value as EngineMode)}
                      className="h-9 w-full rounded-lg border border-zinc-200 bg-white px-2.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                    >
                      <option value="both">Both: Deque axe-core + IBM Equal Access</option>
                      <option value="axe">Deque axe-core Only</option>
                      <option value="ibm">IBM Equal Access Only</option>
                    </select>
                  </div>
                </div>

                <div className="flex flex-wrap gap-4 pt-1 text-xs text-zinc-700 dark:text-zinc-300">
                  <label className="inline-flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={singleRunWcag}
                      onChange={(e) => setSingleRunWcag(e.target.checked)}
                      className="rounded border-zinc-300 text-indigo-600 focus:ring-indigo-500"
                    />
                    Run WCAG 2.0 / 2.1 / 2.2 Scan
                  </label>
                  <label className="inline-flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={singleSubdomains}
                      onChange={(e) => setSingleSubdomains(e.target.checked)}
                      className="rounded border-zinc-300 text-indigo-600 focus:ring-indigo-500"
                    />
                    Include Subdomains
                  </label>
                  <label className="inline-flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={singleIgnoreRobots}
                      onChange={(e) => setSingleIgnoreRobots(e.target.checked)}
                      className="rounded border-zinc-300 text-indigo-600 focus:ring-indigo-500"
                    />
                    Ignore robots.txt
                  </label>
                </div>
              </form>
            </TabsContent>

            {/* Multi-Website CSV Upload Form */}
            <TabsContent value="multi" className="mt-0">
              <form onSubmit={handleMultiSubmit} className="space-y-4">
                <div
                  onClick={() => fileInputRef.current?.click()}
                  onDragOver={(e) => {
                    e.preventDefault();
                    setIsDragging(true);
                  }}
                  onDragLeave={() => setIsDragging(false)}
                  onDrop={(e) => {
                    e.preventDefault();
                    setIsDragging(false);
                    const f = e.dataTransfer.files?.[0];
                    if (f) void handleCsvFile(f);
                  }}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      fileInputRef.current?.click();
                    }
                  }}
                  className={cn(
                    "flex flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-7 text-center transition-colors cursor-pointer",
                    isDragging
                      ? "border-indigo-500 bg-indigo-50/50 dark:bg-indigo-950/20"
                      : "border-zinc-200 bg-zinc-50/60 hover:border-zinc-300 dark:border-zinc-700 dark:bg-zinc-950/40 dark:hover:border-zinc-600"
                  )}
                >
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept=".csv,text/csv"
                    className="hidden"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) void handleCsvFile(f);
                    }}
                  />
                  <UploadCloud className="h-7 w-7 text-indigo-600 dark:text-indigo-400 mb-2" />
                  <p className="text-sm font-medium">
                    Drop your website URLs CSV here, or <span className="text-indigo-600 dark:text-indigo-400 underline">browse file</span>
                  </p>
                  <p className="text-xs text-zinc-500 dark:text-zinc-400 mt-1 max-w-xl">
                    Accepts a <code className="px-1 py-0.5 rounded bg-zinc-200/70 dark:bg-zinc-800">url</code> /{" "}
                    <code className="px-1 py-0.5 rounded bg-zinc-200/70 dark:bg-zinc-800">website</code> column or a plain list of URLs.
                    All websites run simultaneously and produce separate reports.
                  </p>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div className="flex items-center gap-2">
                    <Button type="button" variant="outline" size="sm" onClick={() => setShowPaste((v) => !v)}>
                      {showPaste ? "Hide Paste Box" : "Or paste CSV / URLs"}
                    </Button>
                    <a
                      href="/api/sample-csv"
                      download="sample_websites.csv"
                      className="inline-flex items-center gap-1 text-indigo-600 dark:text-indigo-400 hover:underline font-medium"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Download Sample CSV
                    </a>
                  </div>
                  {csvFileLabel && <span className="text-zinc-500 dark:text-zinc-400">Source: {csvFileLabel}</span>}
                </div>

                {showPaste && (
                  <div className="space-y-2 rounded-lg border border-zinc-200 bg-zinc-50 p-3 dark:border-zinc-800 dark:bg-zinc-950">
                    <textarea
                      rows={4}
                      value={pasteText}
                      onChange={(e) => setPasteText(e.target.value)}
                      placeholder={"url,label,max_pages\nhttps://example.com,Example,5\nhttps://quotes.toscrape.com,Quotes,10"}
                      className="w-full rounded-md border border-zinc-200 bg-white p-2.5 text-xs font-mono dark:border-zinc-700 dark:bg-zinc-900"
                    />
                    <div className="flex justify-end">
                      <Button type="button" variant="secondary" size="sm" onClick={handleParsePaste}>
                        Parse CSV Text
                      </Button>
                    </div>
                  </div>
                )}

                {csvEntries.length > 0 && (
                  <div className="rounded-lg border border-zinc-200 dark:border-zinc-800 overflow-hidden">
                    <div className="flex items-center justify-between bg-zinc-50 px-3 py-2 text-xs border-b border-zinc-200 dark:bg-zinc-950 dark:border-zinc-800">
                      <div className="flex items-center gap-2">
                        <span className="font-semibold">{csvEntries.length} valid website URLs queued</span>
                        {invalidRows.length > 0 && <Badge variant="warning">{invalidRows.length} skipped</Badge>}
                      </div>
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setCsvEntries([]);
                          setInvalidRows([]);
                          setCsvFileLabel("");
                          if (fileInputRef.current) fileInputRef.current.value = "";
                        }}
                      >
                        Clear
                      </Button>
                    </div>
                    <div className="max-h-48 overflow-y-auto">
                      <table className="w-full text-xs">
                        <thead className="bg-zinc-50/70 text-zinc-500 dark:bg-zinc-900/70 dark:text-zinc-400">
                          <tr>
                            <th className="px-3 py-2 text-left font-medium">#</th>
                            <th className="px-3 py-2 text-left font-medium">Website URL</th>
                            <th className="px-3 py-2 text-left font-medium">Label</th>
                            <th className="px-3 py-2 text-left font-medium">Max Pages</th>
                            <th className="px-3 py-2 text-right font-medium"></th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-zinc-100 dark:divide-zinc-800">
                          {csvEntries.map((item, idx) => (
                            <tr key={`${item.url}-${idx}`}>
                              <td className="px-3 py-2 text-zinc-400 tabular-nums">{idx + 1}</td>
                              <td className="px-3 py-2 font-mono">{item.url}</td>
                              <td className="px-3 py-2 text-zinc-600 dark:text-zinc-400">{item.label || "—"}</td>
                              <td className="px-3 py-2 tabular-nums">{item.max_pages ?? "Default"}</td>
                              <td className="px-3 py-2 text-right">
                                <button
                                  type="button"
                                  aria-label={`Remove ${item.url}`}
                                  onClick={() => setCsvEntries((prev) => prev.filter((_, i) => i !== idx))}
                                  className="text-zinc-400 hover:text-rose-600 cursor-pointer"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
                  <div>
                    <label className="block text-xs font-medium text-zinc-600 dark:text-zinc-400 mb-1">Batch Name</label>
                    <input
                      type="text"
                      value={batchName}
                      onChange={(e) => setBatchName(e.target.value)}
                      placeholder="Optional label"
                      className="h-9 w-full rounded-lg border border-zinc-200 bg-white px-2.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-zinc-600 dark:text-zinc-400 mb-1">Parallel Workers</label>
                    <select
                      value={concurrency}
                      onChange={(e) => setConcurrency(Number(e.target.value))}
                      className="h-9 w-full rounded-lg border border-zinc-200 bg-white px-2.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                    >
                      <option value={0}>Auto (up to 8 parallel)</option>
                      <option value={2}>2 simultaneous</option>
                      <option value={4}>4 simultaneous</option>
                      <option value={6}>6 simultaneous</option>
                      <option value={8}>8 simultaneous</option>
                      <option value={12}>12 simultaneous</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-zinc-600 dark:text-zinc-400 mb-1">Max Pages / Site</label>
                    <select
                      value={multiMaxPages}
                      onChange={(e) => setMultiMaxPages(Number(e.target.value))}
                      className="h-9 w-full rounded-lg border border-zinc-200 bg-white px-2.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                    >
                      <option value={1}>1 page</option>
                      <option value={5}>Up to 5 pages</option>
                      <option value={10}>Up to 10 pages</option>
                      <option value={25}>Up to 25 pages</option>
                      <option value={50}>Up to 50 pages</option>
                      <option value={0}>Unlimited</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-zinc-600 dark:text-zinc-400 mb-1">Delay (s)</label>
                    <input
                      type="number"
                      min={0}
                      max={10}
                      step={0.1}
                      value={multiDelay}
                      onChange={(e) => setMultiDelay(Number(e.target.value))}
                      className="h-9 w-full rounded-lg border border-zinc-200 bg-white px-2.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-zinc-600 dark:text-zinc-400 mb-1">WCAG Engine</label>
                    <select
                      value={multiEngine}
                      onChange={(e) => setMultiEngine(e.target.value as EngineMode)}
                      className="h-9 w-full rounded-lg border border-zinc-200 bg-white px-2.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                    >
                      <option value="both">Axe-Core + IBM</option>
                      <option value="axe">Axe-Core Only</option>
                      <option value="ibm">IBM Equal Access</option>
                    </select>
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-4 pt-1">
                  <div className="flex flex-wrap gap-4 text-xs text-zinc-700 dark:text-zinc-300">
                    <label className="inline-flex items-center gap-2 cursor-pointer">
                      <input type="checkbox" checked={multiRunWcag} onChange={(e) => setMultiRunWcag(e.target.checked)} />
                      WCAG Scan
                    </label>
                    <label className="inline-flex items-center gap-2 cursor-pointer">
                      <input type="checkbox" checked={multiSubdomains} onChange={(e) => setMultiSubdomains(e.target.checked)} />
                      Include Subdomains
                    </label>
                    <label className="inline-flex items-center gap-2 cursor-pointer">
                      <input type="checkbox" checked={multiIgnoreRobots} onChange={(e) => setMultiIgnoreRobots(e.target.checked)} />
                      Ignore robots.txt
                    </label>
                  </div>
                  <Button type="submit" size="lg" disabled={submitting || csvEntries.length === 0}>
                    {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
                    {csvEntries.length ? `Scan ${csvEntries.length} URLs Simultaneously` : "Scan All URLs Simultaneously"}
                  </Button>
                </div>
              </form>
            </TabsContent>
          </Tabs>

          {feedback && (
            <div
              className={cn(
                "mt-4 flex items-center gap-2 rounded-lg border px-3.5 py-2.5 text-xs font-medium",
                feedback.ok
                  ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300"
                  : "border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300"
              )}
            >
              {feedback.ok ? <CheckCircle2 className="h-4 w-4 shrink-0" /> : <AlertCircle className="h-4 w-4 shrink-0" />}
              <span>{feedback.text}</span>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Restrained Metric Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        {[
          { label: "Websites in Scope", val: metrics.totalSites, sub: `${metrics.activeCount} active now` },
          { label: "Pages Crawled", val: metrics.totalPages, sub: "Discovered & indexed" },
          { label: "WCAG Violations", val: metrics.totalViolations, sub: "A / AA / AAA issues" },
          { label: "Compliance Pass Rate", val: metrics.passRate, sub: "Level A+ passing sites" },
        ].map((item) => (
          <div
            key={item.label}
            className="rounded-xl border border-zinc-200 bg-white px-4 py-3.5 dark:border-zinc-800 dark:bg-zinc-900"
          >
            <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500 dark:text-zinc-400">
              {item.label}
            </div>
            <div className="mt-1 text-2xl font-semibold tracking-tight tabular-nums">{item.val}</div>
            <div className="text-xs text-zinc-500 dark:text-zinc-400 mt-0.5">{item.sub}</div>
          </div>
        ))}
      </div>

      {/* Simultaneous Website Execution Table / Cards */}
      <Card>
        <CardHeader>
          <div>
            <CardTitle>{selectedBatch ? selectedBatch.name : "Website Audit Runs & Separate Reports"}</CardTitle>
            <CardDescription>
              {selectedBatch
                ? `${scopedRuns.length} website(s) in batch — each URL produces its own isolated report.`
                : "Select a batch or view every website audit run with separate per-URL reports."}
            </CardDescription>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {batches.length > 0 && (
              <select
                value={selectedBatchId || ""}
                onChange={(e) => onSelectBatch(e.target.value || null)}
                aria-label="Filter by batch"
                className="h-8 rounded-lg border border-zinc-200 bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950"
              >
                <option value="">All Batches &amp; Runs</option>
                {batches.map((b) => (
                  <option key={b.batch_id} value={b.batch_id}>
                    {b.name} ({b.completed_sites}/{b.total_sites})
                  </option>
                ))}
              </select>
            )}
            <Button variant="outline" size="sm" onClick={onOpenAnalytics}>
              View Progress Charts
            </Button>
            {selectedBatch && (
              <a
                href={`/api/batches/${encodeURIComponent(selectedBatch.batch_id)}/download-zip`}
                download
                className="inline-flex h-8 items-center gap-1.5 rounded-md bg-indigo-600 px-3 text-xs font-medium text-white hover:bg-indigo-700"
              >
                <FolderArchive className="h-3.5 w-3.5" />
                Download Batch ZIP
              </a>
            )}
          </div>
        </CardHeader>

        <CardContent className="p-0">
          {scopedRuns.length === 0 ? (
            <div className="p-8 text-center text-sm text-zinc-500 dark:text-zinc-400">
              No audit runs yet. Launch a single URL or upload a CSV file above.
            </div>
          ) : (
            <div className="divide-y divide-zinc-100 dark:divide-zinc-800">
              {scopedRuns.map((run) => {
                const liveState = live[run.run_id];
                const stage = liveState?.stage || run.status || "completed";
                const isRunning = ["queued", "crawling", "scanning", "running"].includes(stage);
                const pagesCrawled = Math.max(run.total_pages_crawled || 0, liveState?.pages_crawled || 0);
                const pagesScanned = liveState?.pages_scanned || 0;
                const totalToScan = liveState?.total_to_scan || 0;
                const violationsCount = run.total_violations_found || liveState?.violations_so_far || 0;

                let pct = 100;
                if (stage === "queued") pct = 10;
                else if (stage === "crawling") pct = 38;
                else if (stage === "scanning") pct = totalToScan > 0 ? 50 + Math.round((pagesScanned / totalToScan) * 46) : 68;

                return (
                  <div key={run.run_id} className="px-5 py-4 hover:bg-zinc-50/60 dark:hover:bg-zinc-800/30 transition-colors">
                    <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
                      <div className="min-w-0 space-y-1.5 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold text-sm truncate">{run.start_url}</span>
                          <Badge variant={statusBadgeVariant(stage)}>
                            {isRunning && <Loader2 className="h-3 w-3 animate-spin" />}
                            {stage}
                          </Badge>
                          <Badge variant={gradeBadgeVariant(run.compliance_grade || "")}>
                            {run.compliance_grade || "Pending"}
                          </Badge>
                        </div>

                        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-zinc-500 dark:text-zinc-400">
                          <span className="font-mono">{run.run_id}</span>
                          <span className="tabular-nums">{pagesCrawled} pages crawled</span>
                          <span className="tabular-nums">{violationsCount} rules flagged</span>
                          <span>{formatDateTime(run.started_at)}</span>
                        </div>

                        {isRunning && (
                          <div className="max-w-md pt-1">
                            <div className="h-1.5 w-full rounded-full bg-zinc-200 dark:bg-zinc-800 overflow-hidden">
                              <div
                                className="h-full bg-indigo-600 transition-all duration-300"
                                style={{ width: `${pct}%` }}
                              />
                            </div>
                            <p className="mt-1 text-[11px] font-mono text-zinc-500 truncate">
                              {liveState?.logs?.[liveState.logs.length - 1] || `Executing ${stage}...`}
                            </p>
                          </div>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                        <Button size="sm" onClick={() => onOpenReport(run.run_id)}>
                          Inspect Report
                        </Button>
                        <a
                          href={`/api/runs/${encodeURIComponent(run.run_id)}/download/html`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex h-8 items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:bg-zinc-800"
                        >
                          <ExternalLink className="h-3 w-3" />
                          HTML
                        </a>
                        <a
                          href={`/api/runs/${encodeURIComponent(run.run_id)}/download/compliance_csv`}
                          download
                          className="inline-flex h-8 items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:bg-zinc-800"
                        >
                          CSV
                        </a>
                        <a
                          href={`/api/runs/${encodeURIComponent(run.run_id)}/download/zip`}
                          download
                          className="inline-flex h-8 items-center gap-1 rounded-md border border-zinc-200 bg-white px-2.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:bg-zinc-800"
                        >
                          ZIP
                        </a>
                        <Button size="sm" variant="ghost" onClick={() => onOpenConsoleForRun(run.run_id)}>
                          <Terminal className="h-3.5 w-3.5" />
                        </Button>
                        {isRunning && (
                          <Button
                            size="sm"
                            variant="destructive"
                            onClick={() => void api.cancelRun(run.run_id).then(onRefresh)}
                          >
                            <Square className="h-3 w-3" />
                            Cancel
                          </Button>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Embedded Live Process Log Feed */}
      <Card>
        <CardHeader className="py-3">
          <div>
            <CardTitle className="text-sm">Live Worker Process Feed</CardTitle>
            <CardDescription>Real-time crawl, Axe-Core, IBM Equal Access, and export events.</CardDescription>
          </div>
          <div className="flex items-center gap-2">
            <select
              value={logRunFilter}
              onChange={(e) => setLogRunFilter(e.target.value)}
              aria-label="Filter process logs"
              className="h-8 rounded-md border border-zinc-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950"
            >
              <option value="">All Simultaneous Workers</option>
              {runs.slice(0, 20).map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.base_domain} ({r.run_id.slice(-8)})
                </option>
              ))}
            </select>
          </div>
        </CardHeader>
        <CardContent className="p-0">
          <div className="max-h-48 overflow-y-auto bg-zinc-950 px-4 py-3 font-mono text-xs text-zinc-200 rounded-b-xl space-y-1">
            {visibleLogs.length === 0 ? (
              <div className="text-zinc-500">Waiting for scan activity...</div>
            ) : (
              visibleLogs.map((entry, idx) => (
                <div key={`${entry.run_id}-${idx}`} className="leading-relaxed">
                  <span className="text-zinc-500">[{entry.ts}]</span>{" "}
                  <span className="text-indigo-400">[{entry.domain}]</span>{" "}
                  <span
                    className={cn(
                      entry.stage === "failed"
                        ? "text-rose-400"
                        : entry.stage === "completed"
                          ? "text-emerald-400"
                          : "text-sky-400"
                    )}
                  >
                    [{entry.stage.toUpperCase()}]
                  </span>{" "}
                  <span>{entry.message}</span>
                </div>
              ))
            )}
          </div>
        </CardContent>
      </Card>
    </div>
  );
};

