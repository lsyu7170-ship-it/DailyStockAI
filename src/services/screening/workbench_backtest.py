"""Point-in-time strategy evaluation. Missing historical evidence blocks validation.

The current free snapshot API is not a survivorship-free historical universe.
This engine accepts an explicitly configured, provenance-bearing archive only.
"""
from datetime import date
import os
from pathlib import Path
import statistics

import pandas as pd
from pydantic import BaseModel,Field,ConfigDict

from src.services.screening import workbench
from src.services.screening.workbench_filters import WorkbenchFilters,base_check,number
from src.services.screening.workbench_scoring import score_rows,diversified,WEIGHTS


class BacktestRequest(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    mode:str=Field(pattern=r'^(steady_value|trend_growth|breakout_watch)$')
    start_date:date
    end_date:date
    commission_bps:float=Field(3,ge=0,le=100)
    slippage_bps:float=Field(10,ge=0,le=200)
    sell_tax_bps:float=Field(5,ge=0,le=100)
    industry_limit:int=Field(3,ge=1,le=20)


def dataset():
    location=os.getenv('SCREENING_BACKTEST_DATASET')
    return workbench.read(Path(location)) if location else None


def validate_archive(data,mode=None):
    if not data:raise ValueError('尚未配置历史时点数据集：需要含退市股票的历史股票池、历史快照、真实成交限制和沪深300数据。当前股票池不能替代历史股票池。')
    meta=data.get('metadata',{})
    required=['point_in_time','includes_delisted','historical_limits','financial_versions','unadjusted_execution_prices']
    absent=[key for key in required if meta.get(key) is not True]
    if absent or not meta.get('source') or not meta.get('verified_at'):
        raise ValueError('历史数据资格不完整：'+', '.join(absent or ['source/verified_at']))
    if mode and meta.get('strategy_weights',{}).get(mode)!=WEIGHTS[mode]:
        raise ValueError('历史档案冻结的策略权重与当前策略不一致，不能冒充事先固定的样本外验证')
    records=data.get('decisions',[])
    dates=[v['date'] for v in records]
    if len(dates)!=len(set(dates)) or dates!=sorted(dates):raise ValueError('历史决策日期必须唯一且按时间排序')
    if not data.get('histories') or not data.get('benchmark'):raise ValueError('缺少股票历史或沪深300历史')
    latest=workbench.get_effective_trading_date('cn',current_time=workbench.get_market_now('cn'))
    benchmark_dates=pd.to_datetime([r['date'] for r in data['benchmark']],errors='coerce')
    if benchmark_dates.isna().any() or benchmark_dates.duplicated().any() or not benchmark_dates.is_monotonic_increasing:
        raise ValueError('沪深300历史日期非法、重复或未排序')
    if benchmark_dates[-1].date()>latest:raise ValueError('档案包含未来或未确认收盘的基准行情')
    calendar=workbench.get_trading_dates('cn',benchmark_dates[0].date(),benchmark_dates[-1].date())
    if calendar is None or not benchmark_dates.isin(calendar).all():raise ValueError('档案基准包含非交易日，不能按行数当作交易日')
    for code,bars in data['histories'].items():
        dates=pd.to_datetime([r['date'] for r in bars],errors='coerce')
        if not len(dates) or dates.isna().any() or dates.duplicated().any() or not dates.is_monotonic_increasing:
            raise ValueError('历史日期非法、重复或未排序：'+code)
        if dates[-1].date()>latest:raise ValueError('档案包含未来或未确认日K：'+code)
    for record in records:
        if not record.get('universe_source') or not record.get('recorded_at'):raise ValueError('每期股票池必须记录来源和保存时点')
        if pd.Timestamp(record['recorded_at']).date()>date.fromisoformat(record['date']):raise ValueError('历史股票池记录时间晚于决策日，不能用于样本外验证')
        if set(record.get('universe',[]))!={r['code'] for r in record.get('snapshot',[])}:raise ValueError('每期快照必须覆盖当时完整股票池，包含退市及不可成交股票')
    return records


def status():
    dates=len(list((workbench.root_dir()/'universe_archive').glob('*.json')))
    try:
        records=validate_archive(dataset())
        return {'available':True,'dates':len(records),'message':'已配置历史档案；运行时继续校验时点、费用、涨跌停和样本外区间。历史表现不保证未来收益。'}
    except ValueError as exc:return {'available':False,'dates':dates,'message':str(exc)}


def locked(bar,side):
    """Use actual historical limits; never infer a constant 10% for every stock."""
    limit=number(bar.get('upper_limit' if side=='buy' else 'lower_limit'))
    if limit is None:raise ValueError('缺少历史涨跌停价格，不能确认成交')
    op,hi,lo=[number(bar.get(k)) for k in ('raw_open','raw_high','raw_low')]
    if any(v is None for v in (op,hi,lo)):raise ValueError('缺少未复权实际成交价')
    return abs(hi-lo)<.005 and (op>=limit-.005 if side=='buy' else op<=limit+.005)


def evaluate_trade(bars,benchmark,signal_date,horizon,request):
    # Dates are exchange sessions, not row positions across a suspension gap.
    sessions=sorted(k for k in benchmark if k>signal_date)
    if len(sessions)<horizon:return None,'后续交易日不足'
    entry_date=sessions[0];entry=bars.get(entry_date)
    if not entry or (number(entry.get('volume')) or 0)<=0 or locked(entry,'buy'):return None,'次日停牌或一字涨停，不能假设买入'
    exit_date=sessions[horizon-1];exit_bar=bars.get(exit_date)
    # T+1 respected because the shortest holding horizon is five sessions.
    if not exit_bar or (number(exit_bar.get('volume')) or 0)<=0 or locked(exit_bar,'sell'):
        return None,'计划退出不可成交，需完整延迟成交或退市结算记录；不计作成功交易'
    opening=number(entry.get('open'));closing=number(exit_bar.get('close'))
    if not opening or not closing:raise ValueError('缺少同口径复权价格')
    buy_cost=(request.commission_bps+request.slippage_bps)/10000
    sell_cost=(request.commission_bps+request.slippage_bps+request.sell_tax_bps)/10000
    net=(closing*(1-sell_cost))/(opening*(1+buy_cost))-1
    path=[1.0];equity_path=[]
    for day in sessions[:horizon]:
        bar=bars.get(day)
        if not bar or number(bar.get('close')) is None:raise ValueError('持有期行情缺失，回撤无法验证')
        value=float(bar['close'])/(opening*(1+buy_cost))
        if day==exit_date:value*=1-sell_cost
        path.append(value);equity_path.append({'date':day,'equity':value})
    peak=1.0;drawdown=0.0
    for value in path:
        peak=max(peak,value);drawdown=min(drawdown,value/peak-1)
    bm_entry=number(benchmark[entry_date].get('open'));bm_exit=number(benchmark[exit_date].get('close'))
    if not bm_entry or not bm_exit:raise ValueError('沪深300同日开盘或收盘缺失')
    return {'entry_date':entry_date,'exit_date':exit_date,'return_pct':net*100,
        'max_drawdown_pct':drawdown*100,'excess_pct':(net-(bm_exit/bm_entry-1))*100,'equity_path':equity_path},None


def run(request:BacktestRequest):
    data=dataset();records=validate_archive(data,request.mode)
    if request.start_date>request.end_date:raise ValueError('回测开始日期不得晚于结束日期')
    if request.start_date.isoformat()<data['metadata'].get('out_of_sample_start','9999-12-31'):
        raise ValueError('所选区间不是预先划定的样本外区间；禁止用评分调参区间冒充样本外')
    if date.fromisoformat(data['metadata'].get('parameters_frozen_at','9999-12-31'))>=request.start_date:
        raise ValueError('权重及参数未在测试区间之前冻结')
    filters=WorkbenchFilters(mode=request.mode,industry_limit=request.industry_limit)
    benchmark={r['date']:r for r in data['benchmark']}
    trials={h:[] for h in (5,10,20)};unfilled={h:[] for h in trials};decisions=0;last_date=None;cohorts=[]
    for record in records:
        day=date.fromisoformat(record['date'])
        if not request.start_date<=day<=request.end_date:continue
        # Non-overlapping 20-session cohorts keep evaluation independent.
        if last_date and len([d for d in benchmark if last_date<d<=record['date']])<20:continue
        rows=[]
        for original in record['snapshot']:
            if not base_check(original,filters,day)[0]:continue
            code=original['code'];history=data['histories'].get(code)
            if not history:raise ValueError('历史股票池成员行情缺失：'+code)
            raw=pd.DataFrame(history);raw.attrs.update(adjustment='qfq',volume_unit='shares',daily_source=data['metadata']['source'])
            # calculate_metrics clips all data beyond the decision close.
            metrics=workbench.calculate_metrics(raw,day,filters)
            row=workbench._compact_row(original,day,[]);row.update(metrics)
            published=original.get('publication_date')
            if any(number(original.get(k)) is not None for k in ('roe','profit_growth','net_margin')) and (not published or published>record['date']):
                raise ValueError('财务字段缺少当时可知的公告日期：'+code)
            rows.append(row)
        bm=pd.DataFrame([r for d,r in sorted(benchmark.items()) if d<=record['date']])
        if len(bm)<22 or bm.date.iloc[-1]!=record['date']:raise ValueError('缺少当日沪深300指标')
        metrics={'data_date':record['date'],'return_20d':(bm.close.iloc[-1]/bm.close.iloc[-21]-1)*100,
            'previous_return_20d':(bm.close.iloc[-2]/bm.close.iloc[-22]-1)*100}
        ranked,_=score_rows(rows,filters,metrics)
        picks=diversified(ranked,filters.industry_limit)
        cohorts.append({'date':record['date'],'count':len(picks)})
        for row in picks:
            bars={r['date']:r for r in data['histories'][row['code']]}
            for horizon in trials:
                trade,reason=evaluate_trade(bars,benchmark,record['date'],horizon,request)
                if trade:trials[horizon].append({'code':row['code'],'signal_date':record['date'],**trade})
                else:unfilled[horizon].append({'code':row['code'],'signal_date':record['date'],'reason':reason})
        last_date=record['date'];decisions+=1
    # An exit failure can systematically hide losses. Block summary, never drop it silently.
    invalid=[v for values in unfilled.values() for v in values if v['reason'].startswith('计划退出') or v['reason']=='后续交易日不足']
    if invalid:raise ValueError(f'{len(invalid)}条交易缺少完整退出/后续记录，拒绝输出可能有选择偏差的收益统计')
    summary={}
    for horizon,values in trials.items():
        returns=[r['return_pct'] for r in values]
        capital=1.0;peak=1.0;maximum_drawdown=0.0;curve=[]
        for cohort in cohorts:
            trades=[r for r in values if r['signal_date']==cohort['date']]
            count=cohort['count']
            if not count:continue
            days=sorted({p['date'] for t in trades for p in t['equity_path']})
            prior_capital=capital
            for day in days:
                # Equal allocation to all picks; blocked entries remain in cash.
                ratio=(count-len(trades)+sum(next(p['equity'] for p in t['equity_path'] if p['date']==day) for t in trades))/count
                capital=prior_capital*ratio;peak=max(peak,capital)
                maximum_drawdown=min(maximum_drawdown,capital/peak-1)
                curve.append({'date':day,'equity':capital})
        summary[str(horizon)]={'trades':len(values),'win_rate':sum(v>0 for v in returns)/len(returns) if returns else None,
            'median_return_pct':statistics.median(returns) if returns else None,
            'portfolio_max_drawdown_pct':maximum_drawdown*100 if curve else None,'portfolio_equity_curve':curve,
            'worst_trade_drawdown_pct':min((r['max_drawdown_pct'] for r in values),default=None),
            'median_excess_hs300_pct':statistics.median([r['excess_pct'] for r in values]) if values else None,
            'unfilled_entries':len(unfilled[horizon])}
    return {'mode':request.mode,'decisions':decisions,'summary':summary,'trades':trials,'unfilled':unfilled,
        'costs':request.model_dump(mode='json'),'ai_requests':0,'out_of_sample':True,
        'warning':'固定权重、非重叠样本外队列；每期候选等权、无法买入的资金留在现金；同时报告组合资金曲线与单笔回撤。复权价格收益不含独立现金分红；历史表现不保证未来收益。'}
