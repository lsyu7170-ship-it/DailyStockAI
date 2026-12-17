"""Read-only daily workflow overview."""
from fastapi import APIRouter
from src.services.daily_workflow import DailyWorkflowService

router = APIRouter()


@router.get('')
def overview():
    return DailyWorkflowService().get()
