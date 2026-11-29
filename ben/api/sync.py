"""FastAPI sync router for BEN — Phase 8 (Cross-Device Sync Readiness).

Provides opt-in sync endpoints for authorized devices to export/import
goals, memories, workflows, and daily tasks using per-device revocable
API tokens managed in `ben.core.security`.

The backend stays bound to 127.0.0.1 by default; export/import endpoints
always enforce a valid revocable device token and never expose model API keys.

Endpoints:
    POST   /api/sync/pair/start        – Generate an ephemeral pairing code
    POST   /api/sync/pair/complete     – Exchange pairing code for a device token
    POST   /api/sync/register-device   – Register a device and issue a revocable token
    GET    /api/sync/devices           – List registered devices (no token values)
    POST   /api/sync/revoke/{id}       – Revoke a device token
    GET    /api/sync/export            – Export goals, memories, workflows, tasks, logs
    POST   /api/sync/import            – Import memories, tasks, and logs
    GET    /api/sync/status            – Sync readiness status & host binding info
"""

import json
from typing import Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from ben.config import settings
from ben.core.security import (
    complete_device_pairing,
    create_pairing_code,
    has_device_permission,
    list_registered_devices,
    register_device_token,
    revoke_device_token,
    strip_server_secrets,
    verify_device_token,
)
from ben.memory.models import ConversationStore, CoreMemoryStore
from ben.scheduler.engine import DailyLogStore, WorkflowStore
from ben.utils.logger import logger

router = APIRouter(prefix="/api/sync", tags=["sync"])


# ---------------------------------------------------------------------------
# Auth Helper
# ---------------------------------------------------------------------------

def _extract_token(
    x_device_token: Optional[str],
    authorization: Optional[str],
) -> Optional[str]:
    if x_device_token and x_device_token.strip():
        return x_device_token.strip()
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def _require_device_auth(
    x_device_token: Optional[str] = None,
    authorization: Optional[str] = None,
    required_permission: str = "read",
) -> dict:
    """Require a valid non-revoked device token for sync endpoints."""
    token = _extract_token(x_device_token, authorization)
    if not token:
        raise HTTPException(
            status_code=401,
            detail="Missing X-Device-Token header. Pair or register a device first.",
        )
    device = verify_device_token(token)
    if not device:
        raise HTTPException(
            status_code=403,
            detail="Invalid or revoked device token.",
        )
    if not has_device_permission(device, required_permission):
        raise HTTPException(
            status_code=403,
            detail=f"Insufficient permissions. Required: '{required_permission}'.",
        )
    return device


# ---------------------------------------------------------------------------
# Request Models
# ---------------------------------------------------------------------------

class DeviceRegisterRequest(BaseModel):
    device_name: str = Field(..., min_length=1, max_length=100)
    permissions: str = Field(default="read")


class PairingStartRequest(BaseModel):
    permissions: str = Field(default="readwrite")


class PairingCompleteRequest(BaseModel):
    pairing_code: str = Field(..., min_length=4, max_length=32)
    device_name: str = Field(..., min_length=1, max_length=100)


class ImportDataRequest(BaseModel):
    memories: list = Field(default_factory=list)
    daily_logs: list = Field(default_factory=list)
    workflows: list = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/pair/start")
async def start_device_pairing(req: Optional[PairingStartRequest] = None):
    """Create a short-lived single-use pairing code for another device."""
    perms = req.permissions if req else "readwrite"
    try:
        pairing = create_pairing_code(permissions=perms)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"pairing_ready": True, **pairing}


@router.post("/pair/complete")
async def finish_device_pairing(req: PairingCompleteRequest):
    """Complete pairing with a valid code and receive a revocable device token."""
    try:
        res = complete_device_pairing(req.pairing_code, req.device_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not res:
        raise HTTPException(status_code=403, detail="Invalid or expired pairing code.")
    return {
        "registered": True,
        **res,
        "warning": "Save this token securely. It will not be shown again.",
    }


@router.post("/register-device")
async def register_device(req: DeviceRegisterRequest):
    """Register a new device directly and return its revocable token once."""
    try:
        res = register_device_token(req.device_name, permissions=req.permissions)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return {
        "registered": True,
        **res,
        "warning": "Save this token securely. It will not be shown again.",
    }


@router.get("/devices")
async def list_devices():
    """List all registered devices (metadata only — no raw tokens or hashes)."""
    return {"devices": list_registered_devices()}


@router.post("/revoke/{device_id}")
async def revoke_device(device_id: str):
    """Revoke a device's sync token immediately."""
    if not revoke_device_token(device_id):
        raise HTTPException(status_code=404, detail="Device not found.")
    return {"revoked": True, "device_id": device_id}


@router.get("/export")
async def export_data(
    x_device_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
):
    """Export goals, memories, conversations, workflows, and daily logs.

    Requires a valid device token via X-Device-Token or Authorization Bearer header.
    Strictly strips any server API keys or secrets.
    """
    device = _require_device_auth(x_device_token, authorization, required_permission="read")

    memories = CoreMemoryStore.list_all()
    goals = [m for m in memories if m.get("category") == "goal"]
    tasks = [m for m in memories if m.get("category") in ("project", "context", "note")]
    conversations = ConversationStore.list_conversations(limit=200)
    workflows = WorkflowStore.list_all()
    daily_logs = DailyLogStore.list_recent(days=90)

    payload = {
        "export_version": "1.1",
        "device": device["device_name"],
        "permissions": device["permissions"],
        "data": {
            "goals": goals,
            "tasks": tasks,
            "memories": memories,
            "conversations": conversations,
            "workflows": workflows,
            "daily_logs": daily_logs,
        },
    }
    return strip_server_secrets(payload)


@router.post("/import")
async def import_data(
    req: ImportDataRequest,
    x_device_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
):
    """Import memories, daily logs, and scheduled workflows from an authorized device.

    Requires a valid device token with 'readwrite' or 'admin' permissions.
    """
    _require_device_auth(x_device_token, authorization, required_permission="readwrite")

    imported_memories = 0
    imported_logs = 0
    imported_workflows = 0

    for mem in req.memories:
        try:
            content = str(mem.get("content", "")).strip()
            if not content:
                continue
            CoreMemoryStore.create(
                category=mem.get("category", "note"),
                content=content,
            )
            imported_memories += 1
        except (ValueError, Exception) as exc:
            logger.warning(f"Skip import memory: {exc}")

    for log in req.daily_logs:
        try:
            log_date = str(log.get("log_date", "")).strip()
            if not log_date:
                continue
            tasks_done = log.get("tasks_done", "[]")
            if isinstance(tasks_done, list):
                tasks_done = json.dumps(tasks_done)
            DailyLogStore.log_day(
                log_date=log_date,
                tasks_done=tasks_done,
                notes=str(log.get("notes", "")),
                mood=log.get("mood"),
                score=log.get("score"),
            )
            imported_logs += 1
        except Exception as exc:
            logger.warning(f"Skip import daily log: {exc}")

    for wf in req.workflows:
        try:
            name = str(wf.get("name", "")).strip()
            if not name:
                continue
            wtype = wf.get("workflow_type", "custom")
            if wtype not in ("morning_planner", "evening_review", "performance_analysis", "custom"):
                wtype = "custom"
            WorkflowStore.create(
                name=name,
                workflow_type=wtype,
                description=str(wf.get("description", "")),
                cron_hour=wf.get("cron_hour"),
                cron_minute=int(wf.get("cron_minute", 0)),
                config=wf.get("config", "{}") if isinstance(wf.get("config", "{}"), str) else json.dumps(wf.get("config")),
            )
            imported_workflows += 1
        except Exception as exc:
            logger.warning(f"Skip import workflow: {exc}")

    return {
        "imported": True,
        "memories_imported": imported_memories,
        "logs_imported": imported_logs,
        "workflows_imported": imported_workflows,
    }


@router.get("/status")
async def sync_status():
    """Return cross-device sync readiness status without leaking secrets."""
    devices = list_registered_devices()
    active_count = sum(1 for d in devices if not d.get("revoked"))
    return {
        "sync_ready": True,
        "bound_host": settings.ben_host,
        "localhost_default": settings.ben_host in ("127.0.0.1", "localhost"),
        "active_devices": active_count,
        "total_devices": len(devices),
        "export_endpoint": "/api/sync/export",
        "import_endpoint": "/api/sync/import",
        "auth_method": "X-Device-Token header (revocable per-device token)",
    }
