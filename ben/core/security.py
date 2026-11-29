"""Security and sandboxing module for BEN local tools — Phase 6.

Enforces:
1. Strict directory boundaries (approved workspaces allowlist only).
2. Path traversal blocking (.., symlinks, absolute root escapes).
3. Secret & credential isolation (never read .env, .git, SSH/TLS keys).
4. System directory protection (C:\\Windows, System32, Program Files).
5. Application execution allowlist (no arbitrary shell or executables).
6. Sanitized audit logging (no secrets or credential leakage).
"""

import hashlib
import os
import secrets
import shutil
import time
import uuid
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from ben.config import settings
from ben.utils.logger import logger


class RiskLevel(str, Enum):
    READ_ONLY = "read-only"
    SENSITIVE = "sensitive"
    DESTRUCTIVE = "destructive"


class SecurityViolation(Exception):
    """Raised when an operation attempts to violate local sandbox boundaries."""
    pass


# ---------------------------------------------------------------------------
# Strict Allowlists & Blocklists
# ---------------------------------------------------------------------------

# Approved applications that BEN is permitted to launch
ALLOWED_APPLICATIONS: Dict[str, Dict[str, Any]] = {
    "notepad": {
        "binaries": ["notepad.exe", "notepad"],
        "description": "Windows Notepad text editor",
    },
    "calc": {
        "binaries": ["calc.exe", "calc"],
        "description": "Windows Calculator",
    },
    "calculator": {
        "binaries": ["calc.exe", "calc"],
        "description": "Windows Calculator",
    },
    "chrome": {
        "binaries": ["chrome.exe", "chrome"],
        "description": "Google Chrome web browser",
    },
    "code": {
        "binaries": ["code.cmd", "code.exe", "code"],
        "description": "Visual Studio Code editor",
    },
    "explorer": {
        "binaries": ["explorer.exe", "explorer"],
        "description": "Windows File Explorer",
    },
}

# Blocked filenames (secrets, environment, keys, repository internals)
BLOCKED_FILENAMES: Set[str] = {
    ".env",
    ".env.example",
    ".env.local",
    ".env.production",
    ".env.development",
    ".env.test",
    ".git",
    ".gitignore",
    ".gitattributes",
    "id_rsa",
    "id_ecdsa",
    "id_ed25519",
    "known_hosts",
    "authorized_keys",
    "credentials",
    "secrets.json",
}

# Blocked file extensions
BLOCKED_EXTENSIONS: Set[str] = {
    ".key",
    ".pem",
    ".pfx",
    ".p12",
    ".pkcs12",
    ".crt",
    ".der",
    ".kdbx",
}

# Sensitive directory names that must not be traversed into
BLOCKED_DIR_NAMES: Set[str] = {
    ".git",
    ".ssh",
    ".aws",
    ".azure",
    ".gnupg",
}

# System directories that must never be accessed
BLOCKED_SYSTEM_PREFIXES: List[str] = [
    r"c:\windows",
    r"c:\winnt",
    r"c:\program files",
    r"c:\program files (x86)",
    r"c:\recovery",
    r"c:\system volume information",
    "/etc",
    "/var",
    "/proc",
    "/sys",
    "/root",
    "/dev",
]


# ---------------------------------------------------------------------------
# Path & Workspace Validation
# ---------------------------------------------------------------------------

def get_approved_workspaces() -> List[Path]:
    """Return all canonical resolved directories approved for tool access."""
    return settings.allowed_workspaces


def validate_safe_path(
    user_path: str | Path,
    must_exist: bool = False,
    must_be_file: bool = False,
    must_be_dir: bool = False,
    allowed_roots: Optional[List[Path]] = None,
) -> Path:
    """Validate that a file or directory path is safe and inside approved workspaces.

    Raises:
        SecurityViolation: If path traversal, system directory, or blocked file is detected.
        FileNotFoundError: If must_exist=True and target does not exist.
        ValueError: If must_be_file/must_be_dir constraints fail.
    """
    if not user_path:
        raise SecurityViolation("Path cannot be empty.")

    raw_str = str(user_path).strip().strip("'\"")
    if not raw_str:
        raise SecurityViolation("Path cannot be empty or whitespace.")

    # Explicitly check for traversal attempts in raw string
    if ".." in raw_str.replace("\\", "/").split("/"):
        # We also check after resolving, but catching explicit traversal early is essential
        pass

    try:
        resolved = Path(raw_str).expanduser().resolve()
    except Exception as exc:
        raise SecurityViolation(f"Invalid path representation: {exc}")

    # 1. Block root drives (e.g., C:\ or /)
    if resolved == resolved.parent or not resolved.parts:
        raise SecurityViolation("Root drive paths are strictly prohibited.")

    # 2. Block system directories
    norm_resolved = str(resolved).lower()
    for sys_prefix in BLOCKED_SYSTEM_PREFIXES:
        if norm_resolved == sys_prefix.lower() or norm_resolved.startswith(sys_prefix.lower() + os.sep):
            raise SecurityViolation("Access to operating system directories is strictly prohibited.")

    # 3. Ensure path is within at least one approved workspace
    approved = allowed_roots or get_approved_workspaces()
    is_contained = False
    for root in approved:
        try:
            if resolved.is_relative_to(root):
                is_contained = True
                break
        except AttributeError:
            # Fallback for Python < 3.9 if ever run
            try:
                resolved.relative_to(root)
                is_contained = True
                break
            except ValueError:
                continue

    if not is_contained:
        raise SecurityViolation(
            f"Path '{resolved.name}' is outside approved workspace directories."
        )

    # 4. Check for blocked secret / credential files
    name_lower = resolved.name.lower()
    if name_lower in BLOCKED_FILENAMES or name_lower.startswith(".env"):
        raise SecurityViolation("Access to sensitive credential or environment files is strictly prohibited.")

    if resolved.suffix.lower() in BLOCKED_EXTENSIONS:
        raise SecurityViolation(f"Access to file extension '{resolved.suffix}' is strictly prohibited.")

    # 5. Check all path segments for blocked directories (.git, .ssh, etc.)
    for part in resolved.parts:
        if part.lower() in BLOCKED_DIR_NAMES:
            raise SecurityViolation(f"Access inside '{part}' directory is strictly prohibited.")

    # 6. Existence and type checks
    if must_exist and not resolved.exists():
        raise FileNotFoundError(f"File or directory not found: {resolved.name}")

    if must_be_file and resolved.exists() and not resolved.is_file():
        raise ValueError(f"Path is not a regular file: {resolved.name}")

    if must_be_dir and resolved.exists() and not resolved.is_dir():
        raise ValueError(f"Path is not a directory: {resolved.name}")

    return resolved


# ---------------------------------------------------------------------------
# Application Validation
# ---------------------------------------------------------------------------

def validate_app_name(app_name: str) -> str:
    """Validate that an application name is in the approved application allowlist.

    Returns the normalized canonical application key.
    Raises SecurityViolation if application is not permitted.
    """
    if not app_name or not isinstance(app_name, str):
        raise SecurityViolation("Application name must be a non-empty string.")

    cleaned = app_name.strip().lower()
    # Strip common file extensions if passed
    if cleaned.endswith(".exe") or cleaned.endswith(".cmd"):
        cleaned = cleaned.rsplit(".", 1)[0]

    if cleaned not in ALLOWED_APPLICATIONS:
        allowed = ", ".join(sorted(ALLOWED_APPLICATIONS.keys()))
        raise SecurityViolation(
            f"Application '{app_name}' is not in the approved application allowlist. "
            f"Permitted applications: {allowed}"
        )

    return cleaned


def resolve_app_binary(app_key: str) -> str:
    """Find the executable binary for an approved application."""
    app_info = ALLOWED_APPLICATIONS.get(app_key)
    if not app_info:
        raise SecurityViolation(f"Unknown application: '{app_key}'")

    for binary in app_info["binaries"]:
        found = shutil.which(binary)
        if found:
            return found

    # Fallback to the first binary name (Windows system PATH will search for it)
    return app_info["binaries"][0]


# ---------------------------------------------------------------------------
# Audit Logging
# ---------------------------------------------------------------------------

def audit_log(
    tool_name: str,
    arguments: Dict[str, Any],
    risk_level: str,
    approved: bool,
    status: str,
    details: str = "",
) -> None:
    """Safely log tool execution attempts to application logger without leaking secrets."""
    sanitized_args: Dict[str, Any] = {}
    sensitive_keys = {"password", "secret", "key", "token", "credential", "auth"}

    for k, v in arguments.items():
        if any(sec in k.lower() for sec in sensitive_keys):
            sanitized_args[k] = "[REDACTED]"
        else:
            sanitized_args[k] = str(v)[:200]  # Cap length for safe logging

    logger.info(
        f"[AUDIT] Tool='{tool_name}' Risk='{risk_level}' Approved={approved} "
        f"Status='{status}' Args={sanitized_args} Details='{details}'"
    )


# ---------------------------------------------------------------------------
# Phase 8: Cross-Device Pairing & Per-Device Revocable Token Auth
# ---------------------------------------------------------------------------

VALID_DEVICE_PERMISSIONS = ("read", "readwrite", "admin")
_PERMISSION_RANK = {"read": 1, "readwrite": 2, "admin": 3}

# Ephemeral pairing codes: code -> {"expires_at": float, "permissions": str}
_PAIRING_CODES: Dict[str, Dict[str, Any]] = {}
PAIRING_TTL_SECONDS = 300


def ensure_device_tokens_table() -> None:
    """Ensure the device_tokens table exists in SQLite."""
    from ben.memory.database import get_db

    with get_db() as db:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS device_tokens (
                id           TEXT PRIMARY KEY,
                device_name  TEXT NOT NULL,
                token_hash   TEXT NOT NULL UNIQUE,
                permissions  TEXT NOT NULL DEFAULT 'read',
                last_used_at TEXT DEFAULT NULL,
                revoked      INTEGER NOT NULL DEFAULT 0,
                created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
            )
            """
        )


def hash_device_token(token: str) -> str:
    """Return SHA-256 hex digest of a raw device token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_device_token() -> str:
    """Generate a high-entropy revocable device token distinct from model API keys."""
    return f"ben_dev_{secrets.token_urlsafe(36)}"


def register_device_token(device_name: str, permissions: str = "read") -> Dict[str, Any]:
    """Create and persist a new per-device revocable API token.

    Returns metadata including the raw token once only.
    """
    from ben.memory.database import get_db

    cleaned_name = (device_name or "").strip()
    if not cleaned_name or len(cleaned_name) > 100:
        raise ValueError("Device name must be between 1 and 100 characters.")
    if permissions not in VALID_DEVICE_PERMISSIONS:
        raise ValueError(f"Permissions must be one of: {', '.join(VALID_DEVICE_PERMISSIONS)}.")

    ensure_device_tokens_table()
    raw_token = generate_device_token()
    token_hash = hash_device_token(raw_token)
    device_id = str(uuid.uuid4())

    with get_db() as db:
        db.execute(
            "INSERT INTO device_tokens (id, device_name, token_hash, permissions) VALUES (?, ?, ?, ?)",
            (device_id, cleaned_name, token_hash, permissions),
        )

    audit_log(
        "DeviceRegister",
        {"device_id": device_id, "device_name": cleaned_name, "permissions": permissions},
        RiskLevel.SENSITIVE.value,
        True,
        "registered",
    )

    return {
        "device_id": device_id,
        "device_name": cleaned_name,
        "token": raw_token,
        "permissions": permissions,
    }


def create_pairing_code(permissions: str = "readwrite") -> Dict[str, Any]:
    """Create a short-lived single-use device pairing code for opt-in pairing."""
    if permissions not in VALID_DEVICE_PERMISSIONS:
        raise ValueError(f"Permissions must be one of: {', '.join(VALID_DEVICE_PERMISSIONS)}.")

    now = time.time()
    # Prune expired pairing codes
    expired = [k for k, v in _PAIRING_CODES.items() if v["expires_at"] <= now]
    for k in expired:
        _PAIRING_CODES.pop(k, None)

    code = f"BEN-{secrets.token_hex(3).upper()}"
    _PAIRING_CODES[code] = {"expires_at": now + PAIRING_TTL_SECONDS, "permissions": permissions}
    return {"pairing_code": code, "expires_in_seconds": PAIRING_TTL_SECONDS, "permissions": permissions}


def complete_device_pairing(pairing_code: str, device_name: str) -> Optional[Dict[str, Any]]:
    """Exchange a valid single-use pairing code for a per-device revocable token."""
    code = (pairing_code or "").strip().upper()
    entry = _PAIRING_CODES.pop(code, None)
    if not entry or entry["expires_at"] <= time.time():
        return None
    return register_device_token(device_name=device_name, permissions=entry["permissions"])


def verify_device_token(token: Optional[str]) -> Optional[Dict[str, Any]]:
    """Verify a raw device token, update last_used_at, and return device record if active."""
    from ben.memory.database import get_db

    if not token or not isinstance(token, str):
        return None

    ensure_device_tokens_table()
    token_hash = hash_device_token(token.strip())

    with get_db() as db:
        row = db.execute(
            "SELECT id, device_name, permissions, last_used_at, revoked, created_at "
            "FROM device_tokens WHERE token_hash=? AND revoked=0",
            (token_hash,),
        ).fetchone()
        if row:
            db.execute(
                "UPDATE device_tokens SET last_used_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",
                (row["id"],),
            )
            return dict(row)
    return None


def has_device_permission(device: Dict[str, Any], required: str = "read") -> bool:
    """Return True if the device's permission level satisfies the required permission."""
    dev_rank = _PERMISSION_RANK.get(device.get("permissions", ""), 0)
    req_rank = _PERMISSION_RANK.get(required, 99)
    return dev_rank >= req_rank


def revoke_device_token(device_id: str) -> bool:
    """Revoke a registered device token by device_id."""
    from ben.memory.database import get_db

    ensure_device_tokens_table()
    with get_db() as db:
        cur = db.execute("UPDATE device_tokens SET revoked=1 WHERE id=?", (device_id,))
    revoked = cur.rowcount > 0
    if revoked:
        audit_log("DeviceRevoke", {"device_id": device_id}, RiskLevel.SENSITIVE.value, True, "revoked")
    return revoked


def list_registered_devices() -> List[Dict[str, Any]]:
    """List registered devices without ever exposing token hashes or raw tokens."""
    from ben.memory.database import get_db

    ensure_device_tokens_table()
    with get_db() as db:
        rows = db.execute(
            "SELECT id, device_name, permissions, last_used_at, revoked, created_at "
            "FROM device_tokens ORDER BY created_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def strip_server_secrets(payload: Any) -> Any:
    """Recursively ensure no configured API keys appear in exported sync payloads."""
    secret = settings.api_key
    extra_keys = [
        k for k in (
            secret,
            os.environ.get("ANTHROPIC_API_KEY"),
            os.environ.get("GEMINI_API_KEY"),
            os.environ.get("API_KEY"),
        )
        if k and len(k.strip()) > 5
    ]

    if isinstance(payload, str):
        out = payload
        for s in extra_keys:
            if s in out:
                out = out.replace(s, "[REDACTED_SECRET]")
        return out
    if isinstance(payload, list):
        return [strip_server_secrets(item) for item in payload]
    if isinstance(payload, dict):
        return {k: strip_server_secrets(v) for k, v in payload.items()}
    return payload

