import React, { useCallback, useEffect, useMemo, useState } from "react";
import { BarChart3, FileText, Globe, Moon, RefreshCw, Sun, Terminal } from "lucide-react";
import { AnalyticsDashboard } from "./components/AnalyticsDashboard";
import { ConsoleWorkspace } from "./components/ConsoleWorkspace";
import { ReportDialog } from "./components/ReportDialog";
import { ReportsHistory } from "./components/ReportsHistory";
import { ScanWorkbench } from "./components/ScanWorkbench";
import { Badge } from "./components/ui/badge";
import { Button } from "./components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "./components/ui/tabs";
import { api } from "./lib/api";
import type { OverviewResponse } from "./types/audit";

export const App: React.FC = () => {
  const [activeTab, setActiveTab] = useState("workbench");
  const [overview, setOverview] = useState<OverviewResponse>({
    batches: [],
    runs: [],
    live: {},
    logs: [],
  });
  const [selectedBatchId, setSelectedBatchId] = useState<string | null>(null);
  const [inspectRunId, setInspectRunId] = useState<string | null>(null);
  const [consoleRunFilter, setConsoleRunFilter] = useState<string>("");
  const [darkMode, setDarkMode] = useState<boolean>(() => localStorage.getItem("a11ycrawl_theme") === "dark");

  useEffect(() => {
    document.documentElement.classList.toggle("dark", darkMode);
    localStorage.setItem("a11ycrawl_theme", darkMode ? "dark" : "light");
  }, [darkMode]);

  const refresh = useCallback(async () => {
    try {
      const data = await api.getOverview();
      setOverview(data);
    } catch {
      // ignore transient poll errors
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), 2000);
    return () => clearInterval(timer);
  }, [refresh]);

  const activeCount = useMemo(
    () =>
      overview.runs.filter((r) => {
        const st = overview.live[r.run_id]?.stage || r.status;
        return ["queued", "crawling", "scanning", "running"].includes(st);
      }).length,
    [overview]
  );

  return (
    <div className="min-h-screen bg-zinc-50 text-zinc-950 dark:bg-zinc-950 dark:text-zinc-50">
      {/* Top Navigation Bar */}
      <header className="sticky top-0 z-30 border-b border-zinc-200 bg-white/95 backdrop-blur-xs dark:border-zinc-800 dark:bg-zinc-900/95">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 sm:px-6 py-3">
          <div className="flex items-center gap-3">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white">
              <Globe className="h-4 w-4" />
            </div>
            <div>
              <div className="text-sm font-semibold tracking-tight">A11yCrawl</div>
              <div className="text-[11px] text-zinc-500 dark:text-zinc-400">
                Web Crawler &amp; Dual-Engine WCAG Compliance Workbench
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Badge variant={activeCount > 0 ? "active" : "neutral"}>
              {activeCount} Active Scan{activeCount === 1 ? "" : "s"}
            </Badge>
            <Button variant="ghost" size="icon" aria-label="Refresh overview" onClick={() => void refresh()}>
              <RefreshCw className="h-4 w-4" />
            </Button>
            <Button
              variant="outline"
              size="icon"
              aria-label="Toggle color theme"
              onClick={() => setDarkMode((d) => !d)}
            >
              {darkMode ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </Button>
          </div>
        </div>
      </header>

      {/* Main Workspace */}
      <main className="mx-auto max-w-7xl px-4 sm:px-6 py-6">
        <Tabs value={activeTab} onValueChange={setActiveTab}>
          <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
            <TabsList className="h-10">
              <TabsTrigger value="workbench" className="h-8 px-3.5 text-xs">
                <Globe className="h-3.5 w-3.5" />
                Audit Runner &amp; Monitor
              </TabsTrigger>
              <TabsTrigger value="analytics" className="h-8 px-3.5 text-xs">
                <BarChart3 className="h-3.5 w-3.5" />
                Visual Analytics
              </TabsTrigger>
              <TabsTrigger value="console" className="h-8 px-3.5 text-xs">
                <Terminal className="h-3.5 w-3.5" />
                Console &amp; Logs
              </TabsTrigger>
              <TabsTrigger value="reports" className="h-8 px-3.5 text-xs">
                <FileText className="h-3.5 w-3.5" />
                Reports &amp; History
              </TabsTrigger>
            </TabsList>
          </div>

          <TabsContent value="workbench" className="mt-0">
            <ScanWorkbench
              batches={overview.batches}
              runs={overview.runs}
              live={overview.live}
              logs={overview.logs}
              selectedBatchId={selectedBatchId}
              onSelectBatch={setSelectedBatchId}
              onRefresh={refresh}
              onOpenReport={(rid) => setInspectRunId(rid)}
              onOpenConsoleForRun={(rid) => {
                setConsoleRunFilter(rid);
                setActiveTab("console");
              }}
              onOpenAnalytics={() => setActiveTab("analytics")}
            />
          </TabsContent>

          <TabsContent value="analytics" className="mt-0">
            <AnalyticsDashboard
              batches={overview.batches}
              selectedBatchId={selectedBatchId}
              onSelectBatch={setSelectedBatchId}
            />
          </TabsContent>

          <TabsContent value="console" className="mt-0">
            <ConsoleWorkspace
              runs={overview.runs}
              logs={overview.logs}
              initialRunFilter={consoleRunFilter}
              onRefresh={refresh}
            />
          </TabsContent>

          <TabsContent value="reports" className="mt-0">
            <ReportsHistory runs={overview.runs} onOpenReport={(rid) => setInspectRunId(rid)} />
          </TabsContent>
        </Tabs>
      </main>

      <ReportDialog runId={inspectRunId} onClose={() => setInspectRunId(null)} />
    </div>
  );
};
export default App;

