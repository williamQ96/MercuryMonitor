"""Additional read-only routes for the existing private LAN dashboard."""
import ipaddress
import json
from pathlib import Path
import shutil
from .schema import status

STATIC=Path(__file__).resolve().parent
ASSETS={"/monitor/":("monitor.html","text/html"),"/monitor/app.js":("app.js","text/javascript"),
        "/monitor/style.css":("style.css","text/css")}
DOWNLOAD="/monitor/MercuryMonitor.exe"


def respond(http,folder):
    path=http.path
    if not (path=="/monitor" or path.startswith("/monitor/")):
        return False
    # Only a private IPv4 literal or the local hostname may address this endpoint.
    host=http.headers.get("Host","").split(":")[0].lower()
    if host not in {"localhost","127.0.0.1"}:
        try:addr=ipaddress.IPv4Address(host)
        except ValueError:addr=None
        if not addr or not any(addr in ipaddress.ip_network(n) for n in
                               ("192.168.0.0/16","10.0.0.0/8","172.16.0.0/12")):
            http.send_error(403)
            return True
    if path=="/monitor":
        http.send_response(302)
        http.send_header("Location","/monitor/")
        http.end_headers()
        return True
    code=200
    if path in ASSETS:
        name,mime=ASSETS[path]
        payload=(STATIC/name).read_bytes()
    elif path=="/monitor/status.json":
        mime="application/json"
        try:
            with (folder/"mercury-monitor.json").open("rb") as f:
                raw=f.read(262145)
            if len(raw)>262144:raise ValueError()
            payload=json.dumps(status(json.loads(raw)),allow_nan=False).encode()
        except (OSError,ValueError,TypeError,KeyError,OverflowError,RecursionError):
            code=503
            payload=b'{"error":"snapshot unavailable","stale":true}'
    elif path==DOWNLOAD:
        target=folder/"MercuryMonitor.exe"
        if not target.is_file() or target.is_symlink():
            http.send_error(404)
            return True
        with target.open("rb") as f:
            http.send_response(200)
            http.send_header("Content-Type","application/octet-stream")
            http.send_header("Content-Disposition",'attachment; filename="MercuryMonitor.exe"')
            http.send_header("Content-Length",str(target.stat().st_size))
            http.send_header("X-Content-Type-Options","nosniff")
            http.end_headers()
            shutil.copyfileobj(f,http.wfile,128*1024)
        return True
    else:
        http.send_error(404)
        return True
    http.send_response(code)
    http.send_header("Content-Type",mime+"; charset=utf-8")
    http.send_header("Content-Length",str(len(payload)))
    http.send_header("Cache-Control","no-store")
    http.send_header("X-Content-Type-Options","nosniff")
    http.send_header("Cross-Origin-Resource-Policy","same-origin")
    http.send_header("Content-Security-Policy","default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
    http.end_headers()
    http.wfile.write(payload)
    return True
