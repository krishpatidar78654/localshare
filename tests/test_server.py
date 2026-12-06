import io
from pathlib import Path
import time
import zipfile

from publicshare_app.config import AppConfig, ConfigStore
from publicshare_app.server import create_app


def _make_test_app(tmp_path: Path, **cfg_overrides):
    shared = tmp_path / "PublicShare"
    cfg = AppConfig(shared_dir=str(shared), **cfg_overrides)
    store = ConfigStore(initial=cfg)
    app, socketio, store, devices, history = create_app(config_store=store)
    app.config["TESTING"] = True
    return app, store, shared


def test_info_and_qr_endpoints(tmp_path: Path):
    app, _, shared = _make_test_app(tmp_path)
    client = app.test_client()

    res = client.get("/api/info", environ_base={"REMOTE_ADDR": "127.0.0.1"})
    assert res.status_code == 200
    data = res.get_json()
    assert data["is_host"] is True
    assert data["storage"]["root"] == str(shared)
    assert (shared / "Uploads").is_dir()

    qr_res = client.get("/api/qr")
    assert qr_res.status_code == 200
    assert qr_res.mimetype == "image/png"
    assert qr_res.data.startswith(b"\x89PNG\r\n\x1a\n")


def test_upload_list_search_preview_download_and_zip(tmp_path: Path):
    app, _, shared = _make_test_app(tmp_path)
    client = app.test_client()

    # Upload valid file (goes to Uploads by default)
    res = client.post(
        "/api/upload",
        data={"files": (io.BytesIO(b"hello publicshare"), "Resume.txt")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 201
    body = res.get_json()
    assert len(body["saved"]) == 1
    assert (shared / "Uploads" / "Resume.txt").read_bytes() == b"hello publicshare"

    # Reject blocked .exe upload
    bad_res = client.post(
        "/api/upload",
        data={"files": (io.BytesIO(b"MZ"), "malware.exe")},
        content_type="multipart/form-data",
    )
    assert bad_res.status_code == 400
    assert bad_res.get_json()["rejected"][0]["filename"] == "malware.exe"

    # Create folder and search
    mk_res = client.post("/api/mkdir", json={"parent_path": "", "name": "Notes"})
    assert mk_res.status_code == 201
    assert (shared / "Notes").is_dir()

    search_res = client.get("/api/files?q=resume")
    assert search_res.status_code == 200
    items = search_res.get_json()["items"]
    assert any(item["name"] == "Resume.txt" for item in items)

    # Preview & Download
    prev_res = client.get("/api/preview/Uploads/Resume.txt")
    assert prev_res.status_code == 200
    assert prev_res.data == b"hello publicshare"

    dl_res = client.get("/api/download/Uploads/Resume.txt")
    assert dl_res.status_code == 200
    assert dl_res.data == b"hello publicshare"

    # ZIP Download
    zip_res = client.post("/api/download-zip", json={"paths": ["Uploads/Resume.txt"]})
    assert zip_res.status_code == 200
    with zipfile.ZipFile(io.BytesIO(zip_res.data)) as zf:
        assert "Uploads/Resume.txt" in zf.namelist()

    # History recorded upload + 2 downloads
    hist_res = client.get("/api/history")
    assert len(hist_res.get_json()["history"]) >= 2


def test_upload_max_size_enforcement(tmp_path: Path):
    app, _, _ = _make_test_app(tmp_path, max_upload_mb=1)
    client = app.test_client()

    too_big = b"a" * (1024 * 1024 + 500)
    res = client.post(
        "/api/upload",
        data={"files": (io.BytesIO(too_big), "large.bin")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 413


def test_path_traversal_blocked(tmp_path: Path):
    app, _, _ = _make_test_app(tmp_path)
    client = app.test_client()

    assert client.get("/api/files?path=../../Windows").status_code == 400
    assert client.get("/api/download/../secret.txt").status_code == 400
    assert client.get("/api/preview/../../secret.txt").status_code == 400


def test_pin_protection_and_session_timeout(tmp_path: Path):
    app, _, _ = _make_test_app(tmp_path, pin="1234", session_timeout_minutes=15)
    client = app.test_client()

    # Unauthenticated redirects on / and returns 401 on /api/*
    assert client.get("/").status_code == 302
    assert client.get("/api/files").status_code == 401

    # Wrong PIN fails
    bad = client.post("/api/login", json={"pin": "9999"})
    assert bad.status_code == 401

    # Correct PIN succeeds
    good = client.post("/api/login", json={"pin": "1234"})
    assert good.status_code == 200
    assert client.get("/api/files").status_code == 200

    # Simulate > 15 min inactivity
    with client.session_transaction() as sess:
        sess["last_active"] = time.time() - (16 * 60)

    assert client.get("/api/files").status_code == 401


def test_settings_restricted_to_host(tmp_path: Path):
    app, _, _ = _make_test_app(tmp_path)
    client = app.test_client()

    remote = client.post(
        "/api/settings",
        json={"pin": "9999"},
        environ_base={"REMOTE_ADDR": "192.168.1.77"},
    )
    assert remote.status_code == 403

    local = client.post(
        "/api/settings",
        json={"pin": "4321"},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    )
    assert local.status_code == 200
    assert local.get_json()["settings"]["pin_enabled"] is True
