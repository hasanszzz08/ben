"""BEN Scheduler Engine — Phase 8.

Lightweight local scheduler persisted in SQLite. Uses asyncio background
tasks (no APScheduler dependency) to execute scheduled workflows:

- Morning Daily Planner
- Evening Progress Review
- Personal Performance Analysis
- Custom user-defined scheduled tasks

Each workflow definition is stored in a `scheduled_workflows` table.
Execution history is stored in `workflow_runs`.
"""

import asyncio
import uuid
from datetime import datetime, timezone, timedelta
from enum import Enum
from typing import Any, Dict, List, Optional

from ben.memory.database import get_db
from ben.utils.logger import logger


# ---------------------------------------------------------------------------
# Schema for Phase 8 tables (applied via migration)
# ---------------------------------------------------------------------------

PHASE8_SCHEMA = """
-- ─────────────────────────────────────────────────
-- scheduled_workflows: recurring or manual tasks
-- ─────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS scheduled_workflows (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    workflow_type TEXT NOT NULL DEFAULT 'custom'
                CHECK(workflow_type IN ('morning_planner','evening_review','performance_analysis','custom')),
    cron_hour   INTEGER DEFAULT NULL,
    cron_minute INTEGER DEFAULT 0,
    enabled     INTEGER NOT NULL DEFAULT 1,
    last_run_at TEXT DEFAULT NULL,
    next_run_at TEXT DEFAULT NULL,
    config      TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

-- ─────────────────────────────────────────────────
-- workflow_runs: execution log
-- ─────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS workflow_runs (
    id              TEXT PRIMARY KEY,
    workflow_id     TEXT NOT NULL REFERENCES scheduled_workflows(id) ON DELETE CASCADE,
    status          TEXT NOT NULL DEFAULT 'running'
                    CHECK(status IN ('running','completed','failed','cancelled')),
    result          TEXT DEFAULT NULL,
    error           TEXT DEFAULT NULL,
    started_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    completed_at    TEXT DEFAULT NULL,
    duration_ms     REAL DEFAULT NULL
);

CREATE INDEX IF NOT EXISTS idx_workflow_runs_wid
    ON workflow_runs(workflow_id, started_at DESC);

-- ─────────────────────────────────────────────────
-- daily_logs: progress tracking for evening reviews
-- ─────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS daily_logs (
    id          TEXT PRIMARY KEY,
    log_date    TEXT NOT NULL,
    tasks_done  TEXT NOT NULL DEFAULT '[]',
    notes       TEXT NOT NULL DEFAULT '',
    mood        TEXT DEFAULT NULL CHECK(mood IS NULL OR mood IN ('great','good','okay','struggling','bad')),
    score       INTEGER DEFAULT NULL,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_daily_logs_date ON daily_logs(log_date);

-- ─────────────────────────────────────────────────
-- device_tokens: per-device revocable API tokens
-- ─────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS device_tokens (
    id          TEXT PRIMARY KEY,
    device_name TEXT NOT NULL,
    token_hash  TEXT NOT NULL UNIQUE,
    permissions TEXT NOT NULL DEFAULT 'read',
    last_used_at TEXT DEFAULT NULL,
    revoked     INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
"""


class WorkflowType(str, Enum):
    MORNING_PLANNER = "morning_planner"
    EVENING_REVIEW = "evening_review"
    PERFORMANCE_ANALYSIS = "performance_analysis"
    CUSTOM = "custom"


class RunStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


# ---------------------------------------------------------------------------
# DB Initialization
# ---------------------------------------------------------------------------

def init_phase8_tables() -> None:
    """Create Phase 8 tables (idempotent)."""
    with get_db() as db:
        db.executescript(PHASE8_SCHEMA)
    logger.info("Phase 8 scheduler tables initialized.")


# ---------------------------------------------------------------------------
# Workflow CRUD
# ---------------------------------------------------------------------------

class WorkflowStore:
    """Persist and retrieve scheduled workflows."""

    @staticmethod
    def create(
        name: str,
        workflow_type: str = "custom",
        description: str = "",
        cron_hour: Optional[int] = None,
        cron_minute: int = 0,
        config: str = "{}",
    ) -> Dict[str, Any]:
        wid = str(uuid.uuid4())
        with get_db() as db:
            db.execute(
                "INSERT INTO scheduled_workflows "
                "(id, name, description, workflow_type, cron_hour, cron_minute, config) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (wid, name, description, workflow_type, cron_hour, cron_minute, config),
            )
            row = db.execute(
                "SELECT * FROM scheduled_workflows WHERE id=?", (wid,)
            ).fetchone()
        return dict(row)

    @staticmethod
    def get(workflow_id: str) -> Optional[Dict[str, Any]]:
        with get_db() as db:
            row = db.execute(
                "SELECT * FROM scheduled_workflows WHERE id=?", (workflow_id,)
            ).fetchone()
        return dict(row) if row else None

    @staticmethod
    def list_all(enabled_only: bool = False) -> List[Dict[str, Any]]:
        q = "SELECT * FROM scheduled_workflows"
        params: list = []
        if enabled_only:
            q += " WHERE enabled = 1"
        q += " ORDER BY created_at DESC"
        with get_db() as db:
            rows = db.execute(q, params).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def update(
        workflow_id: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        cron_hour: Optional[int] = None,
        cron_minute: Optional[int] = None,
        enabled: Optional[bool] = None,
        config: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        sets, params = [], []
        if name is not None:
            sets.append("name = ?"); params.append(name)
        if description is not None:
            sets.append("description = ?"); params.append(description)
        if cron_hour is not None:
            sets.append("cron_hour = ?"); params.append(cron_hour)
        if cron_minute is not None:
            sets.append("cron_minute = ?"); params.append(cron_minute)
        if enabled is not None:
            sets.append("enabled = ?"); params.append(int(enabled))
        if config is not None:
            sets.append("config = ?"); params.append(config)
        if not sets:
            return WorkflowStore.get(workflow_id)
        sets.append("updated_at = strftime('%Y-%m-%dT%H:%M:%fZ','now')")
        params.append(workflow_id)
        with get_db() as db:
            db.execute(
                f"UPDATE scheduled_workflows SET {', '.join(sets)} WHERE id=?", params
            )
            row = db.execute(
                "SELECT * FROM scheduled_workflows WHERE id=?", (workflow_id,)
            ).fetchone()
        return dict(row) if row else None

    @staticmethod
    def delete(workflow_id: str) -> bool:
        with get_db() as db:
            cur = db.execute("DELETE FROM scheduled_workflows WHERE id=?", (workflow_id,))
        return cur.rowcount > 0

    @staticmethod
    def mark_run(workflow_id: str) -> None:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        with get_db() as db:
            db.execute(
                "UPDATE scheduled_workflows SET last_run_at=?, "
                "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                (now, workflow_id),
            )


# ---------------------------------------------------------------------------
# Workflow Run History
# ---------------------------------------------------------------------------

class WorkflowRunStore:
    """Track execution history for workflows."""

    @staticmethod
    def start_run(workflow_id: str) -> str:
        rid = str(uuid.uuid4())
        with get_db() as db:
            db.execute(
                "INSERT INTO workflow_runs (id, workflow_id, status) VALUES (?, ?, 'running')",
                (rid, workflow_id),
            )
        return rid

    @staticmethod
    def complete_run(run_id: str, result: str, duration_ms: float) -> None:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        with get_db() as db:
            db.execute(
                "UPDATE workflow_runs SET status='completed', result=?, "
                "completed_at=?, duration_ms=? WHERE id=?",
                (result, now, duration_ms, run_id),
            )

    @staticmethod
    def fail_run(run_id: str, error: str, duration_ms: float) -> None:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        with get_db() as db:
            db.execute(
                "UPDATE workflow_runs SET status='failed', error=?, "
                "completed_at=?, duration_ms=? WHERE id=?",
                (error, now, duration_ms, run_id),
            )

    @staticmethod
    def list_runs(workflow_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        with get_db() as db:
            rows = db.execute(
                "SELECT * FROM workflow_runs WHERE workflow_id=? "
                "ORDER BY started_at DESC LIMIT ?",
                (workflow_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def get_run(run_id: str) -> Optional[Dict[str, Any]]:
        with get_db() as db:
            row = db.execute(
                "SELECT * FROM workflow_runs WHERE id=?", (run_id,)
            ).fetchone()
        return dict(row) if row else None


# ---------------------------------------------------------------------------
# Daily Log Store (for evening reviews)
# ---------------------------------------------------------------------------

class DailyLogStore:
    """Track daily progress entries for evening reviews."""

    @staticmethod
    def log_day(
        log_date: str,
        tasks_done: str = "[]",
        notes: str = "",
        mood: Optional[str] = None,
        score: Optional[int] = None,
    ) -> Dict[str, Any]:
        lid = str(uuid.uuid4())
        with get_db() as db:
            db.execute(
                "INSERT OR REPLACE INTO daily_logs "
                "(id, log_date, tasks_done, notes, mood, score) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (lid, log_date, tasks_done, notes, mood, score),
            )
            row = db.execute(
                "SELECT * FROM daily_logs WHERE id=?", (lid,)
            ).fetchone()
        return dict(row)

    @staticmethod
    def get_day(log_date: str) -> Optional[Dict[str, Any]]:
        with get_db() as db:
            row = db.execute(
                "SELECT * FROM daily_logs WHERE log_date=?", (log_date,)
            ).fetchone()
        return dict(row) if row else None

    @staticmethod
    def list_recent(days: int = 7) -> List[Dict[str, Any]]:
        with get_db() as db:
            rows = db.execute(
                "SELECT * FROM daily_logs ORDER BY log_date DESC LIMIT ?",
                (days,),
            ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def get_range(start_date: str, end_date: str) -> List[Dict[str, Any]]:
        with get_db() as db:
            rows = db.execute(
                "SELECT * FROM daily_logs WHERE log_date >= ? AND log_date <= ? "
                "ORDER BY log_date ASC",
                (start_date, end_date),
            ).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Workflow Executor (async background runner)
# ---------------------------------------------------------------------------

_scheduler_task: Optional[asyncio.Task] = None
_scheduler_running = False


async def _run_workflow_logic(
    workflow: Dict[str, Any], client_mgr: Any = None
) -> str:
    """Execute the actual workflow logic and return result text."""
    import json
    wtype = workflow.get("workflow_type", "custom")

    if wtype == "morning_planner":
        return await _morning_planner(client_mgr)
    elif wtype == "evening_review":
        return await _evening_review(client_mgr)
    elif wtype == "performance_analysis":
        return await _performance_analysis(client_mgr)
    else:
        return f"Custom workflow '{workflow['name']}' executed successfully."


async def build_morning_plan(client_mgr: Any = None) -> Dict[str, Any]:
    """Build a prioritized daily action plan from SQLite goals, projects, and tasks."""
    from ben.memory.models import CoreMemoryStore

    goals = CoreMemoryStore.list_all(active_only=True, category="goal")
    projects = CoreMemoryStore.list_all(active_only=True, category="project")
    contexts = CoreMemoryStore.list_all(active_only=True, category="context")
    notes = CoreMemoryStore.list_all(active_only=True, category="note")

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    # Identify urgent items with deadlines or high-priority markers
    deadline_keywords = ("deadline", "due", "urgent", "exam", "today", "tomorrow", "asap", "milestone")
    prioritized_tasks: List[Dict[str, Any]] = []

    for item in goals + projects + contexts:
        text = item.get("content", "")
        is_urgent = any(kw in text.lower() for kw in deadline_keywords)
        priority = "high" if is_urgent or item.get("category") == "goal" else "medium"
        prioritized_tasks.append({
            "id": item["id"],
            "category": item["category"],
            "title": text,
            "priority": priority,
            "deadline_flagged": is_urgent,
        })

    # Sort high-priority and deadline-flagged tasks to the top
    prioritized_tasks.sort(key=lambda t: (0 if t["deadline_flagged"] else 1, 0 if t["priority"] == "high" else 1))

    plan_lines = [f"# BEN Daily Planner — {today}\n"]
    plan_lines.append("## Active Goals")
    if goals:
        for i, g in enumerate(goals, 1):
            plan_lines.append(f"  {i}. {g['content']}")
    else:
        plan_lines.append("  (No active goals set)")

    plan_lines.append("\n## Active Projects")
    if projects:
        for i, p in enumerate(projects, 1):
            plan_lines.append(f"  {i}. {p['content']}")
    else:
        plan_lines.append("  (No active projects)")

    plan_lines.append("\n## Prioritized Action Plan")
    if prioritized_tasks:
        for i, task in enumerate(prioritized_tasks[:7], 1):
            badge = "[URGENT]" if task["deadline_flagged"] else f"[{task['priority'].upper()}]"
            plan_lines.append(f"  {i}. {badge} ({task['category']}) {task['title']}")
    else:
        plan_lines.append("  1. Review goals and prioritize top 3 tasks")
        plan_lines.append("  2. Check deadlines and upcoming milestones")
        plan_lines.append("  3. Block focused work time for priority items")

    if notes:
        plan_lines.append("\n## Notes & Context")
        for n in notes[:5]:
            plan_lines.append(f"  • {n['content']}")

    ai_recommendations = None
    if client_mgr and getattr(client_mgr, "is_configured", False):
        try:
            context_str = "\n".join(plan_lines)
            prompt = (
                "Based on these goals and projects, create a concise prioritized "
                f"daily action plan with 3-5 specific tasks:\n\n{context_str}"
            )
            ai_recommendations = await asyncio.to_thread(
                client_mgr.generate,
                prompt=prompt,
                max_tokens=500,
            )
            plan_lines.append(f"\n## AI-Recommended Priority Tasks\n{ai_recommendations}")
        except Exception as exc:
            plan_lines.append(f"\n(AI enhancement skipped: {exc})")

    return {
        "date": today,
        "goals_count": len(goals),
        "projects_count": len(projects),
        "prioritized_tasks": prioritized_tasks,
        "ai_recommendations": ai_recommendations,
        "markdown": "\n".join(plan_lines),
    }


async def _morning_planner(client_mgr: Any = None) -> str:
    """Generate a prioritized daily action plan markdown string."""
    plan = await build_morning_plan(client_mgr)
    return plan["markdown"]


async def build_evening_review(
    client_mgr: Any = None,
    target_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Inspect today's log + active goals and identify productivity bottlenecks."""
    import json
    from ben.memory.models import CoreMemoryStore

    review_date = target_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    log = DailyLogStore.get_day(review_date)
    goals = CoreMemoryStore.list_all(active_only=True, category="goal")
    recent_logs = DailyLogStore.list_recent(days=7)

    tasks: List[str] = []
    bottlenecks: List[str] = []
    prompt_questions = [
        "What were your top completed tasks today?",
        "Did anything block your focus or slow you down?",
        "How would you rate today's progress (1-10)?",
    ]

    review_lines = [f"# BEN Evening Review — {review_date}\n"]

    if log:
        try:
            tasks = json.loads(log.get("tasks_done", "[]"))
        except (json.JSONDecodeError, TypeError):
            tasks = []

        review_lines.append(f"## Tasks Completed: {len(tasks)}")
        for t in tasks:
            review_lines.append(f"  ✓ {t}")
        if log.get("notes"):
            review_lines.append(f"\n## Notes: {log['notes']}")
        if log.get("mood"):
            review_lines.append(f"\n## Mood: {log['mood']}")
        if log.get("score") is not None:
            review_lines.append(f"## Productivity Score: {log['score']}/10")

        # Identify bottlenecks
        if len(tasks) == 0:
            bottlenecks.append("No completed tasks were logged today.")
        if log.get("score") is not None and log["score"] <= 4:
            bottlenecks.append(f"Low productivity score ({log['score']}/10) — inspect blockers in schedule.")
        if log.get("mood") in ("struggling", "bad"):
            bottlenecks.append(f"Low energy/mood reported ('{log['mood']}') — consider lighter task batching tomorrow.")
        notes_lower = (log.get("notes") or "").lower()
        for blocker_word in ("blocked", "stuck", "distracted", "procrastinat", "tired", "delayed", "error"):
            if blocker_word in notes_lower:
                bottlenecks.append(f"Reported blocker keyword '{blocker_word}' in daily notes.")
                break
    else:
        bottlenecks.append("Today's progress has not been logged yet.")
        review_lines.append("No daily log found for today.")
        review_lines.append("Prompt: Log your completed tasks, mood, and blockers using /api/workflows/daily-log.")

    if goals and not tasks:
        bottlenecks.append(f"{len(goals)} active goal(s) have no logged task completions today.")

    if len(recent_logs) < 3:
        bottlenecks.append("Logging consistency under 3 days in the past week — daily check-ins improve tracking.")

    if bottlenecks:
        review_lines.append("\n## Identified Bottlenecks")
        for b in bottlenecks:
            review_lines.append(f"  ! {b}")

    if goals:
        review_lines.append("\n## Goals Still Active")
        for g in goals:
            review_lines.append(f"  ○ {g['content']}")

    return {
        "date": review_date,
        "has_log": log is not None,
        "tasks_completed": tasks,
        "mood": log.get("mood") if log else None,
        "score": log.get("score") if log else None,
        "bottlenecks": bottlenecks,
        "active_goals_count": len(goals),
        "prompt_questions": prompt_questions,
        "markdown": "\n".join(review_lines),
    }


async def _evening_review(client_mgr: Any = None) -> str:
    """Generate an evening review markdown string."""
    review = await build_evening_review(client_mgr)
    return review["markdown"]


async def build_performance_analysis(
    client_mgr: Any = None,
    days: int = 7,
) -> Dict[str, Any]:
    """Generate weekly performance insights from SQLite logs, goals, and activity."""
    import json
    from collections import Counter
    from ben.memory.models import CoreMemoryStore

    days = max(1, min(90, int(days)))
    end_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    start_date = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")

    logs = DailyLogStore.get_range(start_date, end_date)
    all_goals = CoreMemoryStore.list_all(category="goal")
    active_goals = [g for g in all_goals if g.get("active")]
    completed_goals_estimate = len(all_goals) - len(active_goals)

    # Query recent session / message activity for study & coding consistency
    with get_db() as db:
        msg_row = db.execute(
            "SELECT COUNT(*) FROM messages WHERE created_at >= ?",
            (start_date,),
        ).fetchone()
        session_messages = msg_row[0] if msg_row else 0

    analysis_lines = [f"# BEN Performance Analysis — {start_date} to {end_date}\n"]
    analysis_lines.append(f"## Days Logged: {len(logs)}/{days}\n")

    total_tasks = 0
    moods: List[str] = []
    scores: List[int] = []

    for log in logs:
        try:
            tasks = json.loads(log.get("tasks_done", "[]"))
            total_tasks += len(tasks)
        except (json.JSONDecodeError, TypeError):
            pass
        if log.get("mood"):
            moods.append(log["mood"])
        if log.get("score") is not None:
            scores.append(int(log["score"]))

    avg_score: Optional[float] = round(sum(scores) / len(scores), 2) if scores else None
    trend = "insufficient_data"
    if len(scores) >= 2:
        half = max(1, len(scores) // 2)
        first_avg = sum(scores[:half]) / half
        second_avg = sum(scores[half:]) / len(scores[half:])
        if second_avg - first_avg >= 0.5:
            trend = "improving"
        elif first_avg - second_avg >= 0.5:
            trend = "declining"
        else:
            trend = "steady"

    analysis_lines.append(f"## Total Tasks Completed: {total_tasks}")
    analysis_lines.append(f"## Active Goals: {len(active_goals)} (Archived/Completed: {completed_goals_estimate})")
    analysis_lines.append(f"## Study/Coding Sessions Activity: {session_messages} messages")

    if avg_score is not None:
        analysis_lines.append(f"## Average Productivity Score: {avg_score:.1f}/10 (Trend: {trend})")
    else:
        analysis_lines.append("## Productivity Score: Not tracked")

    mood_counts: Dict[str, int] = {}
    dominant_mood: Optional[str] = None
    if moods:
        counter = Counter(moods)
        mood_counts = dict(counter)
        dominant_mood = counter.most_common(1)[0][0]
        analysis_lines.append(f"## Dominant Mood: {dominant_mood}")
        for mood, count in counter.items():
            analysis_lines.append(f"  - {mood}: {count} day(s)")

    consistency_ratio = len(logs) / days
    if consistency_ratio >= 0.7:
        consistency_label = "strong"
        analysis_lines.append("\n## Consistency\n  ✓ Strong logging consistency this period!")
    elif consistency_ratio >= 0.4:
        consistency_label = "moderate"
        analysis_lines.append("\n## Consistency\n  ~ Moderate consistency. Try to log daily.")
    else:
        consistency_label = "low"
        analysis_lines.append("\n## Consistency\n  ✗ Low consistency. Consider setting daily reminders.")

    return {
        "start_date": start_date,
        "end_date": end_date,
        "days_window": days,
        "days_logged": len(logs),
        "total_tasks_completed": total_tasks,
        "active_goals_count": len(active_goals),
        "completed_goals_count": completed_goals_estimate,
        "average_score": avg_score,
        "productivity_trend": trend,
        "dominant_mood": dominant_mood,
        "mood_breakdown": mood_counts,
        "consistency": consistency_label,
        "session_messages_count": session_messages,
        "markdown": "\n".join(analysis_lines),
    }


async def _performance_analysis(client_mgr: Any = None) -> str:
    """Generate weekly performance insights markdown string."""
    report = await build_performance_analysis(client_mgr)
    return report["markdown"]


async def execute_workflow(workflow_id: str, client_mgr: Any = None) -> Dict[str, Any]:
    """Execute a workflow by ID and record the run."""
    import time

    workflow = WorkflowStore.get(workflow_id)
    if not workflow:
        return {"success": False, "error": "Workflow not found."}

    run_id = WorkflowRunStore.start_run(workflow_id)
    start = time.perf_counter()

    try:
        result = await _run_workflow_logic(workflow, client_mgr)
        duration = (time.perf_counter() - start) * 1000
        WorkflowRunStore.complete_run(run_id, result, duration)
        WorkflowStore.mark_run(workflow_id)
        logger.info(f"Workflow '{workflow['name']}' completed in {duration:.0f}ms")
        return {"success": True, "run_id": run_id, "result": result, "duration_ms": duration}
    except Exception as exc:
        duration = (time.perf_counter() - start) * 1000
        err = str(exc)
        WorkflowRunStore.fail_run(run_id, err, duration)
        logger.error(f"Workflow '{workflow['name']}' failed: {err}")
        return {"success": False, "run_id": run_id, "error": err, "duration_ms": duration}


# ---------------------------------------------------------------------------
# Background Scheduler Loop
# ---------------------------------------------------------------------------

async def _scheduler_loop() -> None:
    """Background loop checking for due workflows every 60 seconds."""
    global _scheduler_running
    _scheduler_running = True
    logger.info("BEN Scheduler started.")

    while _scheduler_running:
        try:
            await asyncio.sleep(60)
            now = datetime.now(timezone.utc)
            current_hour = now.hour
            current_minute = now.minute

            workflows = WorkflowStore.list_all(enabled_only=True)
            for wf in workflows:
                if wf.get("cron_hour") is not None:
                    if wf["cron_hour"] == current_hour and wf["cron_minute"] == current_minute:
                        # Check if already run this minute
                        last = wf.get("last_run_at")
                        if last:
                            try:
                                last_dt = datetime.fromisoformat(last.rstrip("Z")).replace(tzinfo=timezone.utc)
                                if (now - last_dt).total_seconds() < 120:
                                    continue
                            except (ValueError, TypeError):
                                pass
                        logger.info(f"Scheduler triggering: {wf['name']}")
                        await execute_workflow(wf["id"])
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.error(f"Scheduler error: {exc}")
            await asyncio.sleep(10)

    _scheduler_running = False
    logger.info("BEN Scheduler stopped.")


def start_scheduler() -> Optional[asyncio.Task]:
    """Start the background scheduler. Safe to call multiple times."""
    global _scheduler_task
    if _scheduler_task and not _scheduler_task.done():
        return _scheduler_task
    try:
        loop = asyncio.get_event_loop()
        _scheduler_task = loop.create_task(_scheduler_loop())
        return _scheduler_task
    except RuntimeError:
        return None


def stop_scheduler() -> None:
    """Cancel the background scheduler task."""
    global _scheduler_task, _scheduler_running
    _scheduler_running = False
    if _scheduler_task and not _scheduler_task.done():
        _scheduler_task.cancel()
        _scheduler_task = None
