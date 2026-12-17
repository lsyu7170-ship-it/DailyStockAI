"""Python screening workspace using the existing snapshot/daily/chart modules."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
import json
import logging
import os
from pathlib import Path
import threading
import time
import uuid

import pandas as pd

from data_provider.chart_history import normalize_chart_daily
from src.config import get_config
from src.core.trading_calendar import get_effective_trading_date,get_market_now,get_trading_dates
from src.services.chart_service import add_chart_indicators
from src.services.screening.config import Config as ScreeningConfig
from src.services.screening.daily import fetch_daily_history
from src.services.screening.daily import _atr_20_pct
from src.services.screening.industry import enrich_industry_concepts
from src.services.screening.snapshot import fetch_snapshot_with_fallback
from src.services.screening.workbench_filters import (
    BOARD_LABELS,CONDITION_LABELS,PRESET_LABELS,MODE_LABELS,WorkbenchFilters,base_check,identify_board,number,
)
from src.services.screening.workbench_scoring import WEIGHTS,score_rows,build_boards
from src.services.task_queue import get_task_queue,TaskStatus

logger=logging.getLogger(__name__)
_LOCK=threading.RLock()
_ACTIVE_TASK=None
VERSION='workbench-v1'
from src.services.screening.normalize import safe_text


def root_dir():
    return Path(os.getenv('SCREENING_WORKBENCH_DATA_DIR') or Path(get_config().database_path).parent/'screening'/'workbench')


def read(path,default=None):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


def write(path,value):
    with _LOCK:
        path.parent.mkdir(parents=True,exist_ok=True)
        temp=path.with_name(path.name+'.tmp')
        temp.write_text(json.dumps(value,ensure_ascii=False,allow_nan=False),encoding='utf-8')
        temp.replace(path)


def settings():
    saved=read(root_dir()/'settings.json',{})
    return {'filters':WorkbenchFilters.model_validate(saved.get('filters',{})).model_dump(),
            'schemes':saved.get('schemes',[]),'boards':BOARD_LABELS,'conditions':CONDITION_LABELS,'presets':PRESET_LABELS,
            'modes':MODE_LABELS,'weights':WEIGHTS,'industries':sorted({v['industry'] for v in read(root_dir()/'industries'/'sina_industry_map_v1.json',{'mapping':{}})['mapping'].values()})}


def save_settings(filters):
    with _LOCK:
        saved=settings();saved['filters']=filters.model_dump()
        write(root_dir()/'settings.json',{'filters':saved['filters'],'schemes':saved['schemes']})
        return saved


def save_scheme(name,filters):
    with _LOCK:
        saved=settings()
        if len(saved['schemes'])>=30:raise ValueError('最多保存30个方案')
        saved['schemes'].append({'id':uuid.uuid4().hex,'name':name,'filters':filters.model_dump()})
        write(root_dir()/'settings.json',{'filters':saved['filters'],'schemes':saved['schemes']})
        return saved


def calculate_metrics(raw,cutoff,filters):
    if raw.attrs.get('adjustment')!='qfq':raise ValueError('前复权口径无法确认')
    start=cutoff-timedelta(days=520)
    multiplier=1 if raw.attrs.get('volume_unit')=='shares' else 100
    df=normalize_chart_daily(raw,start.isoformat(),cutoff.isoformat(),multiplier)
    # Known gaps are not treated as contiguous confirmed daily signals.
    expected=get_trading_dates('cn',df.date.iloc[0].date(),cutoff)
    if expected is None:raise ValueError('交易日历不可用')
    if df.date.iloc[-1].date()!=cutoff:raise ValueError('未覆盖冻结的收盘日期')
    recent=expected[-min(61,len(expected)):]
    if not recent.isin(df.date).all():raise ValueError('近期停牌或日线缺口，信号未确认')
    if len(df)<21:raise ValueError('日线历史不足21个交易日')
    frame=add_chart_indicators(df)
    last,prev=frame.iloc[-1],frame.iloc[-2]
    v5=float(frame.volume.iloc[-6:-1].mean());v10=float(frame.volume.iloc[-11:-1].mean())
    vol=float(last.volume);close=float(last.close);change=(close/float(prev.close)-1)*100
    ratio=vol/v5 if v5>0 else None
    def compare(a,b,op=lambda x,y:x>y):
        x,y=number(a),number(b)
        return None if x is None or y is None else bool(op(x,y))
    dif,dea,bar=number(last.dif),number(last.dea),number(last.macd)
    golden=compare(last.dif,last.dea) and compare(prev.dif,prev.dea,lambda a,b:a<=b)
    death=compare(last.dif,last.dea,lambda a,b:a<b) and compare(prev.dif,prev.dea,lambda a,b:a>=b)
    hist_cross=compare(last.macd,0) and compare(prev.macd,0,lambda a,b:a<=b)
    signals={
        'ma5_gt_ma10':compare(last.ma5,last.ma10),'ma10_gt_ma20':compare(last.ma10,last.ma20),
        'ma_bullish':compare(last.ma5,last.ma10) and compare(last.ma10,last.ma20),
        'price_gt_ma20':compare(close,last.ma20),'price_gt_ma60':compare(close,last.ma60),
        'ma20_up':compare(last.ma20,prev.ma20),'macd_golden':golden,'macd_death':death,
        'dif_gt_dea':compare(last.dif,last.dea),'hist_positive_cross':hist_cross,
        'volume_gt_5':compare(vol,v5),'volume_gt_10':compare(vol,v10),
        'volume_ratio_15':compare(ratio,1.5),'volume_ratio_20':compare(ratio,2),
        'volume_rise':compare(vol,v5) and change>0,'shrink_decline':compare(vol,v5,lambda a,b:a<b) and change<0,
        'rsi_lt_30':compare(last.rsi,30,lambda a,b:a<b),'rsi_gt_70':compare(last.rsi,70),
        'close_high_20':compare(close,frame.close.iloc[-21:-1].max()),
        'close_high_60':compare(close,frame.close.iloc[-61:-1].max()) if len(frame)>=61 else None,
    }
    cross=False
    for i in range(max(1,len(frame)-filters.cross_days),len(frame)):
        a,b=frame.iloc[i],frame.iloc[i-1]
        if compare(a.ma5,a.ma10) and compare(b.ma5,b.ma10,lambda x,y:x<=y):cross=True
    n=filters.breakout_days
    past_high=float(frame.close.iloc[-n-1:-1].max()) if len(frame)>=n+1 else None
    ma20,ma60=number(last.ma20),number(last.ma60)
    near=ma20 is not None and ma20<=close<=ma20*(1+filters.pullback_distance)
    presets={
        'strong':signals['ma_bullish'] and signals['price_gt_ma20'] and signals['ma20_up'] and signals['volume_gt_5'],
        'turning':cross and signals['price_gt_ma20'] and bool(golden or hist_cross or (bar is not None and bar>0 and compare(last.macd,prev.macd))),
        'breakout':compare(close,past_high) and compare(vol,v5*filters.volume_multiplier),
        'pullback':signals['ma20_up'] and compare(ma20,ma60) and near and compare(vol,v5,lambda a,b:a<b),
    }
    status='金叉' if golden else '死叉' if death else 'DIF>DEA' if signals['dif_gt_dea'] else 'DIF≤DEA' if dif is not None and dea is not None else '数据不足'
    false_break=[]
    if signals['close_high_20'] and ratio is not None and ratio<1.5:false_break.append('突破缺乏成交量确认')
    span=float(last.high-last.low)
    if signals['close_high_20'] and span>0 and (float(last.high)-max(float(last.open),close))/span>.4:false_break.append('突破日上影线占比超过40%')
    if len(frame)>=24:
        prior_level=float(frame.close.iloc[-24:-4].max())
        if float(frame.close.iloc[-4:-1].max())>prior_level and close<prior_level:false_break.append('近3日突破后收盘回落至原突破位下方')
    ma10_cross=compare(last.ma10,last.ma20) and compare(prev.ma10,prev.ma20,lambda a,b:a<=b)
    return {'data_date':cutoff.isoformat(),'source':raw.attrs.get('daily_source'),'adjustment':'qfq',
        'previous_ma20':number(prev.ma20),'previous_dif':number(prev.dif),'previous_dea':number(prev.dea),
        'previous_macd':number(prev.macd),'previous_high_20':number(frame.close.iloc[-21:-1].max()),
        'previous_high_60':number(frame.close.iloc[-61:-1].max()) if len(frame)>=61 else None,
        'ma5':number(last.ma5),'ma10':number(last.ma10),'ma20':ma20,'ma60':ma60,'dif':dif,'dea':dea,
        'macd':bar,'rsi':number(last.rsi),'macd_status':status,'volume_ratio_daily':ratio,
        'volume_avg5':v5,'volume_avg10':v10,'daily_volume':vol,'daily_close':close,'daily_change_pct':change,
        'trend_status':'多头排列' if signals['ma_bullish'] else 'MA20上行' if signals['ma20_up'] else '非上升趋势',
        'matched_conditions':sum(v is True for v in signals.values()),'signals':signals,'presets':presets,
        'history_start':frame.date.iloc[0].date().isoformat(),'history_count':len(frame),
        'return_5d':(close/float(frame.close.iloc[-6])-1)*100,
        'return_10d':(close/float(frame.close.iloc[-11])-1)*100,
        'return_20d':(close/float(frame.close.iloc[-21])-1)*100,
        'previous_return_20d':(float(prev.close)/float(frame.close.iloc[-22])-1)*100 if len(frame)>=22 else None,
        'atr_pct':_atr_20_pct(df),'ma20_gt_ma60':compare(ma20,ma60),'ma10_cross_ma20':ma10_cross,
        'ma5_cross_recent':cross,'false_breakout_risks':false_break,
        'preset_evidence':{'ma5_cross_within_days':cross,'previous_close_high':past_high,
            'breakout_days':n,'volume_multiplier':filters.volume_multiplier,'pullback_distance':filters.pullback_distance}}


def _load_daily(code,cutoff,sources,on_fetch=None):
    path=root_dir()/'daily'/cutoff.isoformat()/(code+'.json')
    payload=read(path)
    if payload:
        raw=pd.DataFrame(payload['rows']);raw.attrs.update(payload['attrs'])
        try:
            calculate_metrics(raw,cutoff,WorkbenchFilters())
            return raw,True
        except ValueError:
            logger.warning('Invalid historical cache ignored: %s %s',code,cutoff)
    failures=[]
    if sources and on_fetch:on_fetch()
    for source in sources:
        try:
            raw=fetch_daily_history(code,lookback_days=160,source=source,retries=0)
            if raw.attrs.get('adjustment')!='qfq':raise ValueError('前复权口径无法确认')
            calculate_metrics(raw,cutoff,WorkbenchFilters())
            attrs={k:raw.attrs.get(k) for k in ('adjustment','volume_unit','daily_source')}
            records=json.loads(raw.to_json(orient='records',date_format='iso'))
            write(path,{'rows':records,'attrs':attrs})
            return raw,False
        except Exception as exc:failures.append(str(exc)[:180])
    raise ValueError('; '.join(failures))


def benchmark_history(cutoff):
    """Real HS300 index, never substitute an ETF or another market benchmark."""
    from src.services.screening.source_guard import call_with_timeout
    import akshare as ak
    symbol=os.getenv('SCREENING_BENCHMARK_SYMBOL','sh000300')
    if symbol!='sh000300':raise ValueError('当前策略相对强度基准必须是沪深300 sh000300')
    path=root_dir()/'benchmark'/(symbol+'-'+cutoff.isoformat()+'.json')
    payload=read(path)
    def normalize(raw):
        # Index APIs expose different amount/volume units. Relative strength only
        # needs OHLC; do not fabricate volume to satisfy the stock-chart schema.
        df=raw.copy();required=['date','open','high','low','close']
        if not set(required).issubset(df):raise ValueError('沪深300缺少OHLC字段')
        df['date']=pd.to_datetime(df.date,errors='coerce').dt.normalize()
        if df.date.isna().any():raise ValueError('沪深300日期非法')
        start=cutoff-timedelta(days=1500)
        df=df[(df.date>=pd.Timestamp(start))&(df.date<=pd.Timestamp(cutoff))].sort_values('date')
        if df.empty or df.date.duplicated().any() or df.date.iloc[-1].date()!=cutoff:raise ValueError('沪深300未覆盖同一收盘日期或日期重复')
        sessions=get_trading_dates('cn',start,cutoff)
        if sessions is None or not df.date.isin(sessions).all():raise ValueError('沪深300交易日历校验失败')
        for col in required[1:]:
            df[col]=pd.to_numeric(df[col],errors='coerce')
            if df[col].map(number).isna().any() or (df[col]<=0).any():raise ValueError('沪深300价格非法')
        if ((df.high<df[['open','close','low']].max(axis=1))|(df.low>df[['open','close','high']].min(axis=1))).any():raise ValueError('沪深300OHLC关系非法')
        if not sessions[-22:].isin(df.date).all():raise ValueError('沪深300近期日线缺口')
        return df[required].reset_index(drop=True)
    if payload:return normalize(pd.DataFrame(payload['rows'])),payload['source']
    failures=[]
    for name,fn in [('新浪/AkShare',ak.stock_zh_index_daily),('腾讯/AkShare',ak.stock_zh_index_daily_tx)]:
        try:
            raw=call_with_timeout(fn,symbol=symbol,timeout_sec=25,label='HS300 index daily')
            df=normalize(raw);source=name+' 沪深300指数'
            write(path,{'source':source,'rows':json.loads(df.to_json(orient='records',date_format='iso'))})
            return df,source
        except Exception as exc:failures.append(f'{name}: {str(exc)[:180]}')
    raise ValueError('; '.join(failures))


def benchmark_metrics(cutoff):
    df,source=benchmark_history(cutoff)
    if len(df)<22:raise ValueError('沪深300历史不足')
    return {'symbol':os.getenv('SCREENING_BENCHMARK_SYMBOL','sh000300'),'data_date':cutoff.isoformat(),
        'return_20d':(float(df.close.iloc[-1])/float(df.close.iloc[-21])-1)*100,
        'previous_return_20d':(float(df.close.iloc[-2])/float(df.close.iloc[-22])-1)*100,'source':source}


def quarterly_fundamentals(asof):
    """Free batch reports, retaining period and actual publication date."""
    from src.services.screening.source_guard import call_with_timeout
    import akshare as ak
    path=root_dir()/'fundamentals'/(asof.isoformat()+'.json')
    payload=read(path)
    if payload:return payload['mapping'],payload['notes']
    quarter=(asof.month-1)//3
    # Fetch the latest completed quarter and preceding quarter; Q3 disclosures
    # may be incomplete in early October, so Q2 is still needed for other stocks.
    year=asof.year
    periods=[]
    for shift in (0,1):
        q=quarter-shift;y=year
        if q<=0:y-=1;q+=4
        month=q*3
        period=pd.Timestamp(y,month,1)+pd.offsets.MonthEnd(0)
        periods.append(period.strftime('%Y%m%d'))
    mapping={};notes=[]
    for period in reversed(periods):
        try:
            df=call_with_timeout(ak.stock_yjbb_em,date=period,timeout_sec=30,label='quarterly batch reports')
            for row in df.to_dict('records'):
                code=safe_text(row.get('股票代码'))
                published=pd.to_datetime(row.get('最新公告日期'),errors='coerce')
                if pd.isna(published) or published.date()>asof:continue
                revenue=number(row.get('营业总收入-营业总收入'));profit=number(row.get('净利润-净利润'))
                margin=profit/revenue*100 if profit is not None and revenue and revenue>0 else None
                if len(code)!=6 or not code.isdigit():continue
                existing=mapping.get(code)
                if existing and (existing['report_period'],existing['publication_date'])>(period,published.date().isoformat()):continue
                mapping[code]={'roe':number(row.get('净资产收益率')),'net_margin':margin,
                    'profit_growth':number(row.get('净利润-同比增长')),'report_period':period,
                    'publication_date':published.date().isoformat(),'fundamental_source':'东方财富业绩报表/AkShare'}
        except Exception as exc:notes.append(f'季度 {period} 财报批量接口失败：{str(exc)[:140]}')
    notes.append('财务字段保留实际公告日期；历史更正版本未验证，不把当前财报直接用于历史评分。')
    write(path,{'mapping':mapping,'notes':notes})
    return mapping,notes


def _compact_row(row,asof,missing):
    code=str(row['code']).zfill(6);board=identify_board(row)
    flags=[]
    if 'ST' in str(row.get('name','')).upper():flags.append('ST风险')
    change=number(row.get('change_pct'))
    if change is not None and abs(change)>=9.5:flags.append('当日异常波动，注意板块涨跌幅制度')
    if missing:flags.append('缺失字段：'+','.join(missing))
    return {'code':code,'name':str(row.get('name') or code),'board':board,'board_label':BOARD_LABELS.get(board,'未确认'),
        'price':number(row.get('price')),'change_pct':change,'total_mv':number(row.get('total_mv')),
        'amount':number(row.get('amount')),'volume_ratio_snapshot':number(row.get('volume_ratio')),
        'quote_time':str(row.get('ticktime') or row.get('datetime') or '来源未提供逐股时间'),
        'industry':safe_text(row.get('industry')) or '数据缺失','risk_flags':flags,'data_date':None,
        'pe_ratio':number(row.get('pe_ratio')),'pb_ratio':number(row.get('pb_ratio')),
        'turnover_rate':number(row.get('turnover_rate')),'roe':number(row.get('roe')),
        'net_margin':number(row.get('net_margin')),'profit_growth':number(row.get('profit_growth')),
        'ma5':None,'ma10':None,'ma20':None,'ma60':None,'macd_status':'数据缺失',
        'volume_ratio_daily':None,'trend_status':'日K未计算','matched_conditions':None,'signals':{},'presets':{}}


def screen(filters,task_id,progress):
    now=get_market_now('cn');calendar_cutoff=get_effective_trading_date('cn',current_time=now)
    config=ScreeningConfig.from_env()
    progress(5,'读取现有全市场批量行情接口（不调用AI）')
    snapshot=fetch_snapshot_with_fallback(config.snapshot_source_priority,
        fallback_snapshot_path=config.fallback_snapshot_path,fallback_max_age_hours=config.snapshot_fallback_max_age_hours,
        cache_ttl_seconds=config.snapshot_cache_ttl_seconds)
    warnings=[];excluded=Counter();missing_counts=Counter();rows=[]
    try:
        progress(10,'批量补充真实行业映射（使用现有AkShare/新浪），缓存24小时')
        snapshot,notes=enrich_industry_concepts(snapshot,map_files=config.industry_map_files,
            provider=os.getenv('SCREENING_WORKBENCH_INDUSTRY_PROVIDER','sina'),max_boards=100,
            provider_cache_dir=root_dir()/'industries',provider_cache_ttl_hours=24)
        warnings.extend(notes)
    except Exception as exc:warnings.append(f'行业获取失败，未知行业合并为同一限额组：{str(exc)[:180]}')
    for original in snapshot.to_dict('records'):
        passed,reason,missing=base_check(original,filters,now.date(),premarket=now.hour<9 or(now.hour==9 and now.minute<30))
        missing_counts.update(missing)
        if not passed:excluded[reason]+=1;continue
        industry=safe_text(original.get('industry')) or '数据缺失'
        if any(item==industry or item in industry for item in filters.excluded_industries):
            excluded['excluded_industry']+=1;continue
        rows.append((_compact_row(original,now.date(),missing),original))
    if filters.mode in ('steady_value','trend_growth','custom_multifactor') and rows:
        progress(18,'批量获取已公告财报；保留报告期与公告日期，不编造成长数据')
        fundamentals,notes=quarterly_fundamentals(now.date())
        warnings.extend(notes)
        for row,_ in rows:
            row.update(fundamentals.get(row['code'],{}))
    before=len(snapshot);base_count=len(rows)
    progress(20,f'全市场快照 {before} 只，板块/基础过滤后 {base_count} 只；AI请求0')
    needs_daily=bool(filters.conditions or filters.preset!='none' or filters.enrich_daily or filters.exclude_new or filters.mode in ('trend_growth','breakout_watch','custom_multifactor','steady_value'))
    sources=[];cutoff=calendar_cutoff;dates=[]
    if needs_daily and rows:
        for source in ('tencent','sina_qfq'):
            try:
                probe=fetch_daily_history(rows[0][0]['code'],lookback_days=160,source=source,retries=0)
                if probe.attrs.get('adjustment')!='qfq':raise ValueError('复权口径未确认')
                sources.append(source);dates.append(min(pd.to_datetime(probe.date).max().date(),cutoff))
            except Exception as exc:warnings.append(f'{source}接口探测不可用：{str(exc)[:180]}')
        if dates:cutoff=min(dates)
        if cutoff<calendar_cutoff:warnings.append(f'日K统一使用最新共同可用日期 {cutoff}；最近已收盘交易日为 {calendar_cutoff}。基础行情来自快照，口径分开展示。')
    errors=[];output=[];cache_hits=0;daily_ok=0;fetches=0;actual_new_attempts=0
    max_fetches=max(0,int(os.getenv('SCREENING_WORKBENCH_MAX_FETCHES','400')))
    max_fetch_seconds=max(10,min(3600,int(os.getenv('SCREENING_WORKBENCH_FETCH_SECONDS','180'))))
    deadline=time.monotonic()+max_fetch_seconds
    workers=max(1,min(4,int(os.getenv('SCREENING_WORKBENCH_WORKERS','2'))))
    def one(pair,permit):
        def record_fetch():
            nonlocal actual_new_attempts
            with _LOCK:
                if actual_new_attempts>=max_fetches or time.monotonic()>=deadline:
                    raise ValueError('新增历史获取数量或时间已达上限')
                actual_new_attempts+=1
        row,original=pair
        if needs_daily:
            cache=root_dir()/'daily'/cutoff.isoformat()/(row['code']+'.json')
            if (not permit or time.monotonic()>=deadline) and not cache.exists():
                row['risk_flags'].append('日K未计算：本次新增请求或获取时间已达上限')
                passed=not(filters.conditions or filters.preset!='none' or(filters.exclude_new and filters.missing_policy=='exclude'))
                return row,passed,'本次新增日线请求或获取时间已达上限；再次筛选可继续补全缓存',False
            try:
                raw,hit=_load_daily(row['code'],cutoff,sources,record_fetch)
                metrics=calculate_metrics(raw,cutoff,filters)
                row.update(metrics)
                if filters.exclude_new:
                    known_date=original.get('listing_date') or original.get('list_date') or original.get('上市日期')
                    age_proven=(cutoff-pd.Timestamp(metrics['history_start']).date()).days>=60
                    if not known_date and not age_proven:
                        if filters.missing_policy=='exclude':return row,False,'上市日期缺失，不能确认已上市60天',hit
                        row['risk_flags'].append('无法确认上市满60天，按缺失字段设置跳过该条件')
                checks=[metrics['signals'].get(key) for key in filters.conditions]
                if filters.preset!='none':checks.append(metrics['presets'][filters.preset])
                return row,all(check is True for check in checks),None,hit
            except Exception as exc:
                row['risk_flags'].append('日K数据缺失或未确认')
                # Requested technical conditions never pass on missing signals.
                passed=not(filters.conditions or filters.preset!='none' or(filters.exclude_new and filters.missing_policy=='exclude'))
                return row,passed,str(exc)[:250],False
        # Optional display of already validated MA features; no network here.
        cached=read(Path(get_config().database_path).parent/'radar'/'features'/'radar-v1'/cutoff.isoformat()/(row['code']+'.json'))
        if cached:
            row.update({k:cached['features'].get(k) for k in ('ma5','ma10','ma20','ma60')})
            row['data_date']=cached['data_date'];row['source']=cached['source']
            row['trend_status']='多头排列' if '多头排列' in cached['patterns'] else '缓存MA已计算'
        return row,True,None,bool(cached)
    with ThreadPoolExecutor(max_workers=workers,thread_name_prefix='screening-workbench') as pool:
        futures=[]
        attempts_path=root_dir()/'attempts'/(cutoff.isoformat()+'.json')
        attempts=read(attempts_path,{})
        if needs_daily:
            # Rotate uncached attempts instead of repeatedly starving later codes.
            # This remains a partial pool until the advertised coverage is complete.
            rows.sort(key=lambda pair:(attempts.get(pair[0]['code'],0),pair[0]['code']))
        for pair in rows:
            code=pair[0]['code'];cached=(root_dir()/'daily'/cutoff.isoformat()/(code+'.json')).exists()
            permit=not needs_daily or cached or fetches<max_fetches
            if needs_daily and not cached and permit:
                fetches+=1;attempts[code]=attempts.get(code,0)+1
            futures.append(pool.submit(one,pair,permit))
        if needs_daily:write(attempts_path,attempts)
        for i,future in enumerate(as_completed(futures),1):
            row,passed,error,hit=future.result();cache_hits+=int(hit)
            if row.get('signals'):daily_ok+=1
            if error:
                if len(errors)<100:errors.append({'code':row['code'],'message':error})
                excluded['daily_unavailable']+=1
            if passed:output.append(row)
            elif not error:excluded['technical_conditions']+=1
            if i%10==0 or i==base_count:progress(20+int(75*i/max(1,base_count)),f'基础合格 {base_count}；日K处理 {i}/{base_count}；满足条件 {len(output)}；AI请求0')
    if needs_daily and daily_ok<base_count:warnings.append(f'日K有效覆盖 {daily_ok}/{base_count}；缺失日K不能满足技术条件。每次最多预留 {max_fetches} 只新增获取名额，{max_fetch_seconds}秒后不再开始新请求；名额预留不等于成功取得行情，可重复筛选继续补全缓存。')
    if missing_counts.get('上市日期'):warnings.append('快照缺少部分上市日期；使用历史跨度只能证明至少上市60天，不能据此猜测精确上市日期。')
    if snapshot.attrs.get('stale'):warnings.append('基础快照为陈旧缓存，请核对数据时间；未生成替代行情。')
    benchmark=None
    if needs_daily:
        try:
            benchmark=benchmark_metrics(cutoff)
        except Exception as exc:warnings.append(f'沪深300历史不可用，相对强度留空：{str(exc)[:180]}')
    output,weights=score_rows(output,filters,benchmark)
    boards=build_boards(output,filters)
    industry_unknown=sum(r['industry']=='数据缺失' for r in output)
    if industry_unknown:warnings.append(f'{industry_unknown}只行业缺失；未知行业共用一个限额组，不能据此保证真实行业分散。')
    result={'task_id':task_id,'status':'completed','snapshot_count':before,'base_count':base_count,
        'candidate_count':len(output),'daily_count':daily_ok,'daily_requested':needs_daily,'cache_hits':cache_hits,
        'new_daily_fetches':actual_new_attempts,'reserved_new_daily_slots':fetches,
        'ai_requests':0,'tokens':0,'cost_cny':0,'filters':filters.model_dump(),
        'read_at':now.isoformat(),'snapshot_source':snapshot.attrs.get('snapshot_source'),
        'snapshot_cache_created_at':snapshot.attrs.get('last_good_created_at'),'snapshot_stale':bool(snapshot.attrs.get('stale')),
        'calendar_cutoff':calendar_cutoff.isoformat(),'data_date':cutoff.isoformat() if needs_daily else None,
        'sources':sources,'exclusions':dict(excluded),'missing_fields':dict(missing_counts),
        'warnings':warnings,'errors':errors,'rows':output,'boards':boards,'mode':filters.mode,'weights':weights,
        'benchmark':benchmark,'board_rules':{
            'overall':f'当前模式综合评分排序；每个行业最多{filters.industry_limit}只；TOP20',
            'strong':f'趋势评分≥70且MA20上行；每个行业最多{filters.industry_limit}只；TOP20',
            'breakout':f'20/60日收盘新高、MACD金叉、MA5上穿MA10或MA10上穿MA20，突破评分>0；每个行业最多{filters.industry_limit}只；TOP20',
            'low_chase':f'追高风险低且风险控制评分≥70；每个行业最多{filters.industry_limit}只；TOP20'},
        'ai_ranking':{'ranked':False,'status':'not_requested','requests':0,'known_tokens':0,'unknown_usage_requests':0},
        'completed_at':get_market_now('cn').isoformat()}
    # Archive the actual observed pool; do not backfill history from today's survivors.
    write(root_dir()/'universe_archive'/(now.date().isoformat()+'.json'),{
        'observed_at':now.isoformat(),'source':snapshot.attrs.get('snapshot_source'),
        'codes':[str(v) for v in snapshot.code], 'point_in_time':False,
        'warning':'当前接口快照，没有历史退市股及历史修订版本保证，不能充作无偏历史股票池'})
    write(root_dir()/'runs'/(task_id+'.json'),result)
    write(root_dir()/'latest.json',{'task_id':task_id})
    logger.info('Python screening %s snapshot=%s base=%s matched=%s ai_requests=0',task_id,before,base_count,len(output))
    return {'task_id':task_id,'candidate_count':len(output)}


def start(filters):
    global _ACTIVE_TASK
    with _LOCK:
        queue=get_task_queue()
        if _ACTIVE_TASK:
            prior=queue.get_task(_ACTIVE_TASK)
            if prior and prior.status in (TaskStatus.PENDING,TaskStatus.PROCESSING):raise ValueError('已有筛选任务，请等待完成')
        task_id=uuid.uuid4().hex
        save_settings(filters)
        def run():
            return screen(filters,task_id,lambda p,m:queue.update_task_progress(task_id,p,m))
        task=queue.submit_background_task(run,stock_code='screening_workbench',stock_name='Python条件选股',
            report_type='screening_workbench',message='筛选已提交，不调用AI',task_id=task_id,trace_id=task_id)
        _ACTIVE_TASK=task_id
        return {'task_id':task_id,'status':task.status.value,'progress':0,'message':'筛选已提交，不调用AI'}


def result(task_id,page=1,page_size=20,sort='composite_score',descending=True,board='overall'):
    if not __import__('re').fullmatch(r'[a-f0-9]{32}',task_id):raise ValueError('任务编号无效')
    saved=read(root_dir()/'runs'/(task_id+'.json'))
    if saved:
        all_rows=saved.pop('rows')
        rows=all_rows if board=='all' else saved.get('ai_ranking',{}).get('picks',saved.get('boards',{}).get('overall',[])) if board=='ai' else saved.get('boards',{}).get(board,[])
        if board=='ai' and saved.get('ai_ranking',{}).get('ranked'):sort='llm_score'
        saved.pop('boards',None)
        # Legacy saved runs can contain raw Pydantic errors. Keep diagnostics in
        # server logs, never return stack traces or validator documentation URLs.
        ranking=saved.get('ai_ranking',{})
        if ranking.get('errors'):
            ranking['errors']=[e if not any(k in str(e) for k in ('ValidationError','pydantic.dev','Traceback','input_value'))
                else '模型未返回符合结构要求的排序结果，详细诊断已记录在服务日志' for e in ranking['errors']]
        saved['display_count']=len(rows)
        saved['board']=board
        saved['board_rule']=saved.get('board_rules',{}).get(board,'仅研究综合榜候选；AI失败时保留因子排序' if board=='ai' else '所有满足条件的股票（未经行业名额裁剪）')
        present=[r for r in rows if number(r.get(sort)) is not None]
        missing=[r for r in rows if number(r.get(sort)) is None]
        present.sort(key=lambda r:(float(r[sort]),r['code']),reverse=descending)
        rows=present+sorted(missing,key=lambda r:r['code'])
        return {**saved,'progress':100,'rows':rows[(page-1)*page_size:page*page_size],
            'page':page,'page_size':page_size,'sort':sort,'descending':descending,'pages':max(1,(len(rows)+page_size-1)//page_size)}
    task=get_task_queue().get_task(task_id)
    if task is None or task.report_type!='screening_workbench':raise ValueError('筛选任务不存在或服务已重启')
    return {'task_id':task_id,'status':task.status.value,'progress':task.progress,'message':task.message,'error':task.error,'rows':[]}


def latest(**kwargs):
    saved=read(root_dir()/'latest.json')
    return result(saved['task_id'],**kwargs) if saved else {'status':'idle','rows':[]}
