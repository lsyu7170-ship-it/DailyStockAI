"""Algorithm fixtures are synthetic unit inputs, never served as market data."""
import copy
import json
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.services import strength_radar as radar
from src.core.trading_calendar import get_trading_dates


@pytest.fixture
def history():
    sessions = get_trading_dates('cn', '2026-01-01', '2026-10-08')[-100:]
    close = np.linspace(10, 15, len(sessions))
    df = pd.DataFrame({'date': sessions, 'open': close, 'high': close+.02,
                       'low': close-.02, 'close': close, 'volume': 300000.0})
    df.attrs.update(adjustment='qfq', daily_source='tencent')
    return df, sessions, sessions[-1].date()


def features(history, settings=None):
    df, sessions, cutoff = history
    return radar.extract_features(df, {'code':'000001','name':'测试股票','industry':'测试行业'},
                                  cutoff, sessions, settings or radar.RadarSettings())


def test_ma_returns_and_volume_contract(history):
    df, _, _ = history
    f = features(history)['features']
    assert f['ma60'] == pytest.approx(df.close.tail(60).mean())
    assert f['return_5d'] == pytest.approx((df.close.iloc[-1]/df.close.iloc[-6]-1)*100)
    assert f['return_20d'] == pytest.approx((df.close.iloc[-1]/df.close.iloc[-21]-1)*100)
    assert f['average_amount_20d'] == pytest.approx((df.close*df.volume*100).tail(20).mean())
    df.attrs['volume_unit'] = 'shares'
    df.volume *= 100
    assert features(history)['features']['average_amount_20d'] == pytest.approx(f['average_amount_20d'])


def test_future_bar_does_not_change_frozen_metrics(history):
    df,sessions,cutoff = history
    before = features(history)
    extra = df.iloc[-1:].copy(); extra.date = pd.Timestamp('2026-10-09'); extra.close = 999
    after = pd.concat([df,extra],ignore_index=True); after.attrs.update(df.attrs)
    assert features((after,sessions,cutoff)) == before


@pytest.mark.parametrize('change,reason',[
    ('unadjusted','unverified_adjustment'),('short','insufficient_history'),
    ('gap','recent_session_gap'),('zero','suspended_or_stale'),('illiquid','low_liquidity')])
def test_invalid_candidates_excluded(history,change,reason):
    df,sessions,cutoff = history
    if change == 'unadjusted': df.attrs['adjustment']='none'
    if change == 'short': df=df.tail(60).copy()
    if change == 'gap': df=df.drop(df.index[-4]).copy()
    if change == 'zero': df.loc[df.index[-1],'volume']=0
    if change == 'illiquid': df.volume=1
    with pytest.raises(ValueError,match=reason): features((df,sessions,cutoff))


def test_breakout_and_st_risk(history):
    df,sessions,cutoff=history
    df.loc[df.index[-1],['open','high','low','close','volume']]=[17,17.1,16.9,17,600000]
    row=radar.extract_features(df,{'code':'000001','name':'*ST测试'},cutoff,sessions,radar.RadarSettings())
    assert '多头排列' in row['patterns'] and '放量突破' in row['patterns']
    assert 'ST风险' in row['risk_flags'] and '异常波动' in row['risk_flags']


def test_low_volume_pullback(history):
    df,_,_=history
    df.loc[df.index[-1],['open','high','low','close','volume']]=[14.7,14.72,14.68,14.7,150000]
    assert '缩量回踩' in features(history)['patterns']


def candidate(history,code='000001'):
    row=features(history);row['code']=code
    return radar.rank_candidates([row])['top20'][0]


def test_rank_top100_selection_and_explainable_scores(history):
    rows=[]
    for i in range(150):
        row=features(history);row['code']=f'{i:06d}'
        row['features']['return_20d']=float(i)
        if i%2:row['patterns']=['缩量回踩']
        rows.append(row)
    result=radar.rank_candidates(rows)
    assert len(result['top100'])==100 and len(result['top20'])==20
    assert len(result['trend'])==10 and len(result['pullback'])==10
    assert result['benchmark']['return_20d']==74.5
    assert len({r['code'] for r in result['top20']})==20
    for r in result['top20']:
        assert r['score']==pytest.approx(max(0,sum(s['points'] for s in r['score_breakdown'])),abs=.03)


@pytest.fixture
def isolated(tmp_path,monkeypatch):
    monkeypatch.setattr(radar,'root_dir',lambda:tmp_path)
    monkeypatch.setattr(radar,'_ACTIVE',False)
    return tmp_path


def run_value(rows):
    return {'run_id':'unit-test','status':'researching','top20':rows,
            'ai':{'requests':0,'known_tokens':0,'unknown_usage_requests':0,'reserved_tokens':0,
                  'cache_hits':0,'results':[],'cost_cny':0}}


def response(valid=True,usage=True):
    text=json.dumps({k:'测试说明' for k in ['trend','reasons','support','resistance','risks','invalidation']}) if valid else 'invalid'
    return SimpleNamespace(text=text,model='ollama_chat/unit',backend='litellm',
                           usage={'usage_available':usage,'total_tokens':100} if usage else {})


def test_research_request_limit_and_cache(isolated,history):
    rows=[candidate(history,f'00000{i}') for i in range(1,4)]
    value=run_value(rows);config=SimpleNamespace(litellm_model='ollama_chat/unit')
    settings=radar.RadarSettings(request_limit=2)
    with patch.object(radar,'generate_research',return_value=response()) as generate:
        radar._research(value,config,settings,3)
        assert generate.call_count==2 and value['ai']['requests']==2
        assert value['ai']['known_tokens']==200
        radar._research(value,config,settings,3)
        assert generate.call_count==2 and value['ai']['cache_hits']==2
        assert value['ai']['stop_reason']


def test_budget_stops_before_dispatch(isolated,history):
    value=run_value([candidate(history)]);config=SimpleNamespace(litellm_model='ollama_chat/unit')
    with patch.object(radar,'generate_research') as generate:
        radar._research(value,config,radar.RadarSettings(token_budget=1),1)
        generate.assert_not_called()
        assert value['ai']['requests']==0


def test_failed_json_still_counts_known_usage(isolated,history):
    value=run_value([candidate(history)]);config=SimpleNamespace(litellm_model='ollama_chat/unit')
    with patch.object(radar,'generate_research',return_value=response(valid=False)):
        radar._research(value,config,radar.RadarSettings(),1)
    assert value['ai']['requests']==1 and value['ai']['known_tokens']==100
    assert value['ai']['unknown_usage_requests']==0 and value['ai']['errors']


def test_missing_usage_is_unknown_not_zero(isolated,history):
    value=run_value([candidate(history)]);config=SimpleNamespace(litellm_model='ollama_chat/unit')
    with patch.object(radar,'generate_research',return_value=response(usage=False)):
        radar._research(value,config,radar.RadarSettings(),1)
    assert value['ai']['unknown_usage_requests']==1
    assert value['ai']['results'][0]['usage_tokens'] is None


def test_cache_threshold_and_data_date(history):
    old=candidate(history);new=copy.deepcopy(old);new['data_date']='2026-10-09'
    assert not radar.significant_change(old,new,.03)
    new['features']['price']*=1.04
    assert radar.significant_change(old,new,.03)
    new=copy.deepcopy(old);new['risk_flags'].append('ST风险')
    assert radar.significant_change(old,new,.03)


def test_prompt_has_compact_evidence_and_no_history(history):
    prompt=radar.research_prompt(candidate(history))
    assert '历史收盘数据' in prompt and '不得编造' in prompt
    assert '2026-10-08' in prompt and 'tencent' in prompt
    assert 'history' not in prompt and len(prompt)<5000


def test_routes_conflict_and_selection_guard(isolated):
    from api.v1.endpoints.radar import router
    app=FastAPI();app.include_router(router,prefix='/radar')
    client=TestClient(app)
    with patch.object(radar,'start_scan',side_effect=ValueError('running')):
        assert client.post('/radar/scan').status_code==409
    assert client.post('/radar/research',json={'count':21}).status_code==422
    assert client.post('/radar/research',json={'code':'../../x'}).status_code==422
    assert client.get('/radar').json()['status']=='idle'


def test_reject_cloud_routes(monkeypatch):
    cfg=SimpleNamespace(agent_litellm_model='cloud',litellm_model='cloud',llm_model_list=[
        {'model_name':'cloud','litellm_params':{'model':'openai/cloud','api_base':'https://example.com'}}])
    monkeypatch.setattr(radar,'get_config',lambda:cfg)
    with pytest.raises(ValueError,match='收费云端'):radar.local_ai_config()
