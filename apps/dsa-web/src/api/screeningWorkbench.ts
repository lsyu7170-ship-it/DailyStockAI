import apiClient from './index';

export type ScreeningFilters = {
  mode:string;industry_limit:number;excluded_industries:string[];custom_weights:Record<string,number>;
  boards:string[];price_min:number|null;price_max:number|null;cap_min:number|null;cap_max:number|null;
  change_min:number|null;change_max:number|null;amount_min:number|null;amount_max:number|null;
  exclude_st:boolean;exclude_suspended:boolean;exclude_new:boolean;missing_policy:'exclude'|'skip';
  conditions:string[];preset:string;cross_days:number;breakout_days:number;volume_multiplier:number;
  pullback_distance:number;enrich_daily:boolean;
};
export const defaultScreeningFilters:ScreeningFilters={boards:['sh_main','sz_main'],
  mode:'balanced_alpha',industry_limit:3,excluded_industries:[],custom_weights:{trend:25,momentum:25,liquidity:20,fundamental:15,risk:15},
  price_min:null,price_max:null,cap_min:null,cap_max:null,change_min:null,change_max:null,
  amount_min:null,amount_max:null,exclude_st:true,exclude_suspended:true,exclude_new:false,
  missing_policy:'exclude',conditions:[],preset:'none',cross_days:3,breakout_days:20,
  volume_multiplier:1.5,pullback_distance:.03,enrich_daily:false};
export type ScreeningScheme={id:string;name:string;filters:ScreeningFilters};
export type WorkbenchSettings={filters:ScreeningFilters;schemes:ScreeningScheme[];
  modes:Record<string,string>;weights:Record<string,Record<string,number>>;industries:string[];
  boards:Record<string,string>;conditions:Record<string,string>;presets:Record<string,string>};
export type WorkbenchRow={code:string;name:string;board:string;board_label:string;industry:string;
  trend_score:number|null;momentum_score:number|null;composite_score:number|null;risk_score:number|null;activity_score:number|null;
  return_5d:number|null;return_10d:number|null;return_20d:number|null;relative_hs300_20d:number|null;atr_pct:number|null;rsi:number|null;
  chase_risk:string;technical_signals:string[];trend_explanation:string;score_explanation:string;effective_weights:Record<string,number>;
  factor_coverage_pct:number|null;publication_date?:string;report_period?:string;llm_score?:number;llm_reason?:string;
  price:number|null;change_pct:number|null;total_mv:number|null;amount:number|null;
  ma5:number|null;ma10:number|null;ma20:number|null;ma60:number|null;macd_status:string;
  volume_ratio_daily:number|null;volume_ratio_snapshot:number|null;trend_status:string;
  matched_conditions:number|null;data_date:string|null;quote_time:string;source?:string;
  risk_flags:string[];signals:Record<string,boolean|null>};
export type WorkbenchResult={status:string;task_id?:string;progress?:number;message?:string;error?:string;
  board_rule?:string;display_count?:number;weights?:Record<string,number>;benchmark?:{source:string;data_date:string;return_20d:number};
  ai_ranking?:{status:string;ranked:boolean;message?:string;requests:number;request_limit?:number;known_tokens:number;unknown_usage_requests:number;model?:string;errors?:string[]};
  rows:WorkbenchRow[];snapshot_count?:number;base_count?:number;candidate_count?:number;daily_count?:number;
  daily_requested?:boolean;cache_hits?:number;new_daily_fetches?:number;ai_requests?:number;tokens?:number;
  filters?:ScreeningFilters;read_at?:string;snapshot_source?:string;snapshot_cache_created_at?:string;
  snapshot_stale?:boolean;calendar_cutoff?:string;data_date?:string|null;sources?:string[];
  exclusions?:Record<string,number>;missing_fields?:Record<string,number>;warnings?:string[];
  errors?:{code:string;message:string}[];page?:number;page_size?:number;pages?:number;completed_at?:string};
export type WorkbenchSort='change_pct'|'amount'|'total_mv'|'matched_conditions'|'price'|'composite_score'|'trend_score'|'momentum_score'|'activity_score';
const prefix='/api/v1/screening/workbench';
export type ScreeningDetail={task_id:string;row:WorkbenchRow;filters:ScreeningFilters;read_at?:string;snapshot_source?:string;data_date?:string;evidence:{condition:string;actual:string|number|null;threshold:string;satisfied:boolean|null;basis:string}[]};
export const workbenchApi={
  detail:async(taskId:string,code:string,signal?:AbortSignal)=>(await apiClient.get<ScreeningDetail>(`${prefix}/tasks/${taskId}/stocks/${code}`,{signal})).data,
  settings:async(signal?:AbortSignal)=>(await apiClient.get<WorkbenchSettings>(`${prefix}/settings`,{signal})).data,
  save:async(filters:ScreeningFilters)=>(await apiClient.put<WorkbenchSettings>(`${prefix}/settings`,filters)).data,
  scheme:async(name:string,filters:ScreeningFilters)=>(await apiClient.post<WorkbenchSettings>(`${prefix}/schemes`,{name,filters})).data,
  start:async(filters:ScreeningFilters)=>(await apiClient.post<WorkbenchResult>(`${prefix}/tasks`,filters)).data,
  result:async(taskId:string|null,page:number,sort:WorkbenchSort,descending:boolean,signal?:AbortSignal,board='overall')=>(await apiClient.get<WorkbenchResult>(taskId?`${prefix}/tasks/${taskId}`:`${prefix}/latest`,{params:{page,page_size:20,sort,descending,board},signal})).data,
  aiRanking:async(taskId:string)=>(await apiClient.post(`${prefix}/tasks/${taskId}/ai-ranking`)).data,
  backtestStatus:async()=>(await apiClient.get<{available:boolean;message:string;dates:number}>(`${prefix}/backtest/status`)).data,
  backtest:async(body:{mode:string;start_date:string;end_date:string;commission_bps:number;slippage_bps:number;sell_tax_bps:number;industry_limit:number})=>(await apiClient.post<{summary:Record<string,{trades:number;win_rate:number|null;median_return_pct:number|null;portfolio_max_drawdown_pct:number|null;median_excess_hs300_pct:number|null}>;warning:string}>(`${prefix}/backtest`,body,{timeout:120000})).data,
};

/** A presentation adapter: absent metrics remain null, never inferred or simulated. */
export function detailRow(value:Partial<WorkbenchRow>&{code:string;name:string}):WorkbenchRow{
  return {board:'',board_label:'来源未保存',industry:'数据缺失',trend_score:null,momentum_score:null,composite_score:null,risk_score:null,activity_score:null,return_5d:null,return_10d:null,return_20d:null,relative_hs300_20d:null,atr_pct:null,rsi:null,chase_risk:'未评估',technical_signals:[],trend_explanation:'',score_explanation:'',effective_weights:{},factor_coverage_pct:null,price:null,change_pct:null,total_mv:null,amount:null,ma5:null,ma10:null,ma20:null,ma60:null,macd_status:'数据缺失',volume_ratio_daily:null,volume_ratio_snapshot:null,trend_status:'未确认',matched_conditions:null,data_date:null,quote_time:'来源未提供逐股时间',risk_flags:[],signals:{},...value};
}
