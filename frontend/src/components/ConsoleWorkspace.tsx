import React, { useEffect, useMemo, useRef, useState } from "react";
import { Check, Copy, Download, Play, Terminal, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { cn } from "../lib/utils";
import type { CombinedLogEntry, RunRecord } from "../types/audit";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "./ui/card";

interface ConsoleWorkspaceProps {
  runs: RunRecord[];
  logs: CombinedLogEntry[];
  initialRunFilter?: string;
  onRefresh: () => Promise<void>;
}

interface CommandHistoryItem {
  ts: string;
  cmd: string;
  output: string;
  ok: boolean;
}

const COMMAND_EXAMPLES = [
  {
    tag: "Single URL",
    variant: "info" as const,
    title: "Crawl & Dual-Engine Scan One Website",
    desc: "Crawls a single URL and runs both Deque axe-core and IBM Equal Access side by side.",
    terminalCmd: "python cli.py single https://example.com --max-pages 25 --engine both",
    consoleCmd: "single https://example.com --max-pages 5 --engine both",
  },
  {
    tag: "CSV Simultaneous",
    variant: "active" as const,
    title: "Run Multi-Website CSV Simultaneously",
    desc: "Reads a CSV of different websites, executes them concurrently, and outputs separate reports per URL.",
    terminalCmd: "python cli.py batch websites.csv --concurrency 6 --max-pages 15",
    consoleCmd: null,
  },
  {
    tag: "Inline Multi-URL",
    variant: "active" as const,
    title: "Scan Multiple URLs Inline Simultaneously",
    desc: "Pass two or more website URLs directly on the command line to run them in parallel.",
    terminalCmd: "python cli.py multi https://example.com https://quotes.toscrape.com --concurrency 2 --max-pages 10",
    consoleCmd: "multi https://example.com https://quotes.toscrape.com --concurrency 2 --max-pages 5",
  },
  {
    tag: "Engine Selection",
    variant: "warning" as const,
    title: "Choose Specific Engine (Axe, IBM, or Both)",
    desc: "Run Deque axe-core only, IBM Equal Access only, or side-by-side comparison mode.",
    terminalCmd: "python cli.py single https://example.com --engine axe --unlimited --exact-domain",
    consoleCmd: "single https://example.com --engine axe --max-pages 5",
  },
  {
    tag: "Auth / Login",
    variant: "neutral" as const,
    title: "Authenticated Crawl & Ignore Robots",
    desc: "Use interactive browser login or pass session cookies to audit protected routes.",
    terminalCmd: "python crawl_site.py https://example.com 50 --login --ignore-robots",
    consoleCmd: null,
  },
  {
    tag: "Reports & DB",
    variant: "success" as const,
    title: "List Runs, Print Summary & Export Reports",
    desc: "Inspect audit history in SQLite or export separate HTML, CSV, and JSON files for any run.",
    terminalCmd: "python cli.py list && python cli.py summary",
    consoleCmd: "list-runs",
  },
];

export const ConsoleWorkspace: React.FC<ConsoleWorkspaceProps> = ({
  runs,
  logs,
  initialRunFilter = "",
  onRefresh,
}) => {
  const [runFilter, setRunFilter] = useState(initialRunFilter);
  const [stageFilter, setStageFilter] = useState("");
  const [autoScroll, setAutoScroll] = useState(true);
  const [cmdInput, setCmdInput] = useState("");
  const [cmdOutputs, setCmdOutputs] = useState<CommandHistoryItem[]>([]);
  const [cmdHistory, setCmdHistory] = useState<string[]>([]);
  const [histIdx, setHistIdx] = useState(-1);
  const [copiedCmd, setCopiedCmd] = useState<string | null>(null);
  const termRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (initialRunFilter) setRunFilter(initialRunFilter);
  }, [initialRunFilter]);

  const filteredLogs = useMemo(() => {
    return logs
      .filter((l) => {
        if (runFilter && l.run_id !== runFilter) return false;
        if (stageFilter && l.stage.toLowerCase() !== stageFilter) return false;
        return true;
      })
      .slice(-250);
  }, [logs, runFilter, stageFilter]);

  useEffect(() => {
    if (autoScroll && termRef.current) {
      termRef.current.scrollTop = termRef.current.scrollHeight;
    }
  }, [filteredLogs, cmdOutputs, autoScroll]);

  async function executeCmd(raw: string) {
    const trimmed = raw.trim();
    if (!trimmed) return;
    if (trimmed.toLowerCase() === "clear") {
      setCmdOutputs([]);
      return;
    }
    setCmdHistory((prev) => [...prev, trimmed]);
    setHistIdx(-1);
    const ts = new Date().toTimeString().slice(0, 8);
    try {
      const res = await api.execConsole(trimmed);
      setCmdOutputs((prev) => [...prev, { ts, cmd: trimmed, output: res.output, ok: res.ok }]);
      await onRefresh();
    } catch (err) {
      setCmdOutputs((prev) => [...prev, { ts, cmd: trimmed, output: (err as Error).message, ok: false }]);
    }
  }

  function handleDownloadLogs() {
    const lines = [
      ...filteredLogs.map((e) => `[${e.ts}] [${e.domain}] [${e.stage.toUpperCase()}] ${e.message}`),
      ...cmdOutputs.map((c) => `[${c.ts}] $ ${c.cmd}\n${c.output}`),
    ];
    const blob = new Blob([lines.join("\n")], { type: "text/plain;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `audit_console_${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.log`;
    a.click();
  }

  return (
    <div className="space-y-6">
      {/* Interactive Web Console + Live Log Stream */}
      <Card>
        <CardHeader>
          <div>
            <CardTitle className="flex items-center gap-2">
              <Terminal className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />
              Interactive Console Runner &amp; Live Log View
            </CardTitle>
            <CardDescription>
              Execute audit commands directly or filter real-time logs across simultaneous workers.
            </CardDescription>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={runFilter}
              onChange={(e) => setRunFilter(e.target.value)}
              aria-label="Filter logs by run"
              className="h-8 rounded-md border border-zinc-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950"
            >
              <option value="">All Simultaneous Runs</option>
              {runs.slice(0, 25).map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.base_domain} ({r.run_id.slice(-8)})
                </option>
              ))}
            </select>
            <select
              value={stageFilter}
              onChange={(e) => setStageFilter(e.target.value)}
              aria-label="Filter logs by stage"
              className="h-8 rounded-md border border-zinc-200 bg-white px-2 text-xs dark:border-zinc-700 dark:bg-zinc-950"
            >
              <option value="">All Stages</option>
              <option value="queued">Queued</option>
              <option value="crawling">Crawling</option>
              <option value="scanning">WCAG Scanning</option>
              <option value="completed">Completed</option>
              <option value="failed">Failed</option>
            </select>
            <label className="inline-flex items-center gap-1.5 text-xs text-zinc-600 dark:text-zinc-300 cursor-pointer px-2">
              <input type="checkbox" checked={autoScroll} onChange={(e) => setAutoScroll(e.target.checked)} />
              Auto-scroll
            </label>
            <Button size="sm" variant="outline" onClick={() => setCmdOutputs([])}>
              <Trash2 className="h-3.5 w-3.5" />
              Clear Cmd Output
            </Button>
            <Button size="sm" variant="secondary" onClick={handleDownloadLogs}>
              <Download className="h-3.5 w-3.5" />
              Download Logs
            </Button>
          </div>
        </CardHeader>

        <CardContent className="space-y-3">
          <div
            ref={termRef}
            role="log"
            aria-live="polite"
            className="h-80 overflow-y-auto rounded-lg border border-zinc-800 bg-zinc-950 p-4 font-mono text-xs text-zinc-200 space-y-1"
          >
            {filteredLogs.length === 0 && cmdOutputs.length === 0 ? (
              <div className="text-zinc-500">Type &apos;help&apos; below or launch a scan to stream worker logs...</div>
            ) : (
              <>
                {filteredLogs.map((entry, idx) => (
                  <div key={`${entry.run_id}-${idx}`}>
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
                ))}
                {cmdOutputs.map((item, idx) => (
                  <div key={`cmd-${idx}`} className="pt-2 border-t border-zinc-800/80">
                    <div>
                      <span className="text-zinc-500">[{item.ts}]</span>{" "}
                      <span className="text-amber-400">$ {item.cmd}</span>
                    </div>
                    <pre className={cn("whitespace-pre-wrap mt-1", item.ok ? "text-zinc-200" : "text-rose-400")}>
                      {item.output}
                    </pre>
                  </div>
                ))}
              </>
            )}
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              const val = cmdInput;
              setCmdInput("");
              void executeCmd(val);
            }}
            className="flex items-center gap-2 rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-1.5"
          >
            <span className="font-mono text-xs font-semibold text-emerald-400">a11ycrawl&gt;</span>
            <input
              type="text"
              value={cmdInput}
              onChange={(e) => setCmdInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "ArrowUp" && cmdHistory.length) {
                  e.preventDefault();
                  const next = histIdx === -1 ? cmdHistory.length - 1 : Math.max(0, histIdx - 1);
                  setHistIdx(next);
                  setCmdInput(cmdHistory[next] || "");
                } else if (e.key === "ArrowDown" && cmdHistory.length) {
                  e.preventDefault();
                  const next = histIdx === -1 ? -1 : histIdx + 1 >= cmdHistory.length ? -1 : histIdx + 1;
                  setHistIdx(next);
                  setCmdInput(next === -1 ? "" : cmdHistory[next] || "");
                }
              }}
              placeholder="single https://example.com --max-pages 10   |   multi https://a.com https://b.com   |   help"
              className="flex-1 bg-transparent text-xs font-mono text-zinc-100 outline-none placeholder:text-zinc-500"
            />
            <Button type="submit" size="sm">
              Execute
            </Button>
          </form>
        </CardContent>
      </Card>

      {/* Console Command Reference */}
      <Card>
        <CardHeader>
          <div>
            <CardTitle>Console Command Reference</CardTitle>
            <CardDescription>
              Run these commands from PowerShell/Bash using <code className="px-1 rounded bg-zinc-100 dark:bg-zinc-800">cli.py</code> or test directly in the console above.
            </CardDescription>
          </div>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {COMMAND_EXAMPLES.map((item) => (
              <div
                key={item.title}
                className="flex flex-col justify-between rounded-xl border border-zinc-200 bg-zinc-50/50 p-4 dark:border-zinc-800 dark:bg-zinc-950/40"
              >
                <div>
                  <div className="flex items-center gap-2 mb-1.5">
                    <Badge variant={item.variant}>{item.tag}</Badge>
                    <h4 className="text-sm font-semibold">{item.title}</h4>
                  </div>
                  <p className="text-xs text-zinc-500 dark:text-zinc-400 mb-3">{item.desc}</p>
                  <pre className="rounded-lg border border-zinc-800 bg-zinc-950 p-2.5 text-xs font-mono text-zinc-200 overflow-x-auto whitespace-pre-wrap">
                    {item.terminalCmd}
                  </pre>
                </div>

                <div className="flex flex-wrap gap-2 mt-3">
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      void navigator.clipboard?.writeText(item.terminalCmd);
                      setCopiedCmd(item.terminalCmd);
                      setTimeout(() => setCopiedCmd(null), 1500);
                    }}
                  >
                    {copiedCmd === item.terminalCmd ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
                    {copiedCmd === item.terminalCmd ? "Copied" : "Copy CLI"}
                  </Button>
                  {item.consoleCmd && (
                    <Button
                      type="button"
                      size="sm"
                      variant="secondary"
                      onClick={() => void executeCmd(item.consoleCmd!)}
                    >
                      <Play className="h-3.5 w-3.5" />
                      Run Here
                    </Button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </CardContent>
      </Card>
    </div>
  );
};

