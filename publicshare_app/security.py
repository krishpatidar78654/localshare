"""Security, validation, path safety, and session helpers for PublicShare."""

from __future__ import annotations

from pathlib import Path
import re
import time

from werkzeug.utils import secure_filename


_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def resolve_safe_path(root_dir: Path, rel_path: str = "") -> Path:
    """Resolve rel_path strictly inside root_dir, blocking path traversal."""
    root_resolved = root_dir.resolve()
    cleaned = (rel_path or "").replace("\\", "/").strip("/")
    if not cleaned:
        return root_resolved

    parts = [part for part in cleaned.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise ValueError("Path traversal is not allowed.")

    candidate = root_resolved.joinpath(*parts).resolve()
    if candidate != root_resolved and not candidate.is_relative_to(root_resolved):
        raise ValueError("Resolved path escapes shared root directory.")
    return candidate


def sanitize_filename(filename: str) -> str:
    """Sanitize an uploaded filename while preserving readable names and extension."""
    raw_name = Path((filename or "").replace("\\", "/")).name.strip()
    # Strip control characters and disallowed Windows characters
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", raw_name).strip(". ")
    if not cleaned:
        cleaned = secure_filename(raw_name)
    if not cleaned:
        return ""

    stem = Path(cleaned).stem.upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        cleaned = f"file_{cleaned}"
    return cleaned


def unique_destination_path(directory: Path, filename: str) -> Path:
    """Return a non-colliding destination Path inside directory."""
    target = directory / filename
    if not target.exists():
        return target

    stem = Path(filename).stem
    suffix = Path(filename).suffix
    counter = 1
    while True:
        candidate = directory / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def validate_extension(
    filename: str,
    filter_mode: str,
    allowed_extensions: list[str],
    blocked_extensions: list[str],
) -> tuple[bool, str]:
    """Validate a filename's extension according to filter_mode."""
    ext = Path(filename).suffix.lower().lstrip(".")
    blocked = {e.lower().lstrip(".") for e in blocked_extensions}
    allowed = {e.lower().lstrip(".") for e in allowed_extensions}

    if filter_mode == "all":
        return True, ""

    if ext and ext in blocked:
        return False, f"File type '.{ext}' is blocked by security policy."

    if filter_mode == "allowlist":
        if not ext or ext not in allowed:
            return False, f"File type '.{ext or 'none'}' is not in the allowed file types list."

    return True, ""


def is_localhost_request(remote_addr: str | None) -> bool:
    """Return True if the request originates from the host machine."""
    if not remote_addr:
        return False
    addr = remote_addr.strip().lower()
    return addr in {"127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost"}


def is_session_expired(
    last_active_ts: float | None,
    timeout_minutes: int,
    now: float | None = None,
) -> bool:
    """Return True if session inactivity exceeds timeout_minutes."""
    if last_active_ts is None:
        return True
    current = time.time() if now is None else now
    return (current - last_active_ts) > (max(1, timeout_minutes) * 60)
