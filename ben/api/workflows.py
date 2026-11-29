"""FastAPI workflow router for BEN — Phase 8 (Scheduled Workflows & Planning).

Endpoints:
    GET    /api/workflows/                      – List all scheduled workflows
    POST   /api/workflows/                      – Create a new scheduled workflow
    POST   /api/workflows/seed-defaults         – Seed built-in workflows (idempotent)
    POST   /api/workflows/daily-log             – Log daily progress for evening review
    GET    /api/workflows/daily-logs            – List recent daily logs
    GET    /api/workflows/daily-log/{log_date}  – Get daily log for specific YYYY-MM-DD
    POST   /api/workflows/morning-planner       – Generate prioritized daily action plan
    POST   /api/workflows/evening-review        – Run evening progress review + bottlenecks
    GET    /api/workflows/performance-analysis  – Weekly productivity & consistency insights
    GET    /api/workflows/{workflow_id}         – Get workflow details
    PATCH  /api/workflows/{workflow_id}         – Update workflow settings / enable state
    POST   /api/workflows/{workflow_id}/pause   – Pause a scheduled workflow
    POST   /api/workflows/{workflow_id}/resume  – Resume a paused workflow
    DELETE /api/workflows/{workflow_id}         – Delete a workflow
    POST   /api/workflows/{workflow_id}/run     – Manually trigger a workflow
    GET    /api/workflows/{workflow_id}/runs    – Get execution history for a workflow
"""

import json
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ben.scheduler.engine import (
    DailyLogStore,
    WorkflowRunStore,
    WorkflowStore,
    build_evening_review,
    build_morning_plan,
    build_performance_analysis,
    execute_workflow,
)

router = APIRouter(prefix="/api/workflows", tags=["workflows"])


# ---------------------------------------------------------------------------
# Request Models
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
    log_date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    tasks_done: list[str] = Field(default_factory=list)
    notes: str = Field(default="", max_length=2000)
    mood: Optional[str] = Field(default=None)
    score: Optional[int] = Field(default=None, ge=1, le=10)


class EveningReviewTriggerRequest(BaseModel):
    log_date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    tasks_done: Optional[list[str]] = None
    notes: Optional[str] = Field(default=None, max_length=2000)
    mood: Optional[str] = None
    score: Optional[int] = Field(default=None, ge=1, le=10)


# ---------------------------------------------------------------------------
# Collection & Fixed Workflow Endpoints (registered BEFORE /{workflow_id})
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


@router.post("/seed-defaults")
async def seed_default_workflows():
    """Create the three built-in workflows if they don't exist."""
    existing = WorkflowStore.list_all()
    existing_types = {w["workflow_type"] for w in existing}
    created = []

    if "morning_planner" not in existing_types:
        created.append(
            WorkflowStore.create(
                name="Morning Daily Planner",
                workflow_type="morning_planner",
                description="Pulls active goals, tasks, and deadlines. Generates a prioritized daily action plan.",
                cron_hour=7,
                cron_minute=0,
            )
        )

    if "evening_review" not in existing_types:
        created.append(
            WorkflowStore.create(
                name="Evening Progress Review",
                workflow_type="evening_review",
                description="Prompts progress logging, updates records, and identifies bottlenecks.",
                cron_hour=21,
                cron_minute=0,
            )
        )

    if "performance_analysis" not in existing_types:
        created.append(
            WorkflowStore.create(
                name="Weekly Performance Analysis",
                workflow_type="performance_analysis",
                description="Generates weekly insights on goal completion, consistency, and productivity trends.",
                cron_hour=18,
                cron_minute=0,
            )
        )

    return {"seeded": len(created), "workflows": created}


@router.post("/daily-log")
async def log_daily_progress(req: DailyLogRequest):
    """Log daily progress (completed tasks, mood, notes, score) for evening review."""
    if req.mood and req.mood not in ("great", "good", "okay", "struggling", "bad"):
        raise HTTPException(status_code=400, detail="Invalid mood value.")
    target_date = req.log_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    log = DailyLogStore.log_day(
        log_date=target_date,
        tasks_done=json.dumps(req.tasks_done),
        notes=req.notes,
        mood=req.mood,
        score=req.score,
    )
    return {"logged": True, "daily_log": log}


@router.get("/daily-logs")
async def list_recent_logs(days: int = 7):
    """Get recent daily progress logs."""
    return {"daily_logs": DailyLogStore.list_recent(days=min(max(days, 1), 90))}


@router.get("/daily-log/{log_date}")
async def get_daily_log(log_date: str):
    """Get the daily log for a specific YYYY-MM-DD date."""
    log = DailyLogStore.get_day(log_date)
    if not log:
        raise HTTPException(status_code=404, detail="No log found for this date.")
    return {"daily_log": log}


@router.post("/morning-planner")
async def trigger_morning_planner():
    """Run Morning Daily Planner immediately using active SQLite goals and projects."""
    from ben.api.chat import _client_mgr

    plan = await build_morning_plan(client_mgr=_client_mgr)
    return {"workflow": "morning_planner", **plan}


@router.post("/evening-review")
async def trigger_evening_review(req: Optional[EveningReviewTriggerRequest] = None):
    """Optionally log today's completed tasks/notes and generate evening review + bottlenecks."""
    from ben.api.chat import _client_mgr

    target_date = (req.log_date if req and req.log_date else None) or datetime.now(timezone.utc).strftime("%Y-%m-%d")

    if req and (req.tasks_done is not None or req.notes is not None or req.mood is not None or req.score is not None):
        if req.mood and req.mood not in ("great", "good", "okay", "struggling", "bad"):
            raise HTTPException(status_code=400, detail="Invalid mood value.")
        DailyLogStore.log_day(
            log_date=target_date,
            tasks_done=json.dumps(req.tasks_done or []),
            notes=req.notes or "",
            mood=req.mood,
            score=req.score,
        )

    review = await build_evening_review(client_mgr=_client_mgr, target_date=target_date)
    return {"workflow": "evening_review", **review}


@router.get("/performance-analysis")
async def trigger_performance_analysis(days: int = 7):
    """Generate weekly performance insights from stored SQLite progress & goal records."""
    report = await build_performance_analysis(days=days)
    return {"workflow": "performance_analysis", **report}


# ---------------------------------------------------------------------------
# Dynamic /{workflow_id} Endpoints (MUST come after static routes)
# ---------------------------------------------------------------------------

@router.get("/{workflow_id}")
async def get_workflow(workflow_id: str):
    """Get a specific workflow by ID."""
    wf = WorkflowStore.get(workflow_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return {"workflow": wf}


@router.patch("/{workflow_id}")
async def update_workflow(workflow_id: str, req: UpdateWorkflowRequest):
    """Update a workflow's settings or enabled state."""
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


@router.post("/{workflow_id}/pause")
async def pause_workflow(workflow_id: str):
    """Pause a scheduled workflow (sets enabled=False)."""
    wf = WorkflowStore.update(workflow_id, enabled=False)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return {"paused": True, "workflow": wf}


@router.post("/{workflow_id}/resume")
async def resume_workflow(workflow_id: str):
    """Resume a paused scheduled workflow (sets enabled=True)."""
    wf = WorkflowStore.update(workflow_id, enabled=True)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return {"resumed": True, "workflow": wf}


@router.delete("/{workflow_id}")
async def delete_workflow(workflow_id: str):
    """Delete a workflow and its run history."""
    if not WorkflowStore.delete(workflow_id):
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return {"deleted": True}


@router.post("/{workflow_id}/run")
async def run_workflow(workflow_id: str):
    """Manually trigger a workflow execution."""
    if not WorkflowStore.get(workflow_id):
        raise HTTPException(status_code=404, detail="Workflow not found.")
    from ben.api.chat import _client_mgr

    result = await execute_workflow(workflow_id, client_mgr=_client_mgr)
    if not result.get("success"):
        raise HTTPException(status_code=500, detail=result.get("error", "Workflow failed."))
    return result


@router.get("/{workflow_id}/runs")
async def get_run_history(workflow_id: str, limit: int = 20):
    """Get execution history for a workflow."""
    if not WorkflowStore.get(workflow_id):
        raise HTTPException(status_code=404, detail="Workflow not found.")
    runs = WorkflowRunStore.list_runs(workflow_id, limit=min(limit, 100))
    return {"workflow_id": workflow_id, "runs": runs}
