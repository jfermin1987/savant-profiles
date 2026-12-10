#!/usr/bin/env python3
from flask import Flask, request, Response
import requests
import time

app = Flask(__name__)

BRIDGE = "http://127.0.0.1:8765"
BOUNDARY = "frame"

def get_jpeg():
    url = BRIDGE + "/cgi-bin/video.cgi?mode=1&camera=1"
    r = requests.get(url, timeout=8)
    if r.status_code == 200 and r.content:
        return r.content
    return b""

def mjpeg_generator():
    while True:
        try:
            frame = get_jpeg()
            if frame:
                yield (
                    b"--" + BOUNDARY.encode() + b"\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    b"Content-Length: " + str(len(frame)).encode() + b"\r\n"
                    b"Cache-Control: no-cache\r\n"
                    b"\r\n" + frame + b"\r\n"
                )
            time.sleep(0.20)
        except GeneratorExit:
            break
        except Exception as e:
            print(f"[PROXY80-MJPEG-ERR] {e}", flush=True)
            time.sleep(1)

@app.route("/", defaults={"path": ""}, methods=["GET", "POST", "HEAD"])
@app.route("/<path:path>", methods=["GET", "POST", "HEAD"])
def proxy(path):
    query = request.query_string.decode("utf-8", "ignore")
    print(f"[PROXY80] {request.method} /{path}?{query}", flush=True)

    # Savant MJPEG camera stream
    if path == "cgi-bin/video.cgi" and "camera=1" in query and "mode=1" not in query:
        headers = {
            "Content-Type": f"multipart/x-mixed-replace; boundary={BOUNDARY}",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Connection": "close",
        }
        if request.method == "HEAD":
            return Response(status=200, headers=headers)
        return Response(mjpeg_generator(), status=200, headers=headers)

    # Single JPEG snapshot
    if path == "cgi-bin/video.cgi" and "mode=1" in query:
        frame = get_jpeg()
        headers = {
            "Content-Type": "image/jpeg",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Connection": "close",
            "Content-Length": str(len(frame)),
        }
        if request.method == "HEAD":
            return Response(status=200 if frame else 503, headers=headers)
        return Response(frame, status=200 if frame else 503, headers=headers)

    # Everything else goes to bridge
    url = BRIDGE + "/" + path
    if query:
        url += "?" + query

    try:
        r = requests.request(
            request.method,
            url,
            data=request.get_data(),
            headers={k: v for k, v in request.headers if k.lower() not in ["host", "connection"]},
            stream=False,
            timeout=10,
        )

        headers = {}
        ct = r.headers.get("Content-Type")
        if ct:
            headers["Content-Type"] = ct
        headers["Cache-Control"] = "no-cache"
        headers["Pragma"] = "no-cache"
        headers["Connection"] = "close"

        if request.method == "HEAD":
            return Response(status=r.status_code, headers=headers)

        return Response(r.content, status=r.status_code, headers=headers)

    except Exception as e:
        print(f"[PROXY80-ERR] {e}", flush=True)
        return Response(str(e), status=502, mimetype="text/plain")

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=80, threaded=True)
