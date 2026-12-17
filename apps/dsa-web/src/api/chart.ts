import apiClient from './index';

export type ChartPeriod = 'daily' | 'weekly' | 'monthly';
export type ChartAdjustment = 'qfq' | 'none';
export type IndicatorKey = 'ma5' | 'ma10' | 'ma20' | 'ma60' | 'dif' | 'dea' | 'macd' | 'rsi' | 'k' | 'd' | 'j';
export interface ChartBar {
  date: string; start_date: string; open: number; high: number; low: number; close: number;
  volume: number; amount: number | null; change_percent: number | null;
  session_count: number; missing_sessions: number; is_partial: boolean;
  indicators: Record<IndicatorKey, number | null>;
}
export interface ChartHistory {
  stock_code: string; period: ChartPeriod; adjustment: ChartAdjustment; source: string;
  timezone: string; volume_unit: string; amount_unit: string; cutoff_date: string; fetched_at: string;
  warnings: string[]; data: ChartBar[];
}
export async function loadChart(code: string, period: ChartPeriod, adjustment: ChartAdjustment, signal: AbortSignal) {
  const response = await apiClient.get<ChartHistory>(`/api/v1/stocks/${encodeURIComponent(code)}/chart`, {
    params: { period, adjustment }, signal, timeout: 70000,
  });
  return response.data;
}
