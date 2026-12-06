from publicshare_app.devices import DeviceRegistry, TransferHistory, identify_device


def test_identify_device_examples():
    s23 = identify_device(
        "Mozilla/5.0 (Linux; Android 14; SM-S911B) AppleWebKit/537.36 Chrome/122.0.0.0 Mobile Safari/537.36",
        "192.168.1.20",
    )
    assert s23["device_name"] == "Galaxy S23"
    assert s23["device_type"] == "phone"
    assert s23["browser"] == "Chrome"

    redmi = identify_device(
        "Mozilla/5.0 (Linux; Android 13; Redmi Note 12) AppleWebKit/537.36 Chrome/120.0.0.0 Mobile",
        "192.168.1.21",
    )
    assert "Redmi Note" in redmi["device_name"]

    iphone = identify_device(
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1",
        "10.0.0.5",
    )
    assert iphone["device_name"] == "iPhone"
    assert iphone["browser"] == "Safari"

    host_pc = identify_device(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Edg/122.0.0.0",
        "127.0.0.1",
    )
    assert host_pc["device_name"] == "Windows PC (Host)"
    assert host_pc["browser"] == "Edge"


def test_device_registry_and_history():
    reg = DeviceRegistry()
    reg.touch("192.168.1.50", "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0)", sid="sid-1")
    devices = reg.list_devices()
    assert len(devices) == 1
    assert devices[0]["online"] is True

    reg.disconnect_sid("sid-1")
    devices_after = reg.list_devices()
    assert len(devices_after) == 1
    assert devices_after[0]["online"] is False

    hist = TransferHistory(max_items=5)
    hist.add("upload", "assignment.pdf", "Uploads/assignment.pdf", 2048, "iPhone", "192.168.1.50")
    hist.add("download", "notes.zip", "notes.zip", 4096, "Galaxy S23", "192.168.1.51")
    recent = hist.list_recent()
    assert len(recent) == 2
    assert recent[0]["filename"] == "notes.zip"
    assert recent[1]["filename"] == "assignment.pdf"
