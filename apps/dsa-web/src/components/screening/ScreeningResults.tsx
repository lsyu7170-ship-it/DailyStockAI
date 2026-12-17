import {useState} from 'react';
import type {WorkbenchRow} from '../../api/screeningWorkbench';
import {signalName} from '../../utils/screeningDisplay';

const fmt=(n?:number|null)=>n==null?'—':n.toLocaleString('zh-CN',{maximumFractionDigits:2});
const columns:[keyof WorkbenchRow,string][]=[['industry','行业'],['composite_score','综合分'],['change_pct','当日涨跌幅'],['chase_risk','追高风险'],['trend_score','趋势分'],['momentum_score','动量分'],['risk_score','风险控制分'],['activity_score','活跃度'],['return_5d','近5日涨幅'],['return_20d','近20日涨幅'],['price','最新价格'],['amount','成交额（亿）'],['total_mv','总市值（亿）'],['board_label','交易板块'],['ma5','MA5'],['ma10','MA10'],['ma20','MA20'],['ma60','MA60'],['macd_status','MACD状态'],['volume_ratio_daily','日线相对量比'],['technical_signals','技术信号']];
const defaults=['industry','composite_score','change_pct','chase_risk'];
const key='dsa.screening.columns.v1';
function display(row:WorkbenchRow,field:keyof WorkbenchRow){
  const value=row[field];if(value==null)return '—';
  if(field==='technical_signals')return row.technical_signals.map(signalName).join(' · ')||'未确认';
  if(typeof value==='number')return fmt(field==='amount'||field==='total_mv'?value/1e8:value)+(field==='change_pct'||field.startsWith('return_')?'%':field==='volume_ratio_daily'?'×':'');
  return String(value);
}
export function ScreeningResults({rows,onOpen,onWatch,busyCode}:{rows:WorkbenchRow[];onOpen:(r:WorkbenchRow)=>void;onWatch:(r:WorkbenchRow)=>void;busyCode:string|null}){
  const [visible,setVisible]=useState<string[]>(()=>{try{const stored=JSON.parse(localStorage.getItem(key)??'null');return Array.isArray(stored)&&stored.every(v=>typeof v==='string')?stored.filter(v=>columns.some(([k])=>k===v)):defaults;}catch{return defaults;}});
  const toggle=(field:string)=>setVisible(current=>{const next=current.includes(field)?current.filter(k=>k!==field):[...current,field];localStorage.setItem(key,JSON.stringify(next));return next;});
  const selected=columns.filter(([k])=>visible.includes(k));
  const actions=(row:WorkbenchRow)=><div className="flex flex-wrap gap-2"><button className="btn-secondary px-2 py-1.5 text-xs" disabled={busyCode===row.code} onClick={()=>onWatch(row)}>加入自选</button><button className="btn-secondary px-2 py-1.5 text-xs" onClick={()=>onOpen(row)}>查看已有报告</button></div>;
  return <><details className="border-b border-white/10 p-3 text-xs"><summary className="cursor-pointer text-secondary-text">可选列设置（保存在本机）</summary><div className="mt-3 grid grid-cols-2 gap-3 lg:grid-cols-4">{columns.map(([field,label])=><label key={field} className="flex gap-2"><input type="checkbox" checked={visible.includes(field)} onChange={()=>toggle(field)}/>{label}</label>)}</div></details>
    <div className="hidden overflow-x-auto md:block" data-testid="screening-desktop-results"><table className="w-full text-left text-xs"><thead className="bg-background text-secondary-text"><tr><th className="sticky left-0 z-20 min-w-36 bg-card px-3 py-3">股票 / 详情</th>{selected.map(([k,label])=><th key={k} className="whitespace-nowrap px-3 py-3 font-normal">{label}</th>)}<th className="sticky right-0 z-20 min-w-52 bg-card px-3 py-3">操作</th></tr></thead><tbody>{rows.map(row=><tr key={row.code} className="border-b border-white/5"><td className="sticky left-0 z-10 bg-card px-3 py-4"><button className="text-left hover:text-cyan" onClick={()=>onOpen(row)}><span className="block font-semibold">{row.name}</span><span className="mt-1 block font-mono text-secondary-text">{row.code}</span></button></td>{selected.map(([k])=><td key={k} className="max-w-64 px-3 py-3">{display(row,k)}</td>)}<td className="sticky right-0 z-10 bg-card px-3 py-3">{actions(row)}</td></tr>)}</tbody></table></div>
    <div className="space-y-3 p-3 md:hidden" data-testid="screening-mobile-results">{rows.map(row=><article key={row.code} className="rounded-xl border border-white/10 p-3"><button onClick={()=>onOpen(row)} className="flex w-full items-center justify-between text-left"><span className="font-semibold">{row.name}<span className="ml-2 text-xs text-secondary-text">{row.code}</span></span><span className="text-xs text-cyan">详情 →</span></button><div className="my-3 grid grid-cols-2 gap-2 text-xs">{selected.map(([k,label])=><p className="min-w-0 break-words" key={k}><span className="text-secondary-text">{label} </span>{display(row,k)}</p>)}</div>{actions(row)}</article>)}</div>
  </>;
}
