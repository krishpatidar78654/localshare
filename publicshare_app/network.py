"""Dynamic LAN IP detection and QR code generation for PublicShare."""

from __future__ import annotations

import io
import ipaddress
import platform
import re
import socket
import subprocess
from typing import Any

from PIL import Image
import qrcode


_VIRTUAL_ADAPTER_HINTS = (
    "vethernet",
    "vmware",
    "virtualbox",
    "vbox",
    "hyper-v",
    "wsl",
    "docker",
    "loopback",
    "pseudo",
    "teredo",
    "isatap",
    "bluetooth",
)


def is_private_lan_ip(ip_str: str) -> bool:
    """Return True if ip_str is an RFC1918 LAN IPv4 address (10.x, 172.16-31.x, 192.168.x)."""
    try:
        addr = ipaddress.ip_address(ip_str.strip())
    except ValueError:
        return False
    if addr.version != 4:
        return False
    if addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_unspecified:
        return False
    return addr.is_private


def get_primary_local_ip() -> str:
    """Probe the OS routing table via UDP socket without transmitting data."""
    candidates: list[str] = []
    for target in (("10.255.255.255", 1), ("192.168.255.255", 1), ("8.8.8.8", 80)):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.settimeout(0.2)
            sock.connect(target)
            ip = sock.getsockname()[0]
            if is_private_lan_ip(ip):
                return ip
            if ip and not ip.startswith("127."):
                candidates.append(ip)
        except OSError:
            continue
        finally:
            sock.close()

    detected = detect_lan_ips()
    if detected:
        return detected[0]["ip"]
    if candidates:
        return candidates[0]
    return "127.0.0.1"


def _parse_windows_ipconfig(output: str) -> list[dict[str, Any]]:
    """Extract interface names and private IPv4 addresses from Windows ipconfig."""
    results: list[dict[str, Any]] = []
    current_iface = "Network Adapter"
    seen_ips: set[str] = set()

    for raw_line in output.splitlines():
        line = raw_line.rstrip()
        if line and not line.startswith(" ") and line.endswith(":"):
            current_iface = line[:-1].strip()
            continue

        if "IPv4" in line or "IP Address" in line:
            match = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})", line)
            if not match:
                continue
            ip = match.group(1)
            if ip in seen_ips or not is_private_lan_ip(ip):
                continue
            seen_ips.add(ip)
            iface_lower = current_iface.lower()
            is_virtual = any(hint in iface_lower for hint in _VIRTUAL_ADAPTER_HINTS)
            results.append(
                {
                    "ip": ip,
                    "interface": current_iface,
                    "is_virtual": is_virtual,
                }
            )
    return results


def detect_lan_ips(primary_ip: str | None = None) -> list[dict[str, Any]]:
    """Return sorted list of detected private LAN IPv4 addresses on this machine."""
    if primary_ip is None:
        # Probe default route safely without recursion.
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.settimeout(0.2)
            sock.connect(("10.255.255.255", 1))
            probe_ip = sock.getsockname()[0]
            primary_ip = probe_ip if is_private_lan_ip(probe_ip) else ""
        except OSError:
            primary_ip = ""
        finally:
            sock.close()

    entries: list[dict[str, Any]] = []
    seen: set[str] = set()

    if platform.system().lower() == "windows":
        try:
            startupinfo = None
            if hasattr(subprocess, "STARTUPINFO"):
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            proc = subprocess.run(
                ["ipconfig"],
                capture_output=True,
                text=True,
                timeout=3,
                startupinfo=startupinfo,
                check=False,
            )
            for item in _parse_windows_ipconfig(proc.stdout):
                seen.add(item["ip"])
                entries.append(item)
        except (OSError, subprocess.SubprocessError):
            pass

    # Cross-platform fallback / supplement via hostname resolution
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip not in seen and is_private_lan_ip(ip):
                seen.add(ip)
                entries.append(
                    {
                        "ip": ip,
                        "interface": "Local Network",
                        "is_virtual": False,
                    }
                )
    except OSError:
        pass

    if primary_ip and primary_ip not in seen and is_private_lan_ip(primary_ip):
        entries.insert(
            0,
            {
                "ip": primary_ip,
                "interface": "Primary Interface",
                "is_virtual": False,
            },
        )

    def _sort_key(item: dict[str, Any]) -> tuple[int, int, str]:
        is_primary_flag = 0 if item["ip"] == primary_ip else 1
        virtual_flag = 1 if item.get("is_virtual") else 0
        return (is_primary_flag, virtual_flag, item["ip"])

    entries.sort(key=_sort_key)
    for idx, item in enumerate(entries):
        item["is_primary"] = item["ip"] == primary_ip or (idx == 0 and not primary_ip)

    if not entries:
        entries.append(
            {
                "ip": "127.0.0.1",
                "interface": "Loopback (No LAN detected)",
                "is_virtual": False,
                "is_primary": True,
            }
        )
    return entries


def resolve_active_ip(preferred_ip: str = "") -> tuple[str, list[dict[str, Any]]]:
    """Resolve the active LAN IP, honoring preferred_ip if still present on host."""
    interfaces = detect_lan_ips()
    available_ips = {entry["ip"] for entry in interfaces}
    if preferred_ip and preferred_ip in available_ips:
        return preferred_ip, interfaces
    return interfaces[0]["ip"], interfaces


def build_share_url(ip: str, port: int) -> str:
    """Format the shareable LAN URL."""
    return f"http://{ip}:{port}"


def generate_qr_pil_image(url: str, size: int = 240) -> Image.Image:
    """Generate a PIL Image containing a crisp QR code for url."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#111827", back_color="#ffffff").convert("RGB")
    if size:
        img = img.resize((size, size), Image.Resampling.NEAREST)
    return img


def generate_qr_png_bytes(url: str, size: int = 320) -> bytes:
    """Generate PNG bytes for a QR code pointing to url."""
    img = generate_qr_pil_image(url, size=size)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
