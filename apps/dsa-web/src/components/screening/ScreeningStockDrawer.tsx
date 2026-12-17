import {useEffect,useRef,useState} from 'react';
import {Drawer} from '../common/Drawer';
import {ReportMarkdownBody} from '../report/ReportMarkdownBody';
import KlineCharts from '../charts/KlineCharts';
import {loadChart} from '../../api/chart';
import type {ChartHistory,ChartPeriod,ChartAdjustment} from '../../api/chart';
import {historyApi} from '../../api/history';
import {analysisApi,DuplicateTaskError} from '../../api/analysis';
import type {HistoryItem,TaskStatus} from '../../types/analysis';
import {workbenchApi} from '../../api/screeningWorkbench';
import type {WorkbenchRow,WorkbenchResult,ScreeningDetail} from '../../api/screeningWorkbench';
import {factorNames,filterDescription,signalName,safeUserError} from '../../utils/screeningDisplay';
import {areStockCodesEquivalent} from '../../utils/stockCode';

const number=(v?:number|null)=>v==null?'数据缺失':v.toLocaleString('zh-CN',{maximumFractionDigits:4});
type Props={row:WorkbenchRow;result:WorkbenchResult;onClose:()=>void;context?:{conditions:string[];evidence:ScreeningDetail['evidence'];skills?:string[]}};
export function ScreeningStockDrawer({row,result,onClose,context}:Props){
  const [detail,setDetail]=useState<ScreeningDetail|null>(null);
  const [reports,setReports]=useState<HistoryItem[]>([]);const [markdown,setMarkdown]=useState('');
  const [reportId,setReportId]=useState<number|null>(null);const [reportLoading,setReportLoading]=useState(true);
  const [reportError,setReportError]=useState('');const [detailError,setDetailError]=useState('');
  const [taskId,setTaskId]=useState<string|null>(null);const [status,setStatus]=useState<TaskStatus|null>(null);
  const [submitting,setSubmitting]=useState(false);const submitLock=useRef(false);
  const [period,setPeriod]=useState<ChartPeriod>('daily');const [adjust,setAdjust]=useState<ChartAdjustment>('qfq');
  const [chart,setChart]=useState<ChartHistory|null>(null);const [chartError,setChartError]=useState('');
  const [chartLoading,setChartLoading]=useState(true);
  const saved=row; // This component is keyed by frozen task + stock, not editable filters.
  useEffect(()=>{
    const controller=new AbortController();let active=true;
    if(result.task_id)workbenchApi.detail(result.task_id,row.code,controller.signal).then(setDetail).catch(e=>{if(active&&!controller.signal.aborted)setDetailError(safeUserError(e));});
    historyApi.getList({stockCode:row.code,limit:20},{signal:controller.signal}).then(async list=>{
      if(!active)return;const items=list.items.filter(r=>areStockCodesEquivalent(r.stockCode,row.code));setReports(items);
      if(items[0]){const content=await historyApi.getMarkdown(items[0].id);if(active){setReportId(items[0].id);setMarkdown(content);}}
    }).catch(e=>{if(active&&!controller.signal.aborted)setReportError(safeUserError(e));}).finally(()=>{if(active)setReportLoading(false);});
    analysisApi.getTasks({limit:100}).then(list=>{if(!active)return;const ongoing=list.tasks.find(t=>t.assetType!=='index'&&areStockCodesEquivalent(t.stockCode,row.code)&&['pending','processing'].includes(t.status));if(ongoing)setTaskId(ongoing.taskId);}).catch(()=>{ /* Viewing history remains available if task discovery fails. */ });
    return()=>{active=false;controller.abort();};
  },[row.code,result.task_id]);
  useEffect(()=>{
    const controller=new AbortController();
    loadChart(row.code,period,adjust,controller.signal).then(value=>{if(!controller.signal.aborted){setChart(value);setChartError('');}}).catch(e=>{if(!controller.signal.aborted){setChart(null);setChartError(safeUserError(e));}}).finally(()=>{if(!controller.signal.aborted)setChartLoading(false);});
    return()=>controller.abort();
  },[row.code,period,adjust]);
  useEffect(()=>{
    if(!taskId)return;let active=true;let timer:ReturnType<typeof setTimeout>;
    const poll=async()=>{
      try{
        const value=await analysisApi.getStatus(taskId);if(!active)return;setStatus(value);
        if(value.status==='completed'){
          if(!value.result?.stockCode||!areStockCodesEquivalent(value.result.stockCode,row.code)||value.result.report?.meta?.assetType==='index')throw new Error('任务返回的股票不匹配，未打开报告');
          const list=await historyApi.getList({stockCode:row.code,limit:20});if(!active)return;
          const record=list.items.find(r=>areStockCodesEquivalent(r.stockCode,row.code)&&r.queryId===value.result?.queryId);
          if(!record)throw new Error('任务已完成，报告尚未入库，请点击刷新已有报告');
          const content=await historyApi.getMarkdown(record.id);if(!active)return;
          setReports(list.items.filter(r=>areStockCodesEquivalent(r.stockCode,row.code)));setReportId(record.id);setMarkdown(content);setReportError('');setTaskId(null);return;
        }
        if(['failed','cancelled'].includes(value.status)){setReportError(value.status==='failed'?'报告生成失败，已有报告保留；详细原因请查任务日志。':'报告任务已取消');setTaskId(null);return;}
      }catch(e){if(active)setReportError(safeUserError(e));}
      if(active)timer=setTimeout(()=>void poll(),4000);
    };void poll();return()=>{active=false;clearTimeout(timer);};
  },[taskId,row.code]);
  const view=async(id:number)=>{setReportLoading(true);setReportError('');try{setMarkdown(await historyApi.getMarkdown(id));setReportId(id);}catch(e){setReportError(safeUserError(e));}finally{setReportLoading(false);}};
  const generate=async()=>{
    if(submitLock.current||taskId)return;submitLock.current=true;setSubmitting(true);setReportError('');
    try{const accepted=await analysisApi.analyzeAsync({stockCode:row.code,stockName:row.name,notify:false,selectionSource:'manual',...(context?.skills?.length?{skills:context.skills}:{})});
      const id='taskId' in accepted?accepted.taskId:accepted.accepted.find(t=>t.stockCode===row.code)?.taskId??accepted.duplicates.find(t=>t.stockCode===row.code)?.existingTaskId;
      if(!id)throw new Error('未返回该股票的任务编号');setTaskId(id);
    }catch(e){if(e instanceof DuplicateTaskError)setTaskId(e.existingTaskId);else setReportError(safeUserError(e));}
    finally{submitLock.current=false;setSubmitting(false);}
  };
  return <Drawer isOpen onClose={onClose} title={`${row.name} · ${row.code}`} width="max-w-5xl"><div className="min-w-0 space-y-5 text-sm" data-testid="screening-stock-detail">
    <p className="text-xs text-secondary-text">本次任务 {result.task_id??result.message??'经典选股结果'} · 打开详情不会改变榜单、排序、分页或滚动位置。</p>
    <section className="space-y-2"><h3 className="font-semibold text-cyan">本次结果的筛选条件</h3><div className="flex flex-wrap gap-2">{(context?.conditions??filterDescription(detail?.filters??result.filters)).map((v,i)=><span className="rounded-lg bg-white/5 px-2 py-1 text-xs" key={i}>{v}</span>)}</div><p className="text-xs text-secondary-text">快照读取 {detail?.read_at??result.read_at??'来源未保存'} · 快照来源 {detail?.snapshot_source??result.snapshot_source??'来源未保存'}<br/>技术日K {saved.data_date??'未获取'} · 日线来源 {saved.source??'未获取'} · 单股快照时间 {saved.quote_time}</p></section>
    <section><h3 className="mb-2 font-semibold">命中理由与实际指标</h3>{detailError?<p role="alert">{detailError}</p>:null}<div className="hidden overflow-x-auto md:block"><table className="w-full min-w-[530px] text-left text-xs"><thead><tr>{['条件','实际值','阈值 / 比较规则','是否满足'].map(v=><th key={v} className="p-2">{v}</th>)}</tr></thead><tbody>{(detail?.evidence??context?.evidence)?.map((e,i)=><tr key={i} className="border-t border-white/10"><td className="p-2">{e.condition}<p className="text-secondary-text">{e.basis}</p></td><td className="p-2">{e.actual??'数据缺失'}</td><td className="p-2">{e.threshold}</td><td className="p-2">{e.satisfied===true?'满足':e.satisfied===false?'未满足':'无法确认'}</td></tr>)}</tbody></table></div><div className="space-y-3 md:hidden">{(detail?.evidence??context?.evidence)?.map((e,i)=><article key={i} className="rounded-xl border border-white/10 p-3 text-xs leading-6"><div className="flex items-start justify-between gap-3"><h4 className="font-semibold">{e.condition}</h4><span className={e.satisfied===true?'shrink-0 text-cyan':'shrink-0 text-amber-400'}>{e.satisfied===true?'满足':e.satisfied===false?'未满足':'无法确认'}</span></div><p className="break-words">实际值：{e.actual??'数据缺失'}</p><p className="break-words text-secondary-text">阈值：{e.threshold}</p><p className="text-secondary-text">{e.basis}</p></article>)}</div><p className="mt-2 text-xs text-secondary-text">{(saved.technical_signals??[]).map(signalName).join(' · ')||'无已确认技术信号'}。旧任务未保存的前日指标显示缺失，不补造历史证据。</p></section>
    <section className="rounded-xl border border-white/10 p-3 text-xs leading-6"><h3 className="text-sm font-semibold">评分说明</h3><p>趋势 {number(saved.trend_score)} · 动量 {number(saved.momentum_score)} · 风险控制 {number(saved.risk_score)}（高分表示控制较好） · 综合 {number(saved.composite_score)}</p><p>{saved.trend_explanation} {saved.score_explanation}</p><p>实际权重 {Object.entries(saved.effective_weights??{}).map(([k,v])=>`${factorNames[k]??'其他因子'} ${number(v*100)}%`).join(' · ')} · 因子覆盖 {number(saved.factor_coverage_pct)}%</p><p>MA5 {number(saved.ma5)} / MA10 {number(saved.ma10)} / MA20 {number(saved.ma20)} / MA60 {number(saved.ma60)} · RSI {number(saved.rsi)} · ATR {number(saved.atr_pct)}%</p><p>近5日 {number(saved.return_5d)}% · 近20日 {number(saved.return_20d)}% · 相对沪深300 {number(saved.relative_hs300_20d)}百分点</p><p className="text-amber-400">追高风险：{saved.chase_risk}。{saved.risk_flags.join('；')||'未触发内置风险标记，不代表无风险'}</p>{saved.llm_reason?<p>AI研究分 {saved.llm_score}：{saved.llm_reason}</p>:null}</section>
    <section className="space-y-3" id="screening-existing-report"><h3 className="font-semibold text-cyan">已有AI报告 · 查看不生成新任务</h3><div className="flex flex-wrap items-center gap-2"><select aria-label="选择已有报告" value={reportId??''} onChange={e=>void view(Number(e.target.value))} className="min-w-0 max-w-full rounded-lg border border-white/10 bg-card p-2"><option value="" disabled>无已有报告</option>{reports.map(r=><option key={r.id} value={r.id}>{r.createdAt} · 报告 #{r.id}</option>)}</select><button className="btn-secondary px-3 py-2 text-xs" disabled={submitting||!!taskId} onClick={()=>void generate()}>{submitting?'提交中…':taskId?'报告生成中…':'生成新AI报告'}</button><button className="btn-secondary px-3 py-2 text-xs" disabled={reportLoading} onClick={async()=>{setReportLoading(true);try{const list=await historyApi.getList({stockCode:row.code,limit:20});const items=list.items.filter(r=>areStockCodesEquivalent(r.stockCode,row.code));setReports(items);if(items[0])await view(items[0].id);}catch(e){setReportError(safeUserError(e));}finally{setReportLoading(false);}}}>刷新已有报告</button></div>{taskId?<p role="status" className="text-xs text-cyan">任务 {taskId} · {status?.status==='processing'?'生成中':'等待处理'} · {status?.progress??0}%；完成后在此打开对应股票报告，关闭抽屉不会取消任务。</p>:null}{reportError?<p role="alert" className="text-xs text-amber-400">{reportError}</p>:null}{reportLoading?<p className="text-xs">读取已有报告…</p>:markdown?<ReportMarkdownBody content={markdown}/>:<p className="text-xs text-secondary-text">暂无已保存报告。需要分析时请主动点击「生成新AI报告」。</p>}</section>
    <section className="space-y-3"><h3 className="font-semibold text-cyan">K线 · 复用现有行情与图表</h3><div className="flex flex-wrap gap-2">{(['daily','weekly','monthly'] as const).map((p,i)=><button key={p} className={`btn-secondary px-3 py-2 text-xs ${period===p?'text-cyan':''}`} onClick={()=>{setChartLoading(true);setPeriod(p);}} disabled={period===p}>{['日K','周K','月K'][i]}</button>)}<select aria-label="详情K线复权" value={adjust} onChange={e=>{setChartLoading(true);setAdjust(e.target.value as ChartAdjustment);}} className="rounded-lg border border-white/10 bg-card p-2 text-xs"><option value="qfq">前复权</option><option value="none">不复权</option></select></div>{chartLoading?<p className="text-xs">读取真实行情…</p>:null}{chartError?<p role="alert" className="text-xs text-amber-400">{chartError}</p>:null}{chart&&!chartLoading?<><p className="text-xs text-secondary-text">{chart.source} · 截止 {chart.cutoff_date} · 获取 {chart.fetched_at} · {chart.warnings.join('；')}</p><KlineCharts history={chart}/></>:null}</section>
  </div></Drawer>;
}
