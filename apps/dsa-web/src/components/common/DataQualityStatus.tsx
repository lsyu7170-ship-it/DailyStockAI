
export type DataQualityState = 'available' | 'stale' | 'missing' | 'unknown' | 'partial' | 'failed';
export interface DataQualityFacts {
  state?: DataQualityState;
  asOf?: string | null;
  source?: string | null;
  basis?: string | null;
  stale?: boolean | null;
  expectedDate?: string | null;
  impact?: string;
  diagnostics?: unknown;
}
const labels: Record<DataQualityState, string> = { available: '有可验证数据', stale: '数据过期', missing: '数据缺失', unknown: '状态未知', partial: '数据不完整', failed: '获取失败' };
const bases: Record<string, string> = { realtime: '实时原始报价', close: '已确认收盘数据', report: '报告记录', ledger: '账本记录', observed: '已记录观察值', monitor: '监控运行证据', unknown: '价格口径未知' };
export function qualityState(facts: DataQualityFacts): DataQualityState {
  if (facts.state === 'failed' || facts.state === 'missing') return facts.state;
  if (facts.stale === true || facts.asOf && facts.expectedDate && facts.asOf.slice(0, 10) < facts.expectedDate.slice(0, 10)) return 'stale';
  if (!facts.asOf || !facts.source) return facts.state === 'partial' ? 'partial' : 'unknown';
  return facts.state ?? 'unknown';
}
export default function DataQualityStatus({facts, onRetry, retryLabel = '重试读取', settingsHref}: {facts: DataQualityFacts; onRetry?: () => void; retryLabel?: string; settingsHref?: string}) {
  const state = qualityState(facts);
  return <section aria-label="数据质量" className={`min-w-0 rounded-xl border px-3 py-2 text-xs leading-6 ${state === 'available' ? 'border-cyan/20 bg-cyan/5 text-secondary-text' : 'border-amber-400/25 bg-amber-400/5 text-secondary-text'}`}>
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1"><strong className={state === 'available' ? 'text-cyan' : 'text-amber-500'}>{labels[state]}</strong><span>数据时间 {facts.asOf || '来源未提供'}</span><span>来源 {facts.source || '未知'}</span><span>{bases[facts.basis ?? 'unknown'] ?? '口径未知'}</span></div>
    <p className="break-words">{facts.impact || (state === 'available' ? '按本页原有口径使用；此状态不保证当前实时行情。' : '无法确认当前行情或信号，缺失不代表正常或未触发。')}</p>
    <div className="flex flex-wrap gap-3">{onRetry ? <button className="text-cyan hover:underline" onClick={onRetry}>{retryLabel}</button> : null}{settingsHref ? <a className="text-cyan hover:underline" href={settingsHref}>检查数据设置</a> : null}</div>
    {facts.diagnostics != null ? <details className="mt-1"><summary className="cursor-pointer">技术诊断</summary><pre className="max-h-40 overflow-auto whitespace-pre-wrap break-all text-[11px]">{typeof facts.diagnostics === 'string' ? facts.diagnostics : JSON.stringify(facts.diagnostics, null, 2)}</pre></details> : null}
  </section>;
}
