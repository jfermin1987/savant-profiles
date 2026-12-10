#!/usr/bin/env python3
"""
Hikvision DS-K1T342EFWX-E1 <-> Savant Bridge v3.0
===================================================
Purpose:
  - Pseudo-coprocessor for Savant Entry + Door Lock services.
  - Keeps the simple Hikvision routes already used by the custom profile.
  - Adds 2N-like compatibility routes so Savant actions/parsers have more
    familiar endpoints to hit during testing.
  - Camera Recording intentionally left out of the XML profile; this bridge
    only serves live MJPEG preview and door/entry state.

Security note:
  Prefer environment variables for credentials in production:
    HIK_AK, HIK_SK, HIK_DOOR_ID, HIK_USER_ID,
    DEVICE_IP, DEVICE_USER, DEVICE_PASS, SAVANT_UID
"""

import os
import subprocess
import threading
import time
from datetime import datetime

import requests
from requests.auth import HTTPDigestAuth
from flask import Flask, jsonify, request, Response
from xml.sax.saxutils import escape

# Set HIK_AK, HIK_SK, HIK_DOOR_ID, HIK_USER_ID, DEVICE_IP and DEVICE_PASS as
# environment variables (e.g. in the systemd unit). Never hard-code them here.
# ── Config ────────────────────────────────────────────────────────
HIK_BASE    = os.environ.get("HIK_BASE", "https://ius.hikcentralconnect.com")
HIK_AK      = os.environ.get("HIK_AK", "")
HIK_SK      = os.environ.get("HIK_SK", "")
HIK_DOOR_ID = os.environ.get("HIK_DOOR_ID", "")
HIK_USER_ID = os.environ.get("HIK_USER_ID", "")

DEVICE_IP   = os.environ.get("DEVICE_IP", "192.168.1.100")
DEVICE_USER = os.environ.get("DEVICE_USER", "admin")
DEVICE_PASS = os.environ.get("DEVICE_PASS", "")
RTSP_URL    = os.environ.get(
    "RTSP_URL",
    f"rtsp://{DEVICE_USER}:{DEVICE_PASS}@{DEVICE_IP}:554/ISAPI/Streaming/channels/101",
)

BRIDGE_PORT     = int(os.environ.get("BRIDGE_PORT", "8765"))
RING_TIMEOUT_S  = int(os.environ.get("RING_TIMEOUT_S", "45"))
UNLOCK_HOLD_S   = float(os.environ.get("UNLOCK_HOLD_S", "4"))
TOKEN_REFRESH_S = int(os.environ.get("TOKEN_REFRESH_S", "86400"))
SAVANT_UID      = os.environ.get("SAVANT_UID", "")  # optional State Center push

# ── State ─────────────────────────────────────────────────────────

def safe_motion_ring_state():
    """Direct safe ring state write to Savant using MotionDetected; avoids EntryRing/OnCall."""
    try:
        from datetime import datetime, timezone
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        subprocess.run([
            "/Users/RPM/Applications/RacePointMedia/sclibridge", "writestate",
            "Facial Hik.Security_camera.MotionDetected", "1",
            "Facial Hik.Security_camera.MotionDetectedTimeStamp", ts,
            "Facial Hik.Security_camera.EntryRing", "0",
            "Facial Hik.Security_camera.OnCall", "0",
            "Facial Hik.Security_camera.PhoneStatus", "idle",
            "Facial Hik.Security_camera.Answering", "0",
            "Facial Hik.Security_camera.LastEvent", "doorbell_motion_ring",
            "Facial Hik.Security_camera.LastEventTs", ts,
            "Facial Hik.Security_camera.BridgeStatus", "running"
        ], timeout=3, capture_output=True)
        print("[SAFE-MOTION-RING] MotionDetected=1 EntryRing=0 OnCall=0")
    except Exception as e:
        print(f"[SAFE-MOTION-RING-ERR] {e}")

def safe_motion_ring_clear():
    """Schedule safe motion ring clear without blocking bridge event processing."""
    try:
        import threading
        import time

        def _clear_later():
            try:
                time.sleep(15)
                subprocess.run([
                    "/Users/RPM/Applications/RacePointMedia/sclibridge", "writestate",
                    "Facial Hik.Security_camera.MotionDetected", "0",
                    "Facial Hik.Security_camera.EntryRing", "0",
                    "Facial Hik.Security_camera.OnCall", "0",
                    "Facial Hik.Security_camera.PhoneStatus", "idle",
                    "Facial Hik.Security_camera.Answering", "0",
                    "Facial Hik.Security_camera.BridgeStatus", "running"
                ], timeout=3, capture_output=True)
                print("[SAFE-MOTION-RING] cleared after delay")
            except Exception as e:
                print(f"[SAFE-MOTION-RING-CLEAR-ERR] {e}")

        threading.Thread(target=_clear_later, daemon=True).start()
        print("[SAFE-MOTION-RING] clear scheduled")
    except Exception as e:
        print(f"[SAFE-MOTION-RING-CLEAR-SCHED-ERR] {e}")


def utc_now():
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")

state = {
    "bridgeStatus": "starting",
    "callState": "idle",          # idle | ringing | active
    "entryRing": 0,
    "entryRingTimestamp": "",
    "onCall": 0,
    "answering": 0,
    "msgId": "",
    "doorId": HIK_DOOR_ID,
    "doorLockStatus": "Locked",   # Locked | Unlocked | Unknown
    "relay1": 0,
    "switch_1": 0,
    "lastEvent": "",
    "lastEventTs": "",
    "lastError": "",
    "ringTs": 0.0,
    "rtspURL": RTSP_URL,
    "tokenExpiry": 0,
}

_lock = threading.RLock()
_token = {"value": "", "expiry": 0}
app = Flask(__name__)

# ── Helpers ───────────────────────────────────────────────────────
def set_state(**kwargs):
    with _lock:
        state.update(kwargs)


def flat_status():
    with _lock:
        return {
            "bridgeStatus": state["bridgeStatus"],
            "callState": state["callState"],
            "entryRing": int(state["entryRing"]),
            "entryRingTimestamp": state["entryRingTimestamp"],
            "onCall": str(state["onCall"]),
            "answering": int(state["answering"]),
            "msgId": state["msgId"],
            "doorId": state["doorId"],
            "doorLockStatus": state["doorLockStatus"],
            "relay1": int(state["relay1"]),
            "switch_1": int(state["switch_1"]),
            "lastEvent": state["lastEvent"],
            "lastEventTs": state["lastEventTs"],
            "lastError": state["lastError"],
        }




def flat_status_xml():
    s = flat_status()

    def x(key):
        value = s.get(key, "")
        if value is None:
            value = ""
        return escape(str(value))

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<entry>',
        '  <bridgeStatus>' + x("bridgeStatus") + '</bridgeStatus>',
        '  <entryRing>' + x("entryRing") + '</entryRing>',
        '  <entryRingTimestamp>' + x("entryRingTimestamp") + '</entryRingTimestamp>',
        '  <onCall>' + x("onCall") + '</onCall>',
        '  <answering>' + x("answering") + '</answering>',
        '  <msgId>' + x("msgId") + '</msgId>',
        '  <callState>' + x("callState") + '</callState>',
        '  <doorLockStatus>' + x("doorLockStatus") + '</doorLockStatus>',
        '  <doorId>' + x("doorId") + '</doorId>',
        '  <relay1>' + x("relay1") + '</relay1>',
        '  <switch_1>' + x("switch_1") + '</switch_1>',
        '  <lastEvent>' + x("lastEvent") + '</lastEvent>',
        '  <lastEventTs>' + x("lastEventTs") + '</lastEventTs>',
        '  <lastError>' + x("lastError") + '</lastError>',
        '</entry>',
        ''
    ]
    return "\n".join(lines)


def savant_status():
    s = flat_status()
    out = dict(s)
    out["none"] = dict(s)
    return out

def log_savant_request(label="SAVANT"):
    body = request.get_data(as_text=True)[:500]
    print(f"[{label}] {request.method} {request.full_path} body={body}")

# ── Optional Savant State Center push ─────────────────────────────

def savant_normalize_value(variable, value):
    """Normalize values for Savant State Center."""
    name = str(variable)

    if isinstance(value, bool):
        return "1" if value else "0"

    text = str(value)

    if text.lower() == "true":
        return "1"
    if text.lower() == "false":
        return "0"

    return text

def savant_set(variable, value):
    # RING SILENT MODE:
    # The Savant app restarts when Entry/Ring-related states are updated.
    # Keep door-open states working, but suppress ring/call state writes.
    try:
        vname = str(variable)
        vval = str(value)

        blocked_names = {
            "EntryRing",
            "EntryRingTimeStamp",
            "EntryRingTimestamp",
            "OnCall",
            "Answering",
            "PhoneStatus",
            "CallSessionId",
            "CallId"
        }

        if vname in blocked_names:
            print(f"[SCLI-SKIP-RING] {vname}={vval}")
            if vname in ("EntryRing", "EntryRingTimeStamp", "EntryRingTimestamp", "OnCall", "Answering", "PhoneStatus"):
                if str(vval).lower() in ("1", "true", "ringing"):
                    safe_motion_ring_state()
                elif vname == "EntryRing" and str(vval).lower() in ("0", "false"):
                    safe_motion_ring_clear()
            return

        if vname == "LastEvent" and vval in (
            "ring_detected",
            "ring_cleared",
            "ring_cleared_timeout",
            "ring_cleared_debug",
            "device_canceled",
            "call_detected",
            "call_cleared"
        ):
            print(f"[SCLI-SKIP-RING] {vname}={vval}")
            return

        if vname == "LastEventTs":
            # Only block ring timestamps; door_open_command and door_lock_virtual can still update LastEventTs.
            try:
                le = str(state.get("lastEvent", ""))
                if le.startswith("ring") or "call" in le:
                    print(f"[SCLI-SKIP-RING] {vname}={vval}")
                    return
            except Exception:
                pass

    except Exception:
        pass
    # SAFE RING MODE:
    # Do not allow the bridge to activate Savant Entry call engine.
    # EntryRing=1 / OnCall=1 makes the Savant app restart because SIP/call stack is incomplete.
    try:
        vname = str(variable)
        vval = str(value)

        if vname == "EntryRing" and vval in ("1", "true", "True"):
            variable = "LastEvent"
            value = "ring_detected"

        elif vname == "OnCall" and vval in ("1", "true", "True"):
            variable = "LastEventTs"
            try:
                value = state.get("lastEventTs", "") or state.get("entryRingTimestamp", "")
            except Exception:
                value = ""

        elif vname == "PhoneStatus" and vval.lower() == "ringing":
            variable = "LastEvent"
            value = "ring_detected"

    except Exception:
        pass
    """Write directly to Savant State Center using sclibridge writestate."""
    try:
        prefix = globals().get("SAVANT_STATE_PREFIX", "Facial Hik.Security_camera.")
        state_name = prefix + str(variable)
        safe_value = savant_normalize_value(variable, value)

        result = subprocess.run([
            "/Users/RPM/Applications/RacePointMedia/sclibridge",
            "writestate",
            state_name,
            safe_value
        ], timeout=3, capture_output=True, text=True)

        if result.returncode != 0:
            print(f"[SCLI-ERR] {state_name}={safe_value} rc={result.returncode} out={result.stdout} err={result.stderr}")
        else:
            print(f"[SCLI] {state_name}={safe_value}")
    except Exception as e:
        print(f"[SCLI] {variable}={value}: {e}")

def savant_set_many(pairs):
    """Write multiple Savant states in one sclibridge writestate call."""
    try:
        prefix = globals().get("SAVANT_STATE_PREFIX", "Facial Hik.Security_camera.")
        args = ["/Users/RPM/Applications/RacePointMedia/sclibridge", "writestate"]
        for key, value in pairs.items():
            args.append(prefix + str(key))
            args.append(savant_normalize_value(key, value))
        result = subprocess.run(args, timeout=5, capture_output=True, text=True)
        if result.returncode != 0:
            print(f"[SCLI-ERR-MANY] rc={result.returncode} out={result.stdout} err={result.stderr}")
        else:
            print(f"[SCLI-MANY] {pairs}")
    except Exception as e:
        print(f"[SCLI-MANY] {e}")

def push_core_states():
    s = flat_status()
    savant_set("EntryRing", "true" if s["entryRing"] else "false")
    savant_set("EntryRingTimeStamp", s["entryRingTimestamp"])
    savant_set("OnCall", s["onCall"])
    savant_set("Answering", "true" if s["answering"] else "false")
    savant_set("DoorLockStatus_1", s["doorLockStatus"])

# ── HikCentral Connect token/actions ──────────────────────────────
def refresh_token():
    r = requests.post(
        f"{HIK_BASE}/api/hccgw/platform/v1/token/get",
        json={"appKey": HIK_AK, "secretKey": HIK_SK},
        headers={"Content-Type": "application/json"},
        timeout=15,
    )
    d = r.json()
    if d.get("errorCode") != "0":
        raise RuntimeError(f"Token error: {d}")
    tok = d["data"]["accessToken"]
    exp = d["data"]["expireTime"]
    with _lock:
        _token["value"] = tok
        _token["expiry"] = exp - TOKEN_REFRESH_S
        state["tokenExpiry"] = exp
        state["lastError"] = ""
    print(f"[TOKEN] OK, expira {exp}")
    return tok


def get_token():
    with _lock:
        if time.time() < _token["expiry"] and _token["value"]:
            return _token["value"]
    return refresh_token()


def hik_headers():
    return {"Token": get_token(), "Content-Type": "application/json"}


def hik_post(path, body=None):
    try:
        r = requests.post(
            HIK_BASE + path,
            headers=hik_headers(),
            json=body or {},
            timeout=10,
        )
        return r.json()
    except Exception as e:
        err = f"{path}: {e}"
        print(f"[HIK] {err}")
        set_state(lastError=err, bridgeStatus="degraded")
        return {}

# ── Entry/ring state ──────────────────────────────────────────────
def set_ring(talk_info):
    ts = utc_now()
    set_state(
        callState="ringing",
        entryRing=1,
        entryRingTimestamp=ts,
        onCall=1,
        answering=0,
        msgId=talk_info.get("msgId", ""),
        lastEvent="ring_detected",
        lastEventTs=ts,
        ringTs=time.time(),
        bridgeStatus="running",
    )
    print(f"[RING] Detectado — msgId={talk_info.get('msgId', '')}")
    push_core_states()


def clear_ring(reason="timeout"):
    ts = utc_now()
    set_state(
        callState="idle",
        entryRing=0,
        onCall=0,
        answering=0,
        msgId="",
        lastEvent=f"ring_cleared_{reason}",
        lastEventTs=ts,
        ringTs=0.0,
    )
    print(f"[RING] Limpiado ({reason})")
    push_core_states()


def ring_watchdog():
    while True:
        time.sleep(5)
        with _lock:
            ring_ts = state["ringTs"]
            cs = state["callState"]
        if cs == "ringing" and ring_ts > 0 and time.time() - ring_ts > RING_TIMEOUT_S:
            clear_ring("timeout")


def cloud_poll_worker():
    time.sleep(3)
    resp = hik_post(
        "/api/hccgw/rawmsg/v1/mq/subscribe",
        {"subscribeType": 1, "msgType": ["Msg140001"]},
    )
    print(f"[HIK] Subscribe: {resp.get('errorCode')}")
    while True:
        try:
            resp = hik_post("/api/hccgw/rawmsg/v1/mq/messages")
            if resp.get("errorCode") != "0":
                time.sleep(2)
                continue
            data = resp.get("data") or {}
            batch_id = data.get("batchId", "")
            events = data.get("event") or []
            for ev in events:
                talk = (ev.get("data") or {}).get("deviceTalkInfo")
                if not talk:
                    continue
                mt = talk.get("msgType")
                if mt == 0:
                    set_ring(talk)
                elif mt in (1, 2, 3):
                    clear_ring({1: "answered_elsewhere", 2: "device_hung_up", 3: "device_canceled"}[mt])
            if batch_id and events:
                hik_post("/api/hccgw/rawmsg/v1/mq/messages/complete", {"batchId": batch_id})
        except Exception as e:
            print(f"[POLL] {e}")
            set_state(lastError=str(e), bridgeStatus="degraded")
            time.sleep(5)
            continue
        time.sleep(0.5)

# ── Door/call actions ─────────────────────────────────────────────
def relock_later(delay=UNLOCK_HOLD_S):
    def _worker():
        time.sleep(delay)
        ts = utc_now()
        set_state(
            doorLockStatus="Locked",
            relay1=0,
            switch_1=0,
            lastEvent="door_relocked_virtual",
            lastEventTs=ts,
        )
        print("[DOOR-PUSH-SKIP] Relock done; not pushing DoorLockStatus_1/relay1/switch_1 to Entry")
    threading.Thread(target=_worker, daemon=True).start()


def hik_open_door():
    resp = hik_post(
        "/api/hccgw/acs/v1/remote/control",
        {
            "remoteControl": {
                "actionType": 1,
                "elementlist": [HIK_DOOR_ID],
                "direction": 0,
                "areaId": "-1",
                "depthTraversal": 0,
            }
        },
    )
    ok = resp.get("errorCode") == "0"
    ts = utc_now()
    if ok:
        set_state(
            bridgeStatus="running",
            doorLockStatus="Unlocked",
            relay1=1,
            switch_1=1,
            lastEvent="door_open_command",
            lastEventTs=ts,
            lastError="",
        )
        print("[DOOR-PUSH-SKIP] Open Door OK; not pushing DoorLockStatus_1/relay1/switch_1 to Entry")
        relock_later()
    else:
        set_state(lastEvent="door_open_failed", lastEventTs=ts, lastError=str(resp))
    print(f"[DOOR] Open → ok={ok} resp={resp}")
    return {"ok": ok, "success": ok, "errorCode": resp.get("errorCode", "unknown"), "result": resp.get("data", {})}


def hik_call_receive(status_code):
    with _lock:
        msg_id = state["msgId"]
    if not msg_id:
        return {"ok": False, "success": False, "error": "no_active_call"}
    resp = hik_post(
        "/api/hccgw/devcall/v1/call/receive",
        {"recordId": msg_id, "userId": HIK_USER_ID, "status": status_code},
    )
    return {"ok": resp.get("errorCode") == "0", "success": resp.get("errorCode") == "0", "errorCode": resp.get("errorCode")}

# ── MJPEG stream ──────────────────────────────────────────────────
def generate_mjpeg():
    boundary = b"--mjpegframe"
    while True:
        try:
            r = requests.get(
                f"http://{DEVICE_IP}/ISAPI/Streaming/channels/101/picture",
                auth=HTTPDigestAuth(DEVICE_USER, DEVICE_PASS),
                timeout=5,
            )
            if r.status_code == 200 and r.content:
                frame = r.content
                yield (
                    boundary + b"\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    b"Content-Length: " + str(len(frame)).encode() + b"\r\n\r\n" +
                    frame + b"\r\n"
                )
        except Exception as e:
            print(f"[CAM] {e}")
            time.sleep(1)
            continue
        time.sleep(0.2)

# ── Native/simple routes for custom Hikvision XML ─────────────────
@app.route("/status", methods=["GET"])
def route_status():
    return jsonify(savant_status())


@app.route("/entry/status", methods=["GET"])
def route_entry_status():
    return Response(flat_status_xml(), status=200, mimetype="text/xml")

@app.route("/camera/snapshot", methods=["GET"])
@app.route("/api/camera/snapshot", methods=["GET"])
def route_camera_snapshot():
    return Response(
        generate_mjpeg(),
        status=200,
        headers={
            "Content-Type": "multipart/x-mixed-replace; boundary=mjpegframe",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )



@app.route("/door/lock", methods=["GET", "POST"])
def route_door_lock():
    try:
        from datetime import datetime, timezone
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        state["doorLockStatus"] = "Locked"
        state["relay1"] = 0
        state["switch_1"] = 0
        state["bridgeStatus"] = "running"
        state["lastError"] = ""
        state["lastEvent"] = "door_lock_virtual"
        state["lastEventTs"] = ts

        savant_set("DoorLockStatus_1", "Locked")
        savant_set("relay1", 0)
        savant_set("switch_1", 0)
        savant_set("LastEvent", "door_lock_virtual")
        savant_set("LastEventTs", ts)

        return jsonify({"success": True, "ok": True, "virtual": True, "doorLockStatus": "Locked"})
    except Exception as e:
        print(f"[DOOR-LOCK-ERR] {e}")
        return jsonify({"success": False, "ok": False, "error": str(e)}), 500


# ── IC-style CCTV camera aliases for Savant image_access ─────────
def get_single_jpeg_frame():
    try:
        r = requests.get(
            f"http://{DEVICE_IP}/ISAPI/Streaming/channels/101/picture",
            auth=HTTPDigestAuth(DEVICE_USER, DEVICE_PASS),
            timeout=5,
        )
        if r.status_code == 200 and r.content:
            return r.content
    except Exception as e:
        print(f"[CAM-JPG] {e}")
    return b""

@app.route("/cgi-bin/video.cgi", methods=["GET"])
def route_icstyle_video():
    mode = request.args.get("mode", "")
    camera = request.args.get("camera", "1")
    print(f"[CAM-IC] /cgi-bin/video.cgi mode={mode} camera={camera}")

    # IC Realtime-style single JPEG snapshot:
    # /cgi-bin/video.cgi?mode=1&camera=1
    if mode == "1":
        frame = get_single_jpeg_frame()
        if not frame:
            return Response("camera snapshot unavailable", status=503, mimetype="text/plain")
        return Response(
            frame,
            status=200,
            headers={
                "Content-Type": "image/jpeg",
                "Cache-Control": "no-cache",
                "Connection": "close",
            },
        )

    # IC Realtime-style MJPEG stream:
    # /cgi-bin/video.cgi?camera=1
    return Response(
        generate_mjpeg(),
        status=200,
        headers={
            "Content-Type": "multipart/x-mixed-replace; boundary=mjpegframe",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )


@app.route("/door/open", methods=["POST", "GET"])
@app.route("/relay1/on", methods=["POST", "GET"])
@app.route("/switch/1/on", methods=["POST", "GET"])
@app.route("/lock/1/unlock", methods=["POST", "GET"])
def route_door_open():
    log_savant_request("DOOR")
    return jsonify(hik_open_door())


@app.route("/call/answer", methods=["POST", "GET"])
def route_call_answer():
    log_savant_request("CALL")
    result = hik_call_receive(1)
    if result.get("ok"):
        ts = utc_now()
        set_state(callState="active", answering=1, onCall=1, lastEvent="call_answered", lastEventTs=ts)
        push_core_states()
    return jsonify(result)


@app.route("/call/reject", methods=["POST", "GET"])
def route_call_reject():
    log_savant_request("CALL")
    result = hik_call_receive(2)
    clear_ring("rejected")
    return jsonify(result)


@app.route("/call/hangup", methods=["POST", "GET"])
def route_call_hangup():
    log_savant_request("CALL")
    result = hik_call_receive(3)
    clear_ring("hung_up")
    return jsonify(result)

# ── 2N-like compatibility API ─────────────────────────────────────
@app.route("/api/status/info", methods=["GET"])
def api_status_info():
    return jsonify({
        "success": True,
        "result": {
            "variant": "DS-K1T342EFWX-E1",
            "serialNumber": "AW8653737",
            "hwVersion": "Hikvision",
            "swVersion": "bridge-v3.0",
            "buildType": "hikvision-bridge",
            "deviceName": "Entrada",
        },
    })


@app.route("/api/io/status", methods=["GET"])
def api_io_status():
    s = flat_status()
    return jsonify({
        "success": True,
        "result": {
            "ports": [
                {"port": "relay1", "state": int(s["relay1"])},
                {"port": "input1", "state": int(s["entryRing"])},
            ]
        },
    })


@app.route("/api/switch/status", methods=["GET"])
def api_switch_status():
    s = flat_status()
    return jsonify({
        "success": True,
        "result": {
            "switches": [
                {"switch": 1, "active": bool(s["switch_1"]), "state": int(s["switch_1"])}
            ]
        },
    })


@app.route("/api/io/ctrl", methods=["GET", "POST"])
def api_io_ctrl():
    log_savant_request("2N-IO")
    port = request.args.get("port", "relay1")
    action = request.args.get("action", "on")
    if port == "relay1" and action in ("on", "1", "true"):
        return jsonify(hik_open_door())
    return jsonify({"success": True, "ok": True, "errorCode": "0"})


@app.route("/api/switch/ctrl", methods=["GET", "POST"])
def api_switch_ctrl():
    log_savant_request("2N-SWITCH")
    action = request.args.get("action", "on")
    if action in ("on", "1", "true"):
        return jsonify(hik_open_door())
    return jsonify({"success": True, "ok": True, "errorCode": "0"})


@app.route("/api/call/status", methods=["GET"])
def api_call_status():
    s = flat_status()
    return jsonify({
        "success": True,
        "result": {
            "callState": s["callState"],
            "session": s["msgId"],
            "onCall": s["onCall"],
            "answering": bool(s["answering"]),
        },
    })


@app.route("/api/phone/status", methods=["GET"])
def api_phone_status():
    s = flat_status()
    return jsonify({
        "success": True,
        "result": {
            "accounts": [
                {
                    "sipNumber": "AW8653737",
                    "registered": True,
                    "state": s["callState"],
                    "onCall": s["onCall"],
                }
            ]
        },
    })


@app.route("/api/call/hangup", methods=["GET", "POST"])
def api_call_hangup():
    return route_call_hangup()

# ── Local test routes ─────────────────────────────────────────────
@app.route("/debug/ring", methods=["GET", "POST"])
def debug_ring():
    set_ring({"msgId": f"debug-{int(time.time())}"})
    return jsonify(savant_status())


@app.route("/debug/clear", methods=["GET", "POST"])
def debug_clear():
    clear_ring("debug")
    return jsonify(savant_status())

# ── Catch-all ─────────────────────────────────────────────────────
@app.route("/", defaults={"path": ""}, methods=["GET", "POST", "PUT", "DELETE"])
@app.route("/<path:path>", methods=["GET", "POST", "PUT", "DELETE"])
def catch_all(path):
    if path not in ("entry/status", "status", "camera/snapshot", "api/camera/snapshot", ""):
        log_savant_request("CATCH")
    return jsonify({"success": True, "ok": True, "errorCode": "0", "path": path})

# ── Main ──────────────────────────────────────────────────────────

def savant_push_current_status(reason=""):
    """Push complete current bridge state to Savant State Center."""
    try:
        s = flat_status()

        call_state = str(s.get("callState", "idle"))
        if call_state in ("ringing", "active", "talking"):
            phone_status = call_state
        else:
            phone_status = "idle"

        pairs = {
            "BridgeStatus": s.get("bridgeStatus", "running"),
            "EntryRing": s.get("entryRing", 0),
            "EntryRingTimeStamp": s.get("entryRingTimestamp", ""),
            "OnCall": s.get("onCall", 0),
            "Answering": s.get("answering", 0),
            "PhoneStatus": phone_status,
            "DoorLockStatus_1": s.get("doorLockStatus", "Locked"),
            "relay1": s.get("relay1", 0),
            "switch_1": s.get("switch_1", 0),
            "LastEvent": s.get("lastEvent", ""),
            "LastEventTs": s.get("lastEventTs", ""),
            "LastError": s.get("lastError", ""),
        }

        savant_set_many(pairs)
        print(f"[SCLI-PUSH] {reason} {pairs}")
    except Exception as e:
        print(f"[SCLI-PUSH-ERR] {reason}: {e}")


@app.after_request
def savant_after_request_push(response):
    try:
        p = request.path
        # Do not push on /entry/status because Savant polls it every second.
        if (
            p.startswith("/debug/")
            or p in ("/debug/ring", "/debug/clear")
        ):
            savant_push_current_status(p)
    except Exception as e:
        print(f"[AFTER-REQUEST-PUSH-ERR] {e}")
    return response


if __name__ == "__main__":
    try:
        refresh_token()
        set_state(bridgeStatus="running", lastError="")
    except Exception as e:
        print(f"[INIT] {e}")
        set_state(bridgeStatus="degraded", lastError=str(e))

    threading.Thread(target=cloud_poll_worker, daemon=True).start()
    threading.Thread(target=ring_watchdog, daemon=True).start()
    print(f"[BRIDGE] v3.0 — puerto {BRIDGE_PORT}")
    app.run(host="0.0.0.0", port=BRIDGE_PORT, threaded=True)
