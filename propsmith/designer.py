#!/usr/bin/env python3
"""The designer: the AI plans the parts, then builds, looks at and fixes one part at a time."""
import argparse, base64, json, os, re, shutil, subprocess, sys, time, urllib.error, urllib.request

import guard

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.environ.get("PROPSMITH_DATA") or os.path.join(os.path.dirname(HERE), "data")
LIBRARY = os.environ.get("PROPSMITH_LIBRARY") or os.path.join(os.path.dirname(HERE), "my-assets")
URL = (os.environ.get("PROPSMITH_URL") or "https://api.deepseek.com").rstrip("/")
MODEL = os.environ.get("PROPSMITH_MODEL") or "deepseek-flash"
SPENT = {"usd": 0.0, "limit": float(os.environ.get("PROPSMITH_MAX_COST") or 1.0)}      # stop a job that costs more than this
REFS = []                                      # the user's own photos or blueprints
VIEWS = ["front", "side", "top", "corner"]
# think: "low" = short thinking always, "retry" = full thinking only when a part has to be redone, "full" = always
QUALITY = {
    "low": {"rounds": 1, "polish": 0, "target": 6, "tris": 2000, "max_parts": 5, "max_hours": 1, "think": "low"},
    "medium": {"rounds": 2, "polish": 1, "target": 7, "tris": 5000, "max_parts": 8, "max_hours": 5, "think": "retry"},
    "high": {"rounds": 4, "polish": 2, "target": 8, "tris": 12000, "max_parts": 14, "max_hours": 14, "think": "full"},
}

PLAN = """You are the lead modeler planning a game asset that will be built in Blender one part at a time.
Reply with ONLY JSON:
{"size": [X, Y, Z], "parts": [{"name": "body", "box": [[x0,y0,z0],[x1,y1,z1]], "triangles": 800,
  "description": "what it is, how it is shaped and constructed, exact positions of its pieces, colour and material",
  "touches": ["other part names it is fixed to"]}]}
Rules:
- Units are metres. X = length, Y = width/depth, Z = up. The front faces -Y. Centred on X=0, Y=0, lowest point Z=0.
- "size" is the exact overall size. If a size was requested, use it. The outermost parts must reach it exactly, and
  handles, latches and brackets that stick out must fit INSIDE it, so make the main body smaller to leave room.
- "box" is the space the finished part fills, measured to its outer surfaces.
- List parts in build order: the main body first, then what attaches to it, small details last. Use at most MAX_PARTS parts.
- Identical pieces (4 wheels, 8 corner brackets) are ONE part. Things that move separately in a game (lid, door,
  wheels) are their own part. Names are short, lower case, with underscores.
- Every part must touch the part it is fixed to. Work out the numbers so boxes meet or overlap by 1-3 mm.
- Triangle numbers must add up to no more than the budget. Spend them where the shape is round or close to the eye."""

RULES = """You are an expert Blender 5.3 modeler. You build ONE part of a game asset by writing Python.
Reply with ONE complete ```python code block and nothing after it.
The script is added to a scene that already holds the other finished parts.
Rules:
- Units are metres. X = length, Y = width/depth, Z = up. The front faces -Y. Use the same world coordinates as the plan.
- Build only this part, in its final position. Never change, move or delete existing objects.
- Fill the part's planned box, and never go outside the overall size. It must touch what it is fixed to.
- Model how the real thing is made: plates have thickness, brackets wrap the corner, latches have a hasp, a staple and
  a pin, ropes go through something. Pieces of the part must touch each other.
- Put dimensions in named variables and compute positions from them. Stay within the triangle budget.
- Import only bpy, bmesh, math, mathutils and random. From bpy use only bpy.data.meshes, objects, materials, curves,
  collections, bpy.context and bpy.ops.mesh, object, curve, transform. No classes, getattr, type(), ** or decorators.
- No cameras, lights, ground, rendering, saving, exporting or files.
- The script runs from top to bottom, not inside a function: never write "return" outside a def.
These helpers are already loaded, and each one makes a clean closed solid. Prefer them to bpy.ops:
  mat(name, (r,g,b), rough=0.7, metal=0.0)              -> material; the same name gives the same material
  box(name, (x0,y0,z0), (x1,y1,z1), material, bevel=0.002, segments=1)
  cyl(name, (start xyz), (end xyz), radius, material, sides=24, bevel=0.0, radius_end=None)
  tube(name, [(x,y,z), ...], radius, material, sides=10, smooth_steps=6, strands=0)
       bar, pipe, cable or rope along the points. smooth_steps=1 keeps corners sharp. strands=3 looks like twisted rope.
  lathe(name, [(radius, height), ...], center=(x,y,z), axis="Z", material=None, sides=32)
       turned shapes: wheels, barrels, knobs. First pair = last pair makes a ring (tyre, washer).
  extrude(name, outline, axis, start, end, material, bevel=0.0015, segments=1)
       2D outline pushed along an axis. axis "X": outline is (y,z); "Y": (x,z); "Z": (x,y). L-brackets, plates, panels.
  cut(target, cutter, ...)                               removes the cutters' shape from target and deletes the cutters
  copy(obj, name, move=(0,0,0), mirror=None, turn=None, about=(0,0,0))
       mirror="X" flips across the plane x=0. turn=("Z", 90) rotates in degrees around the point about.
Every helper returns the object. Plain bpy and bmesh also work for shapes the helpers can't make.
API notes: Mesh.use_auto_smooth and Mesh.calc_normals do not exist. Boolean solvers: 'EXACT', 'FLOAT', 'MANIFOLD'."""

LIMITS = """The asset is plain geometry with one flat colour per material. Textures, wood grain, dirt, rust, scratches,
stencils, text and wear are added later by someone else: never mention them and never lower the score for them.
Judge only shape, construction, proportion, placement, and whether the base colours make sense."""

REVIEW_PART = """You are a strict senior 3D artist checking ONE part of a game asset. Images, in order: close-up from the
front, side, top and corner of the part, then the whole asset so far. Later parts are not built yet, so do not
complain that they are missing. """ + LIMITS + """
Look for: a shape that is not what was asked for, pieces that would not work in real life, gaps, parts poking through
each other, wrong proportions, too little detail for its size. Do not assume something is right if you cannot see it.
Reply with only JSON: {"score": 0-10, "problems": ["specific fault and how to fix it", ...]}
10 = a professional would ship it, 7 = clearly right but plain, 4 = major faults. At most 5 problems, worst first."""

CHANGE = """You are the lead modeler. A finished game asset is made of independent parts. The user wants a change.
Pick the FEWEST parts that must change. Every part you don't list stays exactly as it is.
Reply with ONLY JSON:
{"change": [{"part": "existing part name", "fix": "exactly what to do to this part"}],
 "add": [{"name": "new_part", "box": [[x0,y0,z0],[x1,y1,z1]], "triangles": 300, "description": "shape, construction,
   exact positions, colour and material", "touches": ["part it is fixed to"]}],
 "remove": ["part name"]}
Leave lists empty when they aren't needed. Units are metres, Z up, the front faces -Y. Work out boxes from the real
measured boxes you are given. If a part must change size, add "box": [[...],[...]] to its entry in "change"."""

PAINT = """You are a texture artist. A finished game model will get realistic worn surfaces, made by fixed recipes that you control.
Images, in order: front, side, top, corner. You get its list of materials with the pieces that use them.
Reply with ONLY JSON:
{"materials": {"exact material name": {"kind": "painted_metal", "color": [r, g, b], "rust": 0.0-1.0, "wear": 0.0-1.0, "dirt": 0.0-1.0}},
 "card": CARD}
Kinds: painted_metal, bare_metal, wood, rubber, plastic, fabric, concrete, glass (glass is left as it is).
- Include every material, with its exact name. Pick the kind from what the real thing is made of, not from its settings.
- "color" is the clean colour, linear RGB from 0 to 1. Keep the given colour unless the user asks for another one or it is wrong.
- "wear" = chipped edges, scratches, fading, weathered wood. "rust" only matters for metal. "dirt" = mud and dust in corners.
- Start from the condition the user picked and vary it: what gets touched, hit or rained on is worse, sheltered parts are better."""
CARD = """{"name": "oil_barrel_blue", "what": "one short line saying what it is and how it looks", "places": ["garage", "fuel store"],
  "group": [1, 4], "stands": "free", "can_tip": true}"""
CARD_RULES = """
The card helps another program put this model in a game map:
- "name": 2 to 4 lower-case words with underscores, most important word first in meaning, no numbers and no condition words.
- "places": 3 to 6 kinds of places where you would really find it, most likely first.
- "group": the fewest and most that stand together. "stands": "free", "wall" (its back against a wall), "road" (across or beside
  a road) or "surface" (on a table, shelf or crate). "can_tip": could it be lying knocked over?"""
CONDITION = {"new": (0.0, 0.05, 0.05), "used": (0.22, 0.35, 0.3), "worn": (0.5, 0.55, 0.45), "wreck": (0.85, 0.8, 0.65)}   # rust, wear, dirt

REVIEW_ALL = """You are a strict art director checking a finished 3D game asset. Images, in order: front, side, top, corner.
""" + LIMITS + """
Look at it as a whole: is it clearly the thing that was asked for, is anything missing, do the parts fit together?
Reply with only JSON: {"score": 0-10, "problems": [{"part": "name from the part list", "fix": "what is wrong and how to
fix it"}, ...]}
10 = a professional would ship it, 7 = clearly right but plain, 4 = major faults. At most 4 problems, worst first."""


PROGRESS = {"path": None, "attempt": 0, "of": 0, "stage": "", "tokens": 0, "history": [], "best": 0, "part": "",
            "parts_done": 0, "parts_total": 0}


def swap(new, old):
    """Put a finished file in place. Windows refuses for a moment while the page is reading the old one."""
    for n in range(40):
        try:
            return os.replace(new, old)
        except PermissionError:
            if n == 39:
                raise
            time.sleep(0.05)


def picture(data):
    """A picture as a data URL, in its own format."""
    kind = "jpeg" if data[:3] == b"\xff\xd8\xff" else "webp" if data[8:12] == b"WEBP" else "png"
    return "data:image/%s;base64,%s" % (kind, base64.b64encode(data).decode())


def refs():
    return REFS


def about_refs(where):
    """Tell the AI which pictures are the user's, and how to read them."""
    n = len(refs())
    if not n:
        return ""
    return ("\n\nThe %s %s the user's own reference: photos or a blueprint of the real thing. Copy its shape, proportions and "
            "parts. Measurements written on a drawing are exact: use them instead of judging by eye, and convert them to metres. "
            "A size given in the text wins over the pictures. Ignore the background, people and text that isn't a measurement."
            % ("%s %d images" % (where, n) if n > 1 else "%s image" % where, "are" if n > 1 else "is"))


def progress(**kw):
    """Keep a small status file in the project folder (the page reads it to show how the job is going)."""
    PROGRESS.update(kw)
    if not PROGRESS["path"]:
        return
    data = {k: v for k, v in PROGRESS.items() if k != "path"}
    data["updated"] = time.time()
    with open(PROGRESS["path"] + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f)
    swap(PROGRESS["path"] + ".tmp", PROGRESS["path"])


def live(text):
    """What the AI is writing right now, for the live view ."""
    if PROGRESS["path"]:
        with open(os.path.join(os.path.dirname(PROGRESS["path"]), "live.txt"), "w", encoding="utf-8") as f:
            f.write(text[-50000:])


def price(usage):
    """Add up what DeepSeek charges, in dollars. Peak hours cost double (UTC, Monday to Friday)."""
    if "deepseek" not in URL:
        return
    t = time.gmtime()
    peak = 2 if t.tm_wday < 5 and (1 <= t.tm_hour < 4 or 6 <= t.tm_hour < 10) else 1
    hit = usage.get("prompt_cache_hit_tokens") or 0
    miss = (usage.get("prompt_tokens") or 0) - hit
    SPENT["usd"] += peak * (hit * 0.003 + miss * 0.15 + (usage.get("completion_tokens") or 0) * 0.60) / 1e6
    progress(cost=round(SPENT["usd"], 4))


def api_key():
    try:
        with open(os.path.join(HOME, "api.key"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def ask(system, text, images=(), quick=False):
    """Send one request to the AI: the prompt, its scripts and the pictures. -> its answer"""
    if SPENT["usd"] >= SPENT["limit"]:
        sys.exit("This job reached its spending limit of $%.2f. Finished parts are saved." % SPENT["limit"])
    content = [{"type": "text", "text": text}]
    for data in images:
        content.append({"type": "image_url", "image_url": {"url": picture(data), "detail": "auto" if data not in REFS else "original" if "deepseek" in URL else "high"}})
    body = {"model": MODEL, "stream": True, "stream_options": {"include_usage": True}, "max_tokens": 40000,
            "reasoning_effort": "low" if quick else "high",
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
    for again in range(5):
        out, seen, count, start, shown, stop = [], [], 0, time.time(), 0, None
        req = urllib.request.Request(URL + "/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "Authorization": "Bearer " + api_key()})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                for line in r:
                    line = line.decode("utf-8", "replace").strip()
                    if not line.startswith("data:") or line == "data: [DONE]":
                        continue
                    msg = json.loads(line[5:])
                    if msg.get("error"):
                        raise RuntimeError(str(msg["error"]))
                    if msg.get("usage"):
                        price(msg["usage"])
                    if not msg.get("choices"):
                        continue
                    ch = msg["choices"][0]
                    stop = ch.get("finish_reason") or stop
                    d = ch.get("delta") or {}
                    count += bool(d.get("content") or d.get("reasoning_content"))
                    out.append(d.get("content") or "")
                    seen.append(d.get("reasoning_content") or d.get("content") or "")
                    if time.time() - shown > 1:
                        shown = time.time()
                        progress(tokens=count)
                        live("".join(seen))
            if not stop:
                raise OSError("the answer was cut off")
            break
        except urllib.error.HTTPError as e:
            why = {401: "The AI service didn't accept your key. Change it on the page.",
                   402: "Your balance is empty. Add credit at platform.deepseek.com."}.get(e.code)
            if why:
                sys.exit(why)
            if e.code not in (429, 500, 502, 503, 504) or again == 4:
                sys.exit("The AI service refused the request (%s): %s" % (e.code, e.read()[:300].decode("utf-8", "replace")))
        except OSError as e:
            if again == 4:
                sys.exit("Can't reach the AI service: %s" % e)
        print("    The AI service is busy or the line dropped, trying again")
        time.sleep(5 * 2 ** again)
    print("    done: %d tokens, %.1f min, $%.3f so far" % (count, (time.time() - start) / 60, SPENT["usd"]))
    if stop == "length" and not quick:
        return ask(system, text, images, True)
    return "".join(out).strip()


def blender(script, work, out=subprocess.PIPE):
    """Run one of our Blender programs in its own process, without your settings, keys or folders in its environment."""
    keep = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "LANG", "LD_LIBRARY_PATH", "PROPSMITH_CPU",
            "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "NUMBER_OF_PROCESSORS", "XDG_CACHE_HOME")
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    env.update(WORK=os.path.abspath(work), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", BLENDER_USER_RESOURCES=os.path.join(HOME, "blender"))
    return subprocess.Popen([sys.executable, os.path.join(HERE, "blender", script)], stdin=subprocess.DEVNULL, stdout=out,
                            stderr=subprocess.STDOUT, env=env, cwd=work)


def get_code(answer):
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", answer, re.S)
    return max(blocks, key=len) if blocks else None


def safe_read(folder, name, limit=20_000_000):
    """Read a file Blender made, refusing links that point somewhere else."""
    path = os.path.join(folder, "out", name)
    if os.path.realpath(path) != os.path.join(os.path.realpath(folder), "out", name) or not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        return f.read(limit)


def get_json(answer):
    a, b = answer.find("{"), answer.rfind("}")
    try:
        return json.loads(answer[a:b + 1])
    except ValueError:
        return None


def lines(items):
    return "\n".join("- " + str(x) for x in items)


class Job:
    def __init__(self, a, root):
        self.name, self.root, self.a = a.name, root, a
        self.end = time.time() + a.max_hours * 3600
        self.step = 0
        self.history = []
        self.parts = []            # the plan: name, box, triangles, description, touches
        self.done = {}             # part name -> {"code", "score", "faults", "notes"}
        self.report = None
        self.best = None
        self.task = a.description

    def late(self):
        return time.time() > self.end

    # ------------------------------------------------------------- plan ---
    def check_plan(self, plan):
        bad = []
        try:
            size = [float(x) for x in (self.a.size or plan["size"])]
            assert len(size) == 3 and min(size) > 0
            parts, seen = [], set()
            for p in plan["parts"]:
                n = re.sub(r"[^a-z0-9]+", "_", str(p["name"]).lower()).strip("_")[:30]
                box = [[float(x) for x in c] for c in p["box"]]
                assert n and len(box) == 2 and all(len(c) == 3 for c in box)
                box = [[f(box[0][i], box[1][i]) for i in range(3)] for f in (min, max)]
                for i, ax in enumerate("XYZ"):
                    if box[1][i] - box[0][i] < 0.0005:
                        bad.append("The box of '%s' has no thickness along %s (%g to %g). Give it its real size." % (n, ax, box[0][i], box[1][i]))
                if n in seen or any(n.startswith(o + "_") or o.startswith(n + "_") for o in seen):
                    bad.append("Part name '%s' is too similar to another one. Use clearly different names." % n)
                seen.add(n)
                parts.append({"name": n, "box": box, "triangles": max(12, int(p.get("triangles") or 200)),
                              "description": str(p["description"]),
                              "touches": [re.sub(r"[^a-z0-9]+", "_", str(t).lower()).strip("_") for t in p.get("touches") or []]})
        except (AssertionError, KeyError, TypeError, ValueError, IndexError):
            return None, None, ["The JSON is missing something or has the wrong shape."]
        if not 1 <= len(parts) <= self.a.max_parts:
            bad.append("Use at most %d parts, not %d. Combine small ones." % (self.a.max_parts, len(parts)))
        lo = [-size[0] / 2, -size[1] / 2, 0]
        hi = [size[0] / 2, size[1] / 2, size[2]]
        for i, ax in enumerate("XYZ"):
            tol = max(0.002, 0.004 * size[i])
            for p in parts:
                if p["box"][0][i] < lo[i] - tol or p["box"][1][i] > hi[i] + tol:
                    bad.append("'%s' goes outside the overall size along %s: its box is %g to %g, the limit is %g to %g."
                               % (p["name"], ax, p["box"][0][i], p["box"][1][i], lo[i], hi[i]))
            a, b = min(p["box"][0][i] for p in parts), max(p["box"][1][i] for p in parts)
            if a > lo[i] + tol or b < hi[i] - tol:
                bad.append("Along %s the parts only cover %g to %g, but the asset must span %g to %g exactly." % (ax, a, b, lo[i], hi[i]))
        by = {p["name"]: p for p in parts}
        for p in parts:
            for t in p["touches"]:
                q = by.get(t)
                if q and q is not p:
                    gap = max(max(p["box"][0][i] - q["box"][1][i], q["box"][0][i] - p["box"][1][i]) for i in range(3))
                    if gap > 0.002:
                        bad.append("'%s' should touch '%s', but their boxes are %.1f mm apart." % (p["name"], t, gap * 1000))
        total = sum(p["triangles"] for p in parts)
        if total > self.a.tris:                           # just share it out fairly
            for p in parts:
                p["triangles"] = max(12, int(p["triangles"] * self.a.tris / total))
        return size, parts, bad

    def plan(self):
        text = "Plan this asset:\n" + self.task + "\nTriangle budget: %d." % self.a.tris
        if self.a.size:
            text += "\nExact overall size: X=%g, Y=%g, Z=%g metres." % tuple(self.a.size)
        extra, best = "", None
        for n in range(4):
            print("\n=== Planning the parts%s ===" % (" again" if n else ""))
            progress(stage="planning the parts", part="", tokens=0)
            answer = ask(PLAN.replace("MAX_PARTS", str(self.a.max_parts)), text + about_refs("first") + extra, refs(), quick=self.a.think == "low")
            data = get_json(answer)
            size, parts, bad = self.check_plan(data) if isinstance(data, dict) else (None, None, ["That was not valid JSON."])
            for b in bad:
                print("  PLAN FAULT: " + b[:200])
            if parts and (best is None or len(bad) < best[2]):
                best = (size, parts, len(bad))
            if not bad:
                break
            extra = "\n\nYour last plan was:\n%s\n\nFix these faults and return the full JSON again:\n%s" % (answer[-9000:], lines(bad))
        if not best:
            sys.exit("The AI couldn't make a usable plan. Try a simpler description.")
        self.size, self.parts, _ = best
        self.keep_plan()
        print("  %d parts: %s" % (len(self.parts), ", ".join(p["name"] for p in self.parts)))
        progress(parts_total=len(self.parts))

    # ------------------------------------------------------------ build ---
    def build(self, codes, focus=None):
        """Build these part scripts in Blender. -> (folder, report)"""
        self.step += 1
        tag = "v%02d" % self.step
        folder = os.path.join(self.root, tag)
        os.makedirs(os.path.join(folder, "parts"))
        for i, p in enumerate(p for p in self.parts if p["name"] in codes):
            with open(os.path.join(folder, "parts", "%02d_%s.py" % (i + 1, p["name"])), "w", encoding="utf-8") as f:
                f.write(codes[p["name"]])
        with open(os.path.join(folder, "job.json"), "w", encoding="utf-8") as f:
            json.dump({"focus": focus}, f)
        with open(os.path.join(folder, "build.py"), "w", encoding="utf-8") as f:
            f.write("# built from the scripts in parts/\n")
        p = blender("harness.py", folder)
        out = p.communicate()[0]
        try:
            report = json.loads(safe_read(folder, "report.json"))
        except (TypeError, ValueError):
            report = {"ok": False, "error": "Blender stopped without a report:\n" + out.decode("utf-8", "replace")[-1500:]}
        data = safe_read(folder, "model.glb", 2_000_000_000) if report.get("ok") else None
        if data:                                          # what the page shows
            path = os.path.join(self.root, "current.glb")
            with open(path + ".tmp", "wb") as f:
                f.write(data)
            swap(path + ".tmp", path)
        old = os.path.join(self.root, "v%02d" % (self.step - 1), "out", "model.blend")
        if os.path.exists(old):                           # only the pictures of old steps are worth keeping
            os.remove(old)
        return folder, report

    def measure(self, part, report):
        """Faults found by measuring. These are facts, not the AI's opinion."""
        if not report.get("ok"):
            return ["The code failed:\n" + str(report.get("error"))[-2500:]]
        n, bad = part["name"], []
        me = report["by_part"][n]
        lo = [-self.size[0] / 2, -self.size[1] / 2, 0]
        hi = [self.size[0] / 2, self.size[1] / 2, self.size[2]]
        for i, ax in enumerate("XYZ"):
            a, b, wa, wb = me["box"][0][i], me["box"][1][i], part["box"][0][i], part["box"][1][i]
            edge = max(0.002, 0.004 * self.size[i])
            slack = max(0.005, 0.02 * max(self.size))
            for got, want, limit, over in ((a, wa, lo[i], a < lo[i] - edge), (b, wb, hi[i], b > hi[i] + edge)):
                if over:
                    bad.append("It goes outside the overall size along %s: it reaches %.4f, the limit is %.4f." % (ax, got, limit))
                elif abs(want - limit) <= edge and abs(got - limit) > edge:
                    bad.append("Along %s it must reach exactly %.4f, but it ends at %.4f." % (ax, limit, got))
                elif abs(got - want) > slack:
                    bad.append("Along %s it ends at %.4f, but the plan says %.4f." % (ax, got, want))
        if me["triangles"] > part["triangles"] * 1.5:
            bad.append("It uses %d triangles; aim for %d." % (me["triangles"], part["triangles"]))
        loose = [o for o in report["floating_parts"] if o in me["objects"]]
        if loose:
            bad.append("These pieces touch nothing, so they float in the air: " + ", ".join(loose))
        elif report["floating_parts"]:
            bad.append("There is a gap between this part and the rest of the asset.")
        open_ = [o for o in report["open_edges"] if o in me["objects"]]
        if open_:
            bad.append("These pieces are not clean closed solids: " + ", ".join(open_))
        return bad

    def judge(self, part, folder):
        shots = [safe_read(folder, "part_" + v + ".png") for v in VIEWS] + [safe_read(folder, "corner.png")]
        text = "Whole asset: %s\nThe part to judge: '%s' - %s" % (self.task, part["name"], part["description"])
        return self.score(ask(REVIEW_PART, text + about_refs("last"), [x for x in shots if x] + refs(), quick=self.a.think != "full"))

    @staticmethod
    def score(answer):
        data = get_json(answer)
        try:
            return max(0.0, min(10.0, float(data["score"]))), (data.get("problems") or [])[:6]
        except (KeyError, TypeError, ValueError):
            return 0.0, ["(the review could not be read)"]

    def make(self, part, tries, start=None, fixes=()):
        """Work on one part until it's good. start = the version to improve. -> best version, or None"""
        n = part["name"]
        others = {k: v["code"] for k, v in self.done.items() if k != n}
        best, last, crashes, t = start, None, 0, 0
        fixes = list(fixes)
        while t < tries and not (t and best and self.late()):
            t += 1
            print("\n=== %s: try %d ===" % (n, t))
            progress(part=n, attempt=t, of=tries, stage="writing the part", tokens=0)
            text = "The whole asset: %s\nOverall size: X=%g, Y=%g, Z=%g m.\n\nThe plan:\n" % (self.task, *self.size)
            text += "\n".join("- %s%s: box %s to %s. %s" % (p["name"], " (already built)" if p["name"] in others else "",
                                                           p["box"][0], p["box"][1], p["description"][:700]) for p in self.parts)
            if self.report and others:
                text += "\n\nReal measured boxes of the parts already built:\n" + "\n".join(
                    "- %s: %s to %s" % (k, *v["box"]) for k, v in self.report["by_part"].items() if k in others)
                mats = sorted(set(re.findall(r"""mat\(\s*["']([^"']+)["']\s*,\s*(\([^)]*\))""", "\n".join(others.values()))))
                if mats:
                    text += "\nMaterials already used: " + ", ".join("%s %s" % m for m in mats[:12])
            text += "\n\nBUILD THIS PART: %s\nBox: %s to %s. Triangle budget: %d.\n%s" % (
                n, part["box"][0], part["box"][1], part["triangles"], part["description"])
            images = list(refs())
            text += about_refs("first")
            if best:
                text += "\n\nYour best version so far:\n```python\n%s\n```\nFaults to fix:\n%s" % (
                    best["code"], lines(best["faults"] + best["notes"] + fixes))
                mine = best.get("images", [])[:4]
                images += mine
                if mine:
                    text += "\nThe last %d images show" % len(mine) + " that version close up: front, side, top, corner."
            if last and last is not best:
                text += "\n\nYour latest try did not work out, for these reasons:\n" + lines(last["faults"] + last["notes"])
                if not best or not last["ok"]:
                    text += "\nIts code was:\n```python\n%s\n```" % last["code"]
            code = get_code(ask(RULES, text, images, quick=self.a.think == "low" or (self.a.think == "retry" and not best and not last)))
            if not code:
                print("  no code in the answer")
                last = {"code": "", "faults": ["There was no python code block in your answer."], "notes": [], "ok": False}
                crashes += 1
                t -= crashes <= 2
                continue
            try:                                          # a typo costs nothing if it's caught before Blender starts
                guard.check(code, n + ".py")
            except guard.Refused as e:
                print("  NOT ALLOWED: %s" % e)
                last = {"code": code, "faults": ["The script was refused. " + str(e)], "notes": [], "ok": False}
                crashes += 1
                t -= crashes <= 2
                continue
            except SyntaxError as e:
                print("  PYTHON FAULT: %s (line %s)" % (e.msg, e.lineno))
                last = {"code": code, "faults": ["The code failed:\nSyntaxError: %s (line %s: %s)" % (e.msg, e.lineno, (e.text or "").strip())],
                        "notes": [], "ok": False}
                crashes += 1
                t -= crashes <= 2
                continue
            progress(stage="building and rendering")
            folder, report = self.build({**others, n: code}, n)
            faults = self.measure(part, report)
            this = {"code": code, "faults": faults, "notes": [], "score": 0.0, "ok": bool(report.get("ok")), "images": [],
                    "report": report, "folder": folder}
            for f in faults:
                print("  MEASURED FAULT: " + f.strip().splitlines()[-1][:200])
            if this["ok"] and tries == 1 and not start:    # nothing to gain from grading it
                this["score"], this["graded"] = 5.0, False
            elif this["ok"]:
                this["images"] = [x for x in (safe_read(folder, "part_" + v + ".png") for v in VIEWS) if x]
                progress(stage="checking the part", tokens=0)
                print("  Checking it")
                this["score"], this["notes"] = self.judge(part, folder)
                print("  Score: %g/10" % this["score"])
                for x in this["notes"]:
                    print("    - " + str(x)[:300])
            else:                                         # a crash is not a real try (twice at most)
                crashes += 1
                t -= crashes <= 2
            self.note(n, this)
            # each measured fault costs as much as 1.5 points of looks
            this["rank"] = (this["ok"], this["score"] - 1.5 * len(faults))
            last = this
            if this["ok"] and (best is None or this["rank"] > best["rank"]):
                best, fixes = this, []
            if best is this and not faults and this["score"] >= self.a.target:
                break
        return best

    def note(self, part, v):
        self.history.append({"attempt": self.step, "part": part, "score": v["score"] if v["ok"] and v.get("graded", True) else None,
                             "faults": [f.strip().splitlines()[-1][:200] for f in v["faults"]],
                             "notes": [str(x)[:300] for x in v["notes"]]})
        with open(os.path.join(self.root, "log.json"), "w", encoding="utf-8") as f:
            json.dump([{"n": h["attempt"], **{k: h[k] for k in ("part", "score", "faults", "notes")}} for h in self.history], f, indent=2)
        progress(history=self.history[-12:])

    def save(self, folder, report):
        """Keep final/ up to date, so stopping early still leaves a result."""
        final = os.path.join(self.root, "final")
        os.makedirs(final, exist_ok=True)
        shutil.rmtree(os.path.join(final, "parts"), ignore_errors=True)
        shutil.copytree(os.path.join(folder, "parts"), os.path.join(final, "parts"))
        for name in ["model.glb", "model.blend"] + [v + ".png" for v in VIEWS]:
            data = safe_read(folder, name, 2_000_000_000)
            if data:
                with open(os.path.join(final, name + ".tmp"), "wb") as f:
                    f.write(data)
                swap(os.path.join(final, name + ".tmp"), os.path.join(final, name))
        progress(best=self.step, parts_done=len(self.done))

    # ------------------------------------------------------- whole asset ---
    def review_all(self):
        print("\n=== Checking the whole thing ===")
        progress(part="", stage="checking the whole model", attempt=0, of=0, tokens=0)
        folder, report = self.build({k: v["code"] for k, v in self.done.items()})
        if not report.get("ok"):
            return None
        self.report = report
        shots = [x for x in (safe_read(folder, v + ".png") for v in VIEWS) if x]
        score, problems = self.score(ask(REVIEW_ALL, "Requested asset: %s\nIts parts: %s" % (
            self.task, "; ".join("%s (%s)" % (p["name"], p["description"][:200]) for p in self.parts if p["name"] in self.done)) + about_refs("last"), shots + refs(),
            quick=self.a.think == "low"))
        fixes = {}
        for x in problems:
            if isinstance(x, dict) and x.get("part") in self.done:
                fixes.setdefault(x["part"], []).append(str(x.get("fix")))
        print("  Score: %g/10" % score)
        for k, v in fixes.items():
            print("    - %s: %s" % (k, " ".join(v)[:300]))
        self.note("whole model", {"ok": True, "score": score, "faults": [], "notes": ["%s: %s" % (k, " ".join(v)) for k, v in fixes.items()]})
        return {"score": score, "fixes": fixes, "folder": folder, "report": report, "done": dict(self.done)}

    def revise(self, old_root):
        """Change a finished model: only the parts that need it are rebuilt, the rest is reused untouched."""
        with open(os.path.join(old_root, "plan.json"), encoding="utf-8") as f:
            plan = json.load(f)
        self.size, folder, codes = plan["size"], os.path.join(old_root, "final", "parts"), {}
        for f in sorted(os.listdir(folder)):
            with open(os.path.join(folder, f), encoding="utf-8") as g:
                codes[re.sub(r"^\d+_|\.py$", "", f)] = g.read()
        self.parts = [p for p in plan["parts"] if p["name"] in codes]
        request, self.task = self.task, plan.get("task", "a game asset")
        built, report = self.build(codes)
        if not report.get("ok"):
            sys.exit("The old model couldn't be rebuilt: " + str(report.get("error"))[-300:])
        self.report = report
        for p in self.parts:
            self.done[p["name"]] = {"code": codes[p["name"]], "score": 0.0, "faults": self.measure(p, report), "notes": [],
                                    "ok": True, "images": [], "report": report, "folder": built}
        shots = [x for x in (safe_read(built, v + ".png") for v in VIEWS) if x]
        by = {p["name"]: p for p in self.parts}
        text = "The asset: %s\nOverall size: %s m.\n\nIts parts, with real measured boxes:\n%s\n\nTHE CHANGE THE USER WANTS: %s" % (
            self.task, self.size, "\n".join("- %s: box %s to %s. %s" % (n, *report["by_part"][n]["box"], by[n]["description"][:500])
                                           for n in by), request)
        change, add, remove, extra = [], [], [], ""
        for n in range(3):
            print("\n=== Finding which parts to change ===")
            progress(stage="finding which parts to change", part="", tokens=0)
            data = get_json(ask(CHANGE, text + about_refs("last") + extra, shots + refs(), quick=self.a.think == "low")) or {}
            try:
                change = [(str(c["part"]), str(c["fix"]), c.get("box")) for c in data.get("change") or []]
                add = [{"name": re.sub(r"[^a-z0-9]+", "_", str(p["name"]).lower()).strip("_")[:30],
                        "box": [[f(float(p["box"][0][i]), float(p["box"][1][i])) for i in range(3)] for f in (min, max)],
                        "triangles": max(12, int(p.get("triangles") or 300)), "description": str(p["description"]),
                        "touches": p.get("touches") or []} for p in data.get("add") or []]
                remove = [str(x) for x in data.get("remove") or []]
                change = [(c, fix, [[f(float(b[0][i]), float(b[1][i])) for i in range(3)] for f in (min, max)] if b else None)
                          for c, fix, b in change]
                bad = [c for c in [x[0] for x in change] + remove if c not in by] + [p["name"] for p in add if p["name"] in by]
                if (change or add or remove) and not bad and len(remove) < len(by):
                    break
                extra = "\n\nThat didn't work: %s. The existing part names are: %s." % (
                    "wrong names " + ", ".join(bad) if bad else "nothing to do was listed", ", ".join(by))
            except (KeyError, TypeError, ValueError, IndexError, AttributeError):
                extra = "\n\nThe JSON had the wrong shape. Follow the format exactly."
            change = add = remove = []
        if not (change or add or remove):
            sys.exit("The AI couldn't work out which part to change. Name the part, for example: " + ", ".join(by))
        print("  Changing: %s. Adding: %s. Removing: %s. Everything else stays." % tuple(
            ", ".join(x) or "nothing" for x in ([c[0] for c in change], [p["name"] for p in add], remove)))
        for n in remove:
            self.done.pop(n)
        self.parts = [p for p in self.parts if p["name"] not in remove] + add
        boxes = [p["box"] for p in self.parts] + [c[2] for c in change if c[2]]
        self.grow(boxes)                                  # a change may make the whole thing bigger
        jobs = [(by[n], fix, box) for n, fix, box in change] + [(p, "", None) for p in add]
        progress(parts_total=len(jobs))
        failed = []
        for k, (part, fix, box) in enumerate(jobs):
            old = self.done.get(part["name"])
            if fix:
                part["description"] += "\nREQUESTED CHANGE (this matters most): " + fix
            if box:
                part["box"] = box
            got = self.make(part, self.a.rounds, {**old, "rank": (True, -99.0)} if old else None, [fix] if fix else [])
            if got and got is not old and got["rank"][1] > -99:
                self.done[part["name"]], self.report = got, got["report"]
            else:
                failed.append(part["name"])
                print("  Couldn't change %s, keeping it as it was" % part["name"])
            progress(parts_done=k + 1)
        folder, report = self.build({k: v["code"] for k, v in self.done.items()})
        if len(failed) == len(jobs) and not remove or not report.get("ok"):
            sys.exit("The change didn't work. The original model is untouched.")
        self.parts = [p for p in self.parts if p["name"] in self.done]
        self.save(folder, report)
        self.keep_plan()
        progress(stage="finished", part="", parts_done=len(jobs))
        print("\n=== Finished ===\nSize %s m, %d triangles%s\nFiles: %s" % (
            report["size_m"], report["triangles"], ". Not changed: " + ", ".join(failed) if failed else "", os.path.join(self.root, "final")))

    def grow(self, boxes):
        for i in (0, 1):
            self.size[i] = max(self.size[i], 2 * max(max(abs(b[0][i]), abs(b[1][i])) for b in boxes))
        self.size[2] = max(self.size[2], max(b[1][2] for b in boxes))

    def keep_plan(self):
        with open(os.path.join(self.root, "plan.json"), "w", encoding="utf-8") as f:
            json.dump({"size": self.size, "parts": self.parts, "task": self.task}, f, indent=2)

    def run(self):
        self.plan()
        for part in self.parts:
            got = self.make(part, self.a.rounds)
            if got:
                self.done[part["name"]] = got
                self.report = got["report"]
                self.save(got["folder"], got["report"])
                print("  Keeping %s (%g/10, %d measured faults)" % (part["name"], got["score"], len(got["faults"])) if got.get("graded", True) else "  Keeping %s (%d measured faults)" % (part["name"], len(got["faults"])))
            else:
                print("  Couldn't build %s, going on without it" % part["name"])
        if not self.done:
            sys.exit("\nNo part could be built. See %s/log.json" % self.root)
        best = self.review_all()
        for n in range(self.a.polish):
            if not best or self.late() or best["score"] >= self.a.target or not best["fixes"]:
                break
            print("\n=== Polishing, round %d ===" % (n + 1))
            for name, fix in best["fixes"].items():
                part = next(p for p in self.parts if p["name"] == name)
                old = self.done[name]
                got = self.make(part, 2, {**old, "rank": (old["ok"], old["score"] - 1.5 * len(old["faults"]) - 1.5)}, fix)
                self.done[name] = got
                self.report = got["report"] if set(got["report"]["by_part"]) == set(self.done) else self.report
                if self.late():
                    break
            now = self.review_all()
            if now and now["score"] >= best["score"]:
                best = now
            else:
                print("  That was not better, going back")
                self.done = dict(best["done"])
                break
        if best:
            self.save(best["folder"], best["report"])
            with open(os.path.join(best["folder"], "out", "model.glb"), "rb") as f, \
                    open(os.path.join(self.root, "current.glb"), "wb") as g:
                g.write(f.read())
        r = (best or {}).get("report") or self.report
        progress(stage="finished", part="")
        print("\n=== Finished ===\nSize %s m, %d triangles, %d of %d parts%s\nFiles: %s" % (
            r["size_m"], r["triangles"], len(self.done), len(self.parts),
            ", its own score %g/10" % best["score"] if best and True else "", os.path.join(self.root, "final")))


def glb_materials(path):
    """-> {material name: {"color", "metal", "pieces"}} from a .glb file."""
    with open(path, "rb") as f:
        head = f.read(20)
        data = json.loads(f.read(int.from_bytes(head[12:16], "little")))
    names, out = [n.get("name", "") for n in data.get("nodes", [])], {}
    for m in data.get("materials", []):
        p = m.get("pbrMetallicRoughness", {})
        out[m["name"]] = {"color": [round(x, 3) for x in p.get("baseColorFactor", [0.5, 0.5, 0.5])[:3]], "metal": p.get("metallicFactor", 1), "pieces": []}
    mats = [m["name"] for m in data.get("materials", [])]
    for i, n in enumerate(data.get("nodes", [])):
        if "mesh" in n:
            for p in data["meshes"][n["mesh"]]["primitives"]:
                if "material" in p:
                    out[mats[p["material"]]]["pieces"].append(names[i])
    return out


def guess(name, m, amount):
    """Which recipe fits, from the material's name."""
    kind = "bare_metal" if m["metal"] > 0.6 else "plastic"
    for k, words in (("glass", "glass|window|lens"), ("rubber", "rubber|tyre|tire|gasket"), ("fabric", "rope|cloth|fabric|canvas|strap|leather"),
                     ("wood", "wood|plank|timber|board"), ("concrete", "concrete|cement|brick|stone"),
                     ("painted_metal", "paint|body|barrel|drum"), ("bare_metal", "metal|steel|iron|chrome|alumin|brass|rust")):
        if re.search(words, name.lower()):
            kind = k
            break
    return {"kind": kind, "color": m["color"], "rust": amount[0], "wear": amount[1], "dirt": amount[2]}


def make_card(raw, plan, condition, report):
    """Check what the AI wrote about the asset, and fill in what is missing."""
    raw = raw if isinstance(raw, dict) else {}
    text = lambda x, n: " ".join(re.sub(r"[^\w ,.()'/-]", " ", str(x or "")).split())[:n]
    name = re.sub(r"[^a-z0-9]+", "_", str(raw.get("name") or "").lower()).strip("_")[:40]
    task = str(plan.get("task") or "game asset")
    if not name:
        name = "_".join(w for w in re.findall(r"[a-z]+", task.lower()) if w not in ("a", "an", "the", "of", "with", "and", "old"))[:30].strip("_") or "asset"
    try:
        g = sorted(max(1, min(20, int(x))) for x in raw["group"])[:2]
        group = (g[0], g[-1])
    except (KeyError, TypeError, ValueError, IndexError):
        group = (1, 3)
    places = [text(x, 30).lower().replace(",", " ") for x in raw.get("places") or [] if text(x, 30)][:6] if isinstance(raw.get("places"), list) else []
    return {"name": name + ("" if condition == "new" or name.endswith("_" + condition) else "_" + condition),
            "what": text(raw.get("what"), 160) or text(task, 160),
            "places": ", ".join(places) or "anywhere", "group": "%d-%d" % group,
            "stands": raw.get("stands") if raw.get("stands") in ("free", "wall", "road", "surface") else "free",
            "can_tip": "yes" if raw.get("can_tip") is True else "no",
            "size": " x ".join("%g" % round(x, 3) for x in report["size_m"]) + " m (length, depth, height)", "triangles": report["triangles"]}


def file_asset(root, card):
    """Put the finished model in the library: library/NAME/NAME.glb with a short NAME.txt. Never replaces an older one."""
    lib, base, n = LIBRARY, card["name"], 1
    os.makedirs(lib, exist_ok=True)
    while True:
        name = base if n == 1 else "%s_%d" % (base, n)
        try:
            os.mkdir(os.path.join(lib, name + ".part"))
            if not os.path.exists(os.path.join(lib, name)):
                break
            os.rmdir(os.path.join(lib, name + ".part"))
        except FileExistsError:
            pass
        n += 1
    tmp = os.path.join(lib, name + ".part")
    shutil.copy(os.path.join(root, "final", "model.glb"), os.path.join(tmp, name + ".glb"))
    shutil.copy(os.path.join(root, "final", "corner.png"), os.path.join(tmp, name + ".png"))
    with open(os.path.join(tmp, name + ".txt"), "w", encoding="utf-8") as f:
        f.write("".join("%s: %s\n" % (k, name if k == "name" else card[k]) for k in ("name", "what", "size", "places", "group", "stands", "can_tip", "triangles")))
    swap(tmp, os.path.join(lib, name))
    with open(os.path.join(root, "plan.json"), encoding="utf-8") as f:
        plan = json.load(f)
    with open(os.path.join(root, "plan.json"), "w", encoding="utf-8") as f:
        json.dump({**plan, "asset": name}, f, indent=2)
    print("  Saved in the library as %s" % name)


def paint(a, root, src):
    """Give a finished model worn paint, rust and dirt, baked into textures. The original stays as it is."""
    with open(os.path.join(src, "plan.json"), encoding="utf-8") as f:
        plan = json.load(f)
    final, amount = os.path.join(src, "final"), CONDITION[a.condition]
    found = glb_materials(os.path.join(final, "model.glb"))
    mats, card = {n: guess(n, m, amount) for n, m in found.items()}, None
    if not a.plain:
        progress(stage="choosing the surfaces", tokens=0)
        shots = []
        for v in VIEWS:
            with open(os.path.join(final, v + ".png"), "rb") as f:
                shots.append(f.read())
        text = "The model: %s\nCondition: %s (rust %.2f, wear %.2f, dirt %.2f)\nWishes: %s\nMaterials:\n%s" % (
            plan.get("task", "a game asset")[:1500], a.condition, *amount, a.description or "none",
            "\n".join("- %s: colour %s, metallic %.1f, used by %s" % (n, m["color"], m["metal"], ", ".join(m["pieces"][:12])) for n, m in found.items()))
        answer = get_json(ask(PAINT.replace("CARD", CARD) + CARD_RULES, text, shots, quick=True))
        answer = answer if isinstance(answer, dict) else {}
        data, card = answer.get("materials"), answer.get("card")
        for n, m in (data if isinstance(data, dict) else {}).items():
            try:
                if n in mats and len(m["color"]) == 3:
                    mats[n] = {"kind": str(m["kind"]), **{k: max(0.0, min(1.0, float(m.get(k, mats[n][k])))) for k in ("rust", "wear", "dirt")},
                               "color": [max(0.0, min(1.0, float(x))) for x in m["color"]]}
            except (KeyError, TypeError, ValueError):
                pass
    for n, m in mats.items():
        print("  %s: %s, rust %.2f, wear %.2f, dirt %.2f" % (n, m["kind"], m["rust"], m["wear"], m["dirt"]))
    folder = os.path.join(root, "v01")
    os.makedirs(os.path.join(folder, "out"))
    shutil.copy(os.path.join(final, "model.blend"), os.path.join(folder, "in.blend"))
    with open(os.path.join(folder, "paint.json"), "w", encoding="utf-8") as f:
        json.dump({"size": a.texture, "materials": mats}, f, indent=2)
    shutil.copy(os.path.join(final, "model.glb"), os.path.join(root, "current.glb"))
    start = time.time()
    with open(os.path.join(root, "paint.log"), "wb") as log:
        p = blender("paint.py", folder, log)
        while p.poll() is None:
            time.sleep(1)
            progress(stage=(safe_read(folder, "stage.txt", 200) or b"starting blender").decode("utf-8", "replace"), tokens=0)
    try:
        report = json.loads(safe_read(folder, "report.json"))
    except (TypeError, ValueError):
        report = {"ok": False, "error": "Blender stopped without a report. See %s/paint.log" % root}
    if not report.get("ok"):
        sys.exit("Painting failed: " + str(report.get("error")).strip().splitlines()[-1][:300])
    out = os.path.join(root, "final")
    os.makedirs(out)
    for name in ["model.glb", "model.blend", "color.png", "orm.png", "normal.png"] + [v + ".png" for v in VIEWS]:
        data = safe_read(folder, name, 2_000_000_000)
        if data:
            with open(os.path.join(out, name), "wb") as f:
                f.write(data)
    shutil.copy(os.path.join(out, "model.glb"), os.path.join(root, "current.glb"))
    os.remove(os.path.join(folder, "in.blend"))
    with open(os.path.join(root, "plan.json"), "w", encoding="utf-8") as f:
        json.dump({**plan, "painted_from": os.path.basename(src), "condition": a.condition}, f, indent=2)
    file_asset(root, make_card(card, plan, a.condition, report))
    progress(stage="finished", parts_done=0)
    print("\n=== Finished ===\nPainted on the %s in %.1f min. Files: %s" % (report["device"], (time.time() - start) / 60, out))


def main():
    ap = argparse.ArgumentParser(description="Make a 3D game asset, one part at a time.")
    ap.add_argument("name", help="project name, for example ammo-crate")
    ap.add_argument("description", nargs="?", default="", help="what to make, in quotes")
    ap.add_argument("--size", nargs=3, type=float, metavar=("LENGTH", "WIDTH", "HEIGHT"), help="metres")
    ap.add_argument("--quality", choices=list(QUALITY), default="medium",
                    help="low = quick draft, medium = balanced (default), high = best it can do, overnight")
    ap.add_argument("--tris", type=int, help="triangle limit (default 2000, 5000 or 12000, by quality)")
    ap.add_argument("--rounds", type=int, help="most tries per part")
    ap.add_argument("--polish", type=int, help="rounds of fixing the whole model at the end")
    ap.add_argument("--target", type=float, help="a part is good enough at this score")
    ap.add_argument("--max-hours", type=float, help="after this, finish up with one try per part")
    ap.add_argument("--max-cost", type=float, help="DeepSeek only: stop the job at this many dollars (default 1)")
    ap.add_argument("--ref", action="append", default=[], metavar="PICTURE", help="a photo or blueprint to copy (up to 4 times)")
    ap.add_argument("--change", metavar="PROJECT", help="change this finished project; the description says what to change")
    ap.add_argument("--paint", metavar="PROJECT", help="paint this finished project; the description holds special wishes")
    ap.add_argument("--condition", choices=list(CONDITION), default="worn")
    ap.add_argument("--texture", type=int, choices=(1024, 2048, 4096), default=2048, help="texture size (default 2048)")
    ap.add_argument("--plain", action="store_true", help="paint by simple rules, without asking the AI")
    a = ap.parse_args()
    for k, v in QUALITY[a.quality].items():
        if getattr(a, k, None) is None:
            setattr(a, k, v)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", a.name):
        sys.exit("Use only letters, numbers, - and _ in the name.")
    root = os.path.join(HOME, "projects", a.name)
    if a.max_cost:
        SPENT["limit"] = a.max_cost
    if not a.description and not a.paint:
        sys.exit("Say what to make.")
    if os.path.exists(root):
        sys.exit("Project '%s' already exists. Pick another name." % a.name)
    old = os.path.join(HOME, "projects", a.change) if a.change else None
    if old and not (re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", a.change) and os.path.exists(os.path.join(old, "plan.json"))
                    and os.path.isdir(os.path.join(old, "final", "parts"))):
        sys.exit("'%s' can't be changed part by part (it isn't finished, or it was made by the older version)." % a.change)
    if a.paint:
        src = os.path.join(HOME, "projects", a.paint)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", a.paint) or not os.path.exists(os.path.join(src, "final", "model.blend")):
            sys.exit("'%s' isn't a finished model." % a.paint)
        os.makedirs(root)
        progress(path=os.path.join(root, "progress.json"), stage="starting", quality=a.quality)
        return paint(a, root, src)
    for path in a.ref[:4]:
        with open(path, "rb") as f:
            REFS.append(f.read(8_000_000))
    os.makedirs(root)
    progress(path=os.path.join(root, "progress.json"), stage="starting", quality=a.quality)
    print("Quality: %s" % a.quality)
    Job(a, root).revise(old) if old else Job(a, root).run()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nStopped. Finished attempts are still in the project folder.")
