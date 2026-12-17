"""Isolated fixtures only; no live quotes, models, financial records or rules."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from api.app import create_app
from src.config import Config
from src.storage import DatabaseManager, AlertRuleRecord, DecisionSignalRecord, PortfolioTrade, PortfolioCashLedger
from src.services.alert_service import AlertService
from src.services.decision_signal_service import DecisionSignalService
from src.services.decision_signal_alerts import effective_status
from src.services.daily_workflow import build_queue, comparable, signal_quality
from src.services.alert_worker import AlertWorker


def signal(**overrides):
    return dict(id=1, stock_code='600519', market='cn', decision_profile='balanced', horizon='5d',
                market_phase='postmarket', action='buy', status='active', expires_at=None,
                data_quality_summary={'level':'good','daily_bars':{'latest_date':'2026-10-09','source':'fixture'}},
                **overrides)


@pytest.mark.parametrize('field,value', [('stock_code','000001'),('market','hk'),('decision_profile','aggressive'),
                                       ('decision_profile',None),('horizon','10d'),('market_phase','intraday')])
def test_opposite_views_require_same_identity_profile_and_window(field,value):
    previous=signal();previous[field]=value
    assert not comparable(signal(),previous)


def test_missing_data_date_is_unknown_not_creation_freshness():
    item=signal();item['data_quality_summary']={'level':'good'};item['created_at']='2026-10-12T01:00:00Z'
    quality=signal_quality(item)
    assert quality['state']=='unknown' and quality['as_of'] is None
    assert not comparable(item,signal())


def test_intraday_different_data_days_not_comparable():
    a=signal();b=signal();a['horizon']=b['horizon']='intraday'
    b['data_quality_summary']['daily_bars']['latest_date']='2026-10-08'
    assert not comparable(a,b)


def test_missing_stale_price_cannot_trigger_stop_loss():
    config=SimpleNamespace(portfolio_risk_stop_loss_alert_pct=10,portfolio_risk_stop_loss_near_ratio=.8)
    snapshot={'accounts':[{'account_id':1,'positions':[{'symbol':'600519','avg_cost':100,'last_price':0,
               'price_available':False,'price_date':None,'price_stale':True}]}]}
    items=build_queue([],snapshot,[],[],[],{'state':'unknown','message':'未知'},datetime.now(timezone.utc),config)
    assert not any(row['id'].startswith('stop:') for row in items)
    assert next(row for row in items if row['id'].startswith('price:'))['unknown']


def test_expiry_checked_without_mutating_record():
    item=signal();item['expires_at']='2020-01-01T00:00:00Z'
    assert effective_status(item)=='expired' and item['status']=='active'


@pytest.fixture()
def api(tmp_path,monkeypatch):
    monkeypatch.setenv('DATABASE_PATH',str(tmp_path/'daily.db'))
    env=tmp_path/'.env';env.write_text('ADMIN_AUTH_ENABLED=false\nSTOCK_LIST=600519\n',encoding='utf-8')
    monkeypatch.setenv('ENV_FILE',str(env));monkeypatch.setenv('ADMIN_AUTH_ENABLED','false')
    Config.reset_instance();DatabaseManager.reset_instance()
    import src.auth as auth
    monkeypatch.setattr(auth,'_auth_enabled',False)
    client=TestClient(create_app(static_dir=tmp_path/'no-static'))
    db=DatabaseManager.get_instance()
    payload=dict(stock_code='600519',market='cn',source_type='manual',trigger_source='test-fixture',
                 action='hold',decision_profile='balanced',horizon='5d',market_phase='postmarket',
                 stop_loss=90,target_price=110,watch_conditions='缩量后站稳，人工观察',
                 expires_at=(datetime.now(timezone.utc)+timedelta(days=5)).isoformat())
    item=DecisionSignalService(db_manager=db).create_signal(payload)['item']
    try:
        yield client,db,item
    finally:
        if hasattr(client,'close'):
            client.close()
        DatabaseManager.reset_instance();Config.reset_instance()


def count(db,model):
    with db.get_session() as session:
        return session.scalar(select(func.count()).select_from(model))


def test_preview_and_daily_get_are_read_only_and_zero_llm(api,monkeypatch):
    client,db,item=api
    import litellm
    monkeypatch.setattr(litellm,'completion',lambda *a,**k:pytest.fail('LLM called on GET'))
    from src.services.portfolio_service import PortfolioService
    monkeypatch.setattr(PortfolioService,'_fetch_realtime_position_price',lambda *a,**k:pytest.fail('Live price refresh on GET'))
    before=[count(db,m) for m in (AlertRuleRecord,DecisionSignalRecord,PortfolioTrade,PortfolioCashLedger)]
    response=client.get(f'/api/v1/alerts/from-signal/{item["id"]}')
    assert response.status_code==200 and [o['direction'] for o in response.json()['options']]==['below','above']
    assert response.json()['manual_observation']=='缩量后站稳，人工观察'
    response=client.get('/api/v1/daily-workflow')
    assert response.status_code==200 and response.json()['monitor']['state'] in ('unknown','disabled','recent_check')
    assert [count(db,m) for m in (AlertRuleRecord,DecisionSignalRecord,PortfolioTrade,PortfolioCashLedger)]==before


def test_confirmed_price_rule_idempotent_and_real_engine_compatible(api):
    client,db,item=api;url=f'/api/v1/alerts/from-signal/{item["id"]}'
    payload=dict(confirmed=True,field='stop_loss',price=90,direction='below',enabled=False)
    rejected=client.post(url,json={**payload,'confirmed':False})
    assert rejected.status_code==422 and count(db,AlertRuleRecord)==0
    first=client.post(url,json=payload);second=client.post(url,json={**payload,'enabled':True})
    assert first.status_code==200 and first.json()['created']
    assert second.status_code==200 and not second.json()['created']
    assert first.json()['rule']['id']==second.json()['rule']['id'] and count(db,AlertRuleRecord)==1
    assert not second.json()['rule']['enabled']
    service=AlertService(db_manager=db);row=service.repo.get_rule(first.json()['rule']['id'])
    runtime=service.build_runtime_payloads(row)[0].rule
    assert runtime.price==90 and runtime.direction=='below' and runtime.stock_code=='600519'
    assert first.json()['rule']['linked_signal_id']==item['id']


def test_invalidated_advice_keeps_user_rule_and_blocks_new_creation(api):
    client,db,item=api;url=f'/api/v1/alerts/from-signal/{item["id"]}'
    payload=dict(confirmed=True,field='target_price',price=110,direction='above',enabled=True)
    assert client.post(url,json=payload).status_code==200
    with db.get_session() as session:
        session.get(DecisionSignalRecord,item['id']).status='invalidated';session.commit()
    assert client.post(url,json=payload).status_code==400
    rule=client.get('/api/v1/alerts/rules').json()['items'][0]
    assert rule['enabled'] and rule['linked_signal_status']=='invalidated' and count(db,AlertRuleRecord)==1


def test_unstructured_conditions_are_never_converted(api):
    client,db,item=api
    with db.get_session() as session:
        row=session.get(DecisionSignalRecord,item['id']);row.stop_loss=None;row.target_price=None;session.commit()
    url=f'/api/v1/alerts/from-signal/{item["id"]}'
    assert client.get(url).json()['options']==[]
    assert client.post(url,json=dict(confirmed=True,field='stop_loss',price=90,direction='below')).status_code==400
    assert count(db,AlertRuleRecord)==0


def test_monitor_configuration_is_not_runtime_evidence(monkeypatch):
    from src.services import alert_worker
    monkeypatch.setattr(alert_worker,'_RUNTIME_STATE',{})
    assert AlertWorker.runtime_status(SimpleNamespace(agent_event_monitor_enabled=True))['state']=='unknown'
    assert AlertWorker.runtime_status(SimpleNamespace(agent_event_monitor_enabled=False))['state']=='disabled'
