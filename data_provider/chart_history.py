"""Explicit adjustment/volume contracts for A-share charts, isolated from analysis."""
from functools import lru_cache
import logging
import time

import pandas as pd

from data_provider.akshare_fetcher import _akshare_call_with_timeout, _to_sina_tx_symbol
from src.core.trading_calendar import get_trading_dates

logger = logging.getLogger(__name__)


class ChartDataUnavailable(RuntimeError):
    pass


def normalize_chart_daily(raw, start, end, volume_multiplier=1):
    """Reject malformed sessions/quotes; never fill prices or synthesize bars."""
    if raw is None or raw.empty:
        raise ChartDataUnavailable("行情源未返回日线")
    df = raw.rename(columns={"日期": "date", "开盘": "open", "最高": "high", "最低": "low",
                             "收盘": "close", "成交量": "volume", "成交额": "amount"}).copy()
    required = ["date", "open", "high", "low", "close", "volume"]
    if not set(required).issubset(df.columns):
        raise ChartDataUnavailable("行情字段不完整")
    dates = pd.to_datetime(df["date"], errors="coerce")
    if dates.isna().any():
        raise ChartDataUnavailable("行情包含无法解析的交易日期")
    df["date"] = dates.dt.normalize()
    df = df.loc[(df.date >= pd.Timestamp(start)) & (df.date <= pd.Timestamp(end))].sort_values("date")
    if df.empty or df.date.duplicated().any():
        raise ChartDataUnavailable("行情为空或交易日期重复")
    sessions = get_trading_dates("cn", start, end)
    if sessions is None:
        raise ChartDataUnavailable("交易日历不可用，无法校验日线")
    if not df.date.isin(sessions).all():
        raise ChartDataUnavailable("行情含 A 股休市日数据")
    for col in required[1:] + ["amount"]:
        if col not in df:
            df[col] = float("nan")
        df[col] = pd.to_numeric(df[col], errors="coerce")
    numeric = df[required[1:]]
    if numeric.isna().any().any() or not numeric.map(lambda x: float('-inf') < x < float('inf')).all().all():
        raise ChartDataUnavailable("行情含无效价格或成交量")
    if (df[["open", "high", "low", "close"]] <= 0).any().any() or (df.volume < 0).any():
        raise ChartDataUnavailable("行情价格或成交量非法")
    if ((df.high < df[["open", "close", "low"]].max(axis=1)) |
            (df.low > df[["open", "close", "high"]].min(axis=1))).any():
        raise ChartDataUnavailable("OHLC 价格关系不一致")
    df["volume"] *= volume_multiplier
    return df[[*required, "amount"]].reset_index(drop=True)


@lru_cache(maxsize=16)
def _load_daily_cached(code, start, end, adjustment, cache_bucket):
    """Bounded five-minute cache; each entire series comes from one source."""
    import akshare as ak
    attempts = [
        ("东方财富 / AkShare", ak.stock_zh_a_hist,
         dict(symbol=code, period="daily", start_date=start.replace('-', ''),
              end_date=end.replace('-', ''), adjust=adjustment), 100),
        ("新浪财经 / AkShare", ak.stock_zh_a_daily,
         dict(symbol=_to_sina_tx_symbol(code), start_date=start.replace('-', ''),
              end_date=end.replace('-', ''), adjust=adjustment), 1),
    ]
    errors = []
    for source, fn, kwargs, multiplier in attempts:
        try:
            raw = _akshare_call_with_timeout(fn, timeout=25, call_name="chart_history", **kwargs)
            return normalize_chart_daily(raw, start, end, multiplier), source
        except Exception as exc:
            logger.warning("[图表日线] %s %s 失败: %s", code, source, exc)
            errors.append(source)
    raise ChartDataUnavailable("真实行情暂不可用，请稍后重试；已尝试 " + "、".join(errors))


def load_chart_daily(code, start, end, adjustment):
    frame, source = _load_daily_cached(code, start.isoformat(), end.isoformat(), adjustment, int(time.time() // 300))
    return frame.copy(deep=True), source
