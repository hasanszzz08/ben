"""FastAPI workflow router for BEN — Phase 8 (Scheduled Workflows & Planning).

Endpoints:
    GET    /api/workflows/              – List all workflows
    POST   /api/workflows/              – Create a new workflow
    GET    /api/workflows/{id}          – Get workflow details
    PATCH  /api/workflows/{id}          – Update a workflow
    DELETE /api/workflows/{id}          – Delete a workflow
    POST   /api/workflows/{id}/run      – Manually trigger a workflow
    GET    /api/workflows/{id}/runs     – Get run history for a workflow
    POST   /api/workflows/daily-log     – Log today's progress
    GET    /api/workflows/daily-log/{date} – Get a daily log
    GET    /api/workflows/daily-logs    – Get recent daily logs
    POST   /api/workflows/seed-defaults – Seed default workflows (morning/evening/perf)
"""

import asyncio
import json
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ben.scheduler.engine import (
    WorkflowStore,
    WorkflowRunStore,
    DailyLogStore,
    execute_workflow,
    init_phase8_tables,
)
from ben.utils.logger import logger

router = APIRouter(prefix="/api/workflows", tags=["workflows"])


# ---------------------------------------------------------------------------
# Request / Response Models
# ---------------------------------------------------------------------------

class CreateWorkflowRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = Field(default="", max_length=1000)
    workflow_type: str = Field(default="custom")
    cron_hour: Optional[int] = Field(default=None, ge=0, le=23)
    cron_minute: int = Field(default=0, ge=0, le=59)
    config: str = Field(default="{}")


class UpdateWorkflowRequest(BaseModel):
    name: Optional[str] = Field(default=None, max_length=200)
    description: Optional[str] = Field(default=None, max_length=1000)
    cron_hour: Optional[int] = Field(default=None, ge=0, le=23)
    cron_minute: Optional[int] = Field(default=None, ge=0, le=59)
    enabled: Optional[bool] = None
    config: Optional[str] = None


class DailyLogRequest(BaseModel):
    log_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    tasks_done: list[str] = Field(default_factory=list)
    notes: str = Field(default="", max_length=2000)
    mood: Optional[str] = Field(default=None)
    score: Optional[int] = Field(default=None, ge=1, le=10)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/")
async def list_workflows(enabled_only: bool = False):
    """List all scheduled workflows."""
    return {"workflows": WorkflowStore.list_all(enabled_only=enabled_only)}


@router.post("/")
async def create_workflow(req: CreateWorkflowRequest):
    """Create a new scheduled workflow."""
    if req.workflow_type not in ("morning_planner", "evening_review", "performance_analysis", "custom"):
        raise HTTPException(status_code=400, detail="Invalid workflow_type.")
    wf = WorkflowStore.create(
        name=req.name,
        workflow_type=req.workflow_type,
        description=req.description,
        cron_hour=req.cron_hour,
        cron_minute=req.cron_minute,
        config=req.config,
    )
    return {"created": True, "workflow": wf}


@router.get("/{workflow_id}")
async def get_workflow(workflow_id: str):
    """Get a specific workflow by ID."""
    wf = WorkflowStore.get(workflow_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return {"workflow": wf}


@router.patch("/{workflow_id}")
async def update_workflow(workflow_id: str, req: UpdateWorkflowRequest):
    """Update a workflow's settings."""
    wf = WorkflowStore.update(
        workflow_id,
        name=req.name,
        description=req.description,
        cron_hour=req.cron_hour,
        cron_minute=req.cron_minute,
        enabled=req.enabled,
        config=req.config,
    )
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return {"updated": True, "workflow": wf}


@router.delete("/{workflow_id}")
async def delete_workflow(workflow_id: str):
    """Delete a workflow and its run history."""
    if not WorkflowStore.delete(workflow_id):
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return {"deleted": True}


@router.post("/{workflow_id}/run")
async def run_workflow(workflow_id: str):
    """Manually trigger a workflow execution."""
    result = await execute_workflow(workflow_id)
    if not result.get("success"):
        raise HTTPException(status_code=500, detail=result.get("error", "Workflow failed."))
    return result


@router.get("/{workflow_id}/runs")
async def get_run_history(workflow_id: str, limit: int = 20):
    """Get execution history for a workflow."""
    runs = WorkflowRunStore.list_runs(workflow_id, limit=min(limit, 100))
    return {"workflow_id": workflow_id, "runs": runs}


# ---------------------------------------------------------------------------
# Daily Log endpoints (for evening reviews)
# ---------------------------------------------------------------------------

@router.post("/daily-log")
async def log_daily_progress(req: DailyLogRequest):
    """Log today's progress for evening review."""
    if req.mood and req.mood not in ("great", "good", "okay", "struggling", "bad"):
        raise HTTPException(status_code=400, detail="Invalid mood value.")
    log = DailyLogStore.log_day(
        log_date=req.log_date,
        tasks_done=json.dumps(req.tasks_done),
        notes=req.notes,
        mood=req.mood,
        score=req.score,
    )
    return {"logged": True, "daily_log": log}


@router.get("/daily-log/{log_date}")
async def get_daily_log(log_date: str):
    """Get the daily log for a specific date."""
    log = DailyLogStore.get_day(log_date)
    if not log:
        raise HTTPException(status_code=404, detail="No log found for this date.")
    return {"daily_log": log}


@router.get("/daily-logs")
async def list_recent_logs(days: int = 7):
    """Get recent daily logs."""
    return {"daily_logs": DailyLogStore.list_recent(days=min(days, 90))}


# ---------------------------------------------------------------------------
# Seed default workflows
# ---------------------------------------------------------------------------

@router.post("/seed-defaults")
async def seed_default_workflows():
    """Create the three built-in workflows if they don't exist."""
    existing = WorkflowStore.list_all()
    existing_types = {w["workflow_type"] for w in existing}
    created = []

    if "morning_planner" not in existing_types:
        wf = WorkflowStore.create(
            name="Morning Daily Planner",
            workflow_type="morning_planner",
            description="Pulls active goals, tasks, and deadlines. Generates a prioritized daily action plan.",
            cron_hour=7,
            cron_minute=0,
        )
        created.append(wf)

    if "evening_review" not in existing_types:
        wf = WorkflowStore.create(
            name="Evening Progress Review",
            workflow_type="evening_review",
            description="Reviews what got done today, updates progress records, identifies bottlenecks.",
            cron_hour=21,
            cron_minute=0,
        )
        created.append(wf)

    if "performance_analysis" not in existing_types:
        wf = WorkflowStore.create(
            name="Weekly Performance Analysis",
            workflow_type="performance_analysis",
            description="Generates weekly insights on goal completion, consistency, and productivity trends.",
            cron_hour=18,
            cron_minute=0,
        )
        created.append(wf)

    return {"seeded": len(created), "workflows": created}
