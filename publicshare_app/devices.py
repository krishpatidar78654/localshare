"""Device identification, connected clients registry, and transfer history."""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime
import re
import threading
import time
from typing import Any
import uuid


_SAMSUNG_MODEL_MAP = {
    "SM-S911": "Galaxy S23",
    "SM-S916": "Galaxy S23+",
    "SM-S918": "Galaxy S23 Ultra",
    "SM-S921": "Galaxy S24",
    "SM-S926": "Galaxy S24+",
    "SM-S928": "Galaxy S24 Ultra",
    "SM-S901": "Galaxy S22",
    "SM-S908": "Galaxy S22 Ultra",
    "SM-A546": "Galaxy A54",
    "SM-A556": "Galaxy A55",
}


def identify_device(user_agent: str, ip: str = "") -> dict[str, str]:
    """Identify a human-friendly device name, type, and browser from User-Agent."""
    ua = user_agent or ""
    ua_lower = ua.lower()

    # Browser detection
    if "edg/" in ua_lower or "edga/" in ua_lower or "edgios/" in ua_lower:
        browser = "Edge"
    elif "opr/" in ua_lower or "opera" in ua_lower:
        browser = "Opera"
    elif "firefox/" in ua_lower or "fxios/" in ua_lower:
        browser = "Firefox"
    elif "chrome/" in ua_lower or "crios/" in ua_lower:
        browser = "Chrome"
    elif "safari/" in ua_lower:
        browser = "Safari"
    else:
        browser = "Browser"

    # Device name & category detection
    device_name = "Unknown Device"
    device_type = "desktop"

    if "iphone" in ua_lower:
        device_name = "iPhone"
        device_type = "phone"
    elif "ipad" in ua_lower:
        device_name = "iPad"
        device_type = "tablet"
    elif "android" in ua_lower:
        device_type = "tablet" if ("tablet" in ua_lower or "sm-t" in ua_lower or "sm-x" in ua_lower) else "phone"
        matched = False
        for prefix, label in _SAMSUNG_MODEL_MAP.items():
            if prefix.lower() in ua_lower:
                device_name = label
                matched = True
                break
        if not matched:
            redmi_match = re.search(r"(Redmi[^;)]*)", ua, re.IGNORECASE)
            pixel_match = re.search(r"(Pixel[^;)]*)", ua, re.IGNORECASE)
            oneplus_match = re.search(r"(OnePlus[^;)]*)", ua, re.IGNORECASE)
            poco_match = re.search(r"(POCO[^;)]*)", ua, re.IGNORECASE)
            if redmi_match:
                device_name = redmi_match.group(1).strip()
            elif pixel_match:
                device_name = pixel_match.group(1).strip()
            elif oneplus_match:
                device_name = oneplus_match.group(1).strip()
            elif poco_match:
                device_name = poco_match.group(1).strip()
            elif "sm-" in ua_lower:
                device_name = "Samsung Galaxy"
            else:
                device_name = "Android Tablet" if device_type == "tablet" else "Android Phone"
    elif "windows" in ua_lower:
        device_name = "Windows PC"
        device_type = "desktop"
    elif "macintosh" in ua_lower or "mac os x" in ua_lower:
        device_name = "Mac"
        device_type = "desktop"
    elif "cros" in ua_lower:
        device_name = "Chromebook"
        device_type = "desktop"
    elif "linux" in ua_lower:
        device_name = "Linux PC"
        device_type = "desktop"

    if ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
        device_name = f"{device_name} (Host)"

    return {
        "device_name": device_name,
        "device_type": device_type,
        "browser": browser,
    }


@dataclass
class TransferRecord:
    """Single upload/download/preview event in transfer history."""

    id: str
    action: str  # "upload" | "download" | "preview"
    filename: str
    rel_path: str
    size_bytes: int
    device_name: str
    ip: str
    time_label: str
    timestamp: float


class DeviceRegistry:
    """Thread-safe tracker of connected and recently active devices."""

    def __init__(self, active_window_seconds: int = 300):
        self._lock = threading.RLock()
        self._devices: dict[str, dict[str, Any]] = {}
        self._sid_to_key: dict[str, str] = {}
        self._active_window_seconds = active_window_seconds

    @staticmethod
    def _make_key(ip: str, user_agent: str) -> str:
        info = identify_device(user_agent, ip)
        return f"{ip}|{info['device_name']}|{info['browser']}"

    def touch(self, ip: str, user_agent: str, sid: str | None = None) -> dict[str, Any]:
        """Record activity for a device and optionally associate a Socket.IO sid."""
        info = identify_device(user_agent, ip)
        key = f"{ip}|{info['device_name']}|{info['browser']}"
        now = time.time()
        with self._lock:
            entry = self._devices.get(key)
            if entry is None:
                entry = {
                    "id": key,
                    "ip": ip,
                    "device_name": info["device_name"],
                    "device_type": info["device_type"],
                    "browser": info["browser"],
                    "first_seen": now,
                    "last_seen": now,
                    "sids": set(),
                }
                self._devices[key] = entry
            else:
                entry["last_seen"] = now
            if sid:
                entry["sids"].add(sid)
                self._sid_to_key[sid] = key
            return self._serialize(entry)

    def disconnect_sid(self, sid: str) -> None:
        """Mark a Socket.IO session disconnected."""
        with self._lock:
            key = self._sid_to_key.pop(sid, None)
            if key and key in self._devices:
                self._devices[key]["sids"].discard(sid)
                self._devices[key]["last_seen"] = time.time()

    def list_devices(self) -> list[dict[str, Any]]:
        """Return currently online or recently seen devices."""
        now = time.time()
        with self._lock:
            stale_keys = [
                k
                for k, v in self._devices.items()
                if not v["sids"] and (now - v["last_seen"]) > self._active_window_seconds
            ]
            for k in stale_keys:
                del self._devices[k]

            items = [self._serialize(v) for v in self._devices.values()]
            items.sort(key=lambda d: (0 if d["online"] else 1, -d["last_seen"]))
            return items

    @staticmethod
    def _serialize(entry: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": entry["id"],
            "ip": entry["ip"],
            "device_name": entry["device_name"],
            "device_type": entry["device_type"],
            "browser": entry["browser"],
            "online": len(entry["sids"]) > 0,
            "last_seen": entry["last_seen"],
            "last_seen_label": datetime.fromtimestamp(entry["last_seen"]).strftime(
                "%I:%M %p"
            ).lstrip("0"),
        }


class TransferHistory:
    """Thread-safe ring buffer for file transfer history."""

    def __init__(self, max_items: int = 200):
        self._lock = threading.RLock()
        self._records: deque[TransferRecord] = deque(maxlen=max_items)

    def add(
        self,
        action: str,
        filename: str,
        rel_path: str,
        size_bytes: int,
        device_name: str,
        ip: str,
    ) -> dict[str, Any]:
        """Append a new transfer record and return its dictionary form."""
        now = time.time()
        record = TransferRecord(
            id=uuid.uuid4().hex[:10],
            action=action,
            filename=filename,
            rel_path=rel_path,
            size_bytes=size_bytes,
            device_name=device_name,
            ip=ip,
            time_label=datetime.fromtimestamp(now).strftime("%I:%M %p").lstrip("0"),
            timestamp=now,
        )
        with self._lock:
            self._records.appendleft(record)
        return asdict(record)

    def list_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return up to limit most recent transfers."""
        with self._lock:
            return [asdict(r) for r in list(self._records)[:limit]]

    def clear(self) -> None:
        """Clear all transfer history entries."""
        with self._lock:
            self._records.clear()
