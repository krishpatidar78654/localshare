from publicshare_app.network import (
    _parse_windows_ipconfig,
    build_share_url,
    generate_qr_png_bytes,
    is_private_lan_ip,
)


def test_is_private_lan_ip():
    assert is_private_lan_ip("10.52.52.79")
    assert is_private_lan_ip("192.168.1.25")
    assert is_private_lan_ip("172.16.0.10")
    assert is_private_lan_ip("172.31.255.1")

    assert not is_private_lan_ip("127.0.0.1")
    assert not is_private_lan_ip("169.254.10.20")
    assert not is_private_lan_ip("8.8.8.8")
    assert not is_private_lan_ip("not-an-ip")


def test_parse_windows_ipconfig():
    sample = """
Windows IP Configuration

Wireless LAN adapter Wi-Fi:

   Connection-specific DNS Suffix  . :
   IPv4 Address. . . . . . . . . . . : 192.168.43.105
   Subnet Mask . . . . . . . . . . . : 255.255.255.0

Ethernet adapter vEthernet (WSL):

   IPv4 Address. . . . . . . . . . . : 172.25.160.1
   Subnet Mask . . . . . . . . . . . : 255.255.240.0
"""
    parsed = _parse_windows_ipconfig(sample)
    assert len(parsed) == 2
    assert parsed[0]["ip"] == "192.168.43.105"
    assert parsed[0]["is_virtual"] is False
    assert parsed[1]["ip"] == "172.25.160.1"
    assert parsed[1]["is_virtual"] is True


def test_qr_generation_returns_valid_png():
    url = build_share_url("10.52.52.79", 5000)
    assert url == "http://10.52.52.79:5000"
    png = generate_qr_png_bytes(url, size=200)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert len(png) > 200
