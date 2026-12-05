import asyncio, importlib.util, json, os, subprocess, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import collections, logging, time as _time
LOGS = collections.deque(maxlen=400)
AUD = {"reads": 0, "bytes": 0, "peak": 0, "last_read": None, "plays": [], "errors": []}

class _RB(logging.Handler):
    def emit(self, r):
        try:
            LOGS.append("%s %s %s" % (_time.strftime("%H:%M:%S"), r.name, r.getMessage()[:300]))
        except Exception:
            pass

def install_probes():
    import discord, array
    lg = logging.getLogger("discord")
    lg.setLevel(logging.DEBUG)
    lg.addHandler(_RB())
    orig_read = discord.FFmpegPCMAudio.read
    def read(self):
        d = orig_read(self)
        AUD["reads"] += 1
        AUD["bytes"] += len(d)
        AUD["last_read"] = _time.strftime("%H:%M:%S")
        if d:
            a = array.array("h"); a.frombytes(d[: len(d) // 2 * 2])
            p = max((abs(x) for x in a), default=0)
            AUD["peak"] = max(AUD["peak"], p)
        return d
    discord.FFmpegPCMAudio.read = read
    orig_play = discord.VoiceClient.play
    def play(self, source, *, after=None, **kw):
        AUD["plays"].append("%s ch=%s" % (_time.strftime("%H:%M:%S"), getattr(self.channel, "name", "?")))
        def _after(e):
            AUD["errors"].append("%s after err=%r" % (_time.strftime("%H:%M:%S"), e))
            if after: after(e)
        return orig_play(self, source, after=_after, **kw)
    discord.VoiceClient.play = play

STATE = {"ffmpeg": None, "ytdlp_version": None, "yt": None, "token_present": False, "voice": None}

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


def src_test(q="test"):
    import yt_dlp
    out = {}
    for name, query in (("youtube", "ytsearch1:%s" % q), ("soundcloud", "scsearch1:%s" % q)):
        try:
            with yt_dlp.YoutubeDL({"format": "bestaudio/best", "noplaylist": True,
                                   "quiet": True, "no_warnings": True}) as ydl:
                info = ydl.extract_info(query, download=False)
                e = info["entries"][0]
                out[name] = {"ok": True, "title": e.get("title"), "stream_host": (e.get("url") or "")[:70]}
        except Exception as ex:
            out[name] = {"ok": False, "error": str(ex)[:220]}
    return out

def udp_test():
    import socket, struct
    res = {}
    for host, port in (("stun.l.google.com", 19302), ("discord.com", 443)):
        try:
            if port == 443:
                s = socket.create_connection((host, port), timeout=8); s.close()
                res["tcp_%s_%s" % (host, port)] = "ok"; continue
            tid = os.urandom(12)
            req = struct.pack("!HHI", 0x0001, 0, 0x2112A442) + tid
            sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); sk.settimeout(8)
            sk.sendto(req, (host, port))
            data, _ = sk.recvfrom(2048)
            res["udp_%s_%s" % (host, port)] = "ok %d bytes" % len(data); sk.close()
        except Exception as e:
            res["%s_%s" % (host, port)] = "ERR %s" % e
    return res

def voice_test(q="lofi beats"):
    import discord
    mod = sys.modules.get("music_bot")
    if mod is None or not hasattr(mod, "bot"):
        return {"ok": False, "error": "bot module not loaded"}
    bot = mod.bot
    if not bot.guilds:
        return {"ok": False, "error": "bot is in no guilds"}
    guild = bot.guilds[0]
    if not guild.voice_channels:
        return {"ok": False, "error": "no voice channels in %s" % guild.name}
    ch = guild.voice_channels[0]

    async def _go():
        t0 = asyncio.get_event_loop().time()
        vc = guild.voice_client
        created = False
        if vc is None:
            vc = await ch.connect(timeout=25, self_deaf=True)
            created = True
        connected = round(asyncio.get_event_loop().time() - t0, 1)
        played = False
        title = None
        try:
            title, url = await asyncio.to_thread(mod.resolve, q)
            src = discord.FFmpegPCMAudio(url, **mod.FFMPEG_OPTS)
            vc.play(src)
            await asyncio.sleep(10)
            played = True
        finally:
            try:
                vc.stop()
            except Exception:
                pass
            if created:
                try:
                    await vc.disconnect()
                except Exception:
                    pass
        return {"ok": True, "guild": guild.name, "channel": ch.name, "query": q,
                "resolved_title": title, "played": played, "connect_seconds": connected}

    fut = asyncio.run_coroutine_threadsafe(_go(), bot.loop)
    try:
        return fut.result(timeout=60)
    except Exception as ex:
        return {"ok": False, "error": str(ex)[:500]}

def start_bot():
    token = os.environ.get("DISCORD_TOKEN", "").strip()
    STATE["token_present"] = bool(token)
    if not token:
        print("no DISCORD_TOKEN set; serving diagnostics only", flush=True)
        return
    with open("token.txt", "w", encoding="utf-8") as f:
        f.write(token)
    install_probes()
    print("starting music_bot.py", flush=True)
    spec = importlib.util.spec_from_file_location("music_bot", "music_bot.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["music_bot"] = mod
    spec.loader.exec_module(mod)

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
        if u.path == "/srctest":
            q = (parse_qs(u.query).get("q") or ["test"])[0]
            return self._send(200, src_test(q))
        if u.path == "/logs":
            return self._send(200, {"aud": AUD, "logs": list(LOGS)[-150:]})
        if u.path == "/net":
            return self._send(200, udp_test())
        if u.path == "/voicetest":
            qq = (parse_qs(u.query).get("q") or ["lofi beats"])[0]
            def work():
                try:
                    STATE["voice"] = voice_test(qq)
                except Exception as ex:
                    STATE["voice"] = {"ok": False, "error": str(ex)[:500]}
            if STATE["voice"] is None:
                STATE["voice"] = {"status": "running"}
                threading.Thread(target=work, daemon=True).start()
            return self._send(200, STATE["voice"])
        return self._send(200, {"ok": True})
    def log_message(self, *a):
        pass

def main():
    port = int(os.environ.get("PORT", "10000"))
    srv = ThreadingHTTPServer(("0.0.0.0", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def preflight():
        STATE["ffmpeg"] = (run(["ffmpeg", "-version"]).splitlines() or ["missing"])[0]
        STATE["yt"] = yt_test()
    threading.Thread(target=preflight, daemon=True).start()
    start_bot()

if __name__ == "__main__":
    main()
