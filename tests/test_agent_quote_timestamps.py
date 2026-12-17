from types import SimpleNamespace
import pytest
from data_provider.akshare_fetcher import _tencent_provider_timestamp
from data_provider.realtime_types import UnifiedRealtimeQuote, RealtimeSource
from src.agent.tools import data_tools

def test_tencent_timestamp_is_explicit_and_timezone_aware():
    assert _tencent_provider_timestamp('20261009125647') == '2026-10-09T12:56:47+08:00'

@pytest.mark.parametrize('value', ['', '20261309125647', '20261009', 'not a date', None])
def test_invalid_timestamp_is_unknown(value):
    assert _tencent_provider_timestamp(value) is None

def test_quote_tool_preserves_metadata(monkeypatch):
    quote = UnifiedRealtimeQuote(code='600519', name='贵州茅台', source=RealtimeSource.TENCENT,
        price=1272.08, fetched_at='2026-10-09T05:00:00+00:00', provider_timestamp='2026-10-09T04:56:47+00:00',
        is_stale=False, stale_seconds=193)
    monkeypatch.setattr(data_tools, '_get_fetcher_manager', lambda: SimpleNamespace(get_realtime_quote=lambda code: quote))
    r=data_tools._handle_get_realtime_quote('600519')
    assert r['provider_timestamp'] == quote.provider_timestamp
    assert r['fetched_at'] == quote.fetched_at
    assert r['source'] == 'tencent'
    assert r['is_stale'] is False

def test_quote_tool_does_not_invent_provider_time(monkeypatch):
    quote=UnifiedRealtimeQuote(code='600519', price=1272.08)
    monkeypatch.setattr(data_tools, '_get_fetcher_manager', lambda: SimpleNamespace(get_realtime_quote=lambda code: quote))
    assert data_tools._handle_get_realtime_quote('600519')['provider_timestamp'] is None
