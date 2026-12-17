"""Deterministic fixtures only: never used as displayed market data."""
from datetime import date
from types import SimpleNamespace
from collections import Counter
import json

import numpy as np
import pandas as pd
import pytest

from src.services.screening import workbench,workbench_ai
from src.services.screening.workbench_filters import WorkbenchFilters,identify_board,base_check,filter_legacy_snapshot
from src.services.screening.workbench_scoring import score_rows,diversified,weighted_available,WEIGHTS
from src.services.screening.workbench_backtest import BacktestRequest,evaluate_trade,validate_archive,status


@pytest.mark.parametrize('code,exchange,expected',[
    ('600519','SH','sh_main'),('601398','SH','sh_main'),('603000','SH','sh_main'),('605001','SH','sh_main'),
    ('000001','SZ','sz_main'),('002594','SZ','sz_main'),('004999','SZ','sz_main'),
    ('300750','SZ','chinext'),('301000','SZ','chinext'),('688001','SH','star'),
    ('920001','BJ','bse'),('830799','BJ','bse'),('830799','',''),('600519','SZ',''),
    ('510300','SH',''),('900901','SH',''),('000000','SZ','')])
def test_exchange_board_rules(code,exchange,expected):
    assert identify_board({'code':code,'exchange':exchange})==(expected or None)


def test_board_rejects_conflicting_symbol_and_foreign_ticker():
    assert identify_board({'code':'600519','symbol':'SZ600519','exchange':'SH'}) is None
    assert identify_board({'code':'AAPL1'}) is None


def basic(code='600519',**changes):
    return {'code':code,'name':'单位测试证券','price':10,'volume':100000,'open':9.9,'amount':2e8,'total_mv':10e9,**changes}


def test_defaults_and_missing():
    f=WorkbenchFilters()
    assert f.boards==['sh_main','sz_main'] and f.exclude_st and f.exclude_suspended
    assert not base_check(basic('688001'),f,date(2026,10,9))[0]
    assert not base_check(basic(name='*ST测试'),f,date(2026,10,9))[0]
    assert not base_check(basic(volume=0,open=0),f,date(2026,10,9))[0]
    assert not base_check(basic(amount=None),WorkbenchFilters(amount_min=1e8),date(2026,10,9))[0]
    passed,_,missing=base_check(basic(amount=None),WorkbenchFilters(amount_min=1e8,missing_policy='skip'),date(2026,10,9))
    assert passed and missing


def test_legacy_etf_preserved():
    df=pd.DataFrame([basic('688001'),basic('600519'),basic('510300',asset_type='etf')])
    result=filter_legacy_snapshot(df,WorkbenchFilters())
    assert set(result.code)=={'600519','510300'}


@pytest.mark.parametrize('kwargs',[{'price_min':20,'price_max':10},{'boards':['bad']},{'mode':'custom_multifactor','custom_weights':{'trend':0}},{'custom_weights':{'trend':float('nan')}},{'industry_limit':0}])
def test_reject_invalid_settings(kwargs):
    with pytest.raises(ValueError):WorkbenchFilters(**kwargs)


def frame(monkeypatch):
    from src.core.trading_calendar import get_trading_dates
    dates=get_trading_dates('cn','2026-01-02','2026-09-30')[:90]
    monkeypatch.setattr(workbench,'get_trading_dates',lambda market,start,end:dates[(dates.date>=start)&(dates.date<=end)])
    closes=10+np.arange(90)*.02+np.sin(np.arange(90))*.03
    df=pd.DataFrame({'date':dates,'open':closes-.01,'high':closes+.05,'low':closes-.05,'close':closes,'volume':1000.0})
    df.loc[89,'volume']=2000
    df.attrs.update(adjustment='qfq',volume_unit='shares',daily_source='unit_fixture')
    return df


def test_metrics_no_future_and_previous_windows(monkeypatch):
    df=frame(monkeypatch);cutoff=df.date.iloc[-2].date()
    a=workbench.calculate_metrics(df,cutoff,WorkbenchFilters())
    df.loc[89,['close','volume']]=[10000,1e9]
    b=workbench.calculate_metrics(df,cutoff,WorkbenchFilters())
    assert a==b
    last=workbench.calculate_metrics(frame(monkeypatch),frame(monkeypatch).date.iloc[-1].date(),WorkbenchFilters())
    assert last['volume_avg5']==1000 and last['volume_ratio_daily']==2
    assert last['preset_evidence']['previous_close_high']==pytest.approx(frame(monkeypatch).close.iloc[-21:-1].max())
    assert last['return_5d']==pytest.approx((frame(monkeypatch).close.iloc[-1]/frame(monkeypatch).close.iloc[-6]-1)*100)


def test_gap_and_unknown_adjustment_rejected(monkeypatch):
    df=frame(monkeypatch);end=df.date.iloc[-1].date()
    with pytest.raises(ValueError,match='缺口'):workbench.calculate_metrics(df.drop(index=85),end,WorkbenchFilters())
    df.attrs['adjustment']='none'
    with pytest.raises(ValueError,match='复权'):workbench.calculate_metrics(df,end,WorkbenchFilters())


def scored_row(code='600519',**updates):
    return {**basic(code), 'industry':'测试行业','pe_ratio':12,'pb_ratio':1.5,'change_pct':1,
        'turnover_rate':2,'volume_ratio':1.5,'risk_flags':[],'data_date':'2026-10-08',
        'daily_close':11,'ma20':10.8,'ma60':10.2,'ma20_gt_ma60':True,'rsi':60,'atr_pct':2,
        'return_5d':3,'return_10d':5,'return_20d':8,'volume_ratio_daily':1.5,
        'signals':{'ma_bullish':True,'ma20_up':True,'dif_gt_dea':True,'price_gt_ma20':True,'close_high_20':True},
        'roe':12,'net_margin':15,'profit_growth':20,'trend_status':'多头排列',**updates}


def test_distinct_weights_chase_and_missing_factors():
    outputs={}
    for mode in ['steady_value','trend_growth','breakout_watch']:
        rows,weights=score_rows([scored_row()],WorkbenchFilters(mode=mode))
        assert weights==WEIGHTS[mode]
        outputs[mode]=rows[0]['composite_score']
    assert len(set(outputs.values()))==3
    rows,_=score_rows([scored_row(return_20d=50,rsi=90,daily_close=15)],WorkbenchFilters(mode='trend_growth'))
    assert rows[0]['chase_risk']=='高' and rows[0]['risk_score']<30
    rows,_=score_rows([scored_row(roe=None,net_margin=None,profit_growth=None)],WorkbenchFilters(mode='trend_growth'))
    assert rows[0]['score_factors']['fundamental'] is None
    assert rows[0]['factor_coverage_pct']==85 and 'fundamental' not in rows[0]['effective_weights']
    assert weighted_available({'a':None,'b':100},{'a':50,'b':50})==(100,{'b':1.0},50)


def test_industry_caps_and_unknown_bucket():
    rows=[scored_row(str(600000+i),industry='银行' if i<10 else '电子') for i in range(20)]
    picks=diversified(rows,3)
    assert Counter(r['industry'] for r in picks)=={'银行':3,'电子':3}
    assert len(diversified([scored_row(str(600000+i),industry='数据缺失') for i in range(10)],3))==3


def test_persistence_paging_and_ai_zero(tmp_path,monkeypatch):
    monkeypatch.setattr(workbench,'root_dir',lambda:tmp_path)
    f=WorkbenchFilters(mode='trend_growth',industry_limit=2,excluded_industries=['房地产'])
    workbench.save_settings(f);workbench.save_scheme('自定义趋势',f)
    assert workbench.settings()['filters']==f.model_dump()
    assert workbench.settings()['schemes'][0]['filters']==f.model_dump()
    rows=[scored_row(str(600000+i),composite_score=i) for i in range(30)]
    task='a'*32
    workbench.write(tmp_path/'runs'/(task+'.json'),{'status':'completed','rows':rows,'boards':{'overall':rows[:20]},'ai_requests':0,'tokens':0})
    a=workbench.result(task,board='all',page_size=20)
    b=workbench.result(task,board='all',page=2,page_size=20)
    assert len(a['rows'])==20 and len(b['rows'])==10 and a['rows'][0]['composite_score']==29
    assert a['ai_requests']==0 and a['tokens']==0
    with pytest.raises(ValueError):workbench.result('../settings')


@pytest.mark.parametrize('text',[
    '{"ranked":[{"code":"600519","score":101,"reason":"x"}]}',
    '{"ranked":[{"code":"600519","score":true,"reason":"x"}]}',
    '{"ranked":[{"code":"600519","score":50,"reason":" "}]}',
    '{"ranked":[{"code":"600519","score":50,"reason":""}]}',
    '{"ranked":[{"code":"000001","score":50,"reason":"x"}]}',
    '{"ranked":[{"code":"600519","score":50,"reason":"x"},{"code":"600519","score":51,"reason":"x"}]}',
    '模型没有输出可解析的JSON'])
def test_ai_contract_failures(text):
    with pytest.raises((ValueError,TypeError)):workbench_ai.parse(text,['600519'])


@pytest.mark.parametrize('repair_success',[True,False])
def test_one_repair_and_truthful_fallback(tmp_path,monkeypatch,repair_success):
    monkeypatch.setattr(workbench,'root_dir',lambda:tmp_path)
    task='b'*32;row=scored_row()
    saved={'boards':{'overall':[row]},'ai_ranking':{'requests':0,'known_tokens':0,'unknown_usage_requests':0}}
    workbench.write(tmp_path/'runs'/(task+'.json'),saved)
    responses=iter(['结构错误',json.dumps({'ranked':[{'code':'600519','score':60,'reason':'有趋势但需谨慎'}]}) if repair_success else '仍然错误'])
    calls=[]
    def generate(config,prompt,limits):
        calls.append(prompt)
        return SimpleNamespace(text=next(responses),usage={'total_tokens':100},model='ollama_chat/test')
    monkeypatch.setattr(workbench_ai,'generate_research',generate)
    result=workbench_ai.research(task,SimpleNamespace(litellm_model='ollama_chat/test'))
    assert len(calls)==2 and result['requests']==2 and result['known_tokens']==200
    assert result['ranked']==repair_success
    if not repair_success:assert result['message']=='AI排序失败，当前使用因子排序。' and result['picks']==[row]
    if repair_success:
        again=workbench_ai.research(task,SimpleNamespace(litellm_model='ollama_chat/test'))
        assert again['status']=='cached' and len(calls)==2


def test_transport_timeout_not_duplicated(tmp_path,monkeypatch):
    monkeypatch.setattr(workbench,'root_dir',lambda:tmp_path)
    task='c'*32
    workbench.write(tmp_path/'runs'/(task+'.json'),{'boards':{'overall':[scored_row()]},'ai_ranking':{'requests':0,'known_tokens':0,'unknown_usage_requests':0}})
    monkeypatch.setattr(workbench_ai,'generate_research',lambda *args:(_ for _ in ()).throw(TimeoutError('unit timeout')))
    result=workbench_ai.research(task,SimpleNamespace(litellm_model='ollama_chat/test'))
    assert not result['ranked'] and result['requests']==1 and result['unknown_usage_requests']==1


def test_backtest_refuses_survivor_pool(tmp_path,monkeypatch):
    with pytest.raises(ValueError,match='历史时点'):validate_archive(None)
    with pytest.raises(ValueError,match='资格'):validate_archive({'metadata':{'source':'today'}})
    monkeypatch.delenv('SCREENING_BACKTEST_DATASET',raising=False)
    monkeypatch.setattr(workbench,'root_dir',lambda:tmp_path)
    assert status()['available'] is False


def test_trade_costs_actual_limits_and_future_horizon():
    days=[f'2026-09-{i:02}' for i in range(1,7)]
    bars={d:{'open':10,'close':11,'volume':1000,'raw_open':10,'raw_high':11,'raw_low':9,'upper_limit':12,'lower_limit':8} for d in days}
    benchmark={d:{'open':100,'close':101} for d in days}
    req=BacktestRequest(mode='trend_growth',start_date='2026-09-01',end_date='2026-09-30')
    trade,error=evaluate_trade(bars,benchmark,days[0],5,req)
    assert error is None and trade['return_pct']<10 and trade['excess_pct']<9
    bars[days[1]].update(raw_open=12,raw_high=12,raw_low=12)
    trade,error=evaluate_trade(bars,benchmark,days[0],5,req)
    assert trade is None and '涨停' in error
    trade,error=evaluate_trade(bars,benchmark,days[-1],20,req)
    assert trade is None and '不足' in error


def test_complete_python_screen_never_enters_llm(tmp_path,monkeypatch):
    monkeypatch.setattr(workbench,'root_dir',lambda:tmp_path)
    snapshot=pd.DataFrame([basic('600519',industry='消费'),basic('000001',industry='银行'),basic('688001',industry='电子')])
    snapshot.attrs['snapshot_source']='unit_fixture'
    monkeypatch.setattr(workbench,'fetch_snapshot_with_fallback',lambda *a,**k:snapshot)
    monkeypatch.setattr(workbench,'enrich_industry_concepts',lambda df,**k:(df,[]))
    monkeypatch.setattr(workbench_ai,'generate_research',lambda *a,**k:pytest.fail('普通筛选不得调用AI'))
    messages=[];task='d'*32
    workbench.screen(WorkbenchFilters(),task,lambda p,m:messages.append((p,m)))
    result=workbench.result(task)
    assert result['snapshot_count']==3 and result['base_count']==2
    assert {r['code'] for r in result['rows']}=={'600519','000001'}
    assert result['ai_requests']==result['tokens']==0
    assert messages and result['daily_requested'] is False


def test_local_ranker_disables_internal_thinking_only_for_ollama():
    from src.services.screening.ranker import _apply_screening_litellm_generation_params
    ollama=_apply_screening_litellm_generation_params({},model='ollama_chat/local',temperature=.2)
    other=_apply_screening_litellm_generation_params({},model='openai/ordinary',temperature=.2)
    assert ollama['reasoning_effort']=='none' and 'reasoning_effort' not in other


def test_strategy_backtest_full_point_in_time_flow(tmp_path,monkeypatch):
    from src.services.screening import workbench_backtest as bt
    df=frame(monkeypatch);signal=df.date.iloc[65].date().isoformat()
    bars=json.loads(df.to_json(orient='records',date_format='iso'))
    for r in bars:
        r['date']=r['date'][:10]
        r.update(raw_open=r['open'],raw_high=r['high'],raw_low=r['low'],upper_limit=100,lower_limit=1)
    decision_row=scored_row();decision_row['publication_date']='2026-01-01'
    meta={k:True for k in ['point_in_time','includes_delisted','historical_limits','financial_versions','unadjusted_execution_prices']}
    meta.update(source='deterministic_unit_fixture',verified_at=signal,out_of_sample_start=signal,parameters_frozen_at='2025-12-01',strategy_weights=WEIGHTS)
    archive={'metadata':meta,'decisions':[{'date':signal,'recorded_at':signal+'T15:00:00','universe_source':'unit_fixture','universe':['600519'],'snapshot':[decision_row]}],
        'histories':{'600519':bars},'benchmark':bars}
    monkeypatch.setattr(bt,'dataset',lambda:archive)
    req=BacktestRequest(mode='trend_growth',start_date=signal,end_date=signal)
    result=bt.run(req)
    assert result['ai_requests']==0 and result['out_of_sample'] and result['decisions']==1
    assert all(result['summary'][str(h)]['trades']==1 for h in (5,10,20))
    assert result['summary']['20']['portfolio_max_drawdown_pct']<=0
    # Future bars can affect evaluation, but cannot change historical selection.
    bars[-1]['close']*=2
    assert bt.run(req)['trades'][20][0]['code']=='600519'
    archive['metadata']['strategy_weights']={}
    with pytest.raises(ValueError,match='权重'):bt.run(req)


def test_hs300_falls_back_on_same_date_without_inventing_volume(tmp_path,monkeypatch):
    import akshare as ak
    from src.core.trading_calendar import get_trading_dates
    dates=get_trading_dates('cn','2026-08-01','2026-10-09')
    closes=100+np.arange(len(dates))*.2
    bars=pd.DataFrame({'date':dates,'open':closes-.1,'high':closes+.2,'low':closes-.2,'close':closes})
    monkeypatch.setattr(workbench,'root_dir',lambda:tmp_path)
    monkeypatch.setattr(ak,'stock_zh_index_daily',lambda **k:bars.iloc[:-1])
    monkeypatch.setattr(ak,'stock_zh_index_daily_tx',lambda **k:bars)
    benchmark=workbench.benchmark_metrics(date(2026,10,9))
    assert benchmark['data_date']=='2026-10-09' and '腾讯' in benchmark['source']
    assert benchmark['return_20d']==pytest.approx((closes[-1]/closes[-21]-1)*100)
    cached,source=workbench.benchmark_history(date(2026,10,9))
    assert 'volume' not in cached and source==benchmark['source']


def test_daily_cache_counts_attempts_and_honors_budget(tmp_path,monkeypatch):
    df=frame(monkeypatch);day=df.date.iloc[-1].date();calls=[];reservations=[]
    monkeypatch.setattr(workbench,'root_dir',lambda:tmp_path)
    def fetch(code,**kwargs):
        calls.append(kwargs['source'])
        if kwargs['source']=='bad':raise ValueError('unit source unavailable')
        return df
    monkeypatch.setattr(workbench,'fetch_daily_history',fetch)
    raw,hit=workbench._load_daily('600519',day,['bad','good'],lambda:reservations.append('600519'))
    assert not hit and len(raw)==90 and calls==['bad','good'] and reservations==['600519']
    raw,hit=workbench._load_daily('600519',day,['bad','good'],lambda:pytest.fail('Valid cache must not reserve another request'))
    assert hit and calls==['bad','good']
    with pytest.raises(ValueError,match='budget'):
        workbench._load_daily('000001',day,['good'],lambda:(_ for _ in ()).throw(ValueError('budget reached')))
    assert calls==['bad','good']
