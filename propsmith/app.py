# /// script
# requires-python = "==3.13.*"
# dependencies = ["bpy==5.3.1"]
# ///
"""Propsmith: describe a prop, get a painted, game-ready 3D model.

Starts a small web page that only this computer can open. Jobs run one at a time, each in its own process.
"""
import base64, collections, json, os, re, secrets, signal, subprocess, sys, threading, urllib.error, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import designer

DATA, LIBRARY, WEB = designer.HOME, designer.LIBRARY, os.path.join(HERE, "web")
PROJECTS, KEY = os.path.join(DATA, "projects"), os.path.join(DATA, "api.key")
PORT = int(os.environ.get("PROPSMITH_PORT") or 8765)
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
VIEWS = ["corner", "front", "side", "top"]
CSP = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; connect-src 'self' blob:; frame-ancestors 'none'"
WINDOWS = os.name == "nt"


# ------------------------------------------------------------------ files ---
def load(path):
    try:
        if os.path.getsize(path) < 5_000_000:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
    except (OSError, ValueError):
        pass
    return None


def project(name):
    if not NAME.fullmatch(name or "") or not os.path.isdir(os.path.join(PROJECTS, name)):
        raise ValueError("there is no such model")
    return os.path.join(PROJECTS, name)


def paintable(name):
    """The unpainted model behind a project, or None."""
    try:
        src = (load(os.path.join(project(name), "plan.json")) or {}).get("painted_from") or name
        final = os.path.join(project(src), "final")
    except ValueError:
        return None
    return src if all(os.path.isfile(os.path.join(final, n)) for n in ("model.blend", "model.glb", "corner.png")) else None


def assets():
    try:
        names = [n for n in os.listdir(LIBRARY) if NAME.fullmatch(n) and os.path.isfile(os.path.join(LIBRARY, n, n + ".glb"))]
    except OSError:
        return []
    return sorted(names, key=lambda n: -os.path.getmtime(os.path.join(LIBRARY, n)))


# -------------------------------------------------------------------- jobs ---
class Queue:
    def __init__(self):
        self.wait, self.now, self.proc, self.error = collections.deque(), None, None, ""
        self.new = threading.Condition()
        threading.Thread(target=self.work, daemon=True).start()

    def add(self, name, args, refs=()):
        with self.new:
            if len(self.wait) >= 20:
                raise ValueError("20 jobs are already waiting")
            self.wait.append((name, args, refs))
            self.new.notify()

    def work(self):
        while True:
            with self.new:
                while not self.wait:
                    self.new.wait()
                self.now = self.wait.popleft()
            name, args, refs = self.now
            log, files = os.path.join(DATA, "last-job.log"), []
            try:
                for i, data in enumerate(refs):
                    files.append(os.path.join(DATA, "ref-%s-%d.jpg" % (name, i)))
                    with open(files[-1], "wb") as f:
                        f.write(data)
                    args = ["--ref", files[-1], *args]
                with open(log, "wb") as out:
                    self.proc = subprocess.Popen([sys.executable, "-u", os.path.join(HERE, "designer.py"), *args], stdin=subprocess.DEVNULL,
                                                 stdout=out, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONUTF8": "1"},
                                                 **({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS else {"start_new_session": True}))
                    code = self.proc.wait()
                with open(log, encoding="utf-8", errors="replace") as f:
                    rows = [x.strip() for x in f.read()[-4000:].splitlines() if x.strip()]
                self.error = "" if code == 0 else "Stopped." if code < 0 or self.stopped == name else (rows or ["It stopped without a message."])[-1][:400]
            except Exception as e:
                self.error = str(e)
            finally:
                for f in files:
                    if os.path.exists(f):
                        os.remove(f)
                self.now = self.proc = None

    stopped = ""

    def stop(self):
        """End the running job and the Blender it started."""
        p = self.proc
        if not p or not self.now:
            return
        self.stopped = self.now[0]
        if WINDOWS:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        else:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def number(v, lo, hi):
    v = float(v)
    if not lo <= v <= hi:
        raise ValueError("each size must be between %g and %g metres" % (lo, hi))
    return v


def pictures(items):
    out = []
    for x in items or []:
        m = re.fullmatch(r"data:image/jpeg;base64,([A-Za-z0-9+/=]+)", x) if isinstance(x, str) else None
        data = base64.b64decode(m[1]) if m else b""
        if len(out) == 4 or not data.startswith(b"\xff\xd8\xff") or len(data) > 4_000_000:
            raise ValueError("use up to 4 pictures, each a normal photo or drawing")
        out.append(data)
    return out


def make(a):
    if not designer.api_key():
        raise ValueError("add your API key first")
    text = " ".join(str(a.get("description") or "").split())[:4000]
    if a.get("paint"):
        src = paintable(str(a["paint"]))
        if not src:
            raise ValueError("that model isn't finished yet")
        name = re.sub(r"-[a-z0-9]{6}$", "", src) + "-painted-" + secrets.token_hex(3)
        args = ["--paint", src, "--condition", a["condition"] if a.get("condition") in designer.CONDITION else "worn",
                "--texture", str(a["texture"] if a.get("texture") in (1024, 2048, 4096) else 2048)]
        return QUEUE.add(name, [*args, "--", name, text])
    if len(text) < 3:
        raise ValueError("describe what to make")
    name = (re.sub(r"[^a-z0-9]+", "-", text[:32].lower()).strip("-") or "model") + "-" + secrets.token_hex(3)
    args = ["--quality", a["quality"] if a.get("quality") in designer.QUALITY else "medium"]
    if a.get("size"):
        args += ["--size", *(repr(number(x, 0.001, 1000)) for x in (a["size"] if len(a["size"]) == 3 else [0]))]
    QUEUE.add(name, [*args, "--", name, text], pictures(a.get("refs")))


def set_key(a):
    key = "".join(str(a.get("key") or "").split())
    if not 8 <= len(key) <= 300 or not key.isascii():
        raise ValueError("that doesn't look like an API key")
    note = "Key saved."
    if "api.deepseek.com" in designer.URL:                      # check it before keeping it
        try:
            req = urllib.request.Request(designer.URL + "/user/balance", headers={"Authorization": "Bearer " + key})
            with urllib.request.urlopen(req, timeout=20) as r:
                if json.load(r).get("is_available") is False:
                    note = "Key saved, but your DeepSeek balance is empty. Add credit first."
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise ValueError("DeepSeek says that key is wrong. Copy it again")
        except (OSError, ValueError):
            note = "Key saved. It couldn't be checked, because DeepSeek didn't answer."
    os.makedirs(DATA, exist_ok=True)
    with open(os.open(KEY, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(key)
    return note


def open_library():
    os.makedirs(LIBRARY, exist_ok=True)
    if WINDOWS:
        os.startfile(LIBRARY)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", LIBRARY], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# --------------------------------------------------------------- the page ---
def state():
    out = {"key": bool(designer.api_key()), "service": re.sub(r"^https?://", "", designer.URL).split("/")[0], "limit": designer.SPENT["limit"],
           "library": LIBRARY, "assets": assets()[:200], "waiting": len(QUEUE.wait), "project": "", "now": "Nothing made yet.", "busy": bool(QUEUE.now),
           "live": "", "attempts": [], "model": 0, "paint": False, "asset": "", "error": QUEUE.error}
    try:
        names = [n for n in os.listdir(PROJECTS) if NAME.fullmatch(n)]
    except OSError:
        names = []
    running = QUEUE.now[0] if QUEUE.now else ""
    if running and running not in names:
        out["now"] = "Starting"
    if not names:
        return out
    name = running if running in names else max(names, key=lambda n: os.path.getctime(os.path.join(PROJECTS, n)))
    root = os.path.join(PROJECTS, name)
    prog, plan = load(os.path.join(root, "progress.json")) or {}, load(os.path.join(root, "plan.json")) or {}
    log = {x["n"]: x for x in load(os.path.join(root, "log.json")) or []}
    for v in sorted((d for d in os.listdir(root) if re.fullmatch(r"v\d{2,3}", d)), key=lambda d: -int(d[1:]))[:40]:
        n, folder = int(v[1:]), os.path.join(root, v, "out")
        rep, done = load(os.path.join(folder, "report.json")), log.get(n) or {}
        ok = bool(rep and rep.get("ok"))
        want = ["corner"] + ["part_" + s for s in ("corner", "front", "side")] if os.path.isfile(os.path.join(folder, "part_corner.png")) else VIEWS
        info = "%s m, %s triangles" % (" x ".join("%g" % x for x in rep["size_m"]), rep["triangles"]) if ok else \
            "Building and rendering" if name == running and not rep and not done else "This try didn't work."
        out["attempts"].append({"n": n, "part": (load(os.path.join(root, v, "job.json")) or {}).get("focus") or "", "info": info,
                                "score": done.get("score") if ok else None, "time": int(os.path.getmtime(os.path.join(root, v))),
                                "shots": [s for s in want if ok and os.path.isfile(os.path.join(folder, s + ".png"))],
                                "problems": [("Measured: " if k == "faults" else "") + str(p).strip().splitlines()[-1][:300]
                                             for k in ("faults", "notes") for p in done.get(k, []) if str(p).strip()]})
    cost = prog.get("cost")
    if name == running:
        now = str(prog.get("stage") or "starting")[:80].capitalize() + (" (%s tokens)" % prog["tokens"] if prog.get("tokens") else "")
        if prog.get("part"):
            now = "%s, try %s of %s: %s" % (prog["part"].replace("_", " ").capitalize(), prog["attempt"], prog["of"], now[0].lower() + now[1:])
        now += " - $%.3f so far" % cost if cost else ""
        now += " - %s of %s parts done" % (prog["parts_done"], prog["parts_total"]) if prog.get("parts_total") else ""
        try:
            with open(os.path.join(root, "live.txt"), encoding="utf-8", errors="replace") as f:
                out["live"] = f.read(60000)
        except OSError:
            pass
    elif running:
        now = "Starting"
    else:
        now = "Finished." if prog.get("stage") == "finished" else "Not finished."
        now += " It cost $%.3f." % cost if cost else ""
    model = os.path.join(root, "current.glb")
    out.update(project=name, now=now, asset=plan.get("asset") or "", paint=name != running and bool(paintable(name)),
               model=int(os.path.getmtime(model) * 1000) if os.path.isfile(model) else 0)
    return out


class Page(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def ours(self):
        """Only this computer's own page may talk to us, not other websites open in the browser."""
        host = self.headers.get("Host", "")
        return host in ("localhost:%d" % PORT, "127.0.0.1:%d" % PORT) and self.headers.get("Origin", "http://" + host) == "http://" + host

    def reply(self, code, kind, data):
        self.send_response(code)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(data))), ("X-Content-Type-Options", "nosniff"),
                     ("Cache-Control", "no-store"), ("Content-Security-Policy", CSP)):
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(data)
        except OSError:
            pass

    def send(self, path, kind):
        try:
            with open(path, "rb") as f:
                self.reply(200, kind, f.read())
        except OSError:
            self.send_error(404)

    def do_GET(self):
        if not self.ours():
            return self.send_error(403)
        path = self.path.split("?")[0]
        fixed = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/viewer.js": ("viewer.js", "text/javascript"),
                 "/style.css": ("style.css", "text/css")}
        if path in fixed:
            return self.send(os.path.join(WEB, fixed[path][0]), fixed[path][1] + "; charset=utf-8")
        if path == "/state":
            return self.reply(200, "application/json", json.dumps(state()).encode())
        m = re.fullmatch(r"/img/([A-Za-z0-9][A-Za-z0-9_-]*)/(\d{1,3})/((?:part_)?(?:corner|front|side|top))", path)
        if m:
            return self.send(os.path.join(PROJECTS, m[1], "v%02d" % int(m[2]), "out", m[3] + ".png"), "image/png")
        m = re.fullmatch(r"/model/([A-Za-z0-9][A-Za-z0-9_-]*)\.glb", path)
        if m:
            return self.send(os.path.join(PROJECTS, m[1], "current.glb"), "model/gltf-binary")
        m = re.fullmatch(r"/asset/([A-Za-z0-9][A-Za-z0-9_-]*)\.(glb|png|txt)", path)
        if m:
            return self.send(os.path.join(LIBRARY, m[1], m[1] + "." + m[2]),
                             {"glb": "model/gltf-binary", "png": "image/png", "txt": "text/plain; charset=utf-8"}[m[2]])
        self.send_error(404)

    def do_POST(self):
        if not self.ours() or self.headers.get("X-Propsmith") != "1":
            return self.send_error(403)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 < n < 24_000_000:
                raise ValueError("that is too big")
            a, out = json.loads(self.rfile.read(n)), {"ok": True}
            if not isinstance(a, dict):
                raise ValueError("bad request")
            if self.path == "/key":
                out["note"] = set_key(a)
            elif self.path == "/make":
                make(a)
            elif self.path == "/stop":
                QUEUE.stop()
            elif self.path == "/open":
                open_library()
            else:
                return self.send_error(404)
        except (ValueError, TypeError, KeyError, OSError) as e:
            return self.reply(400, "application/json", json.dumps({"error": str(e)}).encode())
        self.reply(200, "application/json", json.dumps(out).encode())


def main():
    global PORT
    print("\n  Propsmith\n\n  Checking Blender...", flush=True)
    r = subprocess.run([sys.executable, "-c", "import bpy; print('BLENDER', bpy.app.version_string)"], capture_output=True, text=True)
    if "BLENDER" not in r.stdout:
        print("  Blender could not start:\n" + (r.stderr or r.stdout)[-800:])
        if sys.platform.startswith("linux"):
            print("\n  On Ubuntu or Debian this usually fixes it:\n    sudo apt install libx11-6 libxi6 libxxf86vm1 libxfixes3 "
                  "libxrender1 libxext6 libgl1 libegl1 libxkbcommon0 libsm6 libice6 libgomp1")
        sys.exit(1)
    os.makedirs(PROJECTS, exist_ok=True)
    os.makedirs(LIBRARY, exist_ok=True)
    for port in range(PORT, PORT + 20):
        try:
            if WINDOWS:                                          # Windows lets two programs share a port, so look first
                import socket
                with socket.socket() as s:
                    if s.connect_ex(("127.0.0.1", port)) == 0:
                        continue
            srv = ThreadingHTTPServer(("127.0.0.1", port), Page)
            break
        except OSError:
            continue
    else:
        sys.exit("  No free port found near %d." % PORT)
    PORT = port
    url = "http://localhost:%d" % PORT
    print("  Ready. Open %s in your browser.\n  Leave this window open. Close it to stop Propsmith.\n" % url, flush=True)
    if not os.environ.get("PROPSMITH_NO_BROWSER"):
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("  Stopped.")
    finally:
        QUEUE.stop()


if __name__ == "__main__":
    QUEUE = Queue()
    main()
