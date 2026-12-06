"""Flask, Flask-SocketIO, and Waitress server implementation for PublicShare."""

from __future__ import annotations

from datetime import datetime
import hmac
import io
import mimetypes
from pathlib import Path
import shutil
import threading
import time
from typing import Any, Callable
import zipfile

from flask import (
    Flask,
    Response,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from flask_socketio import SocketIO
from waitress import create_server

from . import __version__
from .config import ConfigStore, resource_path
from .devices import DeviceRegistry, TransferHistory, identify_device
from .network import build_share_url, generate_qr_png_bytes, resolve_active_ip
from .security import (
    is_localhost_request,
    is_session_expired,
    resolve_safe_path,
    sanitize_filename,
    unique_destination_path,
    validate_extension,
)


_IMAGE_EXTS = {"png", "jpg", "jpeg", "gif", "webp", "svg", "bmp", "ico"}
_VIDEO_EXTS = {"mp4", "webm", "mov", "m4v", "ogg"}
_AUDIO_EXTS = {"mp3", "wav", "ogg", "m4a", "flac", "aac"}
_TEXT_EXTS = {
    "txt",
    "md",
    "csv",
    "json",
    "xml",
    "yaml",
    "yml",
    "log",
    "py",
    "js",
    "ts",
    "html",
    "css",
    "ini",
    "cfg",
}
_ARCHIVE_EXTS = {"zip", "rar", "7z", "tar", "gz"}
_DOC_EXTS = {"doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "ods", "odp", "rtf"}


def format_size(num_bytes: int) -> str:
    """Format byte size into a human-readable string."""
    size = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{num_bytes} B"


def classify_extension(ext: str) -> tuple[str, bool]:
    """Return (category, previewable) for a lowercase extension without dot."""
    if ext in _IMAGE_EXTS:
        return "image", True
    if ext == "pdf":
        return "pdf", True
    if ext in _VIDEO_EXTS:
        return "video", True
    if ext in _AUDIO_EXTS:
        return "audio", True
    if ext in _TEXT_EXTS:
        return "text", True
    if ext in _ARCHIVE_EXTS:
        return "archive", False
    if ext in _DOC_EXTS:
        return "document", False
    return "other", False


def _serialize_fs_entry(entry: Path, root: Path) -> dict[str, Any]:
    """Serialize a directory or file Path relative to root."""
    stat = entry.stat()
    rel = entry.relative_to(root).as_posix()
    parent_rel = entry.parent.relative_to(root).as_posix()
    if parent_rel == ".":
        parent_rel = ""

    is_dir = entry.is_dir()
    ext = "" if is_dir else entry.suffix.lower().lstrip(".")
    category, previewable = ("folder", False) if is_dir else classify_extension(ext)
    size_bytes = 0 if is_dir else stat.st_size
    modified_dt = datetime.fromtimestamp(stat.st_mtime)

    return {
        "name": entry.name,
        "rel_path": rel,
        "parent_path": parent_rel,
        "is_dir": is_dir,
        "ext": ext,
        "category": category,
        "previewable": previewable,
        "size_bytes": size_bytes,
        "size_label": "Folder" if is_dir else format_size(size_bytes),
        "modified_ts": stat.st_mtime,
        "modified_label": modified_dt.strftime("%b %d, %I:%M %p"),
    }


def _build_breadcrumbs(rel_path: str) -> list[dict[str, str]]:
    crumbs = [{"name": "PublicShare", "path": ""}]
    if not rel_path:
        return crumbs
    parts = [p for p in rel_path.replace("\\", "/").split("/") if p]
    accum = []
    for part in parts:
        accum.append(part)
        crumbs.append({"name": part, "path": "/".join(accum)})
    return crumbs


def create_app(
    config_store: ConfigStore | None = None,
    device_registry: DeviceRegistry | None = None,
    transfer_history: TransferHistory | None = None,
) -> tuple[Flask, SocketIO, ConfigStore, DeviceRegistry, TransferHistory]:
    """Create and configure the Flask + SocketIO application."""
    store = config_store or ConfigStore()
    store.ensure_shared_directories()
    devices = device_registry or DeviceRegistry()
    history = transfer_history or TransferHistory()

    template_dir = resource_path("templates")
    static_dir = resource_path("static")

    app = Flask(
        __name__,
        template_folder=str(template_dir),
        static_folder=str(static_dir),
    )
    cfg = store.get()
    app.config["SECRET_KEY"] = cfg.secret_key
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

    socketio = SocketIO(app, async_mode="threading", cors_allowed_origins="*")

    def _client_ip() -> str:
        return request.remote_addr or "0.0.0.0"

    def _client_device_info() -> dict[str, str]:
        return identify_device(request.headers.get("User-Agent", ""), _client_ip())

    def _is_auth_valid() -> bool:
        current_cfg = store.get()
        if not current_cfg.pin:
            return True
        if not session.get("authenticated"):
            return False
        if is_session_expired(session.get("last_active"), current_cfg.session_timeout_minutes):
            session.clear()
            return False
        return True

    def _touch_session_activity() -> None:
        if store.get().pin and session.get("authenticated"):
            session["last_active"] = time.time()

    def _network_snapshot() -> dict[str, Any]:
        current_cfg = store.get()
        active_ip, interfaces = resolve_active_ip(current_cfg.preferred_ip)
        share_url = build_share_url(active_ip, current_cfg.port)
        return {
            "active_ip": active_ip,
            "port": current_cfg.port,
            "share_url": share_url,
            "interfaces": interfaces,
        }

    def _emit_devices() -> None:
        socketio.emit("devices_updated", {"devices": devices.list_devices()})

    @app.before_request
    def _enforce_pin_and_track_device():
        path = request.path
        if path.startswith("/static/") or path in ("/login", "/api/login", "/api/health"):
            return None

        if not _is_auth_valid():
            if path.startswith("/api/"):
                return jsonify({"error": "Access PIN required or session expired.", "pin_required": True}), 401
            return redirect(url_for("login_page"))

        # Track device presence; passive background info fetches do not reset inactivity timeout.
        devices.touch(_client_ip(), request.headers.get("User-Agent", ""))
        if path not in ("/api/devices", "/api/history", "/api/info"):
            _touch_session_activity()
        return None

    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok", "version": __version__})

    @app.get("/login")
    def login_page():
        current_cfg = store.get()
        if not current_cfg.pin or _is_auth_valid():
            return redirect(url_for("index"))
        return render_template("login.html", version=__version__)

    @app.post("/api/login")
    def api_login():
        current_cfg = store.get()
        if not current_cfg.pin:
            session["authenticated"] = True
            session["last_active"] = time.time()
            return jsonify({"authenticated": True})

        payload = request.get_json(silent=True) or {}
        submitted_pin = str(payload.get("pin", "")).strip()
        if hmac.compare_digest(submitted_pin, current_cfg.pin):
            session["authenticated"] = True
            session["last_active"] = time.time()
            devices.touch(_client_ip(), request.headers.get("User-Agent", ""))
            _emit_devices()
            return jsonify({"authenticated": True})

        return jsonify({"authenticated": False, "error": "Invalid Access PIN."}), 401

    @app.post("/api/logout")
    def api_logout():
        session.clear()
        return jsonify({"authenticated": False})

    @app.get("/")
    def index():
        return render_template("index.html", version=__version__)

    @app.get("/api/info")
    def api_info():
        current_cfg = store.get()
        root, uploads = store.ensure_shared_directories()
        net = _network_snapshot()

        file_count = 0
        folder_count = 0
        total_bytes = 0
        try:
            for item in root.iterdir():
                if item.is_dir():
                    folder_count += 1
                elif item.is_file():
                    file_count += 1
                    total_bytes += item.stat().st_size
        except OSError:
            pass

        disk_free_bytes = 0
        try:
            disk_free_bytes = shutil.disk_usage(root).free
        except OSError:
            pass

        return jsonify(
            {
                "version": __version__,
                **net,
                "is_host": is_localhost_request(_client_ip()),
                "this_device": _client_device_info(),
                "settings": current_cfg.to_public_dict(),
                "storage": {
                    "root": str(root),
                    "uploads": str(uploads),
                    "root_files": file_count,
                    "root_folders": folder_count,
                    "root_bytes": total_bytes,
                    "free_bytes": disk_free_bytes,
                    "free_label": format_size(disk_free_bytes),
                },
            }
        )

    @app.get("/api/qr")
    def api_qr():
        current_cfg = store.get()
        net = _network_snapshot()
        requested_ip = request.args.get("ip", "").strip()
        valid_ips = {item["ip"] for item in net["interfaces"]}
        target_ip = requested_ip if requested_ip in valid_ips else net["active_ip"]
        share_url = build_share_url(target_ip, current_cfg.port)
        png_bytes = generate_qr_png_bytes(share_url, size=340)
        return Response(png_bytes, mimetype="image/png", headers={"Cache-Control": "no-store"})

    @app.get("/api/files")
    def api_files():
        root, _ = store.ensure_shared_directories()
        rel_path = request.args.get("path", "").strip()
        query = request.args.get("q", "").strip().lower()
        sort_by = request.args.get("sort", "name").strip().lower()

        if query:
            matches: list[dict[str, Any]] = []
            root_resolved = root.resolve()
            for item in root_resolved.rglob("*"):
                try:
                    resolved_item = item.resolve()
                    if resolved_item != root_resolved and not resolved_item.is_relative_to(root_resolved):
                        continue
                    if query in item.name.lower():
                        matches.append(_serialize_fs_entry(item, root_resolved))
                except OSError:
                    continue
                if len(matches) >= 300:
                    break
            matches.sort(key=lambda x: (0 if x["is_dir"] else 1, x["name"].lower()))
            return jsonify(
                {
                    "path": "",
                    "query": query,
                    "breadcrumbs": _build_breadcrumbs(""),
                    "items": matches,
                }
            )

        try:
            target_dir = resolve_safe_path(root, rel_path)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        if not target_dir.exists() or not target_dir.is_dir():
            return jsonify({"error": "Folder does not exist."}), 404

        items: list[dict[str, Any]] = []
        root_resolved = root.resolve()
        try:
            for entry in target_dir.iterdir():
                try:
                    resolved = entry.resolve()
                    if resolved != root_resolved and not resolved.is_relative_to(root_resolved):
                        continue
                    items.append(_serialize_fs_entry(entry, root_resolved))
                except OSError:
                    continue
        except OSError as exc:
            return jsonify({"error": f"Unable to read folder: {exc}"}), 500

        if sort_by == "date":
            items.sort(key=lambda x: (0 if x["is_dir"] else 1, -x["modified_ts"]))
        elif sort_by == "size":
            items.sort(key=lambda x: (0 if x["is_dir"] else 1, -x["size_bytes"], x["name"].lower()))
        else:
            items.sort(key=lambda x: (0 if x["is_dir"] else 1, x["name"].lower()))

        normalized_rel = target_dir.relative_to(root_resolved).as_posix()
        if normalized_rel == ".":
            normalized_rel = ""

        return jsonify(
            {
                "path": normalized_rel,
                "query": "",
                "breadcrumbs": _build_breadcrumbs(normalized_rel),
                "items": items,
            }
        )

    @app.post("/api/mkdir")
    def api_mkdir():
        root, _ = store.ensure_shared_directories()
        payload = request.get_json(silent=True) or {}
        parent_rel = str(payload.get("parent_path", "")).strip()
        folder_name = sanitize_filename(str(payload.get("name", "")))
        if not folder_name:
            return jsonify({"error": "Invalid folder name."}), 400

        try:
            parent_dir = resolve_safe_path(root, parent_rel)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        if not parent_dir.exists() or not parent_dir.is_dir():
            return jsonify({"error": "Parent folder not found."}), 404

        new_dir = parent_dir / folder_name
        if new_dir.exists():
            return jsonify({"error": f"'{folder_name}' already exists."}), 409

        try:
            new_dir.mkdir(parents=False, exist_ok=False)
        except OSError as exc:
            return jsonify({"error": f"Could not create folder: {exc}"}), 500

        socketio.emit("files_updated", {"path": parent_rel})
        return jsonify({"created": _serialize_fs_entry(new_dir, root.resolve())}), 201

    @app.post("/api/upload")
    def api_upload():
        current_cfg = store.get()
        root, default_uploads = store.ensure_shared_directories()
        max_bytes = current_cfg.max_upload_mb * 1024 * 1024 if current_cfg.max_upload_mb > 0 else 0

        if max_bytes and request.content_length and request.content_length > max_bytes + (2 * 1024 * 1024):
            return (
                jsonify(
                    {
                        "error": f"Upload exceeds maximum allowed size ({current_cfg.max_upload_mb} MB)."
                    }
                ),
                413,
            )

        target_rel = request.form.get("target_dir", "").strip()
        if target_rel:
            try:
                dest_dir = resolve_safe_path(root, target_rel)
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400
            dest_dir.mkdir(parents=True, exist_ok=True)
        else:
            dest_dir = default_uploads

        uploaded_files = request.files.getlist("files")
        if not uploaded_files:
            uploaded_files = request.files.getlist("file")
        uploaded_files = [f for f in uploaded_files if f and f.filename]

        if not uploaded_files:
            return jsonify({"error": "No files were included in the upload."}), 400

        saved: list[dict[str, Any]] = []
        rejected: list[dict[str, str]] = []
        dev = _client_device_info()
        client_ip = _client_ip()
        root_resolved = root.resolve()

        for storage in uploaded_files:
            clean_name = sanitize_filename(storage.filename or "")
            if not clean_name:
                rejected.append({"filename": storage.filename or "unknown", "reason": "Invalid filename."})
                continue

            allowed, reason = validate_extension(
                clean_name,
                current_cfg.filter_mode,
                current_cfg.allowed_extensions,
                current_cfg.blocked_extensions,
            )
            if not allowed:
                rejected.append({"filename": clean_name, "reason": reason})
                continue

            dest_path = unique_destination_path(dest_dir, clean_name)
            written = 0
            limit_exceeded = False

            try:
                with open(dest_path, "wb") as out_f:
                    while True:
                        chunk = storage.stream.read(1024 * 1024)
                        if not chunk:
                            break
                        written += len(chunk)
                        if max_bytes and written > max_bytes:
                            limit_exceeded = True
                            break
                        out_f.write(chunk)
            except OSError as exc:
                dest_path.unlink(missing_ok=True)
                rejected.append({"filename": clean_name, "reason": f"Disk write error: {exc}"})
                continue

            if limit_exceeded:
                dest_path.unlink(missing_ok=True)
                rejected.append(
                    {
                        "filename": clean_name,
                        "reason": f"Exceeds max upload limit of {current_cfg.max_upload_mb} MB.",
                    }
                )
                continue

            entry_data = _serialize_fs_entry(dest_path, root_resolved)
            saved.append(entry_data)
            record = history.add(
                action="upload",
                filename=dest_path.name,
                rel_path=entry_data["rel_path"],
                size_bytes=written,
                device_name=dev["device_name"],
                ip=client_ip,
            )
            socketio.emit("transfer_event", record)

        if saved:
            dest_rel = dest_dir.resolve().relative_to(root_resolved).as_posix()
            socketio.emit("files_updated", {"path": "" if dest_rel == "." else dest_rel})

        status_code = 201 if saved else (413 if any("max upload" in r["reason"].lower() for r in rejected) else 400)
        return jsonify({"saved": saved, "rejected": rejected}), status_code

    @app.get("/api/download/<path:rel_path>")
    def api_download(rel_path: str):
        root, _ = store.ensure_shared_directories()
        try:
            target = resolve_safe_path(root, rel_path)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        if not target.exists() or not target.is_file():
            return jsonify({"error": "File not found."}), 404

        dev = _client_device_info()
        record = history.add(
            action="download",
            filename=target.name,
            rel_path=rel_path,
            size_bytes=target.stat().st_size,
            device_name=dev["device_name"],
            ip=_client_ip(),
        )
        socketio.emit("transfer_event", record)
        return send_file(target, as_attachment=True, download_name=target.name)

    @app.get("/api/preview/<path:rel_path>")
    def api_preview(rel_path: str):
        root, _ = store.ensure_shared_directories()
        try:
            target = resolve_safe_path(root, rel_path)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        if not target.exists() or not target.is_file():
            return jsonify({"error": "File not found."}), 404

        ext = target.suffix.lower().lstrip(".")
        mime, _ = mimetypes.guess_type(target.name)
        if ext in _TEXT_EXTS and (not mime or not mime.startswith("text/")):
            mime = "text/plain; charset=utf-8"

        return send_file(
            target,
            mimetype=mime or "application/octet-stream",
            as_attachment=False,
            conditional=True,
        )

    @app.post("/api/download-zip")
    def api_download_zip():
        root, _ = store.ensure_shared_directories()
        payload = request.get_json(silent=True) or {}
        paths = payload.get("paths") or []
        if not isinstance(paths, list) or not paths:
            return jsonify({"error": "Select at least one file or folder."}), 400

        root_resolved = root.resolve()
        buf = io.BytesIO()
        added_count = 0
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for raw_rel in paths:
                try:
                    target = resolve_safe_path(root_resolved, str(raw_rel))
                except ValueError:
                    continue
                if not target.exists():
                    continue
                if target.is_file():
                    zf.write(target, arcname=target.relative_to(root_resolved).as_posix())
                    added_count += 1
                elif target.is_dir():
                    for child in target.rglob("*"):
                        if child.is_file():
                            zf.write(child, arcname=child.relative_to(root_resolved).as_posix())
                            added_count += 1

        if added_count == 0:
            return jsonify({"error": "No valid files found to archive."}), 404

        buf.seek(0)
        zip_name = f"PublicShare_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
        dev = _client_device_info()
        record = history.add(
            action="download",
            filename=zip_name,
            rel_path="",
            size_bytes=buf.getbuffer().nbytes,
            device_name=dev["device_name"],
            ip=_client_ip(),
        )
        socketio.emit("transfer_event", record)
        return send_file(buf, mimetype="application/zip", as_attachment=True, download_name=zip_name)

    @app.get("/api/devices")
    def api_devices():
        return jsonify({"devices": devices.list_devices()})

    @app.get("/api/history")
    def api_history():
        return jsonify({"history": history.list_recent(limit=60)})

    @app.post("/api/history/clear")
    def api_history_clear():
        if not is_localhost_request(_client_ip()):
            return jsonify({"error": "Only the host machine can clear history."}), 403
        history.clear()
        socketio.emit("history_cleared", {})
        return jsonify({"cleared": True})

    @app.post("/api/settings")
    def api_settings():
        if not is_localhost_request(_client_ip()):
            return jsonify({"error": "Settings can only be changed from the host machine."}), 403

        payload = request.get_json(silent=True) or {}
        updates: dict[str, Any] = {}
        for key in (
            "shared_dir",
            "max_upload_mb",
            "filter_mode",
            "allowed_extensions",
            "blocked_extensions",
            "session_timeout_minutes",
            "preferred_ip",
        ):
            if key in payload:
                updates[key] = payload[key]

        if "pin" in payload:
            updates["pin"] = str(payload["pin"] or "").strip()

        try:
            updated = store.update(**updates)
            store.ensure_shared_directories()
        except (ValueError, OSError) as exc:
            return jsonify({"error": str(exc)}), 400

        net = _network_snapshot()
        socketio.emit(
            "settings_updated",
            {"settings": updated.to_public_dict(), **net},
        )
        return jsonify({"settings": updated.to_public_dict(), **net})

    @app.post("/api/network/refresh")
    def api_network_refresh():
        net = _network_snapshot()
        socketio.emit("network_updated", net)
        return jsonify(net)

    @socketio.on("connect")
    def _on_socket_connect():
        if not _is_auth_valid():
            return False
        devices.touch(_client_ip(), request.headers.get("User-Agent", ""), sid=request.sid)
        _emit_devices()
        return True

    @socketio.on("disconnect")
    def _on_socket_disconnect():
        devices.disconnect_sid(request.sid)
        _emit_devices()

    return app, socketio, store, devices, history


class PublicShareServer:
    """Lifecycle wrapper around Waitress + Flask-SocketIO + network monitor."""

    def __init__(
        self,
        config_store: ConfigStore | None = None,
        on_network_change: Callable[[dict[str, Any]], None] | None = None,
    ):
        self.config_store = config_store or ConfigStore()
        self.on_network_change = on_network_change
        self.app, self.socketio, self.config_store, self.devices, self.history = create_app(
            config_store=self.config_store
        )
        self._server = None
        self._server_thread: threading.Thread | None = None
        self._monitor_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._running = False
        self._last_ip = ""

    @property
    def is_running(self) -> bool:
        return self._running

    def current_network(self) -> dict[str, Any]:
        cfg = self.config_store.get()
        active_ip, interfaces = resolve_active_ip(cfg.preferred_ip)
        return {
            "active_ip": active_ip,
            "port": cfg.port,
            "share_url": build_share_url(active_ip, cfg.port),
            "interfaces": interfaces,
        }

    def start(self) -> dict[str, Any]:
        """Start the Waitress HTTP/WebSocket server in a background thread."""
        if self._running:
            return self.current_network()

        cfg = self.config_store.get()
        self.config_store.ensure_shared_directories()

        # Allow Waitress up to 100 GB; actual upload limits are dynamically checked in Flask.
        self._server = create_server(
            self.app,
            host="0.0.0.0",
            port=cfg.port,
            threads=16,
            max_request_body_size=100 * 1024 * 1024 * 1024,
        )
        self._stop_event.clear()
        self._running = True

        self._server_thread = threading.Thread(
            target=self._run_waitress,
            name="PublicShareWaitress",
            daemon=True,
        )
        self._server_thread.start()

        net = self.current_network()
        self._last_ip = net["active_ip"]

        self._monitor_thread = threading.Thread(
            target=self._monitor_network_loop,
            name="PublicShareNetMonitor",
            daemon=True,
        )
        self._monitor_thread.start()
        return net

    def _run_waitress(self) -> None:
        try:
            if self._server is not None:
                self._server.run()
        finally:
            self._running = False

    def _monitor_network_loop(self) -> None:
        while not self._stop_event.wait(8.0):
            try:
                net = self.current_network()
                if net["active_ip"] != self._last_ip:
                    self._last_ip = net["active_ip"]
                    self.socketio.emit("network_updated", net)
                    if self.on_network_change is not None:
                        self.on_network_change(net)
            except Exception:
                pass

    def stop(self) -> None:
        """Stop the Waitress server and network monitor cleanly."""
        self._stop_event.set()
        if self._server is not None:
            try:
                self._server.close()
            except Exception:
                pass
            self._server = None
        self._running = False
