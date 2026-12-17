"""Explicit, confirmed price rules backed by the existing alert engine and source field."""
from datetime import datetime, timezone
from threading import RLock
import math
import re

from sqlalchemy import select
from src.storage import AlertRuleRecord, AlertTriggerRecord
from src.services.decision_signal_service import DecisionSignalService

_CREATE_LOCK = RLock()


def effective_status(signal, now=None):
    status = signal.get('status', 'unknown')
    if status == 'active' and signal.get('expires_at'):
        try:
            expiry = datetime.fromisoformat(signal['expires_at'].replace('Z', '+00:00'))
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            if expiry <= (now or datetime.now(timezone.utc)):
                return 'expired'
        except (ValueError, TypeError):
            return 'unknown'
    return status


def association(row, db):
    match = re.fullmatch(r'signal:(\d+)', row.source or '')
    if not match:
        return {}
    signal_id = int(match[1])
    try:
        signal = DecisionSignalService(db_manager=db).get_signal(signal_id)
        status = effective_status(signal)
    except ValueError:
        status = 'missing'
    with db.get_session() as session:
        last = session.execute(select(AlertTriggerRecord).where(AlertTriggerRecord.rule_id == row.id)
                               .order_by(AlertTriggerRecord.triggered_at.desc(), AlertTriggerRecord.id.desc()).limit(1)).scalar_one_or_none()
    return dict(linked_signal_id=signal_id, linked_signal_status=status,
                last_recorded_check_at=last.triggered_at.isoformat() if last and last.triggered_at else None)


def preview(signal_id, service):
    from src.services.alert_worker import AlertWorker
    from src.config import get_config
    signal = DecisionSignalService(db_manager=service.db).get_signal(signal_id)
    status = effective_status(signal)
    options = []
    for key, label, direction in (('stop_loss', '止损价格下破观察', 'below'),
                                  ('target_price', '目标价格上破观察', 'above')):
        price = signal.get(key)
        if isinstance(price, (int, float)) and not isinstance(price, bool) and math.isfinite(price) and price > 0:
            options.append(dict(field=key, label=label, price=price, direction=direction))
    rules = service.list_rules(source=f'signal:{signal_id}', page_size=100)
    return dict(signal_id=signal_id, stock_code=signal['stock_code'], market=signal['market'],
                signal_status=status, expires_at=signal.get('expires_at'), options=options,
                manual_observation=signal.get('watch_conditions'), rules=rules['items'],
                rules_total=rules['total'], monitor=AlertWorker.runtime_status(get_config()),
                warning='仅转换固定价格条件；文字条件不自动执行。请核对币种、实时原始价格口径及建议有效期。')


def create(signal_id, payload, service):
    from src.services.alert_service import AlertServiceError
    if payload.get('confirmed') is not True:
        raise AlertServiceError('请检查条件并明确确认后保存')
    signal = DecisionSignalService(db_manager=service.db).get_signal(signal_id)
    if effective_status(signal) != 'active':
        raise AlertServiceError('建议已过期、失效或状态未知，不能直接转为新告警；已有规则不受影响')
    data = preview(signal_id, service)
    if not any(option['field'] == payload.get('field') for option in data['options']):
        raise AlertServiceError('建议未提供可转换的明确价格字段，请作为人工观察事项')
    fields = service._normalize_rule_payload(dict(
        name=payload.get('name'), target_scope='single_symbol', target=signal['stock_code'],
        alert_type='price_cross', parameters=dict(price=payload['price'], direction=payload['direction']),
        severity='warning', enabled=payload.get('enabled', True)), source=f'signal:{signal_id}')
    # No automatic enable/delete/update of an existing rule. Repeated confirmation
    # in this process returns the same persisted semantic rule, even if disabled.
    with _CREATE_LOCK:
        with service.db.get_session() as session:
            existing = session.execute(select(AlertRuleRecord).where(
                AlertRuleRecord.source == fields['source'], AlertRuleRecord.target == fields['target'],
                AlertRuleRecord.alert_type == 'price_cross', AlertRuleRecord.parameters == fields['parameters']
            ).order_by(AlertRuleRecord.id).limit(1)).scalar_one_or_none()
        if existing:
            return dict(created=False, rule=service._serialize_rule(existing))
        return dict(created=True, rule=service._serialize_rule(service.repo.create_rule(fields)))
