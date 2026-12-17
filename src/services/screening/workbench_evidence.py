"""Explain frozen screening results without fetching data or invoking a model."""
from src.services.screening.workbench_filters import CONDITION_LABELS, BOARD_LABELS, PRESET_LABELS


def explain(row, filters):
    evidence = []
    def add(label, actual, threshold, passed, basis='已确认前复权日K'):
        evidence.append(dict(condition=label, actual=actual, threshold=threshold,
                             satisfied=passed, basis=basis))
    def values(*keys):
        return ' / '.join('数据缺失' if row.get(k) is None else f'{row[k]:.4f}' for k in keys)
    comparisons = {
        'ma5_gt_ma10':(('ma5','ma10'),'MA5 > MA10'),
        'ma10_gt_ma20':(('ma10','ma20'),'MA10 > MA20'),
        'ma_bullish':(('ma5','ma10','ma20'),'MA5 > MA10 > MA20'),
        'price_gt_ma20':(('daily_close','ma20'),'日收盘价 > MA20'),
        'price_gt_ma60':(('daily_close','ma60'),'日收盘价 > MA60'),
        'ma20_up':(('ma20','previous_ma20'),'MA20 > 前一交易日MA20'),
        'macd_golden':(('dif','dea','previous_dif','previous_dea'),'本日DIF > DEA，前日DIF ≤ DEA'),
        'macd_death':(('dif','dea','previous_dif','previous_dea'),'本日DIF < DEA，前日DIF ≥ DEA'),
        'dif_gt_dea':(('dif','dea'),'DIF > DEA'),
        'hist_positive_cross':(('macd','previous_macd'),'本日柱 > 0，前日柱 ≤ 0'),
        'volume_gt_5':(('daily_volume','volume_avg5'),'当日量 > 前5日均量（不含当日）'),
        'volume_gt_10':(('daily_volume','volume_avg10'),'当日量 > 前10日均量（不含当日）'),
        'volume_ratio_15':(('volume_ratio_daily',),'日线相对量比 > 1.5'),
        'volume_ratio_20':(('volume_ratio_daily',),'日线相对量比 > 2.0'),
        'volume_rise':(('daily_volume','volume_avg5','daily_change_pct'),'当日量 > 前5日均量，日涨幅 > 0%'),
        'shrink_decline':(('daily_volume','volume_avg5','daily_change_pct'),'当日量 < 前5日均量，日涨幅 < 0%'),
        'rsi_lt_30':(('rsi',),'RSI(14) < 30'), 'rsi_gt_70':(('rsi',),'RSI(14) > 70'),
        'close_high_20':(('daily_close','previous_high_20'),'收盘价 > 前20交易日最高收盘（不含当日）'),
        'close_high_60':(('daily_close','previous_high_60'),'收盘价 > 前60交易日最高收盘（不含当日）'),
    }
    add('交易板块', row.get('board_label'), '、'.join(BOARD_LABELS.get(k,k) for k in filters.get('boards',[])),
        row.get('board') in filters.get('boards',[]), '股票代码与交易所')
    for prefix, key, label, unit in [('price','price','股价','元'),('cap','total_mv','总市值','元'),
                                   ('change','change_pct','涨跌幅','%'),('amount','amount','成交额','元')]:
        lo, hi = filters.get(prefix+'_min'), filters.get(prefix+'_max')
        if lo is not None or hi is not None:
            actual=row.get(key)
            passed=None if actual is None else (lo is None or actual>=lo) and (hi is None or actual<=hi)
            add(label, actual, f'{lo if lo is not None else "不限"} ~ {hi if hi is not None else "不限"} {unit}',passed,'基础行情快照')
    selected=set(filters.get('conditions',[]))
    for key in comparisons:
        if key in selected or row.get('signals',{}).get(key) is True:
            keys, threshold=comparisons[key]
            add(CONDITION_LABELS[key],values(*keys),threshold,row.get('signals',{}).get(key))
    preset=filters.get('preset','none')
    if preset!='none':
        detail=row.get('preset_evidence',{})
        actual=f"前期最高收盘 {detail.get('previous_close_high','缺失')}；相对量比 {row.get('volume_ratio_daily','缺失')}；MA20 {row.get('ma20','缺失')}"
        threshold={'strong':'MA5 > MA10 > MA20；收盘 > MA20；MA20上行；量 > 前5日均量',
            'turning':f"MA5最近{filters.get('cross_days',3)}交易日上穿MA10；收盘 > MA20；MACD转强",
            'breakout':f"突破前{filters.get('breakout_days',20)}交易日最高收盘；量 > 前5日均量×{filters.get('volume_multiplier',1.5)}",
            'pullback':f"MA20上行且 > MA60；收盘在MA20上方{filters.get('pullback_distance',.03)*100:g}%内；缩量"}.get(preset,'条件详情缺失')
        add(PRESET_LABELS.get(preset,'策略条件'),actual,threshold,row.get('presets',{}).get(preset))
    return evidence


def detail(task_id, code):
    from src.services.screening import workbench
    if len(task_id)!=32 or any(c not in '0123456789abcdef' for c in task_id):
        raise ValueError('任务编号无效')
    saved=workbench.read(workbench.root_dir()/'runs'/(task_id+'.json'))
    if not saved: raise ValueError('筛选任务不存在')
    row=next((r for r in saved.get('rows',[]) if r['code']==code),None)
    if row is None: raise ValueError('该股票不属于本次筛选结果')
    return dict(task_id=task_id,row=row,filters=saved.get('filters',{}),evidence=explain(row,saved.get('filters',{})),
                read_at=saved.get('read_at'),snapshot_source=saved.get('snapshot_source'),data_date=saved.get('data_date'))
