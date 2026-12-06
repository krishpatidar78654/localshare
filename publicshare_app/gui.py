"""Tkinter Desktop Host Controller GUI for PublicShare."""

from __future__ import annotations

import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser

from PIL import ImageTk

from . import __version__
from .config import ConfigStore, MAX_UPLOAD_PRESETS_MB
from .network import build_share_url, generate_qr_pil_image
from .server import PublicShareServer


class PublicShareHostGUI:
    """Lightweight Windows desktop host UI for managing the PublicShare server."""

    def __init__(self, config_store: ConfigStore, auto_start: bool = True):
        self.store = config_store
        self.server = PublicShareServer(
            config_store=self.store,
            on_network_change=self._on_network_change_bg,
        )
        self._qr_photo: ImageTk.PhotoImage | None = None
        self._iface_map: dict[str, str] = {}

        self.root = tk.Tk()
        self.root.title(f"PublicShare v{__version__} — Local Network File Sharing")
        self.root.geometry("760x540")
        self.root.minsize(680, 480)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        cfg = self.store.get()
        self.var_folder = tk.StringVar(value=cfg.shared_dir)
        self.var_port = tk.StringVar(value=str(cfg.port))
        self.var_pin = tk.StringVar(value=cfg.pin)
        self.var_max_upload = tk.StringVar(value=self._mb_to_label(cfg.max_upload_mb))
        self.var_filter_mode = tk.StringVar(value=self._filter_to_label(cfg.filter_mode))
        self.var_auto_open = tk.BooleanVar(value=cfg.auto_open_browser)
        self.var_iface = tk.StringVar(value="")
        self.var_url = tk.StringVar(value="Server stopped")
        self.var_status = tk.StringVar(value="Ready to start")

        self._build_ui()
        self._refresh_network_display()

        if auto_start:
            self.root.after(150, self._start_server_initial)

    @staticmethod
    def _mb_to_label(mb: int) -> str:
        for label, val in MAX_UPLOAD_PRESETS_MB.items():
            if val == mb:
                return label
        return "500 MB"

    @staticmethod
    def _filter_to_label(mode: str) -> str:
        return {
            "blocklist": "Block Dangerous (.exe, .bat, .cmd)",
            "allowlist": "Allow Safe Types Only",
            "all": "Allow All File Types",
        }.get(mode, "Block Dangerous (.exe, .bat, .cmd)")

    @staticmethod
    def _label_to_filter(label: str) -> str:
        if label.startswith("Allow Safe"):
            return "allowlist"
        if label.startswith("Allow All"):
            return "all"
        return "blocklist"

    def _build_ui(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass

        main = ttk.Frame(self.root, padding=16)
        main.pack(fill=tk.BOTH, expand=True)

        # Header
        header = ttk.Frame(main)
        header.pack(fill=tk.X, pady=(0, 12))
        ttk.Label(
            header,
            text="PublicShare",
            font=("Segoe UI", 16, "bold"),
        ).pack(side=tk.LEFT)
        ttk.Label(
            header,
            text="  Scan QR → Open Browser → Transfer Files",
            foreground="#64748b",
            font=("Segoe UI", 10),
        ).pack(side=tk.LEFT, pady=(4, 0))

        body = ttk.Frame(main)
        body.pack(fill=tk.BOTH, expand=True)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)

        # Left column: Configuration
        left = ttk.LabelFrame(body, text="Host Configuration", padding=12)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        left.columnconfigure(1, weight=1)

        ttk.Label(left, text="Shared Folder:").grid(row=0, column=0, sticky="w", pady=5)
        folder_row = ttk.Frame(left)
        folder_row.grid(row=0, column=1, sticky="ew", pady=5)
        folder_row.columnconfigure(0, weight=1)
        ttk.Entry(folder_row, textvariable=self.var_folder).grid(row=0, column=0, sticky="ew")
        ttk.Button(folder_row, text="Browse...", command=self._browse_folder).grid(
            row=0, column=1, padx=(6, 0)
        )
        ttk.Button(folder_row, text="Open", command=self._open_shared_folder).grid(
            row=0, column=2, padx=(4, 0)
        )

        ttk.Label(left, text="Network IP:").grid(row=1, column=0, sticky="w", pady=5)
        iface_row = ttk.Frame(left)
        iface_row.grid(row=1, column=1, sticky="ew", pady=5)
        iface_row.columnconfigure(0, weight=1)
        self.combo_iface = ttk.Combobox(
            iface_row, textvariable=self.var_iface, state="readonly"
        )
        self.combo_iface.grid(row=0, column=0, sticky="ew")
        self.combo_iface.bind("<<ComboboxSelected>>", lambda _e: self._on_iface_selected())
        ttk.Button(iface_row, text="Detect", command=self._refresh_network_display).grid(
            row=0, column=1, padx=(6, 0)
        )

        ttk.Label(left, text="Port:").grid(row=2, column=0, sticky="w", pady=5)
        ttk.Entry(left, textvariable=self.var_port, width=10).grid(row=2, column=1, sticky="w", pady=5)

        ttk.Label(left, text="Access PIN:").grid(row=3, column=0, sticky="w", pady=5)
        pin_row = ttk.Frame(left)
        pin_row.grid(row=3, column=1, sticky="ew", pady=5)
        ttk.Entry(pin_row, textvariable=self.var_pin, width=16).pack(side=tk.LEFT)
        ttk.Label(pin_row, text=" (optional, e.g. 1234)", foreground="#64748b").pack(
            side=tk.LEFT
        )

        ttk.Label(left, text="Max Upload:").grid(row=4, column=0, sticky="w", pady=5)
        ttk.Combobox(
            left,
            textvariable=self.var_max_upload,
            values=list(MAX_UPLOAD_PRESETS_MB.keys()),
            state="readonly",
            width=18,
        ).grid(row=4, column=1, sticky="w", pady=5)

        ttk.Label(left, text="File Filter:").grid(row=5, column=0, sticky="w", pady=5)
        ttk.Combobox(
            left,
            textvariable=self.var_filter_mode,
            values=[
                "Block Dangerous (.exe, .bat, .cmd)",
                "Allow Safe Types Only",
                "Allow All File Types",
            ],
            state="readonly",
        ).grid(row=5, column=1, sticky="ew", pady=5)

        ttk.Checkbutton(
            left,
            text="Automatically open dashboard in browser on start",
            variable=self.var_auto_open,
        ).grid(row=6, column=0, columnspan=2, sticky="w", pady=(8, 4))

        btn_apply_row = ttk.Frame(left)
        btn_apply_row.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        ttk.Button(btn_apply_row, text="Apply Settings", command=self._apply_settings).pack(
            side=tk.LEFT
        )
        self.btn_toggle_server = ttk.Button(
            btn_apply_row, text="Start Server", command=self._toggle_server
        )
        self.btn_toggle_server.pack(side=tk.RIGHT)

        # Right column: QR & Live Share URL
        right = ttk.LabelFrame(body, text="Connect Devices (Scan QR)", padding=12)
        right.grid(row=0, column=1, sticky="nsew")

        self.qr_label = ttk.Label(right, background="#ffffff", anchor="center")
        self.qr_label.pack(pady=(6, 10))

        ttk.Label(
            right,
            textvariable=self.var_url,
            font=("Consolas", 11, "bold"),
            foreground="#2563eb",
        ).pack(pady=(0, 8))

        qr_btns = ttk.Frame(right)
        qr_btns.pack(fill=tk.X, pady=(4, 0))
        ttk.Button(qr_btns, text="Copy URL", command=self._copy_url).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 4)
        )
        ttk.Button(qr_btns, text="Open Dashboard", command=self._open_dashboard).pack(
            side=tk.LEFT, expand=True, fill=tk.X, padx=(4, 0)
        )

        # Bottom Status Bar
        status_bar = ttk.Frame(main, padding=(0, 10, 0, 0))
        status_bar.pack(fill=tk.X)
        ttk.Label(status_bar, textvariable=self.var_status, foreground="#334155").pack(
            side=tk.LEFT
        )

    def _browse_folder(self) -> None:
        chosen = filedialog.askdirectory(
            initialdir=self.var_folder.get() or str(Path.home()),
            title="Select Folder to Share",
        )
        if chosen:
            self.var_folder.set(chosen)
            self._apply_settings()

    def _open_shared_folder(self) -> None:
        folder = Path(self.var_folder.get().strip())
        folder.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(folder))
        except OSError as exc:
            messagebox.showerror("Open Folder", f"Could not open folder:\n{exc}")

    def _apply_settings(self) -> bool:
        folder_str = self.var_folder.get().strip()
        if not folder_str:
            messagebox.showwarning("PublicShare", "Please select a shared folder.")
            return False

        try:
            port = int(self.var_port.get().strip())
            if not (1 <= port <= 65535):
                raise ValueError
        except ValueError:
            messagebox.showwarning("PublicShare", "Port must be a number between 1 and 65535.")
            return False

        selected_ip = self._iface_map.get(self.var_iface.get(), "")
        max_mb = MAX_UPLOAD_PRESETS_MB.get(self.var_max_upload.get(), 500)
        filter_mode = self._label_to_filter(self.var_filter_mode.get())

        old_port = self.store.get().port
        try:
            self.store.update(
                shared_dir=folder_str,
                port=port,
                pin=self.var_pin.get().strip(),
                max_upload_mb=max_mb,
                filter_mode=filter_mode,
                auto_open_browser=self.var_auto_open.get(),
                preferred_ip=selected_ip,
            )
            self.store.ensure_shared_directories()
        except OSError as exc:
            messagebox.showerror("Folder Error", f"Could not initialize shared folder:\n{exc}")
            return False

        if self.server.is_running and port != old_port:
            self.server.stop()
            self._start_server()
        else:
            self._refresh_network_display()
            if self.server.is_running:
                net = self.server.current_network()
                self.server.socketio.emit(
                    "settings_updated",
                    {"settings": self.store.get().to_public_dict(), **net},
                )
        self.var_status.set("Settings updated.")
        return True

    def _on_iface_selected(self) -> None:
        selected_ip = self._iface_map.get(self.var_iface.get(), "")
        self.store.update(preferred_ip=selected_ip)
        self._refresh_network_display()
        if self.server.is_running:
            self.server.socketio.emit("network_updated", self.server.current_network())

    def _refresh_network_display(self) -> None:
        net = self.server.current_network()
        self._iface_map.clear()
        display_values: list[str] = []
        active_display = ""

        for iface in net["interfaces"]:
            label = f"{iface['ip']} ({iface['interface']})"
            self._iface_map[label] = iface["ip"]
            display_values.append(label)
            if iface["ip"] == net["active_ip"]:
                active_display = label

        self.combo_iface["values"] = display_values
        if active_display:
            self.var_iface.set(active_display)
        elif display_values:
            self.var_iface.set(display_values[0])

        url = build_share_url(net["active_ip"], self.store.get().port)
        self.var_url.set(url)
        qr_img = generate_qr_pil_image(url, size=210)
        self._qr_photo = ImageTk.PhotoImage(qr_img)
        self.qr_label.configure(image=self._qr_photo)

    def _on_network_change_bg(self, _net: dict) -> None:
        try:
            self.root.after(0, self._refresh_network_display)
        except tk.TclError:
            pass

    def _start_server_initial(self) -> None:
        if self._start_server() and self.store.get().auto_open_browser:
            self._open_dashboard()

    def _start_server(self) -> bool:
        if not self._apply_settings():
            return False
        try:
            net = self.server.start()
        except OSError as exc:
            messagebox.showerror(
                "Server Error",
                f"Could not start server on port {self.store.get().port}:\n{exc}\n\n"
                "Try changing the Port number and clicking Start Server.",
            )
            self.var_status.set("Failed to start server.")
            return False

        self.btn_toggle_server.configure(text="Stop Server")
        self._refresh_network_display()
        self.var_status.set(f"PublicShare Started — Listening on {net['share_url']}")
        return True

    def _toggle_server(self) -> None:
        if self.server.is_running:
            self.server.stop()
            self.btn_toggle_server.configure(text="Start Server")
            self.var_status.set("Server stopped.")
        else:
            self._start_server()

    def _copy_url(self) -> None:
        url = self.var_url.get()
        self.root.clipboard_clear()
        self.root.clipboard_append(url)
        self.var_status.set(f"Copied {url} to clipboard.")

    def _open_dashboard(self) -> None:
        port = self.store.get().port
        webbrowser.open(f"http://localhost:{port}")

    def _on_close(self) -> None:
        self.server.stop()
        self.root.destroy()

    def run(self) -> None:
        """Start the Tkinter event loop."""
        self.root.mainloop()
