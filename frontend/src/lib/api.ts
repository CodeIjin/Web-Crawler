import type {
  AnalyticsSummaryResponse,
  CsvEntry,
  OverviewResponse,
  ParsedCsvResponse,
  RunReportResponse,
  ScanOptions,
} from "../types/audit";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error((data as { error?: string; output?: string }).error || (data as { output?: string }).output || `HTTP ${res.status}`);
  }
  return data as T;
}

export const api = {
  getOverview: () => requestJson<OverviewResponse>("/api/overview"),

  getAnalytics: (batchId?: string | null) =>
    requestJson<AnalyticsSummaryResponse>(batchId ? `/api/analytics?batch_id=${encodeURIComponent(batchId)}` : "/api/analytics"),

  getRunReport: (runId: string) => requestJson<RunReportResponse>(`/api/runs/${encodeURIComponent(runId)}/report`),

  parseCsvFile: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return requestJson<ParsedCsvResponse>("/api/parse-csv", { method: "POST", body: fd });
  },

  parseCsvText: (csvText: string, filename = "pasted_urls.csv") =>
    requestJson<ParsedCsvResponse>("/api/parse-csv", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ csv_text: csvText, filename }),
    }),

  startSingleScan: (url: string, options: ScanOptions) =>
    requestJson<{ batch_id: string; run_ids: string[] }>("/api/scans/single", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, options }),
    }),

  startBatchScan: (urls: CsvEntry[], options: ScanOptions, batchName?: string, concurrency?: number) =>
    requestJson<{ batch_id: string; run_ids: string[]; total_sites: number; concurrency: number }>("/api/scans/batch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        urls,
        batch_name: batchName || undefined,
        concurrency: concurrency && concurrency > 0 ? concurrency : undefined,
        options,
      }),
    }),

  cancelRun: (runId: string) =>
    requestJson<{ cancelled: boolean; run_id: string }>(`/api/runs/${encodeURIComponent(runId)}/cancel`, {
      method: "POST",
    }),

  execConsole: (command: string) =>
    requestJson<{ ok: boolean; output: string; batch_id?: string; run_ids?: string[] }>("/api/console/exec", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ command }),
    }),
};

