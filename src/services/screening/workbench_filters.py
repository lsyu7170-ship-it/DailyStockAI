"""Validated, reusable stock-board and deterministic screening conditions."""
from __future__ import annotations

from datetime import date
import math
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from src.services.screening.normalize import normalize_code, safe_text

BOARD_LABELS = {'sh_main':'沪市主板','sz_main':'深市主板','chinext':'创业板','star':'科创板','bse':'北交所'}
CONDITION_LABELS = {
    'ma5_gt_ma10':'MA5 > MA10','ma10_gt_ma20':'MA10 > MA20','ma_bullish':'MA5 > MA10 > MA20',
    'price_gt_ma20':'收盘价 > MA20','price_gt_ma60':'收盘价 > MA60','ma20_up':'MA20向上',
    'macd_golden':'MACD金叉','macd_death':'MACD死叉','dif_gt_dea':'DIF > DEA','hist_positive_cross':'MACD柱由负转正',
    'volume_gt_5':'成交量 > 前5日均量','volume_gt_10':'成交量 > 前10日均量',
    'volume_ratio_15':'日线相对量比 > 1.5','volume_ratio_20':'日线相对量比 > 2.0',
    'volume_rise':'放量上涨','shrink_decline':'缩量回调','rsi_lt_30':'RSI(14) < 30',
    'rsi_gt_70':'RSI(14) > 70','close_high_20':'20日收盘新高','close_high_60':'60日收盘新高',
}
PRESET_LABELS = {'none':'自定义筛选','strong':'强势趋势股','turning':'刚刚转强','breakout':'放量突破','pullback':'上升趋势中的回调'}
MODE_LABELS = {'balanced_alpha':'均衡多因子','steady_value':'稳健价值型','trend_growth':'趋势成长型','breakout_watch':'突破观察型','custom_multifactor':'自定义多因子'}
Board = Literal['sh_main','sz_main','chinext','star','bse']
Condition = Literal['ma5_gt_ma10','ma10_gt_ma20','ma_bullish','price_gt_ma20','price_gt_ma60','ma20_up',
    'macd_golden','macd_death','dif_gt_dea','hist_positive_cross','volume_gt_5','volume_gt_10',
    'volume_ratio_15','volume_ratio_20','volume_rise','shrink_decline','rsi_lt_30','rsi_gt_70','close_high_20','close_high_60']


class WorkbenchFilters(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    boards: list[Board] = Field(default_factory=lambda:['sh_main','sz_main'], max_length=5)
    price_min: float | None = Field(None, ge=0)
    price_max: float | None = Field(None, ge=0)
    cap_min: float | None = Field(None, ge=0)
    cap_max: float | None = Field(None, ge=0)
    change_min: float | None = None
    change_max: float | None = None
    amount_min: float | None = Field(None, ge=0)
    amount_max: float | None = Field(None, ge=0)
    exclude_st: bool = True
    exclude_suspended: bool = True
    exclude_new: bool = False
    missing_policy: Literal['exclude','skip'] = 'exclude'
    conditions: list[Condition] = Field(default_factory=list, max_length=20)
    preset: Literal['none','strong','turning','breakout','pullback'] = 'none'
    cross_days: int = Field(3,ge=1,le=10)
    breakout_days: int = Field(20,ge=5,le=120)
    volume_multiplier: float = Field(1.5,ge=1,le=10)
    pullback_distance: float = Field(.03,ge=0,le=.2)
    enrich_daily: bool = False
    mode: Literal['balanced_alpha','steady_value','trend_growth','breakout_watch','custom_multifactor'] = 'balanced_alpha'
    industry_limit: int = Field(3,ge=1,le=20)
    excluded_industries: list[str] = Field(default_factory=list,max_length=100)
    custom_weights: dict[str,float] = Field(default_factory=lambda:{'trend':25,'momentum':25,'liquidity':20,'fundamental':15,'risk':15})

    @model_validator(mode='after')
    def consistent_ranges(self):
        for key in ('price','cap','change','amount'):
            low, high = getattr(self,key+'_min'),getattr(self,key+'_max')
            if low is not None and high is not None and low > high:
                raise ValueError(f'{key}最低值不得高于最高值')
        self.boards=list(dict.fromkeys(self.boards))
        self.conditions=list(dict.fromkeys(self.conditions))
        allowed={'trend','momentum','liquidity','fundamental','risk','value','breakout'}
        if any(k not in allowed or not math.isfinite(v) or v<0 or v>100 for k,v in self.custom_weights.items()):
            raise ValueError('自定义权重必须为支持因子的0—100有限数值')
        if self.mode=='custom_multifactor' and sum(self.custom_weights.values())<=0:
            raise ValueError('自定义因子权重之和必须大于0')
        self.excluded_industries=[v.strip() for v in self.excluded_industries if v.strip()]
        return self


def number(value):
    try:
        n=float(str(value).replace(',','').replace('%',''))
        return n if math.isfinite(n) else None
    except (ValueError,TypeError):
        return None


def identify_board(row):
    """Code ranges plus explicit exchange; names never determine the board.

    Legacy 43/8x codes require a BJ identity (they may otherwise be NEEQ).
    Conflicting exchange metadata is rejected, not silently corrected.
    """
    raw=safe_text(row.get('code'))
    if not re.fullmatch(r'(?:\d{1,6}(?:\.0)?|(?:SH|SZ|BJ)?\d{6}(?:\.(?:SH|SZ|BJ))?)',raw.upper()):return None
    code=normalize_code(raw)
    if not re.fullmatch(r'\d{6}',code):return None
    asset=safe_text(row.get('asset_type') or row.get('assetType')).lower()
    if asset and asset not in ('stock','a_stock','a-share'):return None
    identity=safe_text(row.get('symbol') or raw).upper()
    exchange=safe_text(row.get('exchange')).upper()
    aliases={'SSE':'SH','XSHG':'SH','SHSE':'SH','SZSE':'SZ','XSHE':'SZ','BSE':'BJ','北京':'BJ','上海':'SH','深圳':'SZ'}
    exchange=aliases.get(exchange,exchange)
    identities=[]
    for value in (identity,raw.upper()):
        for ex in ('SH','SZ','BJ'):
            if value.startswith(ex) or value.endswith('.'+ex):identities.append(ex)
    if exchange:identities.append(exchange)
    candidate=None;expected=None
    if code.startswith(('600','601','603','605')):candidate,expected='sh_main','SH'
    elif code.startswith(('688','689')):candidate,expected='star','SH'
    elif 1 <= int(code) <= 4999:candidate,expected='sz_main','SZ'
    elif 300000 <= int(code) <= 309999:candidate,expected='chinext','SZ'
    elif code.startswith('920'):candidate,expected='bse','BJ'
    elif code.startswith(('43','81','82','83','87','88')) and 'BJ' in identities:candidate,expected='bse','BJ'
    if any(ex!=expected for ex in identities):return None
    return candidate


def suspension_state(row, *, premarket=False):
    explicit=row.get('is_suspended')
    if isinstance(explicit,bool):return explicit
    status=safe_text(row.get('trade_status') or row.get('tradestatus') or row.get('status'))
    if status in ('停牌','suspended','0'):return True
    if status in ('交易','trading','1'):return False
    volume,opening=number(row.get('volume')),number(row.get('open'))
    if volume is not None and volume>0:return False
    if not premarket and volume==0 and opening==0:return True
    return None


def base_check(row,filters: WorkbenchFilters,asof: date,*,premarket=False):
    missing=[]
    board=identify_board(row)
    if board not in filters.boards:return False,'board',missing
    if filters.exclude_st and 'ST' in safe_text(row.get('name')).upper():return False,'st',missing
    status=suspension_state(row,premarket=premarket)
    if filters.exclude_suspended:
        if status is True:return False,'suspended',missing
        if status is None:missing.append('停牌状态')
    for name,field in [('price','price'),('cap','total_mv'),('change','change_pct'),('amount','amount')]:
        low,high=getattr(filters,name+'_min'),getattr(filters,name+'_max')
        if low is None and high is None:continue
        value=number(row.get(field))
        if value is None:
            missing.append(field)
            if filters.missing_policy=='exclude':return False,'missing_'+field,missing
        elif (low is not None and value<low) or (high is not None and value>high):return False,name,missing
    if filters.exclude_suspended and status is None and filters.missing_policy=='exclude':
        return False,'missing_suspension',missing
    if filters.exclude_new:
        listing=safe_text(row.get('listing_date') or row.get('list_date') or row.get('上市日期'))
        if listing:
            try:
                listed=date.fromisoformat(listing[:10]) if '-' in listing else date(int(listing[:4]),int(listing[4:6]),int(listing[6:8]))
                if (asof-listed).days<60:return False,'new_listing',missing
            except ValueError:missing.append('上市日期')
        else:missing.append('上市日期')
    return True,None,missing


def filter_legacy_snapshot(frame,filters:WorkbenchFilters):
    """Apply board/base restrictions to stocks, preserve non-stock assets."""
    from src.core.trading_calendar import get_market_now
    now=get_market_now('cn')
    keep=[]
    for row in frame.to_dict('records'):
        code=normalize_code(row.get('code'))
        asset=safe_text(row.get('asset_type') or row.get('assetType')).lower()
        # ETF/fund code ranges are not stock-board permissions.
        if asset in ('etf','fund','index') or code.startswith(('15','16','18','50','51','52','56','58')):
            keep.append(True);continue
        passed,_,_=base_check(row,filters,now.date(),premarket=now.hour<9 or(now.hour==9 and now.minute<30))
        keep.append(passed)
    return frame.loc[keep].copy()
