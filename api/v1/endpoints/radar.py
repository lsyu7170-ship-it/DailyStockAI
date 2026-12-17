"""Additive, asynchronous strength radar endpoints."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from src.services import strength_radar as service

router = APIRouter()


class ResearchRequest(BaseModel):
    count: int | None = Field(default=None, ge=1, le=20)
    code: str | None = Field(default=None, pattern=r"^[034689]\d{5}$")


@router.get("")
def status():
    return service.state()


@router.post("/scan", status_code=202)
def scan():
    try:
        return service.start_scan()
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/research", status_code=202)
def research(body: ResearchRequest):
    try:
        return service.start_research(body.count, body.code)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
