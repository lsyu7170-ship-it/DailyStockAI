"""Validated settings, asynchronous jobs and server-side paginated results."""
from typing import Literal
from fastapi import APIRouter,HTTPException,Query
from pydantic import BaseModel,Field
from src.services.screening import workbench
from src.services.screening.workbench_filters import WorkbenchFilters

router=APIRouter()
Sort=Literal['change_pct','amount','total_mv','matched_conditions','price','composite_score','trend_score','momentum_score','activity_score']
Board=Literal['overall','strong','breakout','low_chase','all','ai']
from src.services.screening.workbench_backtest import BacktestRequest


@router.get('/backtest/status')
def backtest_status():
    from src.services.screening.workbench_backtest import status
    return status()


@router.post('/backtest')
def strategy_backtest(body:BacktestRequest):
    from src.services.screening.workbench_backtest import run
    try:return run(body)
    except ValueError as exc:raise HTTPException(409,str(exc)) from exc


class SchemeRequest(BaseModel):
    name:str=Field(min_length=1,max_length=60)
    filters:WorkbenchFilters


@router.get('/settings')
def settings():return workbench.settings()


@router.put('/settings')
def save(filters:WorkbenchFilters):return workbench.save_settings(filters)


@router.post('/schemes')
def scheme(body:SchemeRequest):
    try:return workbench.save_scheme(body.name.strip(),body.filters)
    except ValueError as exc:raise HTTPException(409,str(exc)) from exc


@router.post('/tasks',status_code=202)
def start(filters:WorkbenchFilters):
    try:return workbench.start(filters)
    except ValueError as exc:raise HTTPException(409,str(exc)) from exc


@router.get('/latest')
def latest(page:int=Query(1,ge=1),page_size:int=Query(20,ge=1,le=100),sort:Sort='composite_score',descending:bool=True,board:Board='overall'):
    try:return workbench.latest(page=page,page_size=page_size,sort=sort,descending=descending,board=board)
    except ValueError as exc:raise HTTPException(404,str(exc)) from exc


@router.get('/tasks/{task_id}')
def status(task_id:str,page:int=Query(1,ge=1),page_size:int=Query(20,ge=1,le=100),sort:Sort='composite_score',descending:bool=True,board:Board='overall'):
    try:return workbench.result(task_id,page,page_size,sort,descending,board)
    except ValueError as exc:raise HTTPException(404,str(exc)) from exc


@router.post('/tasks/{task_id}/ai-ranking',status_code=202)
def ai_ranking(task_id:str):
    from src.services.screening.workbench_ai import start
    if len(task_id)!=32 or any(c not in '0123456789abcdef' for c in task_id):raise HTTPException(422,'任务编号无效')
    try:return start(task_id)
    except ValueError as exc:raise HTTPException(409,str(exc)) from exc


@router.get('/tasks/{task_id}/stocks/{code}')
def stock_detail(task_id:str,code:str):
    from src.services.screening.workbench_evidence import detail
    try:return detail(task_id,code)
    except ValueError as exc:raise HTTPException(404,str(exc)) from exc
