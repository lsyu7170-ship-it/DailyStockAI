"""Deterministic A-share radar. Data providers remain owned by screening."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from datetime import timedelta
import copy
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import threading
import uuid
from urllib.parse import urlsplit

import numpy as np
import pandas as pd

from data_provider.chart_history import normalize_chart_daily
from src.config import get_config
from src.core.trading_calendar import get_effective_trading_date, get_market_now, get_trading_dates
from src.services.screening.config import Config as ScreeningConfig
from src.services.screening.daily import fetch_daily_history
from src.services.screening.snapshot import fetch_snapshot_with_fallback
from src.services.screening.industry import enrich_industry_concepts

logger = logging.getLogger(__name__)
VERSION = 'radar-v1'
_LOCK = threading.RLock()
_ACTIVE = False


@dataclass(frozen=True)
class RadarSettings:
    workers: int = 4
    minimum_amount: float = 20_000_000
    ai_count: int = 10
    request_limit: int = 10
    token_budget: int = 40_000
    output_tokens: int = 1000
    change_threshold: float = .03

    @classmethod
    def from_env(cls):
        return cls(workers=max(1, min(8, int(os.getenv('RADAR_WORKERS', '4')))),
                   minimum_amount=max(0, float(os.getenv('RADAR_MIN_AVG_AMOUNT', '20000000'))),
                   ai_count=max(0, min(20, int(os.getenv('RADAR_AI_COUNT', '10')))),
                   request_limit=max(0, min(20, int(os.getenv('RADAR_AI_REQUEST_LIMIT', '10')))),
                   token_budget=max(0, int(os.getenv('RADAR_AI_TOKEN_BUDGET', '40000'))),
                   output_tokens=max(300, min(2000, int(os.getenv('RADAR_AI_OUTPUT_TOKENS', '1000')))),
                   change_threshold=max(.001, float(os.getenv('RADAR_AI_CHANGE_THRESHOLD', '.03'))))


def root_dir():
    return Path(os.getenv('RADAR_DATA_DIR') or (Path(get_config().database_path).parent / 'radar'))


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    temp.replace(path)


def _read(path, default=None):
    if not path.exists():
        return copy.deepcopy(default)
    return json.loads(path.read_text(encoding='utf-8'))


def state():
    with _LOCK:
        value = _read(root_dir() / 'latest.json', {'status': 'idle'})
        if not _ACTIVE and value.get('status') in ('scanning', 'researching'):
            value['status'] = 'interrupted'
            value['message'] = '服务曾中断，可重新扫描；已获取的日线指标缓存保留。'
        value['settings'] = RadarSettings.from_env().__dict__
        return value


def _update(value):
    with _LOCK:
        _write(root_dir() / 'latest.json', value)


def extract_features(raw, row, cutoff, sessions, settings):
    """Only completed, contiguous sessions; Tencent volume is lots, not shares."""
    code = str(row['code'])
    if raw.attrs.get('adjustment') != 'qfq':
        raise ValueError('unverified_adjustment')
    multiplier = 1 if raw.attrs.get('volume_unit') == 'shares' else 100
    df = normalize_chart_daily(raw, str(sessions[0].date()), cutoff.isoformat(), volume_multiplier=multiplier)
    if len(df) < 61:
        raise ValueError('insufficient_history')
    if df.date.iloc[-1].date() != cutoff or float(df.volume.iloc[-1]) <= 0:
        raise ValueError('suspended_or_stale')
    if list(df.date.tail(61)) != list(sessions[-61:]):
        raise ValueError('recent_session_gap')
    c, v = df.close, df.volume
    last = float(c.iloc[-1])
    mas = {f'ma{n}': float(c.tail(n).mean()) for n in (5, 10, 20, 60)}
    prior_volume = float(v.iloc[-21:-1].mean())
    if prior_volume <= 0:
        raise ValueError('zero_volume')
    # Tencent may omit turnover. This is an explicitly estimated liquidity proxy.
    amounts = df.amount.tail(20)
    estimated = bool(amounts.isna().any())
    avg_amount = float((df.close * df.volume).tail(20).mean()) if estimated else float(amounts.mean())
    if avg_amount < settings.minimum_amount:
        raise ValueError('low_liquidity')
    previous_high = float(df.high.iloc[-21:-1].max())
    volume_ratio = float(v.iloc[-1]) / prior_volume
    bullish = mas['ma5'] > mas['ma10'] > mas['ma20'] > mas['ma60']
    slope = (mas['ma20'] / float(c.iloc[-25:-5].mean()) - 1) * 100
    breakout = last > previous_high and volume_ratio >= 1.5 and last > mas['ma20']
    distance = (last / mas['ma20'] - 1) * 100
    pullback = (mas['ma20'] > mas['ma60'] and slope > 0 and last >= mas['ma20']
                and 0 <= distance <= 5 and last < float(c.tail(10).max()) and volume_ratio <= .8)
    returns = c.pct_change()
    ret5 = (last / float(c.iloc[-6]) - 1) * 100
    ret20 = (last / float(c.iloc[-21]) - 1) * 100
    flags = []
    name = str(row.get('name') or code)
    if 'ST' in name.upper():
        flags.append('ST风险')
    if float(returns.tail(20).abs().max()) >= .095 or float(returns.tail(20).std()) >= .05:
        flags.append('异常波动')
    if distance > 10:
        flags.append('偏离MA20超过10%')
    if estimated:
        flags.append('流动性按收盘价×成交量估算')
    industry = row.get('industry')
    if industry is None or pd.isna(industry) or not str(industry).strip():
        industry = '未提供'
        flags.append('行业资料缺失')
    features = {**mas, 'price': last, 'return_5d': ret5, 'return_20d': ret20,
                'volume_ratio_20d': volume_ratio, 'ma20_slope_5d': slope, 'ma20_distance_pct': distance,
                'previous_high_20d': previous_high, 'average_amount_20d': avg_amount,
                'support': float(df.low.tail(20).min()), 'resistance': float(df.high.tail(20).max())}
    return {'code': code, 'name': name, 'industry': str(industry),
            'data_date': cutoff.isoformat(), 'source': str(raw.attrs.get('daily_source', 'tencent')),
            'adjustment': 'qfq', 'volume_unit': 'shares', 'liquidity_estimated': estimated,
            'patterns': [label for label, enabled in [('多头排列', bullish), ('放量突破', breakout), ('缩量回踩', pullback)] if enabled],
            'risk_flags': flags, 'features': features}


def rank_candidates(rows):
    """Benchmark uses the median 20-session return of all eligible scanned stocks."""
    benchmark = float(np.median([r['features']['return_20d'] for r in rows])) if rows else None
    candidates = []
    for original in rows:
        r = copy.deepcopy(original)
        f = r['features']
        strength = f['return_20d'] - benchmark
        f['relative_strength_20d'] = strength
        components = [
            ('趋势', 30 if '多头排列' in r['patterns'] else 15 if f['ma20'] > f['ma60'] and f['price'] >= f['ma20'] else 0, 'MA5>MA10>MA20>MA60得30；MA20>MA60且价≥MA20得15，否则0'),
            ('动量', min(20, max(0, f['return_5d']) + max(0, f['return_20d']) / 2), 'min(20,max(0,5日涨幅)+max(0,20日涨幅)/2)，涨幅单位为%'),
            ('相对强度', min(20, max(0, strength)), 'min(20,max(0,20日涨幅−合格扫描样本20日涨幅中位数))'),
            ('形态', 20 if '放量突破' in r['patterns'] or '缩量回踩' in r['patterns'] else 10 if '多头排列' in r['patterns'] else 0, '放量突破或缩量回踩得20，仅多头排列得10，否则0'),
            ('流动性', min(10, f['average_amount_20d'] / 100_000_000 * 10), 'min(10,20日平均成交额/1亿元×10)；估算值有风险标记'),
        ]
        penalty = (15 if 'ST风险' in r['risk_flags'] else 0) + (10 if '异常波动' in r['risk_flags'] else 0) + (10 if '偏离MA20超过10%' in r['risk_flags'] else 0)
        components.append(('风险扣分', -penalty, 'ST扣15，异常波动扣10，MA20乖离>10%扣10'))
        r['score_breakdown'] = [{'name': name, 'points': round(points, 2), 'rule': rule} for name, points, rule in components]
        r['score'] = round(max(0, sum(points for _, points, _ in components)), 2)
        r['reasons'] = r['patterns'] + [f"20日相对强度 {strength:+.2f} 个百分点", f"20日均成交额 {f['average_amount_20d']/1e8:.2f} 亿元"]
        if r['patterns']:
            candidates.append(r)
    candidates.sort(key=lambda r: (-r['score'], r['code']))
    top100 = candidates[:100]
    trend = [r for r in top100 if '缩量回踩' not in r['patterns']][:10]
    pullback = [r for r in top100 if '缩量回踩' in r['patterns']][:10]
    selected = trend + pullback
    seen = {r['code'] for r in selected}
    selected += [r for r in top100 if r['code'] not in seen][:20-len(selected)]
    selected.sort(key=lambda r: (-r['score'], r['code']))
    return {'top100': top100, 'top20': selected, 'trend': [r for r in selected if '缩量回踩' not in r['patterns']],
            'pullback': [r for r in selected if '缩量回踩' in r['patterns']],
            'breakout': [r for r in top100 if '放量突破' in r['patterns']],
            'benchmark': {'method': '合格且日期对齐的扫描样本20日涨幅中位数（非指数、非整个A股的保证覆盖）', 'sample_count': len(rows), 'return_20d': benchmark}}


def _universe(snapshot):
    from src.data.stock_index_loader import find_existing_stock_index_path
    rows = {}
    index_path = find_existing_stock_index_path()
    if index_path:
        payload = json.loads(Path(index_path).read_text(encoding='utf-8'))
        for item in payload:
            if len(item) > 8 and item[6] == 'CN' and item[7] == 'stock' and item[8]:
                code = str(item[1])
                if re.fullmatch(r'[034689]\d{5}', code) and not code.startswith('900'):
                    rows[code] = {'code': code, 'name': item[2], 'industry': ''}
    for row in snapshot.to_dict('records'):
        code = str(row.get('code', '')).zfill(6)
        if re.fullmatch(r'[034689]\d{5}', code) and not code.startswith('900'):
            clean = {k: v for k, v in row.items() if not isinstance(v, float) or math.isfinite(v)}
            rows[code] = {**rows.get(code, {}), **clean, 'code': code}
    return sorted(rows.values(), key=lambda r: r['code'])


def start_scan():
    global _ACTIVE
    with _LOCK:
        if _ACTIVE:
            raise ValueError('雷达已有任务运行，请等待完成')
        _ACTIVE = True
        run_id = uuid.uuid4().hex
        value = {'run_id': run_id, 'status': 'scanning', 'started_at': get_market_now('cn').isoformat(),
                 'message': '正在读取全市场快照和项目股票索引', 'processed': 0, 'total': 0,
                 'ai': {'requests': 0, 'known_tokens': 0, 'unknown_usage_requests': 0, 'reserved_tokens': 0, 'cache_hits': 0, 'results': [], 'cost_cny': 0, 'cost_note': '纯Python，未调用AI'}}
        _update(value)
        threading.Thread(target=_scan, args=(value,), daemon=True, name='strength-radar').start()
        return state()


def _scan(value):
    global _ACTIVE
    try:
        settings = RadarSettings.from_env()
        cutoff = get_effective_trading_date('cn', current_time=get_market_now('cn'))
        start = cutoff - timedelta(days=250)
        sessions = get_trading_dates('cn', start, cutoff)
        if sessions is None or len(sessions) < 61:
            raise ValueError('交易日历不可用')
        config = ScreeningConfig.from_env()
        warnings = []
        try:
            snapshot = fetch_snapshot_with_fallback(config.snapshot_source_priority,
                fallback_snapshot_path=config.fallback_snapshot_path,
                cache_ttl_seconds=config.snapshot_cache_ttl_seconds,
                fallback_max_age_hours=config.snapshot_fallback_max_age_hours)
            value['snapshot_source'] = snapshot.attrs.get('snapshot_source')
            if snapshot.attrs.get('stale'):
                warnings.append('快照为陈旧缓存；排名仍只使用冻结日期的有效收盘日线')
            snapshot, notes = enrich_industry_concepts(snapshot, map_files=config.industry_map_files,
                provider='none', provider_cache_dir=config.industry_provider_cache_dir)
            warnings.extend(notes)
        except Exception as exc:
            snapshot = pd.DataFrame()
            warnings.append(f'全市场快照不可用，使用现有股票索引遍历；行业和实时信息可能缺失：{exc}')
        universe = _universe(snapshot)
        if not universe:
            raise ValueError('没有可用A股列表')
        # Probe existing adjusted sources and freeze one common available date.
        # Never compare today's Tencent closes to yesterday's Sina closes.
        sources, latest_dates = [], []
        probe = universe[0]['code']
        for source in ('tencent', 'sina_qfq'):
            try:
                raw = fetch_daily_history(probe, lookback_days=100, source=source, retries=0)
                if raw.attrs.get('adjustment') != 'qfq':
                    raise ValueError('unverified_adjustment')
                last = pd.to_datetime(raw.date).max().date()
                latest_dates.append(min(last, cutoff))
                sources.append(source)
            except Exception as exc:
                warnings.append(f'前复权接口探测 {source} 不可用：{str(exc)[:220]}')
        if not sources:
            raise ValueError('现有前复权接口都不可用；未创建榜单')
        available_date = min(latest_dates)
        if available_date < cutoff:
            warnings.append(f'行情源最新共同可用收盘日期为 {available_date}；未混入 {cutoff} 的部分行情')
            cutoff = available_date
            sessions = get_trading_dates('cn', cutoff-timedelta(days=250), cutoff)
            if sessions is None or len(sessions) < 61:
                raise ValueError('交易日历不可用')
        value.update(total=len(universe), data_date=cutoff.isoformat(), warnings=warnings,
                     daily_sources=sources, message='逐股获取前复权收盘日线；本阶段不会调用AI')
        _update(value)
        accepted, excluded, errors = [], Counter(), []
        cache_dir = root_dir() / 'features' / VERSION / cutoff.isoformat()
        def one(row):
            cache = cache_dir / (row['code'] + '.json')
            cached = _read(cache)
            if cached:
                # Re-evaluate liquidity against the current configured threshold.
                if cached['features']['average_amount_20d'] < settings.minimum_amount:
                    raise ValueError('low_liquidity')
                if cached['name'] != str(row.get('name') or row['code']):
                    cached['name'] = str(row.get('name') or row['code'])
                    cached['risk_flags'] = [r for r in cached['risk_flags'] if r != 'ST风险']
                    if 'ST' in cached['name'].upper():
                        cached['risk_flags'].append('ST风险')
                return cached
            failures = []
            for source in sources:
                try:
                    raw = fetch_daily_history(row['code'], lookback_days=100, source=source, retries=0)
                    candidate = extract_features(raw, row, cutoff, sessions, settings)
                    _write(cache, candidate)
                    return candidate
                except Exception as exc:
                    # Eligibility failures are not repaired by changing providers.
                    if str(exc) in {'insufficient_history', 'recent_session_gap', 'low_liquidity', 'zero_volume'}:
                        raise
                    failures.append(str(exc))
            if failures and all(x == 'suspended_or_stale' for x in failures):
                raise ValueError('suspended_or_stale')
            raise ValueError('; '.join(failures))
        with ThreadPoolExecutor(max_workers=settings.workers, thread_name_prefix='radar-data') as pool:
            pending = {pool.submit(one, row): row['code'] for row in universe}
            for future in as_completed(pending):
                try:
                    accepted.append(future.result())
                except Exception as exc:
                    reason = str(exc)
                    category = reason if reason in {'unverified_adjustment', 'insufficient_history', 'suspended_or_stale', 'recent_session_gap', 'low_liquidity', 'zero_volume'} else 'fetch_or_validation_failed'
                    excluded[category] += 1
                    if len(errors) < 100:
                        errors.append({'code': pending[future], 'reason': reason[:300]})
                value['processed'] += 1
                if value['processed'] % 25 == 0 or value['processed'] == value['total']:
                    value.update(eligible=len(accepted), exclusions=dict(excluded), errors=errors,
                                 message=f"已扫描 {value['processed']}/{value['total']}；合格 {len(accepted)}；AI请求0")
                    _update(value)
        value.update(rank_candidates(accepted))
        value.update(status='completed' if accepted else 'failed', eligible=len(accepted), exclusions=dict(excluded), errors=errors,
                     completed_at=get_market_now('cn').isoformat(), coverage_pct=round(len(accepted)/len(universe)*100, 2),
                     message='Python扫描完成；AI研究需要单独点击' if accepted else '全部日线获取或校验失败，未生成模拟榜单')
        _update(value)
        _write(root_dir() / 'runs' / (value['run_id'] + '.json'), value)
        logger.info('Radar scan %s: total=%d eligible=%d ai_requests=0', value['run_id'], len(universe), len(accepted))
    except Exception as exc:
        value.update(status='failed', message=str(exc))
        _update(value)
        logger.exception('Radar scan failed')
    finally:
        with _LOCK:
            _ACTIVE = False


def significant_change(old, new, threshold):
    if any(old.get(k) != new.get(k) for k in ('source', 'adjustment', 'industry', 'name')):
        return True
    if old.get('patterns') != new.get('patterns') or old.get('risk_flags') != new.get('risk_flags'):
        return True
    for key in ('price', 'ma20', 'ma60'):
        a, b = old['features'][key], new['features'][key]
        if abs(b / a - 1) >= threshold:
            return True
    return (abs(old['features']['volume_ratio_20d'] - new['features']['volume_ratio_20d']) >= .5
            or abs(old['features']['return_20d'] - new['features']['return_20d']) >= 3)


def local_ai_config():
    config = get_config()
    model = config.agent_litellm_model or config.litellm_model
    deployments = [x for x in config.llm_model_list if x.get('model_name') == model]
    if not deployments:
        raise ValueError('雷达AI需要已配置的本地Ollama LiteLLM路由')
    for entry in deployments:
        params = entry['litellm_params']
        endpoint = urlsplit(str(params.get('api_base', '')))
        if not str(params.get('model', '')).startswith(('ollama/', 'ollama_chat/')) or endpoint.hostname not in ('localhost', '127.0.0.1', '::1'):
            raise ValueError('雷达仅允许本机Ollama，禁止收费云端路由')
    return replace(config, generation_backend='litellm', generation_fallback_backend='',
                   litellm_model=model, litellm_fallback_models=[], llm_model_list=deployments)


def research_prompt(candidate):
    evidence = {k: candidate[k] for k in ['code', 'name', 'industry', 'data_date', 'source', 'adjustment', 'features', 'patterns', 'risk_flags', 'score', 'score_breakdown']}
    return ('/no_think 请用中文研究下列Python筛选结果，只输出JSON对象，字段为 trend,reasons,support,resistance,risks,invalidation，各字段为简短字符串。'
            '仅使用给定证据；support/resistance引用已有20日高低范围，不保证成交。'
            '没有实时行情或新闻输入，必须明确这是指定日期的历史收盘数据，不得声称无利空、不得编造新闻、财务和盘中情况。'
            '不得调用工具，不要输出历史行情序列。证据：' + json.dumps(evidence, ensure_ascii=False))


def estimate_reservation(prompt, settings):
    # Conservative input estimate: one UTF-8 byte per token plus bounded output.
    return len(prompt.encode('utf-8')) + settings.output_tokens + 512


def generate_research(config, prompt, settings):
    """Reuse LiteLLM generation/usage contracts without hidden retries or fallbacks."""
    import litellm
    from src.llm.litellm_backend import LiteLLMGenerationBackend
    from src.llm.usage import extract_usage_payload, normalize_litellm_usage

    def completion(text, generation_config, **_):
        params = dict(config.llm_model_list[0]['litellm_params'])
        params.update(messages=[{'role': 'user', 'content': text}],
                      max_tokens=generation_config['max_tokens'], temperature=.2,
                      num_retries=0, timeout=120, response_format={'type': 'json_object'},reasoning_effort='none')
        response = litellm.completion(**params)
        wire_model = params['model']
        usage = normalize_litellm_usage(extract_usage_payload(response), model=wire_model,
                                      provider=wire_model.split('/')[0])
        return response.choices[0].message.content or '', wire_model, usage

    return LiteLLMGenerationBackend(completion).generate(prompt, {'max_tokens': settings.output_tokens})


def start_research(count=None, code=None):
    global _ACTIVE
    with _LOCK:
        value = state()
        if _ACTIVE or value['status'] != 'completed':
            raise ValueError('请先完成Python扫描，且等待当前任务结束')
        config = local_ai_config()
        settings = RadarSettings.from_env()
        limit = min(settings.ai_count if count is None else count, settings.request_limit, 20)
        if limit <= 0:
            raise ValueError('AI请求上限为0：当前为纯Python模式')
        if code and code not in {r['code'] for r in value.get('top20', [])}:
            raise ValueError('AI仅允许研究本次精选TOP20中的股票')
        _ACTIVE = True
        value['status'] = 'researching'
        _update(value)
        threading.Thread(target=_research, args=(value, config, settings, limit, code), daemon=True, name='radar-research').start()
        return state()


def _research(value, config, settings, limit, code=None):
    global _ACTIVE
    try:
        stats = value['ai']
        stats['cost_note'] = '本地Ollama API费用0；不含硬件电费。预算为保守估算，不是账单。'
        stats.setdefault('errors', [])
        candidates = [r for r in value.get('top20', []) if not code or r['code'] == code][:limit]
        for candidate in candidates:
            key = hashlib.sha256((VERSION + config.litellm_model + candidate['code']).encode()).hexdigest()
            path = root_dir() / 'ai_cache' / (key + '.json')
            cached = _read(path)
            if cached and not significant_change(cached['candidate'], candidate, settings.change_threshold):
                item = {**cached['result'], 'cached': True, 'current_data_date': candidate['data_date']}
                stats['cache_hits'] += 1
            else:
                if stats['requests'] >= settings.request_limit:
                    stats['stop_reason'] = '已达到本次扫描累计AI请求上限'
                    break
                prompt = research_prompt(candidate)
                reservation = estimate_reservation(prompt, settings)
                if stats['reserved_tokens'] + reservation > settings.token_budget:
                    stats['stop_reason'] = '下一次请求将超过估算Token预算，已停止'
                    break
                stats['requests'] += 1
                stats['reserved_tokens'] += reservation
                _update(value)  # Persist reservation before dispatch; errors also consume budget.
                usage_recorded = False
                try:
                    result = generate_research(config, prompt, settings)
                    usage = result.usage or {}
                    total = usage.get('normalized_total_tokens')
                    if total is None and usage.get('usage_available', True):
                        total = usage.get('total_tokens')
                    if isinstance(total, (int, float)) and total > 0:
                        stats['known_tokens'] += int(total)
                    else:
                        total = None
                        stats['unknown_usage_requests'] += 1
                    usage_recorded = True
                    text = result.text.strip()
                    parsed = json.loads(re.sub(r'^```(?:json)?\s*|\s*```$', '', text))
                    required = ['trend', 'reasons', 'support', 'resistance', 'risks', 'invalidation']
                    if not isinstance(parsed, dict) or any(not isinstance(parsed.get(k), str) or not parsed[k].strip() for k in required):
                        raise ValueError('AI输出未通过六字段格式校验')
                    item = {'code': candidate['code'], 'name': candidate['name'], 'data_date': candidate['data_date'],
                            'source': candidate['source'], 'model': result.model, 'backend': result.backend,
                            'analysis': {k: parsed[k] for k in required}, 'usage_tokens': total, 'cached': False,
                            'disclosure': '仅有历史收盘技术指标；未提供实时行情、新闻或财务证据。AI判断需复核。'}
                    _write(path, {'candidate': candidate, 'result': item})
                    logger.info('Radar AI code=%s model=%s tokens=%s', candidate['code'], result.model, total)
                except Exception as exc:
                    stats['errors'].append({'code': candidate['code'], 'message': str(exc)[:300]})
                    if not usage_recorded:
                        stats['unknown_usage_requests'] += 1
                    _update(value)
                    continue
            stats['results'] = [x for x in stats['results'] if x['code'] != item['code']] + [item]
            _update(value)
        value.update(status='completed', message='AI研究结束；缓存复用日期和失败原因已记录')
        _update(value)
        _write(root_dir() / 'runs' / (value['run_id'] + '.json'), value)
    except Exception as exc:
        value.update(status='completed', message=f'AI研究不可用：{exc}')
        _update(value)
        logger.exception('Radar research failed')
    finally:
        with _LOCK:
            _ACTIVE = False
