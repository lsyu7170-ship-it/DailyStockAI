"""Calendar-aware OHLC aggregation and chart indicators."""
from datetime import date
import math

import pandas as pd

from data_provider.chart_history import ChartDataUnavailable, load_chart_daily
from src.core.trading_calendar import get_effective_trading_date, get_market_now, get_trading_dates
from src.services.stock_code_utils import resolve_daily_stock_identity
from src.services.stock_list_parser import ParseStatus, parse_analysis_target
from src.stock_analyzer import StockTrendAnalyzer


INDICATOR_KEYS = ["ma5", "ma10", "ma20", "ma60", "dif", "dea", "macd", "rsi", "k", "d", "j"]


def aggregate_chart_bars(daily, period, cutoff):
    frame = daily.copy()
    frame["date"] = pd.to_datetime(frame["date"])
    if period not in {"daily", "weekly", "monthly"}:
        raise ValueError("不支持的 K 线周期")
    frame["bucket"] = (frame.date if period == "daily" else
                       frame.date.dt.to_period("W-FRI" if period == "weekly" else "M"))
    rows = []
    for _, group in frame.groupby("bucket", sort=True):
        first, last = group.iloc[0], group.iloc[-1]
        stamp = pd.Timestamp(last.date)
        if period == "daily":
            period_start = period_end = stamp.date()
        else:
            bucket = stamp.to_period("W-FRI" if period == "weekly" else "M")
            period_start, period_end = bucket.start_time.date(), bucket.end_time.date()
        expected = get_trading_dates("cn", period_start, min(period_end, cutoff))
        if expected is None:
            raise ChartDataUnavailable("周期交易日历不可用")
        missing = len(expected.difference(pd.DatetimeIndex(group.date)))
        rows.append(dict(date=last.date.strftime("%Y-%m-%d"), start_date=first.date.strftime("%Y-%m-%d"),
                         open=float(first.open), high=float(group.high.max()), low=float(group.low.min()),
                         close=float(last.close), volume=float(group.volume.sum()),
                         amount=group.amount.sum(min_count=len(group)), session_count=len(group),
                         missing_sessions=missing, is_partial=(period_end > cutoff or missing > 0)))
    return pd.DataFrame(rows)


def add_chart_indicators(bars):
    """Period-specific indicators; null until warm-up, never zero-fill missing history."""
    frame = bars.copy()
    close = frame.close
    for window in (5, 10, 20, 60):
        frame[f"ma{window}"] = close.rolling(window, min_periods=window).mean()
    # Reuse the analysis module's EMA(12,26,9), doubled histogram convention.
    calculated = StockTrendAnalyzer()._calculate_macd(frame)
    frame["dif"] = calculated.MACD_DIF.where(frame.index >= 25)
    frame["dea"] = calculated.MACD_DEA.where(frame.index >= 33)
    frame["macd"] = calculated.MACD_BAR.where(frame.index >= 33)
    # Wilder RSI(14), seeded with the first 14 close-to-close changes.
    delta = close.diff()
    gains, losses = delta.clip(lower=0), (-delta).clip(lower=0)
    rsi = [None] * len(frame)
    if len(frame) > 14:
        avg_gain, avg_loss = gains.iloc[1:15].mean(), losses.iloc[1:15].mean()
        for i in range(14, len(frame)):
            if i > 14:
                avg_gain = (avg_gain * 13 + gains.iloc[i]) / 14
                avg_loss = (avg_loss * 13 + losses.iloc[i]) / 14
            rsi[i] = 50 if avg_gain == avg_loss == 0 else (100 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss))
    frame["rsi"] = rsi
    low, high = frame.low.rolling(9).min(), frame.high.rolling(9).max()
    k, d = 50.0, 50.0
    ks, ds, js = [], [], []
    for i in range(len(frame)):
        if i < 8:
            ks.append(None); ds.append(None); js.append(None)
            continue
        rsv = 50.0 if high.iloc[i] == low.iloc[i] else 100 * (close.iloc[i] - low.iloc[i]) / (high.iloc[i] - low.iloc[i])
        k = 2 * k / 3 + rsv / 3
        d = 2 * d / 3 + k / 3
        ks.append(k); ds.append(d); js.append(3 * k - 2 * d)
    frame["k"], frame["d"], frame["j"] = ks, ds, js
    frame["change_percent"] = close.pct_change(fill_method=None) * 100
    return frame


def _number(value):
    return float(value) if value is not None and math.isfinite(float(value)) else None


def get_chart_history(stock_code, period="daily", adjustment="qfq", years=8):
    target = parse_analysis_target(stock_code)
    if target.asset_type in {ParseStatus.INDEX, ParseStatus.UNSUPPORTED}:
        raise ValueError("K 线工作台目前只支持 A 股股票，不支持指数或其他市场")
    identity = resolve_daily_stock_identity(stock_code)
    if identity is None or identity.market != "cn" or not identity.normalized_code.isdigit() or len(identity.normalized_code) != 6:
        raise ValueError("K 线工作台目前支持沪深京 A 股六码股票")
    if adjustment not in {"qfq", ""}:
        raise ValueError("图表仅支持前复权或不复权")
    now = get_market_now("cn")
    cutoff = get_effective_trading_date("cn", current_time=now)
    start = date(cutoff.year - years, 1, 1)
    sessions = get_trading_dates("cn", start, cutoff)
    if sessions is None or len(sessions) == 0:
        raise ChartDataUnavailable("交易日历不可用，图表暂停取数")
    daily, source = load_chart_daily(identity.normalized_code, start, cutoff, adjustment)
    bars = add_chart_indicators(aggregate_chart_bars(daily, period, cutoff))
    output = []
    for row in bars.to_dict(orient="records"):
        point = {key: row[key] for key in ["date", "start_date", "session_count", "missing_sessions", "is_partial"]}
        point.update({key: _number(row[key]) for key in ["open", "high", "low", "close", "volume", "amount", "change_percent"]})
        point["indicators"] = {key: _number(row[key]) for key in INDICATOR_KEYS}
        output.append(point)
    missing = len(sessions[(sessions >= daily.date.iloc[0])].difference(pd.DatetimeIndex(daily.date)))
    warnings = []
    if missing:
        warnings.append(f"历史窗口缺少 {missing} 个交易日记录，可能包含停牌或源缺失；未补造 K 线，指标按已取得的交易记录计算。")
    if bars.is_partial.any():
        warnings.append("标记为未完整的周期可能仍在进行中，或存在停牌/数据缺口。")
    if len(bars) < 60:
        warnings.append("历史不足 60 根，MA60 尚不可计算。")
    if daily.date.iloc[-1].date() < cutoff:
        warnings.append("行情未覆盖最近已收盘交易日，请注意数据日期。")
    return dict(stock_code=identity.normalized_code, period=period, adjustment="qfq" if adjustment else "none",
                source=source, timezone="Asia/Shanghai", volume_unit="shares", amount_unit="CNY",
                cutoff_date=cutoff.isoformat(), fetched_at=now.isoformat(), warnings=warnings, data=output)
