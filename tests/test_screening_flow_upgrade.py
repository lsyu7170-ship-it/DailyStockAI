"""Regression fixtures are isolated from real market/portfolio data."""
import json
from datetime import date,timedelta
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from src.services.screening import workbench,workbench_ai
from src.services.screening.workbench_evidence import detail,explain
from src.services import portfolio_service as portfolio


def test_detail_uses_frozen_filters_not_current_settings(tmp_path,monkeypatch):
    monkeypatch.setattr(workbench,'root_dir',lambda:tmp_path)
    task='e'*32
    row={'code':'600519','board':'sh_main','board_label':'沪市主板','ma5':10,'ma10':9,'signals':{'ma5_gt_ma10':True}}
    frozen={'boards':['sh_main'],'conditions':['ma5_gt_ma10'],'price_max':20}
    workbench.write(tmp_path/'runs'/(task+'.json'),{'rows':[row],'filters':frozen,'read_at':'2026-10-09'})
    workbench.write(tmp_path/'settings.json',{'filters':{'price_max':1}})
    before=(tmp_path/'runs'/(task+'.json')).read_bytes()
    result=detail(task,'600519')
    assert result['filters']['price_max']==20
    assert any(e['condition']=='MA5 > MA10' and e['actual']=='10.0000 / 9.0000' and e['satisfied'] for e in result['evidence'])
    assert before==(tmp_path/'runs'/(task+'.json')).read_bytes()
    with pytest.raises(ValueError):detail(task,'688001')
    with pytest.raises(ValueError):detail('../escape','600519')


def test_missing_actual_evidence_is_not_invented():
    rows=explain({'signals':{'ma20_up':True},'ma20':10},{'conditions':['ma20_up']})
    assert any('数据缺失' in str(r['actual']) for r in rows)


def test_missing_json_is_user_error_not_validation_none():
    with pytest.raises(ValueError,match='完整可解析'):workbench_ai.parse('not JSON',['600519'])
    with pytest.raises(ValueError):workbench_ai.parse('{"ranked":null}',['600519'])
    good='```json\n'+json.dumps({'ranked':[{'code':'600519','score':60,'reason':'中文依据'}]})+'\n```'
    assert workbench_ai.parse(good,['600519']).ranked[0].score==60


def test_legacy_validation_errors_are_not_public(tmp_path,monkeypatch):
    monkeypatch.setattr(workbench,'root_dir',lambda:tmp_path)
    task='f'*32
    workbench.write(tmp_path/'runs'/(task+'.json'),{'rows':[],'ai_ranking':{'ranked':False,'status':'failed','errors':['ValidationError https://errors.pydantic.dev input_value=None']}})
    returned=workbench.result(task)
    assert 'pydantic.dev' not in json.dumps(returned)
    assert 'ValidationError' not in json.dumps(returned)


def test_ai_manual_retry_still_bounded_and_sanitized(tmp_path,monkeypatch):
    monkeypatch.setattr(workbench,'root_dir',lambda:tmp_path)
    task='d'*32
    saved={'boards':{'overall':[{'code':'600519'}]},'ai_ranking':{'requests':2,'known_tokens':0,'unknown_usage_requests':0}}
    workbench.write(tmp_path/'runs'/(task+'.json'),saved)
    monkeypatch.setattr(workbench_ai,'generate_research',lambda *a:SimpleNamespace(text='broken',usage={'total_tokens':50},model='unit-test'))
    result=workbench_ai.research(task,SimpleNamespace(litellm_model='ollama_chat/fixture'))
    assert result['requests']==4 and not result['ranked']
    assert result['message']=='AI排序失败，当前使用因子排序。'
    assert all('pydantic' not in e and 'ValidationError' not in e for e in result['errors'])
    with pytest.raises(ValueError,match='4次上限'):workbench_ai.start(task)


def test_failed_price_refresh_keeps_old_raw_price_and_date(tmp_path,monkeypatch):
    today=date.today();cutoff=today-timedelta(days=1);old=cutoff-timedelta(days=1)
    repo=Mock();repo.get_latest_close_with_date.return_value=(123.4,old)
    service=portfolio.PortfolioService(repository=repo) if 'repository' in portfolio.PortfolioService.__init__.__code__.co_varnames else portfolio.PortfolioService(repo=repo)
    monkeypatch.setattr(portfolio,'get_config',lambda:SimpleNamespace(database_path=str(tmp_path/'test.db')))
    monkeypatch.setattr('src.core.trading_calendar.get_effective_trading_date',lambda *a,**k:cutoff)
    monkeypatch.setattr(portfolio,'_latest_unadjusted_close',lambda *a:(_ for _ in ()).throw(TimeoutError('fixture network failure')))
    result=service._resolve_position_price(symbol='600519',as_of_date=today,realtime_prices={'600519':(None,None)},include_realtime=True)
    assert result.price==123.4 and result.price_date==old
    assert result.refresh_status=='failed' and result.is_stale and result.refresh_error
    assert not (tmp_path/'portfolio_prices'/'600519.json').exists()
    reloaded=service._resolve_position_price(symbol='600519',as_of_date=today,include_realtime=False)
    assert reloaded.refresh_status=='failed' and reloaded.refresh_error==result.refresh_error
    historical=service._resolve_position_price(symbol='600519',as_of_date=old,include_realtime=False)
    assert historical.refresh_status=='not_requested' and historical.refresh_error is None
    repo.add_cash_ledger_in_session.assert_not_called()


def test_confirmed_close_survives_fast_reload_without_adjusted_overwrite(tmp_path,monkeypatch):
    today=date.today();cutoff=today-timedelta(days=1)
    repo=Mock();repo.get_latest_close_with_date.return_value=(120,cutoff-timedelta(days=1))
    service=portfolio.PortfolioService(repo=repo)
    monkeypatch.setattr(portfolio,'get_config',lambda:SimpleNamespace(database_path=str(tmp_path/'test.db')))
    monkeypatch.setattr('src.core.trading_calendar.get_effective_trading_date',lambda *a,**k:cutoff)
    monkeypatch.setattr(portfolio,'_latest_unadjusted_close',lambda *a:(125,cutoff,'fixture raw provider'))
    fresh=service._resolve_position_price(symbol='600519',as_of_date=today,realtime_prices={'600519':(None,None)},include_realtime=True)
    cached=service._resolve_position_price(symbol='600519',as_of_date=today,include_realtime=False)
    assert fresh.price==cached.price==125 and fresh.price_date==cached.price_date==cutoff
    assert not cached.is_stale and fresh.refresh_status=='succeeded'
    repo.db.save_daily_data.assert_not_called()


def test_etf_close_uses_existing_etf_provider_without_adjustment(monkeypatch):
    import pandas as pd
    calls=[]
    def fetch(fn,**kwargs):
        calls.append(kwargs)
        return pd.DataFrame([dict(date='2026-10-09',open=4,high=4.2,low=3.9,close=4.1,volume=100,amount=41000)])
    monkeypatch.setattr('data_provider.akshare_fetcher._akshare_call_with_timeout',fetch)
    portfolio._latest_unadjusted_close.cache_clear()
    price,stamp,source=portfolio._latest_unadjusted_close('510300',date(2026,10,9),0)
    assert calls[0]['adjust']=='' and calls[0]['symbol']=='510300'
    assert stamp==date(2026,10,9) and price==4.1 and 'ETF' in source
