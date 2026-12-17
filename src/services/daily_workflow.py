"""Read-only daily work queue: no quote refresh, rule evaluation, LLM or ledger writes."""
from collections import defaultdict
from datetime import datetime, timezone
import json
import logging
from urllib.parse import urlencode

from sqlalchemy import select
from data_provider.base import canonical_stock_code
from src.config import get_config
from src.core.trading_calendar import get_market_now
from src.storage import AnalysisHistory, AlertTriggerRecord, DecisionSignalRecord, DatabaseManager
from src.services.decision_signal_data_quality import normalize_decision_signal_data_quality
from src.services.decision_signal_service import DecisionSignalService
from src.services.decision_signal_alerts import effective_status
from src.services.portfolio_service import PortfolioService
from src.services.portfolio_risk_service import PortfolioRiskService
from src.services.alert_worker import AlertWorker

logger = logging.getLogger(__name__)


def obj(value):
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value or '{}')
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


def signal_quality(signal):
    raw = obj(signal.get('data_quality_summary'))
    quote, bars = obj(raw.get('quote')), obj(raw.get('daily_bars'))
    as_of = quote.get('provider_timestamp') or quote.get('data_timestamp') or quote.get('price_date')
    basis = 'realtime' if as_of else 'unknown'
    if not as_of:
        as_of = bars.get('latest_date') or bars.get('data_date') or raw.get('data_date')
        basis = 'close' if as_of else 'unknown'
    level = normalize_decision_signal_data_quality(raw)
    stale = quote.get('stale', bars.get('stale'))
    state = ('stale' if stale is True else 'missing' if level == 'poor' else
             'partial' if level == 'low' else 'unknown' if not as_of or level == 'unknown' else 'available')
    return dict(state=state, as_of=as_of, source=quote.get('source') or bars.get('source') or raw.get('source'),
                basis=basis, stale=stale, impact='仅依据已保存建议；不能把报告生成或请求时间当作行情时间',
                diagnostics=raw)


def comparable(left, right):
    """Only same identity, known profile, horizon, phase and explicit data window."""
    keys = ('market', 'decision_profile', 'horizon', 'market_phase')
    if any(not left.get(k) or left.get(k) == 'unknown' or left.get(k) != right.get(k) for k in keys):
        return False
    if canonical_stock_code(left['stock_code']) != canonical_stock_code(right['stock_code']):
        return False
    dates = [signal_quality(s)['as_of'] for s in (left, right)]
    if not all(isinstance(d, str) for d in dates):
        return False
    try:
        d1, d2 = [datetime.fromisoformat(d[:10]).date() for d in dates]
    except ValueError:
        return False
    # Conservative window: no swing/long comparison without identical data date.
    window = {'intraday': 0, '1d': 0, '3d': 3, '5d': 5, '10d': 10}.get(left['horizon'], 0)
    return abs((d1 - d2).days) <= window


def signal_link(signal):
    return '/decision-signals?' + urlencode(dict(signalId=signal['id'], stockCode=signal['stock_code']))


def build_queue(signals, snapshot, triggers, reports, watchlist, monitor, now, config):
    items = []
    def add(key, category, title, reason, quality, links, unknown=False):
        items.append(dict(id=key, category=category, title=title, reason=reason,
                          quality=quality, links=links, unknown=unknown))
    portfolio_links = [dict(label='查看持仓', href='/portfolio')]
    fresh_accounts = []
    position_quality = {}
    for account in snapshot.get('accounts', []):
        valid = []
        for pos in account.get('positions', []):
            code = pos.get('symbol', '')
            quality = dict(state='missing' if not pos.get('price_available') else 'stale' if pos.get('price_stale')
                           else 'unknown' if not pos.get('price_date') else 'available',
                           as_of=pos.get('price_date'), source=pos.get('price_provider') or pos.get('price_source'),
                           basis='realtime' if pos.get('price_source') == 'realtime_quote' else 'close',
                           impact='用于持仓估值；过期或缺失价格不能确认当前止损触发',
                           diagnostics=dict(refresh_status=pos.get('price_refresh_status'), error=pos.get('price_refresh_error')))
            position_quality[(account.get('account_id'), code)] = quality
            if quality['state'] != 'available':
                add(f'price:{account.get("account_id")}:{code}', 'update', f'{code} 持仓价格待核对',
                    '价格过期或缺少可验证日期，当前风险是否触发未知，请主动刷新持仓', quality, portfolio_links, True)
            else:
                valid.append(pos)
        fresh_accounts.append({**account, 'positions': valid})
        if account.get('total_cash', 0) < 0:
            add(f'cash:{account.get("account_id")}', 'attention', '账户现金口径需核对',
                '现金按已录入流水从0重放，负现金可能涉及缺少期初资金；不会自动补录',
                dict(state='partial', as_of=None, source='持仓账本', basis='ledger', impact='资金完整性未确认'),
                [dict(label='核对及人工补录', href='/portfolio#portfolio-cash-entry')], True)
    thresholds = dict(stop_loss_alert_pct=float(config.portfolio_risk_stop_loss_alert_pct),
                      stop_loss_near_ratio=float(config.portfolio_risk_stop_loss_near_ratio))
    stops = PortfolioRiskService._build_stop_loss({**snapshot, 'accounts': fresh_accounts}, thresholds)
    for row in stops['items']:
        add(f'stop:{row["account_id"]}:{row["symbol"]}', 'action' if row['is_triggered'] else 'attention',
            f'{row["symbol"]} 持仓亏损风险', f'较成本回撤{row["loss_pct"]:.2f}%，接近阈值{row["near_threshold_pct"]:.2f}%；请核对，不自动交易',
            position_quality[(row['account_id'], row['symbol'])], portfolio_links)
    grouped = defaultdict(list)
    for signal in signals:
        identity = (signal['market'], canonical_stock_code(signal['stock_code']), signal.get('decision_profile'),
                    signal.get('horizon'), signal.get('market_phase'))
        grouped[identity].append(signal)
    for group in grouped.values():
        latest = group[0]
        links = [dict(label='查看建议', href=signal_link(latest))]
        if latest.get('source_report_id'):
            links.append(dict(label='查看关联报告', href=f'/?reportId={latest["source_report_id"]}'))
        status = effective_status(latest, now)
        quality = signal_quality(latest)
        if status != 'active':
            add(f'signal-expiry:{latest["id"]}', 'update', f'{latest["stock_code"]} 建议需复核',
                '建议已过期、失效或非活动；关联用户告警不会自动删除，请核对', quality, links, status == 'unknown')
        elif latest.get('watch_conditions'):
            add(f'watch:{latest["id"]}', 'attention', f'{latest["stock_code"]} 人工观察事项',
                '存在文字观察条件；未执行文字推断，是否触发未知，请查看建议或配置明确价格告警', quality, links, True)
        if len(group) >= 2:
            previous = group[1]
            if comparable(latest, previous) and effective_status(latest, now) == 'active':
                if latest['action'] != previous['action']:
                    positive, negative = {'buy', 'add'}, {'reduce', 'sell', 'avoid'}
                    opposite = (latest['action'] in positive and previous['action'] in negative or
                                latest['action'] in negative and previous['action'] in positive)
                    add(f'change:{latest["id"]}', 'action' if opposite else 'attention',
                        f'{latest["stock_code"]} 同风格建议变化',
                        '同股票、同决策风格、同周期和阶段的已保存建议方向改变；相反观点需人工比较' if opposite
                        else '同股票、同决策风格、同周期和阶段的已保存建议行动改变', quality,
                        links + [dict(label='查看前次建议', href=signal_link(previous))])
            else:
                add(f'compare-unknown:{latest["id"]}', 'attention', f'{latest["stock_code"]} 观点可比性未知',
                    '缺少可比较日期、风格或周期，不进行相反观点比较', quality, links, True)
    for trigger in triggers:
        quality = dict(state='available' if trigger.get('data_timestamp') and trigger.get('status') == 'triggered' else 'unknown',
                       as_of=trigger.get('data_timestamp'), source=trigger.get('data_source'), basis='observed',
                       impact='这是已记录检查，不代表此刻仍满足条件；没有记录不等于未触发')
        add(f'alert:{trigger["id"]}', 'action' if trigger['status'] == 'triggered' else 'update',
            f'{trigger["target"]} 告警记录', trigger.get('reason') or '检查数据不足，触发状态未知', quality,
            [dict(label='查看告警记录', href='/alerts')], trigger['status'] != 'triggered')
    report_map = {canonical_stock_code(row['code']): row for row in reversed(reports)}
    for code in watchlist:
        report = report_map.get(canonical_stock_code(code))
        if not report or report['created_at'][:10] < get_market_now('cn').date().isoformat():
            add(f'report:{code}', 'update', f'{code} 报告待更新',
                f'已有报告生成于{report["created_at"]}，尚无今日报告；行情日期另行核对' if report else '当前读取范围内没有报告，更早历史及行情质量未知',
                dict(state='unknown', as_of=None, source='分析历史', basis='report', impact='报告生成时间不代表行情新鲜度'),
                [dict(label='查看已有报告', href=f'/?reportId={report["id"]}')] if report
                else [dict(label='打开选股与分析入口', href='/screening')], True)
    if monitor['state'] in ('unknown', 'disabled'):
        add('monitor', 'update', '观察条件监控状态需确认', monitor['message'],
            dict(state='unknown', as_of=None, source='告警运行状态', basis='monitor', impact='不能由无触发记录推断条件未满足'),
            [dict(label='查看告警', href='/alerts'), dict(label='检查监控设置', href='/settings')], True)
    rank = {'action': 0, 'attention': 1, 'update': 2}
    items.sort(key=lambda item: (rank[item['category']], item['id']))
    return items


class DailyWorkflowService:
    def __init__(self, db=None):
        self.db = db or DatabaseManager.get_instance()

    def get(self):
        config = get_config()
        now = datetime.now(timezone.utc)
        signals_service = DecisionSignalService(db_manager=self.db)
        diagnostics, signals, snapshot, triggers, reports = [], [], {}, [], []
        try:
            with self.db.get_session() as session:
                rows = session.execute(select(DecisionSignalRecord).where(DecisionSignalRecord.created_at <= now.replace(tzinfo=None))
                                       .order_by(DecisionSignalRecord.created_at.desc(), DecisionSignalRecord.id.desc()).limit(501)).scalars().all()
                signals = [signals_service._serialize(row) for row in rows[:500]]
                if len(rows) > 500:
                    diagnostics.append('建议仅覆盖最新500条，不保证完整历史变化')
        except Exception:
            logger.exception('Daily workflow signal read failed')
            diagnostics.append('建议读取失败，变化状态未知')
        try:
            portfolio = PortfolioService(repo=signals_service.portfolio_repo)
            snapshot = portfolio.get_portfolio_snapshot(include_realtime=False, read_only=True)
        except Exception:
            logger.exception('Daily workflow portfolio read failed')
            diagnostics.append('持仓读取失败，风险状态未知')
        try:
            with self.db.get_session() as session:
                market_now = get_market_now('cn').replace(tzinfo=None)
                records = session.execute(select(AlertTriggerRecord).where(AlertTriggerRecord.triggered_at <= market_now,
                                          AlertTriggerRecord.triggered_at >= market_now.replace(hour=0, minute=0, second=0, microsecond=0))
                                          .order_by(AlertTriggerRecord.triggered_at.desc(), AlertTriggerRecord.id.desc()).limit(20)).scalars().all()
                triggers = [dict(id=r.id, target=r.target, status=r.status, reason=r.reason,
                                 data_timestamp=r.data_timestamp.isoformat() if r.data_timestamp else None,
                                 data_source=r.data_source) for r in records]
                history = session.execute(select(AnalysisHistory).order_by(AnalysisHistory.created_at.desc(), AnalysisHistory.id.desc()).limit(500)).scalars().all()
                reports = [dict(id=r.id, code=r.code, created_at=r.created_at.isoformat()) for r in history if r.created_at]
        except Exception:
            logger.exception('Daily workflow history read failed')
            diagnostics.append('告警或报告历史读取失败，触发与报告更新状态未知')
        monitor = AlertWorker.runtime_status(config)
        items = build_queue(signals, snapshot, triggers, reports, config.stock_list, monitor, now, config)
        for index, message in enumerate(diagnostics):
            items.append(dict(id=f'unknown:{index}', category='update', title='数据覆盖需确认', reason=message, unknown=True,
                              quality=dict(state='unknown', as_of=None, source=None, basis='unknown', impact='不能视为正常或未触发'),
                              links=[dict(label='数据中心', href='/data')]))
        return dict(items=items[:100], total=len(items), truncated=len(items)>100, read_at=now.isoformat(),
                    signal_count=len(signals), monitor=monitor, diagnostics=diagnostics,
                    scope='已保存建议、今日最多20条告警记录、最近500条报告、自选股和只读持仓；无LLM或实时条件试算')
