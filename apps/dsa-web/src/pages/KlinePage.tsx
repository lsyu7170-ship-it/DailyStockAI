import { useEffect, useState } from 'react';
import DataQualityStatus from '../components/common/DataQualityStatus';
import axios from 'axios';
import { useSearchParams } from 'react-router-dom';
import { RefreshCw } from 'lucide-react';
import { AppPage, PageHeader } from '../components/common';
import KlineCharts from '../components/charts/KlineCharts';
import { loadChart } from '../api/chart';
import type { ChartAdjustment, ChartHistory, ChartPeriod } from '../api/chart';
import apiClient from '../api';
import { useUiLanguage } from '../contexts/UiLanguageContext';

export default function KlinePage() {
  const {language}=useUiLanguage();
  const text=(zh:string,en:string)=>language==='zh'?zh:en;
  const [search,setSearch]=useSearchParams();
  const initial=search.get('code')??'';
  const [input,setInput]=useState(initial);
  const [code,setCode]=useState(initial);
  const [watchlist,setWatchlist]=useState<string[]>([]);
  const [period,setPeriod]=useState<ChartPeriod>('daily');
  const [adjustment,setAdjustment]=useState<ChartAdjustment>('qfq');
  const [history,setHistory]=useState<ChartHistory|null>(null);
  const [loading,setLoading]=useState(false);
  const [error,setError]=useState('');
  const [refresh,setRefresh]=useState(0);
  useEffect(()=>{const controller=new AbortController();apiClient.get<{stock_codes:string[]}>('/api/v1/stocks/watchlist',{signal:controller.signal}).then(r=>{setWatchlist(r.data.stock_codes);if(!initial&&r.data.stock_codes[0]){setCode(r.data.stock_codes[0]);setInput(r.data.stock_codes[0]);}}).catch(()=>{});return()=>controller.abort();},[initial]);
  useEffect(()=>{
    if(!code)return;
    const controller=new AbortController();
    loadChart(code,period,adjustment,controller.signal).then(data=>{setHistory(data);setError('');}).catch(err=>{
      if(controller.signal.aborted)return;
      setHistory(null);
      setError(axios.isAxiosError<{message?:string;detail?:{message?:string}}>(err)?err.response?.data?.message??err.response?.data?.detail?.message??err.message:String(err));
    }).finally(()=>{if(!controller.signal.aborted)setLoading(false);});
    return()=>controller.abort();
  },[code,period,adjustment,refresh]);
  // Keep old symbols/adjustments out of the display while the next request loads.
  const selectCode=(next:string)=>{setLoading(true);setHistory(null);setError('');setCode(next);setInput(next);setSearch({code:next});setRefresh(current=>current+1);};
  const latest=history?.data.at(-1);
  const format=(value:number|null|undefined)=>value==null?'—':value.toLocaleString('zh-CN',{maximumFractionDigits:2});
  return <AppPage className="space-y-4">
    <PageHeader eyebrow={text('A 股 · 技术分析','A SHARES · TECHNICAL ANALYSIS')} title={text('K 线工作台','K-line workspace')} description={text('从价格结构读懂趋势。日、周、月线与技术指标联动，无需 AI API Key。','Explore daily, weekly and monthly price structure. No AI API key required.')} />
    <div className="rounded-2xl border border-white/10 bg-card/70 p-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <form className="flex items-center gap-2" onSubmit={event=>{event.preventDefault();if(input.trim())selectCode(input.trim());}}>
          <input aria-label={text('股票代码','Stock code')} className="w-36 rounded-xl border border-white/15 bg-transparent px-3 py-2 text-sm" value={input} onChange={event=>setInput(event.target.value)} placeholder="600519" />
          <button className="btn-primary px-4 py-2" disabled={!input.trim()}>{text('查看','View')}</button>
        </form>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-xl bg-background/70 p-1" aria-label={text('K 线周期','Period')}>
            {([['daily','日 K','Daily'],['weekly','周 K','Weekly'],['monthly','月 K','Monthly']] as const).map(([value,zh,en])=><button key={value} aria-pressed={period===value} onClick={()=>{if(value!==period){setLoading(true);setHistory(null);setError('');setPeriod(value);}}} className={`rounded-lg px-4 py-2 text-sm ${period===value?'bg-cyan/15 text-cyan':'text-secondary-text'}`}>{text(zh,en)}</button>)}
          </div>
          <select aria-label={text('复权方式','Adjustment')} className="rounded-xl border border-white/15 bg-card px-3 py-2 text-sm" value={adjustment} onChange={event=>{setLoading(true);setHistory(null);setError('');setAdjustment(event.target.value as ChartAdjustment);}}><option value="qfq">{text('前复权','Forward adjusted')}</option><option value="none">{text('不复权','Unadjusted')}</option></select>
          <button className="btn-secondary p-2.5" aria-label={text('重新加载','Reload')} onClick={()=>{setLoading(true);setHistory(null);setError('');setRefresh(current=>current+1);}}><RefreshCw size={16} className={loading?'animate-spin':''} /></button>
        </div>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">{watchlist.map(stock=><button key={stock} onClick={()=>selectCode(stock)} className={`rounded-lg border px-3 py-1.5 text-xs ${code===stock?'border-cyan/40 bg-cyan/10 text-cyan':'border-white/10 text-secondary-text'}`}>{stock}</button>)}</div>
    </div>
    {loading || (!history && !error && code) ? <div role="status" className="rounded-2xl border border-white/10 bg-card/50 p-12 text-center text-secondary-text">{text('正在获取真实行情并校验交易日期…','Loading real market data and validating sessions…')}</div> : null}
    {!code ? <p className="p-8 text-center text-secondary-text">{text('输入股票代码或选择自选股开始。','Enter a symbol or choose a watchlist stock.')}</p> : null}
    {error ? <div role="alert" className="rounded-2xl border border-red-400/30 bg-red-400/10 p-5 text-sm text-red-300">{error}<p className="mt-2">{text('未显示替代或模拟行情。请检查代码或稍后重试。','No substitute or simulated prices are displayed. Check the symbol or retry.')}</p></div> : null}
    {history && latest ? <>
      <DataQualityStatus facts={{state:latest.missing_sessions>0?'partial':'available',asOf:latest.date,source:history.source,basis:'close',expectedDate:history.cutoff_date,impact:`使用${history.adjustment==='qfq'?'前复权':'不复权'}收盘数据；${latest.is_partial?'当前周期尚未完整，不作为已确认周期信号。':'本页周期已完成。'} 不用于直接替代持仓原始报价。`,diagnostics:{cutoff:history.cutoff_date,period:history.period,warnings:history.warnings,fetched_at:history.fetched_at}}} onRetry={()=>{setLoading(true);setHistory(null);setError('');setRefresh(current=>current+1);}} settingsHref="/data"/>
      <div className="flex flex-wrap items-end justify-between gap-3 rounded-2xl border border-white/10 bg-card/70 p-5">
        <div><div className="text-sm text-secondary-text">{history.stock_code} · {history.adjustment==='qfq'?text('前复权','Forward adjusted'):text('不复权','Unadjusted')}</div><div className="mt-1 text-3xl font-semibold tabular-nums" style={{color:(latest.change_percent??0)>=0?'#ef5362':'#20b59c'}}>{format(latest.close)} <span className="text-sm">{format(latest.change_percent)}%</span></div></div>
        <div className="grid grid-cols-2 gap-x-6 gap-y-1 text-xs text-secondary-text"><span>{text('开','Open')} {format(latest.open)}</span><span>{text('高','High')} {format(latest.high)}</span><span>{text('低','Low')} {format(latest.low)}</span><span>{text('收','Close')} {format(latest.close)}</span></div>
        <div className="text-right text-xs leading-6 text-secondary-text"><div>{history.source}</div><div>{text('已收盘日线截止','Completed daily cutoff')} {history.cutoff_date} · {text('最新 K 线','Latest bar')} {latest.date}</div><div>{history.data.length} {text('根','bars')} · Asia/Shanghai · {latest.is_partial?text('当前周期尚未完整','Current period is incomplete'):text('已结束周期','Completed period')}</div></div>
      </div>
      {history.warnings.length>0?<div className="rounded-xl border border-amber-400/20 bg-amber-400/5 px-4 py-3 text-xs leading-6 text-amber-500">{history.warnings.map(w=><p key={w}>{w}</p>)}</div>:null}
      <KlineCharts key={`${code}/${period}/${adjustment}/${refresh}`} history={history}/>
    </>:null}
  </AppPage>;
}
