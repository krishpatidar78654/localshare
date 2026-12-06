from pathlib import Path
import pytest

from publicshare_app.security import (
    is_localhost_request,
    is_session_expired,
    resolve_safe_path,
    sanitize_filename,
    unique_destination_path,
    validate_extension,
)


def test_resolve_safe_path_allows_valid_nested(tmp_path: Path):
    sub = tmp_path / "Notes" / "Week1"
    sub.mkdir(parents=True)
    assert resolve_safe_path(tmp_path, "") == tmp_path.resolve()
    assert resolve_safe_path(tmp_path, "Notes/Week1") == sub.resolve()
    assert resolve_safe_path(tmp_path, r"Notes\Week1") == sub.resolve()


def test_resolve_safe_path_blocks_traversal(tmp_path: Path):
    with pytest.raises(ValueError):
        resolve_safe_path(tmp_path, "../secret.txt")
    with pytest.raises(ValueError):
        resolve_safe_path(tmp_path, "Notes/../../outside")
    with pytest.raises(ValueError):
        resolve_safe_path(tmp_path, "..\\..\\Windows")


def test_sanitize_filename():
    assert sanitize_filename("assignment.pdf") == "assignment.pdf"
    assert sanitize_filename("../../evil:name?.txt") == "evil_name_.txt"
    assert sanitize_filename("CON.txt") == "file_CON.txt"
    assert sanitize_filename("   ") == ""


def test_unique_destination_path(tmp_path: Path):
    (tmp_path / "photo.jpg").write_bytes(b"1")
    (tmp_path / "photo (1).jpg").write_bytes(b"2")
    next_path = unique_destination_path(tmp_path, "photo.jpg")
    assert next_path.name == "photo (2).jpg"


def test_validate_extension_modes():
    ok, _ = validate_extension("notes.pdf", "blocklist", ["pdf"], ["exe", "bat", "cmd"])
    assert ok

    ok, msg = validate_extension("payload.exe", "blocklist", ["pdf"], ["exe", "bat", "cmd"])
    assert not ok
    assert ".exe" in msg

    ok, _ = validate_extension("photo.PNG", "allowlist", ["pdf", "png", "jpg"], ["exe"])
    assert ok

    ok, _ = validate_extension("script.py", "allowlist", ["pdf", "png"], ["exe"])
    assert not ok

    ok, _ = validate_extension("tool.bat", "all", [], ["exe", "bat"])
    assert ok


def test_session_timeout_and_localhost():
    assert is_session_expired(1000.0, 15, now=1000.0 + 901.0)
    assert not is_session_expired(1000.0, 15, now=1000.0 + 300.0)
    assert is_session_expired(None, 15, now=1000.0)

    assert is_localhost_request("127.0.0.1")
    assert is_localhost_request("::1")
    assert not is_localhost_request("192.168.1.42")
