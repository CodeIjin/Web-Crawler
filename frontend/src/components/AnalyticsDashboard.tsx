import React, { useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { RefreshCw } from "lucide-react";
import { api } from "../lib/api";
import type { AnalyticsSummaryResponse, BatchRecord } from "../types/audit";
import { Button } from "./ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "./ui/card";

interface AnalyticsDashboardProps {
  batches: BatchRecord[];
  selectedBatchId: string | null;
  onSelectBatch: (batchId: string | null) => void;
}

const STATUS_COLORS: Record<string, string> = {
  Completed: "#059669",
  Running: "#4f46e5",
  Queued: "#d97706",
  "Failed / Cancelled": "#dc2626",
};

const GRADE_COLORS: Record<string, string> = {
  "WCAG AAA": "#059669",
  "WCAG AA": "#0284c7",
  "WCAG A": "#d97706",
  "Non-Compliant": "#dc2626",
  "Other / Running": "#71717a",
};

export const AnalyticsDashboard: React.FC<AnalyticsDashboardProps> = ({
  batches,
  selectedBatchId,
  onSelectBatch,
}) => {
  const [data, setData] = useState<AnalyticsSummaryResponse | null>(null);
  const [loading, setLoading] = useState(false);

  async function load() {
    setLoading(true);
    try {
      const res = await api.getAnalytics(selectedBatchId);
      setData(res);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, [selectedBatchId]);

  const statusSeries = data
    ? [
        { name: "Completed", value: data.status_distribution.completed || 0 },
        { name: "Running", value: data.status_distribution.running || 0 },
        { name: "Queued", value: data.status_distribution.queued || 0 },
        {
          name: "Failed / Cancelled",
          value: (data.status_distribution.failed || 0) + (data.status_distribution.cancelled || 0),
        },
      ].filter((x) => x.value > 0)
    : [];

  const gradeSeries = data
    ? Object.entries(data.grade_distribution)
        .map(([name, value]) => ({ name, value }))
        .filter((x) => x.value > 0)
    : [];

  const perSiteSeries = (data?.per_run_metrics || [])
    .slice(0, 12)
    .reverse()
    .map((r) => ({
      site: (r.base_domain || r.start_url).replace(/^https?:\/\//, "").slice(0, 18),
      pages: r.total_pages_crawled || 0,
      wcagA: r.wcag_a_rules || 0,
      wcagAA: r.wcag_aa_rules || 0,
      wcagAAA: r.wcag_aaa_rules || 0,
      latency: r.avg_latency_ms || 0,
    }));

  const levelSeries = data
    ? ["WCAG A", "WCAG AA", "WCAG AAA"].map((lvl) => ({
        level: lvl,
        rules: data.level_totals[lvl]?.rules || 0,
        elements: data.level_totals[lvl]?.instances || 0,
      }))
    : [];

  const severitySeries = data
    ? ["critical", "serious", "moderate", "minor"].map((sev) => ({
        severity: sev.charAt(0).toUpperCase() + sev.slice(1),
        rules: data.severity_totals[sev]?.rules || 0,
        elements: data.severity_totals[sev]?.instances || 0,
      }))
    : [];

  const topRulesSeries = (data?.top_rules || []).slice(0, 8).map((r) => ({
    rule: `${r.rule_id} (${r.wcag_level})`,
    instances: r.total_instances || 0,
  }));

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <div>
            <CardTitle>Post-Scan Visual Analytics &amp; Progress</CardTitle>
            <CardDescription>
              Interactive charts comparing scan progress, WCAG compliance tiers, severities, and per-URL metrics.
            </CardDescription>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={selectedBatchId || ""}
              onChange={(e) => onSelectBatch(e.target.value || null)}
              aria-label="Analytics Batch Scope"
              className="h-8 rounded-lg border border-zinc-200 bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950"
            >
              <option value="">All Audited Websites (Workspace)</option>
              {batches.map((b) => (
                <option key={b.batch_id} value={b.batch_id}>
                  {b.name} ({b.total_sites} sites)
                </option>
              ))}
            </select>
            <Button variant="outline" size="sm" onClick={() => void load()} disabled={loading}>
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </Button>
          </div>
        </CardHeader>
      </Card>

      {/* Progress & Compliance Donuts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader>
            <div>
              <CardTitle className="text-sm">Scan Execution Progress</CardTitle>
              <CardDescription>Completed, running, queued, and failed websites</CardDescription>
            </div>
          </CardHeader>
          <CardContent className="h-64">
            {statusSeries.length === 0 ? (
              <div className="h-full grid place-items-center text-xs text-zinc-500">No websites in scope yet.</div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie data={statusSeries} dataKey="value" nameKey="name" innerRadius={55} outerRadius={85} paddingAngle={3}>
                    {statusSeries.map((entry) => (
                      <Cell key={entry.name} fill={STATUS_COLORS[entry.name] || "#71717a"} />
                    ))}
                  </Pie>
                  <Tooltip />
                  <Legend verticalAlign="middle" align="right" layout="vertical" />
                </PieChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <div>
              <CardTitle className="text-sm">WCAG Compliance Tier Distribution</CardTitle>
              <CardDescription>Site-level pass/fail tiers across audited URLs</CardDescription>
            </div>
          </CardHeader>
          <CardContent className="h-64">
            {gradeSeries.length === 0 ? (
              <div className="h-full grid place-items-center text-xs text-zinc-500">No compliance grades recorded yet.</div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie data={gradeSeries} dataKey="value" nameKey="name" innerRadius={55} outerRadius={85} paddingAngle={3}>
                    {gradeSeries.map((entry) => (
                      <Cell key={entry.name} fill={GRADE_COLORS[entry.name] || "#71717a"} />
                    ))}
                  </Pie>
                  <Tooltip />
                  <Legend verticalAlign="middle" align="right" layout="vertical" />
                </PieChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Per-Website Comparison Chart */}
      <Card>
        <CardHeader>
          <div>
            <CardTitle className="text-sm">Per-Website Pages Crawled vs. WCAG Violations</CardTitle>
            <CardDescription>Side-by-side comparison across scanned URLs</CardDescription>
          </div>
        </CardHeader>
        <CardContent className="h-80">
          {perSiteSeries.length === 0 ? (
            <div className="h-full grid place-items-center text-xs text-zinc-500">No audited websites to chart yet.</div>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={perSiteSeries} margin={{ top: 10, right: 20, left: 0, bottom: 20 }}>
                <CartesianGrid strokeDasharray="3 3" strokeOpacity={0.25} />
                <XAxis dataKey="site" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Legend />
                <Bar dataKey="pages" name="Pages Crawled" fill="#4f46e5" radius={[4, 4, 0, 0]} />
                <Bar dataKey="wcagA" name="WCAG A" stackId="v" fill="#dc2626" />
                <Bar dataKey="wcagAA" name="WCAG AA" stackId="v" fill="#d97706" />
                <Bar dataKey="wcagAAA" name="WCAG AAA" stackId="v" fill="#0284c7" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </CardContent>
      </Card>

      {/* Standards & Severity */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader>
            <div>
              <CardTitle className="text-sm">Violations by WCAG Standard</CardTitle>
              <CardDescription>Failing rules vs. DOM element instances</CardDescription>
            </div>
          </CardHeader>
          <CardContent className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={levelSeries}>
                <CartesianGrid strokeDasharray="3 3" strokeOpacity={0.25} />
                <XAxis dataKey="level" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Legend />
                <Bar dataKey="rules" name="Failing Rules" fill="#4f46e5" radius={[4, 4, 0, 0]} />
                <Bar dataKey="elements" name="DOM Elements" fill="#0284c7" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <div>
              <CardTitle className="text-sm">Violations by Impact Severity</CardTitle>
              <CardDescription>Critical, serious, moderate, and minor breakdown</CardDescription>
            </div>
          </CardHeader>
          <CardContent className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={severitySeries}>
                <CartesianGrid strokeDasharray="3 3" strokeOpacity={0.25} />
                <XAxis dataKey="severity" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Legend />
                <Bar dataKey="rules" name="Failing Rules" fill="#dc2626" radius={[4, 4, 0, 0]} />
                <Bar dataKey="elements" name="DOM Elements" fill="#f59e0b" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>
      </div>

      {/* Top Rules & Latency */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader>
            <div>
              <CardTitle className="text-sm">Top Failing Accessibility Rules</CardTitle>
              <CardDescription>Ranked by failing DOM elements</CardDescription>
            </div>
          </CardHeader>
          <CardContent className="h-72">
            {topRulesSeries.length === 0 ? (
              <div className="h-full grid place-items-center text-xs text-zinc-500">No failing rules in scope.</div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={topRulesSeries} layout="vertical" margin={{ left: 30, right: 20 }}>
                  <CartesianGrid strokeDasharray="3 3" strokeOpacity={0.25} />
                  <XAxis type="number" tick={{ fontSize: 11 }} />
                  <YAxis dataKey="rule" type="category" width={140} tick={{ fontSize: 10 }} />
                  <Tooltip />
                  <Bar dataKey="instances" name="Element Instances" fill="#e11d48" radius={[0, 4, 4, 0]} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <div>
              <CardTitle className="text-sm">Average Response Latency per Website (ms)</CardTitle>
              <CardDescription>Mean HTTP fetch latency across crawled pages</CardDescription>
            </div>
          </CardHeader>
          <CardContent className="h-72">
            {perSiteSeries.length === 0 ? (
              <div className="h-full grid place-items-center text-xs text-zinc-500">No latency metrics yet.</div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={perSiteSeries}>
                  <CartesianGrid strokeDasharray="3 3" strokeOpacity={0.25} />
                  <XAxis dataKey="site" tick={{ fontSize: 11 }} />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Bar dataKey="latency" name="Avg Latency (ms)" fill="#059669" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
};

