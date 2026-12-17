export function dataStatus(status:string,options:{configured?:boolean;stale?:boolean|null;lastError?:string|null}={}){
  if(options.configured===false||status==='unconfigured')return {label:'未配置',description:'尚未启用或缺少所需配置；不会自动使用收费接口。'};
  if(options.stale||status==='stale')return {label:'数据过期',description:'最近成功数据已过期，当前结果可能来自历史缓存。'};
  if(options.lastError||status==='unavailable')return {label:'检测失败',description:'最近请求未成功，请稍后重试或检查服务日志；历史数据保留。'};
  if(status==='unknown')return {label:'尚未检测',description:'没有最近运行检测记录；已安装或已配置不等于行情可用。'};
  if(status==='partial')return {label:'覆盖不完整',description:'部分市场或字段缺失，只能使用可验证的数据。'};
  if(status==='degraded')return {label:'服务受限',description:'正在使用备用来源，部分数据能力受限。'};
  return {label:'可用',description:'有可用的能力或最近运行记录；具体数据日期请查看更新时间。'};
}
const datasets:Record<string,string>={'quote.realtime':'实时行情','kline.daily':'日K行情','index.daily':'指数日线','market.overview':'大盘概览','financial.snapshot':'财务快照','financial.report':'财务报表','financial.statements':'财务报表','financial.metrics':'财务指标','screening.snapshot':'选股行情快照','news.search':'新闻搜索'};
export const datasetName=(name:string)=>datasets[name]??'其他数据能力';
const markets:Record<string,string>={cn:'A股',hk:'港股',us:'美股',jp:'日股',kr:'韩股',tw:'台股'};
export const marketName=(name:string)=>markets[name]??(name.startsWith('cn.index')?'A股指数':name);
