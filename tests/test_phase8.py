"""Phase 8 tests — Voice I/O, Global Shortcuts, Scheduled Workflows, Daily Planning,
Evening Reviews, Performance Analysis, and Secure Cross-Device Sync.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from ben.app import app


@pytest.fixture(autouse=True)
def isolated_phase8_db(tmp_path):
    """Redirect SQLite DB to a fresh temporary file and reset voice config per test."""
    import ben.memory.database as db_mod
    from ben.voice.listener import update_voice_config

    orig_path = db_mod.DB_PATH
    db_mod.DB_PATH = tmp_path / "test_ben_phase8.db"
    db_mod.DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    if hasattr(db_mod._local, "conn") and db_mod._local.conn:
        db_mod._local.conn.close()
        db_mod._local.conn = None

    db_mod.init_db()
    update_voice_config(tts_enabled=True, stt_enabled=True, muted=False, rate=175, volume=0.9, language="en-US")

    yield

    if hasattr(db_mod._local, "conn") and db_mod._local.conn:
        db_mod._local.conn.close()
        db_mod._local.conn = None
    db_mod.DB_PATH = orig_path


@pytest_asyncio.fixture
async def client():
    """AsyncClient with AI calls safely mocked (zero external API calls)."""
    import ben.api.chat as chat_mod
    from ben.core.client import AnthropicClientManager

    orig_mgr = chat_mod._client_mgr
    mock_mgr = MagicMock(spec=AnthropicClientManager)
    mock_mgr.is_configured = True
    mock_mgr.is_gemini = True
    mock_mgr.default_model = "gemini-3.5-flash-lite"
    mock_mgr.key_char_count = 42
    mock_mgr.generate.return_value = "1. Complete Phase 8 tests\n2. Review project milestones"
    chat_mod._client_mgr = mock_mgr

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        yield c

    chat_mod._client_mgr = orig_mgr


# ===========================================================================
# 1. Scheduled Workflows CRUD & Manual Execution
# ===========================================================================

class TestScheduledWorkflows:
    @pytest.mark.asyncio
    async def test_seed_defaults_and_list(self, client):
        seed_res = await client.post("/api/workflows/seed-defaults")
        assert seed_res.status_code == 200
        assert seed_res.json()["seeded"] == 3

        # Idempotent re-seed should add 0
        seed_again = await client.post("/api/workflows/seed-defaults")
        assert seed_again.status_code == 200
        assert seed_again.json()["seeded"] == 0

        list_res = await client.get("/api/workflows/")
        assert list_res.status_code == 200
        workflows = list_res.json()["workflows"]
        assert len(workflows) == 3
        types = {w["workflow_type"] for w in workflows}
        assert types == {"morning_planner", "evening_review", "performance_analysis"}

    @pytest.mark.asyncio
    async def test_create_pause_resume_run_delete_workflow(self, client):
        create_res = await client.post("/api/workflows/", json={
            "name": "Study Check-In",
            "workflow_type": "custom",
            "description": "Remind me to review flashcards.",
            "cron_hour": 14,
            "cron_minute": 30,
        })
        assert create_res.status_code == 200
        wf = create_res.json()["workflow"]
        wid = wf["id"]
        assert wf["enabled"] == 1

        # Pause
        pause_res = await client.post(f"/api/workflows/{wid}/pause")
        assert pause_res.status_code == 200
        assert pause_res.json()["workflow"]["enabled"] == 0

        # Resume
        resume_res = await client.post(f"/api/workflows/{wid}/resume")
        assert resume_res.status_code == 200
        assert resume_res.json()["workflow"]["enabled"] == 1

        # Manual run
        run_res = await client.post(f"/api/workflows/{wid}/run")
        assert run_res.status_code == 200
        run_data = run_res.json()
        assert run_data["success"] is True
        assert "Study Check-In" in run_data["result"]

        # Run history
        hist_res = await client.get(f"/api/workflows/{wid}/runs")
        assert hist_res.status_code == 200
        runs = hist_res.json()["runs"]
        assert len(runs) == 1
        assert runs[0]["status"] == "completed"

        # Delete
        del_res = await client.delete(f"/api/workflows/{wid}")
        assert del_res.status_code == 200
        assert del_res.json()["deleted"] is True

        # Confirm 404 after delete
        get_missing = await client.get(f"/api/workflows/{wid}")
        assert get_missing.status_code == 404

    @pytest.mark.asyncio
    async def test_invalid_workflow_type_rejected(self, client):
        res = await client.post("/api/workflows/", json={
            "name": "Bad Type",
            "workflow_type": "nonexistent_type",
        })
        assert res.status_code == 400


# ===========================================================================
# 2. Morning Daily Planner, Evening Review & Performance Analysis
# ===========================================================================

class TestPlanningReviewAnalytics:
    @pytest.mark.asyncio
    async def test_morning_planner_pulls_goals_and_deadlines(self, client):
        from ben.memory.models import CoreMemoryStore

        CoreMemoryStore.create("goal", "Finish algorithms exam prep (deadline today)")
        CoreMemoryStore.create("project", "BEN AI Phase 8 release")

        res = await client.post("/api/workflows/morning-planner")
        assert res.status_code == 200
        data = res.json()
        assert data["workflow"] == "morning_planner"
        assert data["goals_count"] == 1
        assert data["projects_count"] == 1
        assert len(data["prioritized_tasks"]) == 2
        assert data["prioritized_tasks"][0]["deadline_flagged"] is True
        assert "Finish algorithms exam prep" in data["markdown"]
        assert "BEN AI Phase 8 release" in data["markdown"]

    @pytest.mark.asyncio
    async def test_daily_logs_route_ordering_and_evening_review_bottlenecks(self, client):
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        # Log progress via POST /daily-log
        log_res = await client.post("/api/workflows/daily-log", json={
            "log_date": today,
            "tasks_done": ["Built scheduler engine"],
            "notes": "Got stuck on audio driver bottleneck briefly",
            "mood": "struggling",
            "score": 4,
        })
        assert log_res.status_code == 200
        assert log_res.json()["logged"] is True

        # Verify GET /api/workflows/daily-logs works cleanly (not shadowed by /{workflow_id})
        logs_res = await client.get("/api/workflows/daily-logs?days=7")
        assert logs_res.status_code == 200
        assert len(logs_res.json()["daily_logs"]) == 1

        # Verify GET /api/workflows/daily-log/{date}
        one_res = await client.get(f"/api/workflows/daily-log/{today}")
        assert one_res.status_code == 200
        assert one_res.json()["daily_log"]["score"] == 4

        # Run evening review and check bottleneck detection
        rev_res = await client.post("/api/workflows/evening-review", json={
            "log_date": today,
        })
        assert rev_res.status_code == 200
        rev = rev_res.json()
        assert rev["has_log"] is True
        assert len(rev["bottlenecks"]) >= 2
        assert "Identified Bottlenecks" in rev["markdown"]

    @pytest.mark.asyncio
    async def test_performance_analysis_weekly_trends(self, client):
        from ben.scheduler.engine import DailyLogStore

        now = datetime.now(timezone.utc)
        for offset, score, mood in [(5, 5, "okay"), (3, 7, "good"), (1, 9, "great"), (0, 9, "great")]:
            d = (now - timedelta(days=offset)).strftime("%Y-%m-%d")
            DailyLogStore.log_day(
                log_date=d,
                tasks_done='["Task A", "Task B"]',
                notes="Steady study progress",
                mood=mood,
                score=score,
            )

        res = await client.get("/api/workflows/performance-analysis?days=7")
        assert res.status_code == 200
        rep = res.json()
        assert rep["days_logged"] == 4
        assert rep["total_tasks_completed"] == 8
        assert rep["average_score"] == 7.5
        assert rep["productivity_trend"] == "improving"
        assert rep["dominant_mood"] == "great"
        assert "BEN Performance Analysis" in rep["markdown"]


# ===========================================================================
# 3. Voice Configuration, Toggle, Listen, Speak & Emergency Stop
# ===========================================================================

class TestVoiceEndpointsAndEmergencyStop:
    @pytest.mark.asyncio
    async def test_voice_config_get_and_update(self, client):
        res = await client.get("/api/chat/voice/config")
        assert res.status_code == 200
        cfg = res.json()
        assert cfg["tts_enabled"] is True
        assert cfg["muted"] is False

        upd = await client.post("/api/chat/voice/config", json={
            "rate": 210,
            "volume": 0.75,
            "language": "en-GB",
        })
        assert upd.status_code == 200
        data = upd.json()
        assert data["rate"] == 210
        assert data["volume"] == 0.75
        assert data["language"] == "en-GB"

    @pytest.mark.asyncio
    async def test_voice_toggle_mute_and_speak_skip(self, client):
        toggle_res = await client.post("/api/chat/voice/toggle", json={"muted": True})
        assert toggle_res.status_code == 200
        assert toggle_res.json()["muted"] is True

        speak_res = await client.post("/api/chat/voice/speak", json={"text": "Hello Hasan"})
        assert speak_res.status_code == 200
        assert speak_res.json()["spoken"] is False
        assert speak_res.json()["muted"] is True

    @pytest.mark.asyncio
    async def test_voice_listen_simulated_and_emergency_stop(self, client):
        listen_res = await client.post("/api/chat/voice/listen", json={
            "simulate_transcript": "Open notepad and list my goals"
        })
        assert listen_res.status_code == 200
        assert listen_res.json()["success"] is True
        assert listen_res.json()["transcript"] == "Open notepad and list my goals"

        with patch("ben.api.chat.stop_speaking", return_value=True) as mock_stop:
            stop_res = await client.post("/api/chat/stop")
            assert stop_res.status_code == 200
            assert stop_res.json()["stopped"] is True
            assert stop_res.json()["speech_stopped"] is True
            mock_stop.assert_called_once()

            vstop_res = await client.post("/api/chat/voice/stop")
            assert vstop_res.status_code == 200
            assert vstop_res.json()["speech_stopped"] is True
            assert mock_stop.call_count == 2


# ===========================================================================
# 4. Desktop Global Shortcuts Configuration
# ===========================================================================

class TestDesktopPhase8Shortcuts:
    def test_desktop_shortcut_mappings(self):
        import desktop.app as desktop_app

        assert hasattr(desktop_app, "GLOBAL_SHORTCUTS")
        shortcuts = desktop_app.GLOBAL_SHORTCUTS
        assert "ctrl+shift+space" in shortcuts["summon"]
        assert "ctrl+shift+v" in shortcuts["voice"]
        assert "ctrl+shift+esc" in shortcuts["emergency_stop"]
        assert hasattr(desktop_app.BENDesktopWindow, "trigger_voice_input")
        assert hasattr(desktop_app.BENDesktopWindow, "toggle_voice_mute")
        assert hasattr(desktop_app.BENDesktopWindow, "emergency_stop")


# ===========================================================================
# 5. Cross-Device Auth Tokens & Secure Sync Endpoints
# ===========================================================================

class TestCrossDeviceSecurityAndSync:
    @pytest.mark.asyncio
    async def test_sync_status_defaults_to_localhost(self, client):
        res = await client.get("/api/sync/status")
        assert res.status_code == 200
        data = res.json()
        assert data["sync_ready"] is True
        assert data["localhost_default"] is True
        assert data["bound_host"] == "127.0.0.1"

    @pytest.mark.asyncio
    async def test_device_token_lifecycle_pairing_and_revocation(self, client):
        from ben.memory.models import CoreMemoryStore

        CoreMemoryStore.create("goal", "Ship cross-device sync safely")

        # Export without token must be 401
        unauth = await client.get("/api/sync/export")
        assert unauth.status_code == 401

        # Opt-in pairing flow
        pair_start = await client.post("/api/sync/pair/start", json={"permissions": "readwrite"})
        assert pair_start.status_code == 200
        code = pair_start.json()["pairing_code"]

        pair_complete = await client.post("/api/sync/pair/complete", json={
            "pairing_code": code,
            "device_name": "Hasan Phone",
        })
        assert pair_complete.status_code == 200
        paired = pair_complete.json()
        token = paired["token"]
        device_id = paired["device_id"]
        assert token.startswith("ben_dev_")

        # Reusing same pairing code must fail
        reuse_res = await client.post("/api/sync/pair/complete", json={
            "pairing_code": code,
            "device_name": "Rogue Device",
        })
        assert reuse_res.status_code == 403

        # Listing devices must NOT leak raw token or hash
        devs_res = await client.get("/api/sync/devices")
        assert devs_res.status_code == 200
        assert token not in devs_res.text
        assert "token_hash" not in devs_res.text

        # Export with valid device token succeeds and never exposes Gemini/Anthropic API key
        exp_res = await client.get("/api/sync/export", headers={"X-Device-Token": token})
        assert exp_res.status_code == 200
        exp_data = exp_res.json()
        assert exp_data["device"] == "Hasan Phone"
        assert len(exp_data["data"]["goals"]) == 1

        from ben.config import settings
        if settings.api_key:
            assert settings.api_key not in exp_res.text

        # Read-only device cannot import
        ro_reg = await client.post("/api/sync/register-device", json={
            "device_name": "Tablet Viewer",
            "permissions": "read",
        })
        ro_token = ro_reg.json()["token"]
        ro_imp = await client.post(
            "/api/sync/import",
            headers={"X-Device-Token": ro_token},
            json={"memories": [{"category": "note", "content": "Should fail"}]},
        )
        assert ro_imp.status_code == 403

        # Readwrite device CAN import
        rw_imp = await client.post(
            "/api/sync/import",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "memories": [{"category": "note", "content": "Synced from mobile device"}],
                "daily_logs": [{"log_date": "2026-11-28", "tasks_done": ["Tested sync"], "score": 8}],
            },
        )
        assert rw_imp.status_code == 200
        assert rw_imp.json()["memories_imported"] == 1
        assert rw_imp.json()["logs_imported"] == 1

        # Revoke token and verify immediate lockout
        rev_res = await client.post(f"/api/sync/revoke/{device_id}")
        assert rev_res.status_code == 200
        assert rev_res.json()["revoked"] is True

        after_revoke = await client.get("/api/sync/export", headers={"X-Device-Token": token})
        assert after_revoke.status_code == 403


# ===========================================================================
# 6. Command Center UI Serving & Static Assets Integration
# ===========================================================================

class TestCommandCenterUI:
    @pytest.mark.asyncio
    async def test_ui_and_modular_static_assets_served(self, client):
        root = await client.get("/")
        assert root.status_code == 200
        html = root.text
        assert "Hello, I'm BEN." in html
        assert "Your intelligence. Your technology. Your control." in html
        assert "/static/css/ben-os.css" in html
        assert "/static/js/ben-app.js" in html

        for asset in (
            "/static/css/ben-os.css",
            "/static/js/ben-orb.js",
            "/static/js/ben-markdown.js",
            "/static/js/ben-app.js",
        ):
            r = await client.get(asset)
            assert r.status_code == 200, f"Asset missing: {asset}"

        from ben.config import settings
        if settings.api_key:
            assert settings.api_key not in html

    @pytest.mark.asyncio
    async def test_chat_config_profile_and_tools_endpoints(self, client):
        cfg = await client.get("/api/chat/config")
        assert cfg.status_code == 200
        assert "available_models" in cfg.json()

        prof = await client.get("/api/chat/profile")
        assert prof.status_code == 200

        tools = await client.get("/api/chat/tools")
        assert tools.status_code == 200
        assert len(tools.json()["tools"]) >= 1

