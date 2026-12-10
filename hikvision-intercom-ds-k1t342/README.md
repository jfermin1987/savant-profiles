# Hikvision DS-K1T342 — Savant Entry + Door Lock

The XML profile points to a **local Python bridge** (port 8765), not to the device.
The bridge handles door unlock (local ISAPI with Digest, or HikCentral Connect),
ring/state push to Savant with `sclibridge writestate`, and a live MJPEG preview.

| File | Purpose |
|---|---|
| `hikvision_ds-k1t342_RECOVERED_READY.xml` | Savant profile (Entry + Door Lock). Wire it to the bridge IP, port 8765. |
| `hikvision_bridge_STABLE_NO_DOOR_PUSH.py` | Flask bridge (stable build) |
| `hikvision_camera_proxy80_STABLE_NO_DOOR_PUSH.py` | Optional MJPEG proxy on port 80 for the camera tile |

**Configuration — environment variables only** (e.g. in the systemd unit):

| Variable | Meaning |
|---|---|
| `DEVICE_IP`, `DEVICE_USER`, `DEVICE_PASS` | Terminal local access (Digest) |
| `HIK_AK`, `HIK_SK` | HikCentral Connect API AppKey / SecretKey |
| `HIK_DOOR_ID`, `HIK_USER_ID` | HikCentral Connect door and user IDs |
| `SAVANT_UID` | Optional, State Center push |

Requires Python 3 with `flask` and `requests`.
