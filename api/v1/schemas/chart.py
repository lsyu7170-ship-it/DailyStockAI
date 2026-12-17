"""Additive chart API; legacy stock history/profile schemas remain unchanged."""
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field
from api.v1.schemas.stocks import KLineData


class ChartBar(KLineData):
    start_date: str
    session_count: int
    missing_sessions: int
    is_partial: bool
    indicators: Dict[str, Optional[float]] = Field(default_factory=dict)


class ChartHistoryResponse(BaseModel):
    stock_code: str
    period: Literal["daily", "weekly", "monthly"]
    adjustment: Literal["qfq", "none"]
    source: str
    timezone: str
    volume_unit: str
    amount_unit: str
    cutoff_date: str
    fetched_at: str
    warnings: List[str]
    data: List[ChartBar]
