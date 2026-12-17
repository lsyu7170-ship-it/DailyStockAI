import {ScreeningStockDrawer} from '../components/screening/ScreeningStockDrawer';
import {detailRow} from '../api/screeningWorkbench';
import {readableAdvice} from '../utils/readableAdvice';
import {useCallback, useEffect, useState} from 'react';
import axios from 'axios';
import {Radar, ScanLine, Sparkles, ChevronDown, ChevronUp} from 'lucide-react';
import {AppPage, PageHeader} from '../components/common';
import {radarApi} from '../api/radar';
import type {RadarCandidate, RadarState} from '../api/radar';
import {useUiLanguage} from '../contexts/UiLanguageContext';

const exclusions: Record<string, string> = {low_liquidity: '流动性不足', insufficient_history: '历史不足',
  suspended_or_stale: '停牌或日期陈旧', recent_session_gap: '近期交易日不连续',
  unverified_adjustment: '复权无法确认', zero_volume: '零成交量', fetch_or_validation_failed: '获取或校验失败'};
const fields: [string, string][] = [['trend','趋势分析'],['reasons','研究理由'],['support','关键支撑'],
  ['resistance','关键阻力'],['risks','可能风险'],['invalidation','判断失效条件']];
const fmt = (n?: number | null, digits=2) => n == null ? '—' : n.toLocaleString('zh-CN', {maximumFractionDigits:digits});

export default function StrengthRadarPage() {
  const {language} = useUiLanguage();
  const text = (zh: string, en: string) => language === 'zh' ? zh : en;
  const [state,setState] = useState<RadarState|null>(null);
  const [error,setError] = useState('');
  const [sending,setSending] = useState(false);
  const [count,setCount] = useState<number|null>(null);
  const [tab,setTab] = useState<'top20'|'trend'|'breakout'|'pullback'|'top100'>('top20');
  const [expanded,setExpanded] = useState<string|null>(null);
  const [detail,setDetail]=useState<{row:RadarCandidate;state:RadarState}|null>(null);
  const load = useCallback(async (signal?: AbortSignal) => {
    try {setState(await radarApi.state(signal));setError('');}
    catch (e) {if (!signal?.aborted) setError(axios.isAxiosError(e) ? e.message : String(e));}
  },[]);
  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    const timer = window.setInterval(() => void load(controller.signal),5000);
    return () => {controller.abort();window.clearInterval(timer);};
  },[load]);
  const busy = sending || state?.status === 'scanning' || state?.status === 'researching';
  const aiCount = count ?? state?.settings.ai_count ?? 10;
  const action = async (kind: 'scan'|'research', code?: string) => {
    setSending(true);setError('');
    try {setState(kind === 'scan' ? await radarApi.scan() : await radarApi.research(code ? 1 : aiCount,code));}
    catch (e) {setError(axios.isAxiosError<{detail?: string}>(e) ? e.response?.data?.detail ?? e.message : String(e));}
    finally {setSending(false);}
  };
  const rows: RadarCandidate[] = state?.[tab] ?? [];
  const ai = state?.ai;
  const progress = state?.total ? Math.min(100,(state.processed ?? 0)/state.total*100) : 0;
  const canResearch = !busy && state?.status === 'completed' && !!state.top20?.length && state.settings.request_limit > 0 && aiCount > 0;
  const selected = new Set(state?.top20?.map(r=>r.code) ?? []);
  return <AppPage className="space-y-5">
    <PageHeader eyebrow={text('A 股 · 全市场发现','A SHARES · MARKET DISCOVERY')} title={text('强势股雷达','Strength radar')}
      description={text('先用规则寻找趋势，再用少量 AI 深入研究。扫描阶段不消耗 AI Token。','Find trends with Python, then research selected candidates with local AI. Scanning uses no AI tokens.')} />
    <section className="rounded-2xl border border-white/10 bg-card/70 p-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3"><Radar className="text-cyan" size={28}/><div><p className="font-semibold">{text('收盘行情 · 前复权','Completed sessions · Forward adjusted')}</p>
          <p className="mt-1 text-xs text-secondary-text">{text('数据日期','Data date')} {state?.data_date ?? '—'} · {text('快照来源','Snapshot source')} {state?.snapshot_source ?? '—'}</p></div></div>
        <div className="flex flex-wrap gap-2">
          <button className="btn-primary flex items-center gap-2 px-4 py-2.5" disabled={busy || !state} onClick={()=>void action('scan')}><ScanLine size={16}/>{text('全市场扫描','Scan all A shares')}</button>
          <label className="flex items-center gap-2 rounded-xl border border-white/10 px-3 text-xs">{text('AI 数量','AI count')}<input aria-label={text('AI分析股票数量','AI candidate count')} type="number" min={0} max={20} className="w-12 bg-transparent py-2.5" value={aiCount} onChange={e=>setCount(Math.max(0,Math.min(20,Number(e.target.value))))}/></label>
          <button className="btn-secondary flex items-center gap-2 px-4 py-2.5" disabled={!canResearch} onClick={()=>void action('research')}><Sparkles size={16}/>{text('AI 深度研究','AI research')}</button>
        </div>
      </div>
      <p role="status" className="mt-4 text-sm text-secondary-text">{state?.message ?? text('读取雷达状态…','Loading radar…')}</p>
      {state?.status === 'scanning' ? <div className="mt-3 h-2 overflow-hidden rounded-full bg-white/10"><div className="h-full rounded-full bg-cyan transition-all" style={{width:`${progress}%`}}/></div> : null}
      <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">{[
        [text('扫描进度','Scan progress'), `${fmt(state?.processed,0)} / ${fmt(state?.total,0)}`],
        [text('合格样本 / 覆盖率','Eligible / coverage'), `${fmt(state?.eligible,0)} / ${fmt(state?.coverage_pct)}%`],
        [text('精选候选股','Selected candidates'), `${state?.top20?.length ?? 0} / 20`],
        [text('20日市场基准','20-session benchmark'), `${fmt(state?.benchmark?.return_20d)}%`],
      ].map(([label,value])=><div key={label} className="rounded-xl bg-background/60 p-3"><div className="text-xs text-secondary-text">{label}</div><div className="mt-1 text-xl font-semibold tabular-nums">{value}</div></div>)}</div>
      {state?.benchmark ? <p className="mt-3 text-xs leading-5 text-secondary-text">{state.benchmark.method}，样本 {state.benchmark.sample_count} 只。覆盖率为通过日期、流动性等校验的样本占遍历股票池比例。</p> : null}
    </section>
    {error ? <div role="alert" className="rounded-xl border border-red-400/30 bg-red-400/10 p-4 text-sm text-red-400">{error}</div> : null}
    {state?.warnings?.length ? <details className="rounded-xl border border-amber-400/20 bg-amber-400/5 p-4 text-xs text-amber-500"><summary className="cursor-pointer">{text('数据来源与覆盖提示','Data provenance and coverage')} ({state.warnings.length})</summary><div className="mt-2 space-y-1">{state.warnings.map((w,i)=><p key={i}>{w}</p>)}</div></details> : null}
    <section className="rounded-2xl border border-white/10 bg-card/70 p-5">
      <div className="flex flex-wrap justify-between gap-3"><h2 className="font-semibold">{text('研究预算','Research budget')}</h2><span className="rounded-full bg-cyan/10 px-3 py-1 text-xs text-cyan">{text('本机 Ollama · API 费用 ¥0','Local Ollama · API cost ¥0')}</span></div>
      <div className="mt-4 grid grid-cols-2 gap-4 lg:grid-cols-4">{[
        [text('累计 AI 请求','Cumulative AI requests'), `${ai?.requests ?? 0} / ${state?.settings.request_limit ?? '—'}`],
        [text('已知实际 Token','Known actual tokens'), fmt(ai?.known_tokens,0)],
        [text('预算预留（估算）','Reserved budget (estimate)'), `${fmt(ai?.reserved_tokens,0)} / ${fmt(state?.settings.token_budget,0)}`],
        [text('缓存命中','Cache hits'), `${ai?.cache_hits ?? 0}`],
      ].map(([label,value])=><div key={label}><p className="text-xs text-secondary-text">{label}</p><p className="mt-1 font-semibold tabular-nums">{value}</p></div>)}</div>
      <p className="mt-3 text-xs text-secondary-text">{ai?.cost_note ?? text('纯 Python 模式；AI 仅在点击后运行。','Python-only until you request AI research.')} {text('用量未知的请求','Requests with unknown usage')}：{ai?.unknown_usage_requests ?? 0}。</p>
      {ai?.stop_reason ? <p className="mt-2 text-sm text-amber-500">{ai.stop_reason}</p> : null}
      {ai?.errors?.map((e,i)=><p key={i} className="mt-2 text-xs text-red-400">{e.code}：{e.message}</p>)}
    </section>
    <section className="overflow-hidden rounded-2xl border border-white/10 bg-card/70">
      <div className="flex flex-wrap gap-2 border-b border-white/10 p-4">{([
        ['top20','精选 TOP 20','Selected TOP 20'],['trend','趋势强势','Strong trends'],['breakout','放量突破','Volume breakouts'],['pullback','缩量回踩','Low-volume pullbacks'],['top100','初筛 TOP 100','Screened TOP 100'],
      ] as const).map(([key,zh,en])=><button key={key} aria-pressed={tab===key} onClick={()=>setTab(key)} className={`rounded-xl px-3 py-2 text-sm ${tab===key?'bg-cyan/15 text-cyan':'text-secondary-text hover:bg-white/5'}`}>{text(zh,en)} <span className="ml-1 text-xs opacity-60">{state?.[key]?.length ?? 0}</span></button>)}</div>
      {!rows.length ? <div className="p-12 text-center text-secondary-text">{text('暂无通过条件的候选股。扫描完成后显示真实结果；不足名额不会补造股票。','No qualifying candidates yet. Only validated real data is shown.')}</div> :
      <div className="overflow-x-auto"><table className="w-full min-w-[900px] text-left text-sm"><thead className="bg-background/40 text-xs text-secondary-text"><tr>{['排名 / 股票','行业','日期','评分','5日 / 20日','量比','入选形态 / 风险','依据'].map(s=><th key={s} className="px-4 py-3 font-normal">{s}</th>)}</tr></thead><tbody>
        {rows.map((row,index)=>{const result=ai?.results.find(r=>r.code===row.code);const open=expanded===row.code;return <RadarRow key={row.code} row={row} rank={index+1} open={open} onOpen={()=>{if(state)setDetail({row,state});}} onToggle={()=>setExpanded(open?null:row.code)}>
          <div className="grid gap-5 lg:grid-cols-2"><div><h3 className="font-semibold">计算依据</h3><p className="mt-2 text-xs leading-6 text-secondary-text">{row.reasons.join('；')}。行情来源 {row.source} · 前复权 · 成交量为股。</p>
            <div className="mt-3 grid grid-cols-4 gap-2">{[5,10,20,60].map(n=><div key={n} className="rounded-lg bg-card/70 p-2 text-xs"><span className="text-secondary-text">MA{n}</span><p className="mt-1 font-mono">{fmt(row.features[`ma${n}`])}</p></div>)}</div>
            <div className="mt-3 space-y-2">{row.score_breakdown.map(s=><div key={s.name} className="flex gap-3 text-xs"><span className="w-20 shrink-0 font-medium">{s.name} {fmt(s.points)}</span><span className="text-secondary-text">{s.rule}</span></div>)}</div>
            <p className="mt-3 text-xs text-secondary-text">相对市场强度 {fmt(row.features.relative_strength_20d)} 个百分点 · 20日历史低/高 {fmt(row.features.support)} / {fmt(row.features.resistance)}</p>
          </div><div><div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">AI 深度研究</h3><div className="flex gap-2"><button className="btn-secondary px-3 py-1.5 text-xs" onClick={()=>{if(state)setDetail({row,state});}}>理由 / 报告 / K线</button><button className="btn-secondary px-3 py-1.5 text-xs" disabled={!canResearch || !selected.has(row.code)} onClick={()=>void action('research',row.code)}>研究这只</button></div></div>
            {result ? <><p className="mt-3 text-xs text-cyan">{result.model} · {result.cached?'缓存复用':'新生成'} · 研究数据 {result.data_date}{result.current_data_date && result.current_data_date!==result.data_date?`（当前榜单 ${result.current_data_date}）`:''} · Token {fmt(result.usage_tokens,0)}</p><div className="mt-3 space-y-3">{fields.map(([key,label])=><div key={key}><p className="text-xs font-semibold">{label}</p><p className="mt-1 text-xs leading-6 text-secondary-text">{readableAdvice(result.analysis[key])}</p></div>)}</div><p className="mt-3 text-xs text-amber-500">{result.disclosure}</p></> : <p className="mt-3 text-xs leading-6 text-secondary-text">只研究精选 TOP20。使用已计算指标，不发送完整历史行情；没有实时行情、新闻或财务输入。未点击时不调用 AI。</p>}
          </div></div>
        </RadarRow>;})}
      </tbody></table></div>}
    </section>
    {state?.exclusions && Object.keys(state.exclusions).length ? <details className="rounded-xl border border-white/10 p-4 text-xs"><summary className="cursor-pointer text-secondary-text">排除统计与获取失败记录</summary><div className="mt-3 flex flex-wrap gap-3">{Object.entries(state.exclusions).map(([k,v])=><span key={k}>{exclusions[k]??k}：{v}</span>)}</div><div className="mt-3 max-h-48 overflow-auto text-secondary-text">{state.errors?.map(e=><p key={e.code} className="py-1">{e.code} · {e.reason}</p>)}</div></details> : null}
    <p className="pb-4 text-xs leading-6 text-secondary-text">趋势形态用于发现研究对象，不代表买入信号或收益保证。ST、异常波动和行情缺口需复核；新股及近期缺失交易日的股票会被排除。</p>
    {detail?<ScreeningStockDrawer key={detail.row.code} onClose={()=>setDetail(null)} row={detailRow({code:detail.row.code,name:detail.row.name,industry:detail.row.industry,data_date:detail.row.data_date,source:detail.row.source,composite_score:detail.row.score,ma5:detail.row.features.ma5??null,ma10:detail.row.features.ma10??null,ma20:detail.row.features.ma20??null,ma60:detail.row.features.ma60??null,return_5d:detail.row.features.return_5d??null,return_20d:detail.row.features.return_20d??null,risk_flags:detail.row.risk_flags,score_explanation:detail.row.reasons.join('；')})} result={{status:'completed',rows:[],message:detail.state.run_id,snapshot_source:detail.state.snapshot_source}} context={{conditions:[`雷达成交额门槛 ${detail.state.settings.minimum_amount}元`,...detail.row.patterns],evidence:detail.row.score_breakdown.map(e=>({condition:e.name,actual:`得分 ${e.points}`,threshold:e.rule,satisfied:null,basis:'Python评分；形态依据见下方说明'}))}}/>:null}
  </AppPage>;
}

function RadarRow({row,rank,open,onOpen,onToggle,children}: {row:RadarCandidate;rank:number;open:boolean;onOpen:()=>void;onToggle:()=>void;children:React.ReactNode}) {
  return <><tr className="border-b border-white/5 hover:bg-white/[.025]">
    <td className="px-4 py-4"><div className="flex items-center gap-3"><span className="w-5 text-xs text-secondary-text">{rank}</span><button className="text-left hover:text-cyan" onClick={onOpen}><span className="block font-semibold">{row.name}</span><span className="mt-1 block font-mono text-xs text-secondary-text">{row.code}</span></button></div></td>
    <td className="px-4 text-xs text-secondary-text">{row.industry}</td><td className="px-4 font-mono text-xs text-secondary-text">{row.data_date}</td>
    <td className="px-4 font-mono text-lg font-semibold text-cyan">{fmt(row.score)}</td><td className="px-4 text-xs"><p style={{color:row.features.return_5d>=0?'#ef5362':'#20b59c'}}>{fmt(row.features.return_5d)}%</p><p className="mt-1" style={{color:row.features.return_20d>=0?'#ef5362':'#20b59c'}}>{fmt(row.features.return_20d)}%</p></td>
    <td className="px-4 font-mono text-xs">{fmt(row.features.volume_ratio_20d)}×</td><td className="max-w-64 px-4 text-xs"><p className="text-cyan">{row.patterns.join(' · ')}</p><p className="mt-1 leading-5 text-amber-500">{row.risk_flags.join(' · ') || '未触发内置风险标记'}</p></td>
    <td className="px-4"><button className="flex items-center gap-1 rounded-lg border border-white/10 px-2 py-1.5 text-xs" aria-expanded={open} onClick={onToggle}>{open?<ChevronUp size={14}/>:<ChevronDown size={14}/>}详情</button></td>
  </tr>{open?<tr><td colSpan={8} className="border-b border-white/10 bg-background/50 p-5">{children}</td></tr>:null}</>;
}
