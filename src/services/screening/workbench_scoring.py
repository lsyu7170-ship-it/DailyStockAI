"""Distinct style scores with explicit missing evidence and chase-risk separation."""
from collections import Counter
import math
import pandas as pd
from src.services.screening.scorer import compute_screen_scores
from src.services.screening.strategy import load_all_strategies
from src.services.screening.config import Config
from src.services.screening.workbench_filters import number

WEIGHTS={
    'steady_value':{'value':40,'liquidity':15,'fundamental':20,'risk':25},
    'trend_growth':{'trend':25,'momentum':25,'liquidity':20,'fundamental':15,'risk':15},
    'breakout_watch':{'breakout':35,'trend':20,'momentum':15,'liquidity':15,'risk':15},
}
FACTOR_LABELS={'trend':'趋势强度','momentum':'价格动量','liquidity':'成交量与流动性',
    'fundamental':'基本面与成长性','risk':'风险控制（高分更安全）','value':'估值','breakout':'突破质量'}


def clamp(value):return max(0,min(100,float(value)))


def weighted_available(values,weights):
    used={k:float(w) for k,w in weights.items() if w>0 and number(values.get(k)) is not None}
    total=sum(used.values())
    score=sum(values[k]*w for k,w in used.items())/total if total else None
    return score, {k:round(w/total,4) for k,w in used.items()} if total else {},round(total/max(sum(weights.values()),1)*100,2)


def score_rows(rows,filters,benchmark=None):
    if not rows:return [],{}
    strategies=load_all_strategies(Config.from_env().strategies_dir)
    balanced=strategies['balanced_alpha'].screening
    source=pd.DataFrame(rows)
    # Reuse existing valuation/liquidity factors and preserve the balanced weights.
    original=compute_screen_scores(source,balanced)
    weights=balanced.factor_weights if filters.mode=='balanced_alpha' else filters.custom_weights if filters.mode=='custom_multifactor' else WEIGHTS[filters.mode]
    result=[]
    for i,row in enumerate(rows):
        r=dict(row);s=r.get('signals') or {};known=bool(s)
        price=number(r.get('daily_close'));ma20=number(r.get('ma20'))
        distance=(price/ma20-1)*100 if price and ma20 else None
        rsi=number(r.get('rsi'));atr=number(r.get('atr_pct'));ratio=number(r.get('volume_ratio_daily'))
        ret5,ret10,ret20=[number(r.get(k)) for k in ('return_5d','return_10d','return_20d')]
        relative=None
        if benchmark and ret20 is not None and benchmark.get('data_date')==r.get('data_date'):
            relative=ret20-benchmark['return_20d']
        r['relative_hs300_20d']=relative
        previous=number(r.get('previous_return_20d'))
        previous_benchmark=number((benchmark or {}).get('previous_return_20d'))
        improvement=relative-(previous-previous_benchmark) if relative is not None and previous is not None and previous_benchmark is not None else None
        r['relative_strength_improvement']=improvement
        trend=(25*bool(s.get('ma_bullish'))+25*bool(r.get('ma20_gt_ma60'))+20*bool(s.get('ma20_up'))
               +20*bool(s.get('dif_gt_dea'))+10*bool(s.get('price_gt_ma20'))) if known else None
        momentum_values={};momentum_weights={}
        for key,value,cap,weight in [('r5',ret5,10,25),('r10',ret10,15,25),('r20',ret20,25,30),('relative',relative,10,20)]:
            if value is not None:momentum_values[key]=clamp(50+value/cap*50);momentum_weights[key]=weight
        momentum=weighted_available(momentum_values,momentum_weights)[0]
        # Never award ever-higher scores simply because a rally gets extreme.
        if momentum is not None:
            momentum=clamp(momentum-max(0,(ret20 or 0)-30)*1.5-max(0,(rsi or 0)-75))
        original_liq=float(original.iloc[i].factor_liquidity_score) if number(r.get('amount')) is not None else None
        volume_quality=clamp(100-abs(ratio-1.8)*30-max(0,ratio-4)*15) if ratio is not None else None
        liquidity=weighted_available({'amount':original_liq,'volume':volume_quality},{'amount':60,'volume':40})[0]
        risk=100.0 if known else None
        flags=[]
        if known and any(number(r.get(k)) is None for k in ('ma60','rsi','atr_pct')):
            flags.append('部分长期/风险指标缺失，不能确认完整趋势风险')
        if risk is not None:
            risk=clamp(risk-max(0,(distance or 0)-3)*4-max(0,(rsi or 0)-65)*1.2
                       -max(0,(atr or 0)-3)*5-max(0,(ret20 or 0)-20)*1.5-max(0,(ratio or 0)-4)*8)
            if 'ST' in r['name'].upper():risk=max(0,risk-35)
        high=known and ((distance or 0)>10 or (rsi or 0)>75 or (ret20 or 0)>35 or (atr or 0)>8)
        medium=known and ((distance or 0)>5 or (rsi or 0)>70 or (ret20 or 0)>20 or (atr or 0)>5)
        risk_complete=known and all(number(r.get(k)) is not None for k in ('ma60','rsi','atr_pct'))
        chasing='高' if high else '中' if medium else '低' if risk_complete else '未确认'
        if high:flags.append('上涨趋势与买入位置不同：乖离、超买或波动触发追高预警')
        false_break=list(r.get('false_breakout_risks') or [])
        if false_break and risk is not None:risk=max(0,risk-min(30,10*len(false_break)))
        breakout=(30*bool(s.get('close_high_20'))+20*bool(s.get('close_high_60'))
                 +15*bool(s.get('macd_golden'))+10*bool(r.get('ma5_cross_recent'))
                 +10*bool(r.get('ma10_cross_ma20'))+15*(ratio is not None and ratio>1.5)) if known else None
        if breakout is not None:breakout=clamp(breakout-10*len(false_break))
        if improvement is not None and improvement>0 and breakout is not None:breakout=clamp(breakout+5)
        funda_values={};funda_weights={}
        for key,raw,weight in [('roe',number(r.get('roe')),40),('net_margin',number(r.get('net_margin')),30),('profit_growth',number(r.get('profit_growth')),30)]:
            if raw is not None:
                funda_values[key]=clamp(raw*5 if key=='roe' else raw*3 if key=='net_margin' else 50+raw)
                funda_weights[key]=weight
        fundamental=weighted_available(funda_values,funda_weights)[0]
        if number(r.get('profit_growth')) is None:flags.append('利润增长数据缺失；不能据技术趋势认定基本面成长')
        elif float(r['profit_growth'])<0:flags.append('已公告净利润同比下降；趋势强不等于业绩成长')
        value=float(original.iloc[i].factor_value_score) if number(r.get('pe_ratio')) is not None or number(r.get('pb_ratio')) is not None else None
        factors={'trend':trend,'momentum':momentum,'liquidity':liquidity,'fundamental':fundamental,'risk':risk,'value':value,'breakout':breakout}
        if filters.mode=='balanced_alpha':
            composite=float(original.iloc[i].screen_score);effective=dict(weights);coverage=None
            explanation='沿用均衡多因子原有估值、流动性、动量、活跃度、稳定性等评分。'
        else:
            composite,effective,coverage=weighted_available(factors,weights)
            explanation='仅按可验证因子归一化，缺失因子未填成中性分或虚构增长。'
        if filters.mode=='trend_growth' and (not known or not s.get('price_gt_ma20') or not s.get('ma20_up')):continue
        if filters.mode=='breakout_watch' and (not known or not any(s.get(k) for k in ('close_high_20','close_high_60','macd_golden')) and not r.get('ma5_cross_recent') and not r.get('ma10_cross_ma20')):continue
        if filters.mode in ('trend_growth','breakout_watch') and composite is None:continue
        r.update(trend_score=round(trend,2) if trend is not None else None,
            momentum_score=round(momentum,2) if momentum is not None else None,
            risk_score=round(risk,2) if risk is not None else None,activity_score=round(liquidity,2) if liquidity is not None else None,
            composite_score=round(composite,2) if composite is not None else None,breakout_score=breakout,
            chase_risk=chasing,ma20_distance_pct=distance,score_factors=factors,
            configured_weights=weights,effective_weights=effective,factor_coverage_pct=coverage,
            trend_explanation=f"{r.get('data_date') or '日K缺失'}：{r.get('trend_status')}；MA20乖离 {distance:.2f}%" if distance is not None else '未获取有效日K，趋势和追高风险不能确认。',
            score_explanation=explanation,technical_signals=[k for k,v in s.items() if v is True]+(['relative_strength_improving'] if improvement is not None and improvement>0 else []),
            risk_flags=list(dict.fromkeys(r.get('risk_flags',[])+flags+false_break)))
        result.append(r)
    result.sort(key=lambda r:(-(r['composite_score'] or 0),r['code']))
    return result,weights


def diversified(rows,industry_limit,limit=20):
    selected=[];counts=Counter()
    for row in rows:
        industry=row.get('industry') or '数据缺失'
        # Unknown industry is one conservative bucket, not one invented industry per stock.
        if counts[industry]>=industry_limit:continue
        counts[industry]+=1;selected.append(row)
        if len(selected)>=limit:break
    return selected


def build_boards(rows,filters):
    return {
        'overall':diversified(rows,filters.industry_limit),
        'strong':diversified([r for r in rows if (r.get('trend_score') or 0)>=70 and r.get('signals',{}).get('ma20_up')],filters.industry_limit),
        'breakout':diversified([r for r in rows if (r.get('breakout_score') or 0)>0 and (any(r.get('signals',{}).get(k) for k in ('close_high_20','close_high_60','macd_golden')) or r.get('ma5_cross_recent') or r.get('ma10_cross_ma20'))],filters.industry_limit),
        'low_chase':diversified([r for r in rows if r.get('chase_risk')=='低' and (r.get('risk_score') or 0)>=70],filters.industry_limit),
    }
