import apiClient from './index';
import { toCamelCase } from './utils';
import type { DataQualityFacts } from '../components/common/DataQualityStatus';

export interface DailyTodo {
  id: string; category: 'action' | 'attention' | 'update'; title: string; reason: string; unknown: boolean;
  quality: DataQualityFacts; links: {label: string; href: string}[];
}
export interface DailyOverview { items: DailyTodo[]; total: number; truncated: boolean; readAt: string; scope: string; signalCount: number; diagnostics: string[] }
export async function getDailyWorkflow(signal?: AbortSignal): Promise<DailyOverview> {
  const response = await apiClient.get('/api/v1/daily-workflow', {signal, timeout: 30000});
  return toCamelCase<DailyOverview>(response.data);
}
