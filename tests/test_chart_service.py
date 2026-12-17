"""Deterministic math/calendar fixtures only; never used as displayed market data."""
from datetime import date
import numpy as np
import pandas as pd
import pytest
from data_provider.chart_history import ChartDataUnavailable, normalize_chart_daily
from src.services.chart_service import aggregate_chart_bars, add_chart_indicators, get_chart_history


def daily(dates):
    n=len(dates)
    return pd.DataFrame(dict(date=pd.to_datetime(dates),open=np.arange(n)+10.0,
        high=np.arange(n)+12.0,low=np.arange(n)+9.0,close=np.arange(n)+11.0,
        volume=np.arange(n)+100.0,amount=np.arange(n)+1000.0))


def test_weekly_ohlcv_and_holiday_labels():
    frame=daily(['2026-09-28','2026-09-29','2026-09-30','2026-10-08'])
    bars=aggregate_chart_bars(frame,'weekly',date(2026,10,8))
    first=bars.iloc[0]
    assert first.date=='2026-09-30'  # Holiday Friday is never a fabricated bar label.
    assert first.start_date=='2026-09-28'
    assert (first.open,first.high,first.low,first.close)==(10,14,9,13)
    assert first.volume==303
    assert first.amount==3003
    assert first.session_count==3
    assert not first.is_partial
    assert bars.iloc[-1].is_partial


def test_month_boundary_missing_sessions_and_amount_unknown():
    frame=daily(['2026-09-29','2026-09-30','2026-10-08'])
    frame.loc[0,'amount']=float('nan')
    bars=aggregate_chart_bars(frame,'monthly',date(2026,10,8))
    assert list(bars.date)==['2026-09-30','2026-10-08']
    assert bars.iloc[0].missing_sessions>0
    assert pd.isna(bars.iloc[0].amount)
    assert bars.iloc[-1].is_partial


def test_normalization_units_and_no_holiday_or_duplicate_quotes():
    frame=daily(['2026-09-29','2026-09-30'])
    normalized=normalize_chart_daily(frame,date(2026,9,29),date(2026,9,30),100)
    assert normalized.volume.iloc[0]==10000
    assert normalized.amount.iloc[0]==1000
    for invalid in [daily(['2026-10-01']),daily(['2026-09-29','2026-09-29'])]:
        with pytest.raises(ChartDataUnavailable):
            normalize_chart_daily(invalid,date(2026,9,29),date(2026,10,8))
    frame.loc[0,'low']=20
    with pytest.raises(ChartDataUnavailable):
        normalize_chart_daily(frame,date(2026,9,29),date(2026,9,30))


def test_ma_macd_and_wilder_rsi_warmup():
    frame=daily(pd.bdate_range('2025-01-01',periods=90))
    result=add_chart_indicators(frame)
    assert pd.isna(result.ma60.iloc[58])
    assert result.ma60.iloc[59]==pytest.approx(frame.close.iloc[:60].mean())
    assert pd.isna(result.rsi.iloc[13])
    assert result.rsi.iloc[14]==100
    assert pd.isna(result.dea.iloc[32])
    assert result.macd.iloc[-1]==pytest.approx(2*(result.dif.iloc[-1]-result.dea.iloc[-1]))
    assert pd.isna(result.k.iloc[7])
    rsv=100*(frame.close.iloc[8]-frame.low.iloc[:9].min())/(frame.high.iloc[:9].max()-frame.low.iloc[:9].min())
    assert result.k.iloc[8]==pytest.approx(100/3+rsv/3)
    assert result.j.iloc[8]==pytest.approx(3*result.k.iloc[8]-2*result.d.iloc[8])


@pytest.mark.parametrize('mode,expected',[('flat',50),('down',0)])
def test_rsi_zero_loss_gain_edges(mode,expected):
    frame=daily(pd.bdate_range('2025-01-01',periods=40))
    frame['close']=30 if mode=='flat' else 100-np.arange(40)
    result=add_chart_indicators(frame)
    assert result.rsi.iloc[-1]==expected


@pytest.mark.parametrize('code',['AAPL','hk00700','sh000016','930606.CSI'])
def test_chart_rejects_non_stock_market_before_network(code):
    with pytest.raises(ValueError): get_chart_history(code)
