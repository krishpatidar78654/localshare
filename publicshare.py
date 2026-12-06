"""PublicShare entrypoint — launches Desktop Host GUI or headless LAN server."""

from __future__ import annotations

import argparse
from pathlib import Path
import time
import webbrowser

from publicshare_app import __version__
from publicshare_app.config import ConfigStore, default_config_path
from publicshare_app.server import PublicShareServer


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="localshare",
        description="PublicShare (localshare) - Lightweight local network file sharing utility",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run without the Tkinter desktop window (terminal server mode).",
    )
    parser.add_argument(
        "--folder",
        type=str,
        default="",
        help="Folder to share (default: D:\\PublicShare if available, else ~/PublicShare).",
    )
    parser.add_argument("--port", type=int, default=0, help="Port to listen on (default: 5000).")
    parser.add_argument("--pin", type=str, default=None, help="Optional Access PIN.")
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open the dashboard in the browser on startup.",
    )
    parser.add_argument(
        "--config",
        type=str,
        default="",
        help="Optional custom config JSON path.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    cfg_path = Path(args.config) if args.config else default_config_path()
    store = ConfigStore(config_path=cfg_path)

    updates = {}
    if args.folder:
        updates["shared_dir"] = args.folder
    if args.port:
        updates["port"] = args.port
    if args.pin is not None:
        updates["pin"] = args.pin
    if args.no_browser:
        updates["auto_open_browser"] = False
    if updates:
        store.update(**updates)

    if args.headless:
        server = PublicShareServer(config_store=store)
        net = server.start()
        cfg = store.get()
        print(f"PublicShare v{__version__} Started")
        print(f"Shared Folder : {cfg.shared_dir}")
        print(f"Local URL     : http://localhost:{cfg.port}")
        print(f"LAN Share URL : {net['share_url']}")
        print(f"PIN Protected : {'Yes' if cfg.pin else 'No'}")
        if cfg.auto_open_browser and not args.no_browser:
            webbrowser.open(f"http://localhost:{cfg.port}")
        try:
            while server.is_running:
                time.sleep(0.5)
        except KeyboardInterrupt:
            print("\nStopping PublicShare...")
        finally:
            server.stop()
        return 0

    from publicshare_app.gui import PublicShareHostGUI

    gui = PublicShareHostGUI(config_store=store, auto_start=True)
    gui.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
