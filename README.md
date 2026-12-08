# PublicShare (`localshare`)

**Scan QR → Open Browser → Transfer Files**

PublicShare is a lightweight, offline-first local network (LAN / Wi-Fi / Hotspot) file-sharing CLI utility for Windows 11. It runs directly on Python with a `localshare.cmd` wrapper on your User PATH—just like `adb`—with no `.exe` compilation needed (avoiding Windows Smart App Control blocks).

## Install & Run (3 Steps)

1. **Clone the repository**
   ```powershell
   git clone https://github.com/krishpatidar78654/localshare
   cd local-send-custom
   ```
2. **Run the one-command installer**
   ```powershell
   .\setup.ps1
   ```
   This verifies Python 3.10+, creates `.venv`, installs dependencies, and adds the repository folder to your User `PATH` without requiring Administrator privileges.
3. **Restart your terminal and run `localshare` from anywhere**
   ```powershell
   localshare
   ```

## CLI Usage

```powershell
# Launch desktop host UI + start server + open browser dashboard
localshare

# Headless terminal mode with custom folder, port, and Access PIN
localshare --headless --folder D:\PublicShare --port 5000 --pin 1234

# Start headless without auto-opening a browser tab
localshare --headless --no-browser

# Show all CLI flags
localshare --help
```

## Features

- **100% Offline & Local Network Only**: Works over Wi-Fi, mobile hotspot, or Ethernet LAN with bundled Bootstrap 5 and Socket.IO assets.
- **Dynamic LAN IP & QR Code**: Automatically detects active `10.x.x.x`, `192.168.x.x`, and `172.16.x.x` addresses and generates a scannable QR code.
- **Bidirectional Transfers**: Browse folders, search files, preview images/PDFs/videos/audio/text in-browser, download single files or ZIP archives, and drag-and-drop multi-file uploads into `Uploads`.
- **Security Controls**: Optional Access PIN with 15-minute inactivity timeout, file extension filtering (blocks `.exe`, `.bat`, `.cmd`, etc. by default), configurable max upload size (`100 MB`, `500 MB`, `1 GB`, `Unlimited`), and host-only settings.
- **Real-Time Updates**: Live connected device detection (`Galaxy S23`, `iPhone`, `Windows PC`, etc.) and transfer history feed.

## Run Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
