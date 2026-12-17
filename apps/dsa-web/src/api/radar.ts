import apiClient from './index';

export type RadarCandidate = {
  code: string; name: string; industry: string; data_date: string; source: string;
  score: number; patterns: string[]; reasons: string[]; risk_flags: string[];
  features: Record<string, number>;
  score_breakdown: {name: string; points: number; rule: string}[];
};
export type RadarResearch = {
  code: string; name: string; data_date: string; current_data_date?: string;
  source: string; model: string; backend: string; cached: boolean;
  usage_tokens: number | null; disclosure: string; analysis: Record<string, string>;
};
export type RadarState = {
  status: 'idle' | 'scanning' | 'researching' | 'completed' | 'failed' | 'interrupted';
  run_id?: string; message?: string; data_date?: string; snapshot_source?: string;
  processed?: number; total?: number; eligible?: number; coverage_pct?: number;
  top100?: RadarCandidate[]; top20?: RadarCandidate[]; trend?: RadarCandidate[];
  breakout?: RadarCandidate[]; pullback?: RadarCandidate[]; warnings?: string[];
  exclusions?: Record<string, number>; errors?: {code: string; reason: string}[];
  benchmark?: {method: string; sample_count: number; return_20d: number | null};
  ai?: {requests: number; known_tokens: number; unknown_usage_requests: number;
    reserved_tokens: number; cache_hits: number; results: RadarResearch[];
    cost_cny: number; cost_note: string; stop_reason?: string;
    errors?: {code: string; message: string}[]};
  settings: {ai_count: number; request_limit: number; token_budget: number; output_tokens: number;
    minimum_amount: number; workers: number; change_threshold: number};
};

export const radarApi = {
  state: async (signal?: AbortSignal) => (await apiClient.get<RadarState>('/api/v1/radar', {signal})).data,
  scan: async () => (await apiClient.post<RadarState>('/api/v1/radar/scan')).data,
  research: async (count: number, code?: string) => (await apiClient.post<RadarState>('/api/v1/radar/research', {count, code})).data,
};
