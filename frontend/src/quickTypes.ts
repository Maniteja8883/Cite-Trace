export interface SeoCheck {
  id: string;
  label: string;
  category: string;
  weight: number;
  earned: number;
  passed: boolean;
  observed: string;
  recommendation: string | null;
}

export interface BlockedTactic {
  tactic: string;
  experiment_id: string;
  outcome: string;
  reason: string;
}

export interface RecalledMemory {
  id?: string;
  document_id?: string;
  experiment_id?: string | null;
  outcome?: string | null;
  data_mode?: string;
  text: string;
  occurred_at?: string | null;
}

export interface HistoryEvent {
  event_id: string;
  url: string;
  domain: string;
  mode: "live" | "simulated";
  change: string;
  score_before: number;
  score_after: number;
  timestamp: string;
  hindsight_synced: boolean;
}

export interface ScanResponse {
  scan_id: string;
  url: string;
  domain: string;
  is_demo_site: boolean;
  mode: "live" | "simulated";
  fetch_notice: string | null;
  analyzed_at: string;
  score: number;
  max_score: number;
  passing_count: number;
  failing_count: number;
  checks: SeoCheck[];
  ai_citation_score: number;
  ai_citation_max_score: number;
  ai_citation_passing_count: number;
  ai_citation_failing_count: number;
  ai_citation_checks: SeoCheck[];
  ai_citation_visibility?: {
    status: "available" | "unavailable";
    engine_used: string | null;
    queries_tested_count: number;
    brand_mentioned_count: number | null;
    domain_cited_count: number | null;
    citation_rate: number | null;
    note: string;
  };
  extracted: {
    title: string;
    title_length: number;
    meta_description: string | null;
    meta_description_length: number;
    h1: string[];
    canonical_url: string | null;
    schema_types: string[];
    word_count: number;
    total_images: number;
    images_missing_alt: number;
    html_lang: string | null;
  };
  memory: {
    bank_id: string;
    hindsight_live: boolean;
    error: string | null;
    recalled_memories: RecalledMemory[];
    blocked_tactics: BlockedTactic[];
  };
  raw_audit_json: Record<string, unknown> | null;
  history: HistoryEvent[];
}

export interface CheckDiff {
  id: string;
  label: string;
  weight: number;
  passed_before: boolean;
  passed_after: boolean;
  changed: boolean;
  observed_before: string;
  observed_after: string;
}

export interface FixPackResponse {
  fix_pack_id: string;
  url: string;
  domain: string;
  mode: "live" | "simulated";
  disclaimer: string;
  generated_at: string;
  model_used: string;
  score_before: number;
  score_after: number;
  score_delta: number;
  ai_citation_score_before: number;
  ai_citation_score_after: number;
  ai_citation_score_delta: number;
  blocked_tactics: BlockedTactic[];
  changes: Array<{
    check_id: string;
    field: string;
    before: string;
    after: string;
  }>;
  check_diffs: CheckDiff[];
  ai_check_diffs?: CheckDiff[];
  checks_after: SeoCheck[];
  ai_citation_checks_after?: SeoCheck[];
  hindsight_synced: boolean;
  download_url: string;
  patched_html_preview: string;
  llms_txt_preview?: string;
  changes_md: string;
  recalled_memories: RecalledMemory[];
  history: HistoryEvent[];
}

export interface McpConfigResponse {
  server_name: string;
  http_mcp_url?: string;
  tools: string[];
  universal_config: Record<string, unknown>;
  macos_config: Record<string, unknown>;
  windows_config: Record<string, unknown>;
}

const API_BASE = ((import.meta as { env?: Record<string, string> }).env?.VITE_API_BASE_URL || "").replace(/\/$/, "");

export function apiUrl(path: string): string {
  return API_BASE ? `${API_BASE}${path}` : path;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(apiUrl(path), {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error((data as { error?: string }).error || `Request failed (${res.status})`);
  }
  return data as T;
}

export const quickApi = {
  scan: (url: string) =>
    requestJson<ScanResponse>("/api/v1/quick/scan", {
      method: "POST",
      body: JSON.stringify({ url }),
    }),
  fixPack: (url: string) =>
    requestJson<FixPackResponse>("/api/v1/quick/fix-pack", {
      method: "POST",
      body: JSON.stringify({ url }),
    }),
  resetDemo: () =>
    requestJson<{ status: string; url: string; score: number }>("/api/v1/quick/demo-site/reset", {
      method: "POST",
    }),
  history: () => requestJson<{ events: HistoryEvent[] }>("/api/v1/quick/history"),
  mcpConfig: () => requestJson<McpConfigResponse>("/api/v1/quick/mcp-config"),
};
