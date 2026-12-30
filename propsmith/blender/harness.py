"""Runs in its own process: builds the model part by part, then measures, renders and exports it.

/work/parts/01_name.py, 02_name.py ...  one script per part, run in order in the same scene
/work/job.json                          {"focus": "name"} = the part being worked on (gets close-ups)
/work/build.py                          used instead when there is no parts folder
"""
import json, math, os, re, sys, traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy                      # must come before bmesh
import bmesh
import shapes
import gpu_pick
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import guard
from mathutils import Vector
from mathutils.bvhtree import BVHTree

WORK = os.environ.get("WORK", "/work")
OUT = os.path.join(WORK, "out")
os.makedirs(OUT, exist_ok=True)
report = {"ok": False}


def finish():
    with open(os.path.join(OUT, "report.json"), "w") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))
    sys.stdout.flush()
    os._exit(0 if report["ok"] else 1)


def tidy(o):
    """Turn curves and modifiers into plain mesh, close open ends, and point the normals outwards."""
    bpy.context.view_layer.update()
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = bpy.data.meshes.new_from_object(ev)
    if o.type == "MESH":
        o.modifiers.clear()
        o.data = me
    else:
        new = bpy.data.objects.new(o.name, me)
        new.matrix_world = o.matrix_world.copy()
        bpy.context.scene.collection.objects.link(new)
        name = o.name
        bpy.data.objects.remove(o)
        new.name = name
        o = new
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")
    holes = [e for e in bm.edges if len(e.link_faces) == 1]
    if holes:
        bmesh.ops.holes_fill(bm, edges=holes, sides=0)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bad = sum(1 for e in bm.edges if len(e.link_faces) != 2)
    bm.free()
    return o, bad


def world(o):
    """-> (points, triangles, tree) of a finished object in world space."""
    me = o.data
    me.calc_loop_triangles()
    pts = [o.matrix_world @ v.co for v in me.vertices]
    tri = [tuple(t.vertices) for t in me.loop_triangles]
    return pts, tri, BVHTree.FromPolygons(pts, tri) if tri else None


def bounds(points):
    return [[f(p[i] for p in points) for i in range(3)] for f in (min, max)]


def touching(a, b, gap=0.003):
    """Do the real surfaces touch? (not only the boxes around them)"""
    (pa, _, ta, ba), (pb, _, tb, bb) = a, b
    if not all(ba[0][i] <= bb[1][i] + gap and bb[0][i] <= ba[1][i] + gap for i in range(3)):
        return False
    if ta.overlap(tb):
        return True
    for pts, tree in ((pa, tb), (pb, ta)):
        for p in pts[::max(1, len(pts) // 1500)]:
            if tree.find_nearest(p, gap)[0] is not None:
                return True
    return False


def floating(geo):
    left, groups = set(geo), []
    while left:
        todo, group = [left.pop()], []
        while todo:
            a = todo.pop()
            group.append(a)
            near = [b for b in left if touching(geo[a], geo[b])]
            left.difference_update(near)
            todo += near
        groups.append(group)
    groups.sort(key=lambda g: -sum(len(geo[n][1]) for n in g))
    return sorted(n for g in groups[1:] for n in g)


def studio(scene, radius):
    w = bpy.data.worlds.new("studio")
    scene.world = w
    w.use_nodes = True
    bg = next((n for n in w.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg:
        bg.inputs[0].default_value = (0.8, 0.85, 0.9, 1)
        bg.inputs[1].default_value = 0.6
    sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
    sun.data.energy, sun.data.angle, sun.rotation_euler = 3, 0.1, (math.radians(45), 0, math.radians(35))
    scene.collection.objects.link(sun)
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam.data.angle = math.radians(35)
    scene.render.engine = "CYCLES"
    report["device"] = gpu_pick.use(scene)
    scene.cycles.samples = 48
    scene.cycles.use_denoising = False
    scene.view_settings.view_transform = "Standard"
    scene.render.resolution_x = scene.render.resolution_y = 768
    return cam


VIEWS = {"front": (0, -1, 0), "side": (1, 0, 0), "top": (0, -0.001, 1), "corner": (1, -1.3, 0.8)}


def shoot(cam, box, names, prefix=""):
    lo, hi = Vector(box[0]), Vector(box[1])
    center, radius = (lo + hi) / 2, max((hi - lo).length / 2, 0.01)
    cam.data.clip_start, cam.data.clip_end = radius / 100, radius * 1000
    dist = radius / math.sin(math.radians(17.5)) * 1.1
    for name, d in names.items():
        d = Vector(d).normalized()
        cam.location = center + d * dist
        cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
        bpy.context.scene.render.filepath = os.path.join(OUT, prefix + name + ".png")
        bpy.ops.render.render(write_still=True)


def run(path, part):
    """Run one part's script and return the finished objects it added."""
    scene = bpy.context.scene
    before = set(scene.objects)
    known = {o.name: (o.matrix_world.copy(), len(o.data.vertices)) for o in before}
    src = open(path, encoding="utf-8").read()
    guard.check(src, os.path.basename(path))
    exec(compile(src, os.path.basename(path), "exec"), {"__name__": "__main__", "__builtins__": guard.builtins(), "bpy": bpy, "math": math, **shapes.HELPERS})
    bpy.context.view_layer.update()
    names = {o.name for o in scene.objects}
    for n, (m, count) in known.items():
        o = scene.objects.get(n)
        if o is None or n not in names or len(o.data.vertices) != count or \
                max(abs(o.matrix_world[i][j] - m[i][j]) for i in range(4) for j in range(4)) > 1e-5:
            raise RuntimeError("This script changed or deleted %r, which belongs to another part. Only add new objects." % n)
    new = [o for o in scene.objects if o not in before]
    made, bad = [], {}
    for o in new:
        if o.type in ("MESH", "CURVE", "SURFACE", "FONT", "META"):
            world_m = o.matrix_world.copy()
            o.parent = None
            o.matrix_world = world_m
            o, holes = tidy(o)
            if part and not o.name.lower().startswith(part):
                o.name = part + "_" + o.name
            if len(o.data.polygons):
                made.append(o)
                if holes:
                    bad[o.name] = holes
                continue
        bpy.data.objects.remove(o)
    if not made:
        raise RuntimeError("the script made no solid objects")
    return made, bad


try:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    folder = os.path.join(WORK, "parts")
    if os.path.isdir(folder):
        scripts = [(os.path.join(folder, f), re.sub(r"^\d+_|\.py$", "", f)) for f in sorted(os.listdir(folder)) if f.endswith(".py")]
    else:
        scripts = [(os.path.join(WORK, "build.py"), "")]
    focus = None
    if os.path.exists(os.path.join(WORK, "job.json")):
        focus = json.load(open(os.path.join(WORK, "job.json"))).get("focus")
    geo, parts, open_edges, pts = {}, {}, {}, []
    for path, part in scripts:
        report["part"] = part
        made, bad = run(path, part)
        open_edges.update(bad)
        bpy.context.view_layer.update()
        mine, tris = [], 0
        for o in made:
            p, t, tree = world(o)
            geo[o.name] = (p, t, tree, bounds(p))
            mine += p
            tris += len(t)
        pts += mine
        parts[part or "model"] = {"box": [[round(v, 4) for v in c] for c in bounds(mine)], "triangles": tris,
                                  "objects": [o.name for o in made]}
    report.pop("part", None)
    lo, hi = bounds(pts)
    names = list(geo)
    report.update(size_m=[round(b - a, 4) for a, b in zip(lo, hi)], box=[[round(v, 4) for v in c] for c in (lo, hi)],
                  triangles=sum(p["triangles"] for p in parts.values()), parts=names, by_part=parts,
                  lowest_z=round(lo[2], 4), center_xy=[round((lo[i] + hi[i]) / 2, 4) for i in (0, 1)],
                  floating_parts=floating(geo)[:20], open_edges=dict(list(open_edges.items())[:20]))

    bpy.ops.export_scene.gltf(filepath=os.path.join(OUT, "model.glb"), export_format="GLB", export_apply=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "model.blend"))

    # Renders: the camera and lights are added after saving, so they never end up in the model.
    cam = studio(bpy.context.scene, 1)
    shoot(cam, (lo, hi), VIEWS)
    if focus in parts:
        # close-ups of one piece of the part (all of it, if the part is one piece or pieces side by side)
        objs = parts[focus]["objects"]
        b = parts[focus]["box"]
        whole = max(b[1][i] - b[0][i] for i in range(3))
        near = [n for n in objs if touching(geo[objs[0]], geo[n], 0.01) or n == objs[0]]
        nb = bounds([Vector(c) for n in near for c in geo[n][3]])
        if len(near) < len(objs) and max(nb[1][i] - nb[0][i] for i in range(3)) < whole * 0.5:
            b = nb
        side = {i: 1 if (b[0][i] + b[1][i]) / 2 >= (lo[i] + hi[i]) / 2 else -1 for i in (0, 1)}
        front = -1 if abs((b[0][1] + b[1][1]) / 2 - (lo[1] + hi[1]) / 2) < 1e-3 else side[1]
        shoot(cam, b, {"front": (0, front, 0), "side": (side[0], 0, 0), "top": (0, -0.001, 1),
                       "corner": (side[0], 1.3 * front, 0.8)}, "part_")
    report["ok"] = True
except BaseException:
    report["error"] = traceback.format_exc()[-3000:]
finish()
