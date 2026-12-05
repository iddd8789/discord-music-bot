import json, os, subprocess, threading, runpy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

STATE = {"ffmpeg": None, "ytdlp_version": None, "yt": None, "token_present": False}

def run(cmd, timeout=60):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return ((p.stdout or "") + (p.stderr or "")).strip()
    except Exception as e:
        return "ERR %s" % e

def yt_test(q="test"):
    try:
        import yt_dlp
        STATE["ytdlp_version"] = getattr(yt_dlp.version, "__version__", "?")
        with yt_dlp.YoutubeDL({"format": "bestaudio/best", "noplaylist": True,
                               "quiet": True, "no_warnings": True}) as ydl:
            info = ydl.extract_info("ytsearch1:%s" % q, download=False)
            e = info["entries"][0]
            return {"ok": True, "title": e.get("title"), "has_url": bool(e.get("url"))}
    except Exception as ex:
        return {"ok": False, "error": str(ex)[:900]}


def udp_test():
    import socket, struct, os as _os
    res = {}
    for host, port in (("stun.l.google.com", 19302), ("discord.com", 443)):
        try:
            if port == 443:
                s = socket.create_connection((host, port), timeout=8)
                s.close()
                res["tcp_%s_%s" % (host, port)] = "ok"
                continue
            tid = _os.urandom(12)
            req = struct.pack("!HHI", 0x0001, 0, 0x2112A442) + tid
            sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sk.settimeout(8)
            sk.sendto(req, (host, port))
            data, _ = sk.recvfrom(2048)
            res["udp_%s_%s" % (host, port)] = "ok %d bytes" % len(data)
            sk.close()
        except Exception as e:
            res["%s_%s" % (host, port)] = "ERR %s" % e
    return res


CLIENTS = ["default", "web_safari", "android", "ios", "tv", "mweb", "web_embedded"]

def yt_try(q="test"):
    import yt_dlp
    out = {}
    for c in CLIENTS:
        opts = {"format": "bestaudio/best", "noplaylist": True, "quiet": True, "no_warnings": True}
        if c != "default":
            opts["extractor_args"] = {"youtube": {"player_client": [c]}}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info("ytsearch1:%s" % q, download=False)
                e = info["entries"][0]
                out[c] = {"ok": True, "title": e.get("title"), "has_url": bool(e.get("url"))}
        except Exception as ex:
            out[c] = {"ok": False, "error": str(ex)[:160]}
    STATE["yttry"] = out

def preflight():
    STATE["ffmpeg"] = (run(["ffmpeg", "-version"]).splitlines() or ["missing"])[0]
    STATE["yt"] = yt_test()
    STATE["net"] = udp_test()

class H(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/diag":
            return self._send(200, STATE)
        if u.path == "/yttry":
            if STATE.get("yttry") is None:
                STATE["yttry"] = {"status": "running"}
                threading.Thread(target=yt_try, daemon=True).start()
            return self._send(200, STATE["yttry"])
        if u.path == "/net":
            return self._send(200, udp_test())
        if u.path == "/yt":
            q = (parse_qs(u.query).get("q") or ["test"])[0]
            return self._send(200, yt_test(q))
        return self._send(200, {"ok": True})
    def log_message(self, *a):
        pass

def main():
    token = os.environ.get("DISCORD_TOKEN", "").strip()
    STATE["token_present"] = bool(token)
    if token:
        with open("token.txt", "w", encoding="utf-8") as f:
            f.write(token)
    port = int(os.environ.get("PORT", "10000"))
    srv = ThreadingHTTPServer(("0.0.0.0", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    threading.Thread(target=preflight, daemon=True).start()
    if not token:
        print("no DISCORD_TOKEN set; serving diagnostics only", flush=True)
        threading.Event().wait()
        return
    print("starting music_bot.py", flush=True)
    runpy.run_path("music_bot.py", run_name="__main__")

if __name__ == "__main__":
    main()
