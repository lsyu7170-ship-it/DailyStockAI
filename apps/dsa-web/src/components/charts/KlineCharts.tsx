import { useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  Bar, Brush, CartesianGrid, Cell, ComposedChart, Line, ReferenceLine,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts';
import type { BarShapeProps } from 'recharts';
import type { ChartBar, ChartHistory, IndicatorKey } from '../../api/chart';
import { clampChartRange, zoomChartRange } from '../../utils/chartViewport';
import { useUiLanguage } from '../../contexts/UiLanguageContext';

type Point = ChartBar & { priceRange: [number, number] } & Record<IndicatorKey, number | null>;
const UP = '#ef5362', DOWN = '#20b59c';
const MA_COLORS = { ma5: '#f0b86e', ma10: '#769bfa', ma20: '#d997ec', ma60: '#35c4cd' };
const format = (value: number | null | undefined, digits = 2) => value == null ? '—' : value.toLocaleString('zh-CN', {maximumFractionDigits:digits});
function Candle({ x, y, width, height, payload }: BarShapeProps) {
  const bar = payload as Point;
  if (!bar || ![x, y, width, height].every(Number.isFinite)) return null;
  const color = bar.close >= bar.open ? UP : DOWN;
  const scale = height / Math.max(bar.high - bar.low, 0.000001);
  const bodyTop = y + (bar.high - Math.max(bar.open, bar.close)) * scale;
  const bodyHeight = Math.max(1, Math.abs(bar.open - bar.close) * scale);
  const bodyWidth = Math.max(1, width * 0.82);
  return <g data-testid="candle">
    <line x1={x + width / 2} x2={x + width / 2} y1={y} y2={y + Math.max(height, 1)} stroke={color} />
    <rect x={x + (width - bodyWidth) / 2} y={bodyTop} width={bodyWidth} height={bodyHeight} fill={color} rx={0.5} />
  </g>;
}
function QuoteTooltip({ active, payload }: { active?: boolean; payload?: ReadonlyArray<{payload?: Point}> }) {
  const bar = payload?.[0]?.payload;
  if (!active || !bar) return null;
  return <div className="rounded-xl border border-white/15 bg-card p-3 text-xs shadow-xl">
    <div className="mb-2 font-semibold">{bar.start_date === bar.date ? bar.date : `${bar.start_date} → ${bar.date}`}</div>
    <div className="grid grid-cols-2 gap-x-5 gap-y-1">
      <span>O {format(bar.open)}</span><span>C {format(bar.close)}</span>
      <span>H {format(bar.high)}</span><span>L {format(bar.low)}</span>
      <span>VOL {format(bar.volume, 0)} 股</span><span>{format(bar.change_percent)}%</span>
      {Object.entries(bar.indicators).map(([key, value]) => <span key={key}>{key.toUpperCase()} {format(value)}</span>)}
    </div>
  </div>;
}
export default function KlineCharts({history}: {history: ChartHistory}) {
  const { language } = useUiLanguage();
  const text = (zh: string, en: string) => language === 'zh' ? zh : en;
  const id = useId();
  const points: Point[] = useMemo(() => history.data.map(bar => ({...bar, ...bar.indicators, priceRange:[bar.low,bar.high]})), [history]);
  const [range, setRange] = useState(() => clampChartRange(points.length - 100, 100, points.length));
  const [enabled, setEnabled] = useState<Record<string,boolean>>({ma5:true,ma10:true,ma20:true,ma60:true});
  const [indicator, setIndicator] = useState<'MACD' | 'RSI' | 'KDJ'>('MACD');
  const viewport = useRef<HTMLDivElement>(null);
  const drag = useRef<{x:number;start:number;size:number} | null>(null);
  const visible = points.slice(range.start, range.end + 1);
  const zoom = (factor: number) => setRange(current => zoomChartRange(current, factor, points.length));
  useEffect(() => {
    const element = viewport.current;
    if (!element) return;
    const wheel = (event: WheelEvent) => {
      event.preventDefault();
      const bounds = element.getBoundingClientRect();
      const anchor = Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width));
      setRange(current => zoomChartRange(current, event.deltaY > 0 ? 1.2 : 0.8, points.length, anchor));
    };
    element.addEventListener('wheel', wheel, {passive:false});
    return () => element.removeEventListener('wheel', wheel);
  }, [points.length]);
  const axisStyle = {fill:'var(--color-secondary-text, #8794aa)',fontSize:10};
  const common = {data:visible, margin:{top:8,right:12,left:0,bottom:0}, syncId:id};
  const xAxis = <XAxis dataKey="date" tick={axisStyle} axisLine={false} tickLine={false} minTickGap={65} tickFormatter={v => String(v).slice(2)} />;
  const grid = <CartesianGrid stroke="currentColor" className="text-secondary-text/10" vertical={false} />;
  const tooltip = <Tooltip content={<QuoteTooltip />} cursor={{stroke:'#718096',strokeDasharray:'3 3'}} />;
  const domain = useMemo(() => {
    const values=visible.flatMap(p => [p.low,p.high,...Object.keys(MA_COLORS).filter(k=>enabled[k]).map(k=>p.indicators[k as IndicatorKey])]).filter((n): n is number => n != null);
    const low=Math.min(...values), high=Math.max(...values), pad=Math.max((high-low)*0.06,high*0.002);
    return [low-pad, high+pad];
  }, [visible,enabled]);
  return <section className="rounded-2xl border border-white/10 bg-card/70 p-3 sm:p-5" aria-label={text('K 线图表','Candlestick charts')}>
    <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
      <div className="flex flex-wrap gap-3">{Object.entries(MA_COLORS).map(([key,color]) => <label key={key} className="flex items-center gap-1.5 text-xs" style={{color}}><input type="checkbox" checked={enabled[key]} onChange={() => setEnabled(current=>({...current,[key]:!current[key]}))} />{key.toUpperCase()}</label>)}</div>
      <div className="flex items-center gap-2 text-xs">
        <button className="btn-secondary px-3 py-1.5" onClick={()=>zoom(0.8)} aria-label={text('放大 K 线','Zoom in')}>＋</button>
        <button className="btn-secondary px-3 py-1.5" onClick={()=>zoom(1.25)} aria-label={text('缩小 K 线','Zoom out')}>−</button>
        <button className="btn-secondary px-3 py-1.5" onClick={()=>setRange(clampChartRange(points.length-100,100,points.length))}>{text('最近 100 根','Latest 100')}</button>
        <button className="btn-secondary px-3 py-1.5" onClick={()=>setRange(clampChartRange(0,points.length,points.length))}>{text('全部','All')}</button>
      </div>
    </div>
    <div className="mb-2 flex flex-wrap justify-between gap-2 text-xs text-secondary-text">
      <span>{text('滚轮缩放 · 拖动主图平移 · 底部选择区间','Scroll to zoom · Drag to pan · Select range below')}</span>
      <span data-testid="chart-range">{visible[0]?.date} — {visible.at(-1)?.date} · {visible.length} {text('根','bars')}</span>
    </div>
    <div ref={viewport} data-testid="price-chart" className="h-[370px] touch-pan-y select-none cursor-grab active:cursor-grabbing" tabIndex={0} role="group" aria-label={text('价格图，左右键平移，上下键缩放','Price chart: arrows pan and zoom')}
      onKeyDown={event=>{if(['ArrowLeft','ArrowRight'].includes(event.key)){event.preventDefault();setRange(current=>clampChartRange(current.start+(event.key==='ArrowLeft'?-10:10),current.end-current.start+1,points.length));}if(['ArrowUp','ArrowDown'].includes(event.key)){event.preventDefault();zoom(event.key==='ArrowUp'?0.8:1.2);}}}
      onPointerDown={event=>{if(event.button!==0)return;drag.current={x:event.clientX,start:range.start,size:range.end-range.start+1};event.currentTarget.setPointerCapture(event.pointerId);}}
      onPointerMove={event=>{const current=drag.current;if(!current)return;const width=event.currentTarget.getBoundingClientRect().width-80;const offset=Math.round((event.clientX-current.x)/Math.max(1,width)*current.size);setRange(clampChartRange(current.start-offset,current.size,points.length));}}
      onPointerUp={()=>{drag.current=null;}} onPointerCancel={()=>{drag.current=null;}}>
      <ResponsiveContainer width="100%" height="100%"><ComposedChart {...common} barCategoryGap="18%">{grid}{xAxis}<YAxis domain={domain} width={70} tick={axisStyle} axisLine={false} tickLine={false} allowDataOverflow tickFormatter={v=>format(Number(v))} />{tooltip}
        <Bar dataKey="priceRange" shape={props=><Candle {...props} />} isAnimationActive={false} name="OHLC" />
        {Object.entries(MA_COLORS).map(([key,color]) => enabled[key] && <Line key={key} dataKey={key} name={key.toUpperCase()} stroke={color} strokeWidth={1.3} dot={false} connectNulls={false} isAnimationActive={false} />)}
      </ComposedChart></ResponsiveContainer>
    </div>
    <div className="mt-3 text-xs text-secondary-text">{text('成交量（股）','Volume (shares)')}</div>
    <div className="h-[105px]" data-testid="volume-chart"><ResponsiveContainer width="100%" height="100%"><ComposedChart {...common}>{grid}{xAxis}<YAxis width={70} tick={axisStyle} axisLine={false} tickLine={false} tickFormatter={v=>`${format(Number(v)/10000,0)}万`} />{tooltip}<Bar dataKey="volume" isAnimationActive={false}>{visible.map(p=><Cell key={p.date} fill={p.close>=p.open?UP:DOWN} opacity={0.65} />)}</Bar></ComposedChart></ResponsiveContainer></div>
    <div className="mt-4 flex flex-wrap items-center gap-2">
      {(['MACD','RSI','KDJ'] as const).map(value=><button key={value} aria-pressed={indicator===value} className={`rounded-lg px-3 py-1.5 text-xs ${indicator===value?'bg-cyan/15 text-cyan':'text-secondary-text hover:bg-white/5'}`} onClick={()=>setIndicator(value)}>{value}{value==='RSI'?' (14)':value==='MACD'?' (12,26,9)':' (9,3,3)'}</button>)}
      <span className="ml-auto text-[11px] text-secondary-text">{indicator==='MACD'?'DIF · DEA · 2×(DIF−DEA)':indicator==='RSI'?'Wilder · 30 / 70':'K · D · J'}</span>
    </div>
    <div className="h-[150px]" data-testid="indicator-chart"><ResponsiveContainer width="100%" height="100%"><ComposedChart {...common}>{grid}{xAxis}<YAxis width={70} domain={indicator==='RSI'?[0,100]:['auto','auto']} tick={axisStyle} axisLine={false} tickLine={false} />{tooltip}
      {indicator==='MACD'?<><ReferenceLine y={0} stroke="#718096" /><Bar dataKey="macd" isAnimationActive={false}>{visible.map(p=><Cell key={p.date} fill={(p.macd??0)>=0?UP:DOWN} />)}</Bar><Line dataKey="dif" stroke="#f0b86e" dot={false} isAnimationActive={false}/><Line dataKey="dea" stroke="#769bfa" dot={false} isAnimationActive={false}/></>:indicator==='RSI'?<><ReferenceLine y={30} stroke="#20b59c" strokeDasharray="3 3"/><ReferenceLine y={70} stroke="#ef5362" strokeDasharray="3 3"/><Line dataKey="rsi" stroke="#d997ec" dot={false} isAnimationActive={false}/></>:<>{(['k','d','j'] as const).map((key,index)=><Line key={key} dataKey={key} stroke={['#f0b86e','#769bfa','#d997ec'][index]} dot={false} isAnimationActive={false}/>)}</>}
    </ComposedChart></ResponsiveContainer></div>
    <div className="mt-2 h-[62px]" data-testid="chart-brush"><ResponsiveContainer width="100%" height="100%"><ComposedChart data={points} margin={{top:0,right:12,left:70,bottom:0}}><Brush dataKey="date" height={40} stroke="#35c4cd" fill="var(--color-card, #141c2b)" startIndex={range.start} endIndex={range.end} onChange={next=>{if(next.startIndex!=null&&next.endIndex!=null)setRange(clampChartRange(next.startIndex,next.endIndex-next.startIndex+1,points.length));}}><ComposedChart><Line dataKey="close" stroke="#35c4cd" dot={false} isAnimationActive={false}/></ComposedChart></Brush></ComposedChart></ResponsiveContainer></div>
    <p className="mt-2 text-[11px] text-secondary-text">{text('指标按当前周期计算；历史不足时留空。红涨绿跌，价格使用所选复权口径，成交量为原始股数。','Indicators use the selected period; insufficient history stays blank. Red = up, green = down; volume is unadjusted shares.')}</p>
  </section>;
}
