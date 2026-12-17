import type {ScreeningFilters} from '../api/screeningWorkbench';

export const signalLabels:Record<string,string>={ma5_gt_ma10:'MA5高于MA10',ma10_gt_ma20:'MA10高于MA20',ma_bullish:'均线多头排列',price_gt_ma20:'收盘价高于MA20',price_gt_ma60:'收盘价高于MA60',ma20_up:'MA20向上',macd_golden:'MACD金叉',macd_death:'MACD死叉',dif_gt_dea:'DIF高于DEA',hist_positive_cross:'MACD柱由负转正',volume_gt_5:'成交量高于前5日均量',volume_gt_10:'成交量高于前10日均量',volume_ratio_15:'日线相对量比大于1.5',volume_ratio_20:'日线相对量比大于2',volume_rise:'放量上涨',shrink_decline:'缩量回调',rsi_lt_30:'RSI低于30',rsi_gt_70:'RSI高于70',close_high_20:'突破前20日收盘新高',close_high_60:'突破前60日收盘新高',relative_strength_improving:'相对市场强度改善',ma5_cross_recent:'MA5近期上穿MA10',ma10_cross_ma20:'MA10上穿MA20'};
export const factorNames:Record<string,string>={trend:'趋势',momentum:'动量',liquidity:'流动性',fundamental:'基本面成长',risk:'风险控制',value:'估值',breakout:'突破质量',activity:'活跃度',stability:'稳定性',reversal:'反转',theme:'题材',theme_heat:'题材热度',size:'规模'};
export const signalName=(key:string)=>signalLabels[key]??'其他技术信号';
const boardNames:Record<string,string>={sh_main:'沪市主板',sz_main:'深市主板',chinext:'创业板',star:'科创板',bse:'北交所'};
const modeNames:Record<string,string>={balanced_alpha:'均衡多因子',steady_value:'稳健价值型',trend_growth:'趋势成长型',breakout_watch:'突破观察型',custom_multifactor:'自定义多因子'};
const presetNames:Record<string,string>={strong:'强势趋势股',turning:'刚刚转强',breakout:'放量突破',pullback:'上升趋势回调'};
export function filterDescription(f?:ScreeningFilters):string[]{
  if(!f)return ['本次筛选条件未保存'];
  const ranges=([['price','股价','元',1],['cap','市值','亿',1e8],['change','涨跌幅','%',1],['amount','成交额','亿',1e8]] as const).flatMap(([key,label,unit,scale])=>{
    const lo=f[`${key}_min`],hi=f[`${key}_max`];
    return lo!=null||hi!=null?[`${label} ${lo==null?'不限':(lo/scale).toLocaleString('zh-CN')}～${hi==null?'不限':(hi/scale).toLocaleString('zh-CN')}${unit}`]:[];
  });
  return [modeNames[f.mode]??'选股模式',...f.boards.map(k=>boardNames[k]??'未确认板块'),`每行业最多${f.industry_limit}只`,
    ...f.excluded_industries.map(v=>`排除行业：${v}`),...f.conditions.map(signalName),...(f.preset!=='none'?[presetNames[f.preset]??'策略条件',`上穿窗口${f.cross_days}日 / 突破窗口${f.breakout_days}日 / 放量${f.volume_multiplier}倍 / 回踩距离${f.pullback_distance*100}%`]:[]),
    ...ranges,...(f.exclude_st?['排除ST']:[]),...(f.exclude_suspended?['排除停牌']:[]),...(f.exclude_new?['上市满60天']:[]),`字段缺失：${f.missing_policy==='skip'?'跳过并标注':'排除'}`];
}
export function sameFilters(a:unknown,b:unknown):boolean{
  const canonical=(v:unknown):string=>Array.isArray(v)?JSON.stringify(v.map(canonical).sort()):v!==null&&typeof v==='object'?JSON.stringify(Object.entries(v).sort(([x],[y])=>x.localeCompare(y)).map(([k,x])=>[k,canonical(x)])):JSON.stringify(v);
  return canonical(a)===canonical(b);
}
export function safeUserError(error:unknown):string {
  const value=error instanceof Error?error.message:String(error);
  return /ValidationError|pydantic\.dev|Traceback|input_value/.test(value)?'请求数据未通过校验，请检查筛选条件；详细诊断保留在日志。':value;
}
