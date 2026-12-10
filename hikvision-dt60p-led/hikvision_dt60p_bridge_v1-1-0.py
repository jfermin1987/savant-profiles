#!/usr/bin/env python3
"""
Hikvision DS-DT60P LED Controller Bridge
Automatic Homes / HADOM SRL
Version: 1.1.0

Runs as an HTTP server on port 8095 on the RPM host.
Translates simple REST commands from Savant into HTTPS Digest Auth
requests to the DT60P controller.

Endpoints exposed to Savant (HTTP, no auth):
  POST /screen/on               → Screen ON
  POST /screen/off              → Screen OFF
  GET  /screen/status           → Returns "on" or "off"
  POST /screen/brightness/{val} → Set brightness 0-100
  POST /program/release/appletv    → Launch AppleTV program (HDMI1)
  POST /program/release/firestick  → Launch Firestick program (HDMI2)
  POST /input/hdmi1 or /input/1     → Alias for AppleTV program
  POST /input/hdmi2 or /input/2     → Alias for Firestick program
  POST /program/release/{id}    → Launch any program by ID
  POST /system/shutdown         → Shutdown controller
  POST /system/reboot           → Reboot controller

Install:
  sudo cp hikvision_dt60p_bridge.py /usr/local/bin/
  sudo chmod +x /usr/local/bin/hikvision_dt60p_bridge.py

Systemd service (save as /etc/systemd/system/hikvision-dt60p-bridge.service):
  [Unit]
  Description=Hikvision DT60P LED Controller Bridge
  After=network.target

  [Service]
  ExecStart=/usr/local/bin/hikvision_dt60p_bridge.py
  Restart=always
  RestartSec=5

  [Install]
  WantedBy=multi-user.target

Enable:
  sudo systemctl daemon-reload
  sudo systemctl enable hikvision-dt60p-bridge
  sudo systemctl start hikvision-dt60p-bridge
"""

import http.server
import json
import logging
import threading
import socketserver
import urllib.request
import urllib.error
import hashlib
import os
import time
import re
import ssl

# ─── Configuration ────────────────────────────────────────────────────────────
BRIDGE_PORT       = 8095
DT60P_HOST        = os.environ.get("DT60P_HOST", "192.168.1.100")
DT60P_PORT        = 443
DT60P_USER        = os.environ.get("DT60P_USER", "admin")
DT60P_PASS        = os.environ.get("DT60P_PASS", "")  # set in the systemd unit, never here
DT60P_BASE        = f"https://{DT60P_HOST}:{DT60P_PORT}/iot/global/0-global/model"

# Program IDs - update if programs are recreated in DT60P web UI
PROGRAMS = {
    "appletv":   "e5e19525-33ff-47ca-a9cd-5d5e2c63",   # HDMI1
    "firestick": "bcd5a1bb-bb06-4ade-a107-a3998b24",   # HDMI2
}

# ─── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [DT60P-Bridge] %(levelname)s %(message)s"
)
log = logging.getLogger("dt60p_bridge")

# ─── SSL context (ignore self-signed cert on DT60P) ───────────────────────────
ssl_ctx = ssl.create_default_context()
ssl_ctx.check_hostname = False
ssl_ctx.verify_mode = ssl.CERT_NONE

# ─── HTTP Digest Auth helper ───────────────────────────────────────────────────
def parse_www_authenticate(header):
    """Parse WWW-Authenticate Digest header into a dict."""
    result = {}
    for match in re.finditer(r'(\w+)=["\']?([^"\',\s]+)["\']?', header):
        result[match.group(1)] = match.group(2)
    return result

def digest_auth_request(method, url, body=None):
    """
    Perform an HTTP request with Digest authentication (SHA-256).
    Returns (status_code, response_body_str).
    """
    body_bytes = body.encode("utf-8") if body else b""
    headers = {"Content-Type": "application/json", "Accept": "application/json"}

    # Step 1: Initial request (expect 401)
    req = urllib.request.Request(url, data=body_bytes if body_bytes else None,
                                  headers=headers, method=method)
    try:
        opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=ssl_ctx)
        )
        resp = opener.open(req, timeout=8)
        data = resp.read().decode("utf-8")
        return resp.status, data
    except urllib.error.HTTPError as e:
        if e.code != 401:
            body_data = e.read().decode("utf-8")
            log.warning(f"HTTP {e.code} from {url}: {body_data}")
            return e.code, body_data
        www_auth = e.headers.get("WWW-Authenticate", "")
    except Exception as ex:
        log.error(f"Request error: {ex}")
        return 0, str(ex)

    # Step 2: Parse challenge
    params = parse_www_authenticate(www_auth)
    realm  = params.get("realm", "")
    nonce  = params.get("nonce", "")
    qop    = params.get("qop", "auth")
    opaque = params.get("opaque", "")
    algorithm = params.get("algorithm", "MD5")

    # Build digest response
    uri = urllib.parse.urlparse(url).path if hasattr(urllib, 'parse') else url.split("://", 1)[1].split("/", 1)[1]
    uri = "/" + url.split("://", 1)[1].split("/", 1)[1] if "/" in url.split("://", 1)[1] else "/"

    nc     = "00000001"
    cnonce = hashlib.md5(str(time.time()).encode()).hexdigest()[:16]

    def H(s):
        if "256" in algorithm:
            return hashlib.sha256(s.encode()).hexdigest()
        return hashlib.md5(s.encode()).hexdigest()

    HA1 = H(f"{DT60P_USER}:{realm}:{DT60P_PASS}")
    HA2 = H(f"{method}:{uri}")
    response_hash = H(f"{HA1}:{nonce}:{nc}:{cnonce}:{qop}:{HA2}")

    auth_header = (
        f'Digest username="{DT60P_USER}", realm="{realm}", '
        f'nonce="{nonce}", uri="{uri}", '
        f'cnonce="{cnonce}", nc={nc}, qop={qop}, '
        f'response="{response_hash}", opaque="{opaque}", algorithm={algorithm}'
    )

    # Step 3: Authenticated request
    headers["Authorization"] = auth_header
    req2 = urllib.request.Request(url, data=body_bytes if body_bytes else None,
                                   headers=headers, method=method)
    try:
        opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=ssl_ctx)
        )
        resp2 = opener.open(req2, timeout=8)
        data2 = resp2.read().decode("utf-8")
        return resp2.status, data2
    except urllib.error.HTTPError as e2:
        body_data = e2.read().decode("utf-8")
        log.warning(f"Auth HTTP {e2.code} from {url}: {body_data}")
        return e2.code, body_data
    except Exception as ex2:
        log.error(f"Authenticated request error: {ex2}")
        return 0, str(ex2)

# ─── DT60P API wrappers ────────────────────────────────────────────────────────
def screen_on():
    url  = f"{DT60P_BASE}/service/set/DisplayScreen/ScreenDisplayCfg"
    body = '{"data":{"Value":{"enabled":true}}}'
    status, resp = digest_auth_request("POST", url, body)
    log.info(f"screen_on → {status}: {resp}")
    return status, resp

def screen_off():
    url  = f"{DT60P_BASE}/service/set/DisplayScreen/ScreenDisplayCfg"
    body = '{"data":{"Value":{"enabled":false}}}'
    status, resp = digest_auth_request("POST", url, body)
    log.info(f"screen_off → {status}: {resp}")
    return status, resp

def screen_status():
    url = f"{DT60P_BASE}/attribute/get/DisplayScreen/ScreenDisplayCfg"
    status, resp = digest_auth_request("GET", url)
    log.info(f"screen_status → {status}: {resp}")
    try:
        data = json.loads(resp)
        enabled = data.get("data", {}).get("Value", {}).get("enabled", False)
        return status, "on" if enabled else "off"
    except Exception:
        return status, "unknown"

def release_program(program_id):
    url  = f"{DT60P_BASE}/service/operate/Program/ReleaseProgramSync"
    body = f'{{"data":{{"programID":"{program_id}"}}}}'
    status, resp = digest_auth_request("POST", url, body)
    log.info(f"release_program({program_id}) → {status}: {resp}")
    return status, resp

def set_brightness(value):
    url  = f"{DT60P_BASE}/service/set/ScreenGroupMaintenance/ScreenGroupBrithtnessCfg"
    body = f'{{"data":{{"Value":{{"brightness":{value}}}}}}}'
    status, resp = digest_auth_request("POST", url, body)
    log.info(f"set_brightness({value}) → {status}: {resp}")
    return status, resp

def system_shutdown():
    url  = f"{DT60P_BASE}/service/operate/SystemMaintenance/Shutdown"
    body = '{}'
    # Shutdown drops connection - that's expected
    try:
        status, resp = digest_auth_request("POST", url, body)
    except Exception:
        status, resp = 200, "Shutdown initiated"
    log.info(f"system_shutdown → {status}")
    return 200, "Shutdown initiated"

def system_reboot():
    url  = f"{DT60P_BASE}/service/operate/SystemMaintenance/SystemReboot"
    body = '{}'
    try:
        status, resp = digest_auth_request("POST", url, body)
    except Exception:
        status, resp = 200, "Reboot initiated"
    log.info(f"system_reboot → {status}")
    return 200, "Reboot initiated"

# ─── HTTP Request Handler ──────────────────────────────────────────────────────
import urllib.parse

class BridgeHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        log.info(fmt % args)

    def send_response_json(self, code, message):
        body = json.dumps({"status": code, "message": message}).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", len(body))
        self.end_headers()
        self.wfile.write(body)

    def send_text(self, code, text):
        body = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", len(body))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.rstrip("/")
        log.info(f"INBOUND GET {path} from {self.client_address[0]}")

        if path == "/screen/status":
            status, text = screen_status()
            self.send_text(200 if status == 200 else 502, text)

        elif path == "/health":
            self.send_text(200, "OK")

        else:
            self.send_response_json(404, f"Unknown GET path: {path}")

    def do_POST(self):
        path = self.path.rstrip("/")
        log.info(f"INBOUND POST {path} from {self.client_address[0]}")

        if path == "/screen/on":
            status, resp = screen_on()
            code = 200 if status == 200 else 502
            self.send_response_json(code, resp)

        elif path == "/screen/off":
            status, resp = screen_off()
            code = 200 if status == 200 else 502
            self.send_response_json(code, resp)

        elif path == "/system/shutdown":
            status, resp = system_shutdown()
            self.send_response_json(200, resp)

        elif path == "/system/reboot":
            status, resp = system_reboot()
            self.send_response_json(200, resp)

        elif path.startswith("/screen/brightness/"):
            try:
                val = int(path.split("/")[-1])
                val = max(0, min(100, val))
                status, resp = set_brightness(val)
                code = 200 if status == 200 else 502
                self.send_response_json(code, resp)
            except ValueError:
                self.send_response_json(400, "Invalid brightness value")

        elif path in ("/input/hdmi1", "/input/1"):
            status, resp = release_program(PROGRAMS["appletv"])
            self.send_response_json(200 if status == 200 else 502, resp)

        elif path in ("/input/hdmi2", "/input/2"):
            status, resp = release_program(PROGRAMS["firestick"])
            self.send_response_json(200 if status == 200 else 502, resp)

        elif path.startswith("/program/release/"):
            key = path.split("/program/release/")[-1].lower()
            # Check if it's a named program
            if key in PROGRAMS:
                program_id = PROGRAMS[key]
            else:
                # Treat as raw program ID
                program_id = key
            status, resp = release_program(program_id)
            code = 200 if status == 200 else 502
            self.send_response_json(code, resp)

        else:
            self.send_response_json(404, f"Unknown POST path: {path}")

# ─── Main ──────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import urllib.parse  # ensure available
    class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True
        allow_reuse_address = True

    server = ThreadingHTTPServer(("0.0.0.0", BRIDGE_PORT), BridgeHandler)
    log.info(f"Hikvision DT60P Bridge listening on port {BRIDGE_PORT}")
    log.info(f"Target: https://{DT60P_HOST}:{DT60P_PORT}")
    log.info(f"Programs: {PROGRAMS}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("Bridge stopped.")
        server.server_close()
