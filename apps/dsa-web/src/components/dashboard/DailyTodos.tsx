import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getDailyWorkflow, type DailyOverview } from '../../api/dailyWorkflow';
import DataQualityStatus from '../common/DataQualityStatus';

const categories = {action: '需要处理', attention: '值得关注', update: '待更新'} as const;
export default function DailyTodos() {
  const [data, setData] = useState<DailyOverview | null>(null);
  const [error, setError] = useState(false);
  const [loading, setLoading] = useState(false);
  const [category, setCategory] = useState<keyof typeof categories>('action');
  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    try { const next = await getDailyWorkflow(signal); if (!signal?.aborted) {setData(next);setError(false);} }
    catch { if (!signal?.aborted) setError(true); }
    finally { if (!signal?.aborted) setLoading(false); }
  }, []);
  useEffect(() => {const controller = new AbortController();void load(controller.signal);return () => controller.abort();}, [load]);
  const rows = data?.items.filter(row => row.category === category) ?? [];
  return <section className="mb-4 rounded-2xl border border-cyan/20 bg-card/70 p-4" aria-label="今日待办">
    <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="font-semibold">今日待办</h2><button className="btn-secondary px-3 py-1.5 text-xs" disabled={loading} onClick={() => void load()}>{loading ? '读取中…' : '刷新待办'}</button></div>
    <p className="mt-2 text-xs leading-6 text-secondary-text">{data?.scope ?? '读取已保存状态，不调用AI、不试跑告警。'}{data?.truncated ? ' · 仅展示前100项，范围不完整' : ''}</p>
    {error ? <DataQualityStatus facts={{state: 'failed', impact: '待办读取失败，风险及触发状态未知；旧结果仅作参考。'}} onRetry={() => void load()}/> : null}
    <div className="my-3 flex flex-wrap gap-2">{Object.entries(categories).map(([key, label]) => <button key={key} aria-pressed={category === key} onClick={() => setCategory(key as keyof typeof categories)} className={`rounded-lg border px-3 py-1.5 text-xs ${category === key ? 'border-cyan/40 text-cyan' : 'border-white/10 text-secondary-text'}`}>{label} {data?.items.filter(row => row.category === key).length ?? '—'}</button>)}</div>
    <div className="max-h-96 space-y-3 overflow-y-auto">{rows.map(row => <article key={row.id} className="rounded-xl border border-white/10 p-3"><div className="flex flex-wrap gap-2"><h3 className="text-sm font-medium">{row.title}</h3>{row.unknown ? <span className="text-xs text-amber-500">判断未知</span> : null}</div><p className="my-2 text-xs leading-6 text-secondary-text">{row.reason}</p><DataQualityStatus facts={row.quality}/><div className="mt-2 flex flex-wrap gap-3">{row.links.map(link => <Link key={link.href} className="text-xs text-cyan hover:underline" to={link.href}>{link.label} →</Link>)}</div></article>)}</div>
    {!loading && !error && rows.length === 0 ? <p className="text-xs text-secondary-text">当前读取范围内暂无此类待办；不代表没有风险或条件未触发。</p> : null}
    {data ? <details className="mt-3 text-xs text-secondary-text"><summary>覆盖与读取说明</summary><p>读取时间 {data.readAt}（不是行情时间）· 建议 {data.signalCount} 条 · 总待办 {data.total} 项</p>{data.diagnostics.map(text => <p key={text}>{text}</p>)}</details> : null}
  </section>;
}
