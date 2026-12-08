"""quant.trading site: serves the static page and forwards applications to a Discord webhook.

Env:
  PORT                 port to listen on (Railway sets it)
  DISCORD_WEBHOOK_URL  webhook of the private channel that receives applications
"""
import json
import os
import time
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
WEBHOOK = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
TYPES = {"Individual", "Family office", "Institution", "Allocator or fund of funds", "Other"}
SERVED = {"/": "index.html", "/index.html": "index.html", "/img/ivan.jpg": "img/ivan.jpg"}
RATE = {}  # ip -> [timestamps]


def clean(v, n):
    v = str(v or "").replace("\r", " ").strip()
    # neutralise Discord mentions and markdown links
    v = v.replace("@", "@​").replace("`", "'")
    return v[:n]


def limited(ip):
    now = time.time()
    hits = [t for t in RATE.get(ip, []) if now - t < 3600]
    hits.append(now)
    RATE[ip] = hits
    if len(RATE) > 5000:
        RATE.clear()
    return len(hits) > 5


class Handler(SimpleHTTPRequestHandler):
    server_version = "qt"
    sys_version = ""

    def __init__(self, *a, **k):
        super().__init__(*a, directory=ROOT, **k)

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        super().end_headers()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            return self.reply(200, {"ok": True})
        if path not in SERVED:
            return self.reply(404, {"error": "not found"})
        self.path = "/" + SERVED[path]
        return super().do_GET()

    def do_HEAD(self):
        return self.do_GET()

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/api/apply":
            return self.reply(404, {"error": "not found"})
        ip = (self.headers.get("X-Forwarded-For") or self.client_address[0]).split(",")[0].strip()
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > 4000:
                return self.reply(400, {"error": "bad request"})
            d = json.loads(self.rfile.read(n))
        except Exception:
            return self.reply(400, {"error": "bad request"})
        if d.get("website"):  # honeypot
            return self.reply(200, {"ok": True})
        name, email, typ = clean(d.get("name"), 120), clean(d.get("email"), 200), str(d.get("type") or "")
        phone = clean(d.get("phone"), 40)
        if not name or sum(c.isdigit() for c in phone) < 7 or "@" not in email or "." not in email or typ not in TYPES or d.get("accredited") is not True:
            return self.reply(400, {"error": "missing fields"})
        if limited(ip):
            return self.reply(429, {"error": "too many requests"})
        if not WEBHOOK:
            return self.reply(503, {"error": "not configured"})
        body = json.dumps({
            "username": "quant.trading applications",
            "allowed_mentions": {"parse": []},
            "embeds": [{
                "title": "New investor application",
                "color": 0,
                "fields": [
                    {"name": "Name", "value": name, "inline": True},
                    {"name": "Email", "value": email, "inline": True},
                    {"name": "Phone", "value": phone, "inline": True},
                    {"name": "Investor type", "value": typ, "inline": True},
                    {"name": "Accredited / qualified", "value": "Confirmed", "inline": True},
                ],
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }],
        }).encode()
        req = urllib.request.Request(WEBHOOK, data=body, method="POST",
                                     headers={"Content-Type": "application/json", "User-Agent": "quant-trading-site"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                ok = 200 <= r.status < 300
        except Exception as e:
            print("webhook error:", e, flush=True)
            ok = False
        return self.reply(200 if ok else 502, {"ok": ok})

    def reply(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(b)

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    print(f"listening on :{port}, webhook {'set' if WEBHOOK else 'MISSING'}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
