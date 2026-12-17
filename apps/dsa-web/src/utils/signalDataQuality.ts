import type { DecisionSignalItem } from '../types/decisionSignals';
import type { DataQualityFacts } from '../components/common/DataQualityStatus';
function record(value: unknown): Record<string, unknown> { return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}; }
function text(value: unknown): string | undefined {return typeof value === 'string' && value ? value : undefined;}
export function signalDataQuality(item: DecisionSignalItem): DataQualityFacts {
  return qualityFromEvidence(item.dataQualitySummary);
}
export function qualityFromEvidence(value: unknown): DataQualityFacts {
  const raw = record(value), quote = record(raw.quote), bars = record(raw.daily_bars ?? raw.dailyBars);
  const quoteDate = text(quote.provider_timestamp ?? quote.providerTimestamp ?? quote.data_timestamp ?? quote.dataTimestamp ?? quote.price_date ?? quote.priceDate);
  const date = quoteDate ?? text(bars.latest_date ?? bars.latestDate ?? bars.data_date ?? bars.dataDate ?? raw.data_date ?? raw.dataDate);
  const level = String(raw.level ?? raw.quality_level ?? raw.qualityLevel ?? raw.status ?? raw.data_quality ?? raw.dataQuality ?? 'unknown');
  return {asOf: date, source: text(quote.source ?? bars.source ?? raw.source), basis: quoteDate ? 'realtime' : date ? 'close' : 'unknown',
    stale: quote.stale === true || bars.stale === true,
    state: ['poor','missing','unavailable','fetch_failed'].includes(level) ? 'missing' : ['low','partial','degraded','stale'].includes(level) ? 'partial' : ['high','good','medium','ok','usable'].includes(level) ? 'available' : 'unknown',
    impact: '仅依据已保存证据；报告生成时间不代表行情时间。过期或缺失证据不能确认当前信号。', diagnostics: value};
}
