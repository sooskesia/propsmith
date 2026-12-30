"""Runs in its own process: gives a finished model worn paint, rust, wood grain and dirt, then bakes it all
into textures a game can use.

/work/in.blend     the finished model
/work/paint.json   {"size": 2048, "materials": {"blue_paint": {"kind": "painted_metal", "color": [r,g,b],
                    "rust": 0-1, "wear": 0-1, "dirt": 0-1}}}
"""
import json, math, os, sys, time, traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy
import numpy as np
from mathutils import Vector
import gpu_pick

WORK = os.environ.get("WORK", "/work")
OUT = os.path.join(WORK, "out")
os.makedirs(OUT, exist_ok=True)
report = {"ok": False}
KINDS = ("painted_metal", "bare_metal", "wood", "rubber", "plastic", "fabric", "concrete", "glass")


def say(stage):
    with open(os.path.join(OUT, "stage.txt"), "w") as f:
        f.write(stage)
    print(time.strftime("%T"), stage, flush=True)


class G:
    """A tiny calculator for shader nodes. Every method returns a node output (or takes a number instead)."""
    def __init__(self, mat):
        self.t, self.l = mat.node_tree, mat.node_tree.links

    def node(self, kind, ins=None, **props):
        n = self.t.nodes.new(kind)
        for k, v in props.items():
            setattr(n, k, v)
        for k, v in (ins or {}).items():
            self.set(n.inputs[k], v)
        return n

    def set(self, sock, v):
        if hasattr(v, "is_output"):
            self.l.new(v, sock)
        elif isinstance(v, (tuple, list)):
            sock.default_value = (*v, 1) if len(v) == 3 and sock.type == "RGBA" else v
        else:
            sock.default_value = v

    def m(self, op, a, b=0.0, c=None, clamp=False):
        n = self.node("ShaderNodeMath", {0: a, 1: b}, operation=op, use_clamp=clamp)
        if c is not None:
            self.set(n.inputs[2], c)
        return n.outputs[0]

    def add(self, *xs):
        out = xs[0]
        for x in xs[1:]:
            out = self.m("ADD", out, x)
        return out

    def mul(self, *xs):
        out = xs[0]
        for x in xs[1:]:
            out = self.m("MULTIPLY", out, x)
        return out

    def inv(self, a):
        return self.m("SUBTRACT", 1.0, a, clamp=True)

    def step(self, x, lo, hi):
        """0 below lo, 1 above hi, smooth in between."""
        n = self.node("ShaderNodeMapRange", interpolation_type="SMOOTHSTEP")
        for k, v in zip(("Value", "From Min", "From Max"), (x, lo, hi)):
            self.set(n.inputs[k], v)
        return n.outputs[0]

    def mix(self, f, a, b):
        n = self.node("ShaderNodeMix", data_type="RGBA")
        s = [i for i in n.inputs if i.enabled]
        for sock, v in zip(s, (f, a, b)):
            self.set(sock, v)
        return next(o for o in n.outputs if o.enabled)

    def lerp(self, f, a, b):
        n = self.node("ShaderNodeMix", data_type="FLOAT")
        s = [i for i in n.inputs if i.enabled]
        for sock, v in zip(s, (f, a, b)):
            self.set(sock, v)
        return next(o for o in n.outputs if o.enabled)

    def noise(self, pos, scale, detail=6, rough=0.6, stretch=(1, 1, 1), seed=0.0):
        v = self.node("ShaderNodeVectorMath", {0: pos, 1: stretch}, operation="MULTIPLY").outputs[0]
        v = self.node("ShaderNodeVectorMath", {0: v, 1: (seed, seed * 0.7, seed * 1.3)}, operation="ADD").outputs[0]
        n = self.node("ShaderNodeTexNoise", {"Vector": v, "Scale": scale, "Detail": detail, "Roughness": rough})
        return self.step(n.outputs[0], 0.25, 0.75)              # use the whole 0-1 range


def dark(c, k):
    return tuple(min(1.0, x * k) for x in c)


def recipe(g, kind, c, amount, dim, lo, hi, seed):
    """-> colour, roughness, metal, height (metres)"""
    rust, wear, dirt = amount
    geo = g.node("ShaderNodeNewGeometry")
    pos, nrm = geo.outputs["Position"], geo.outputs["Normal"]
    f = 1 / max(0.08, dim) ** 0.55                              # small things get finer patterns
    big, mid, fine = (g.noise(pos, s * f, seed=seed + s) for s in (3.2, 11, 60))
    r = min(0.008, max(0.0008, dim * 0.006))
    bev = g.node("ShaderNodeBevel", {"Radius": r}, samples=8).outputs[0]
    dot = g.node("ShaderNodeVectorMath", {0: bev, 1: nrm}, operation="DOT_PRODUCT").outputs["Value"]
    edge = g.step(g.m("SUBTRACT", 1.0, dot), 0.004, 0.09)
    ao = g.node("ShaderNodeAmbientOcclusion", {"Distance": dim * 0.09}, samples=16).outputs["AO"]
    cav = g.step(g.inv(ao), 0.12, 0.75)
    sep = g.node("ShaderNodeSeparateXYZ", {0: pos}).outputs
    low = g.inv(g.step(sep[2], lo, lo + (hi - lo) * 0.28))
    up = g.step(g.node("ShaderNodeSeparateXYZ", {0: nrm}).outputs[2], 0.2, 0.95)
    drip = g.noise(pos, 26 * f, detail=4, stretch=(1, 1, 0.07), seed=seed + 7)

    if kind in ("painted_metal", "bare_metal"):
        steel = (0.33, 0.33, 0.32)
        # rust: grows from patches, joints, worn edges and near the ground, and runs down in streaks
        grow = g.add(g.mul(big, 0.46), g.mul(mid, 0.26), g.mul(edge, 0.22), g.mul(cav, 0.26), g.mul(low, 0.20), g.mul(up, 0.05),
                     g.mul(g.m("SUBTRACT", drip, 0.5), 0.34), g.mul(g.m("SUBTRACT", fine, 0.5), 0.16))
        cutr = 1.10 - 0.84 * rust
        rusted = g.step(grow, cutr, cutr + 0.07) if rust > 0.01 else 0.0
        stain = g.step(grow, cutr - 0.20, cutr + 0.05) if rust > 0.01 else 0.0
        rc = g.mix(g.step(g.add(g.mul(mid, 0.55), g.mul(fine, 0.45)), 0.25, 0.8), (0.052, 0.017, 0.008), (0.21, 0.066, 0.019))
        rc = g.mix(g.mul(g.step(fine, 0.72, 0.95), 0.6), rc, (0.34, 0.135, 0.042))
        if kind == "painted_metal":
            chip = g.add(g.mul(edge, 0.62), g.mul(mid, 0.44), g.mul(fine, 0.32), g.mul(big, 0.20))
            cutw = 1.34 - 0.80 * wear
            chipped = g.step(chip, cutw, cutw + 0.05) if wear > 0.01 else 0.0
            tone = g.mix(big, dark(c, 0.80), dark(c, 1.14))
            sun = tuple(x * 0.72 + 0.28 * (sum(c) / 3 + 0.12) for x in c)          # bleached by weather
            tone = g.mix(g.mul(g.add(g.mul(up, 0.5), g.mul(mid, 0.5)), 0.25 + 0.5 * wear), tone, sun)
            tone = g.mix(g.mul(stain, 0.55), tone, (0.15, 0.062, 0.025))
            col = g.mix(chipped, tone, steel)
            rough = g.lerp(chipped, g.add(0.36 + 0.2 * wear, g.mul(mid, 0.16)), g.add(0.32, g.mul(fine, 0.2)))
            metal = chipped
            height = g.mul(g.inv(chipped) if wear > 0.01 else 1.0, 0.00035)
        else:
            col = g.mix(mid, dark(c, 0.78), dark(c, 1.08))
            scratch = g.step(g.noise(pos, 90 * f, detail=2, stretch=(0.06, 1, 1), seed=seed + 3), 0.8, 0.95)
            col = g.mix(g.mul(scratch, wear), col, dark(c, 1.5))
            rough = g.add(0.28 + 0.22 * wear, g.mul(mid, 0.2))
            metal, height = 1.0, 0.0
        col = g.mix(rusted, col, rc)
        rough = g.lerp(rusted, rough, g.add(0.80, g.mul(fine, 0.18)))
        metal = g.mul(metal, g.inv(rusted)) if rust > 0.01 else metal
        height = g.add(height, g.mul(rusted, g.add(g.mul(fine, 0.0007), g.mul(mid, 0.0006))))
    elif kind == "wood":
        # the grain runs along the longest side of each piece
        a = g.node("ShaderNodeAttribute", attribute_type="OBJECT", attribute_name="grain").outputs["Vector"]
        v = g.node("ShaderNodeVectorMath", {0: pos, 1: a}, operation="MULTIPLY").outputs[0]
        who = g.node("ShaderNodeObjectInfo").outputs["Random"]
        v = g.node("ShaderNodeVectorMath", {0: v, 1: g.node("ShaderNodeCombineXYZ", {0: g.mul(who, 37), 1: g.mul(who, 91), 2: g.mul(who, 53)}).outputs[0]}, operation="ADD").outputs[0]
        ring, fibre = g.noise(v, 26, detail=5, seed=seed), g.noise(v, 190, detail=4, seed=seed + 5)
        crack = g.mul(g.step(g.noise(v, 60, detail=3, seed=seed + 9), 0.90, 0.99), wear)
        col = g.mix(ring, dark(c, 0.62), dark(c, 1.22))
        col = g.mix(g.mul(fibre, 0.35), col, dark(c, 0.55))
        col = g.mix(g.mul(who, 0.30), col, dark(c, 0.62))
        soft = g.noise(v, 14, detail=5, seed=seed + 2)
        gray = g.step(g.add(g.mul(up, 0.35), g.mul(edge, 0.5), g.mul(soft, 0.5), g.mul(big, 0.2)), 1.15 - wear, 1.75 - wear)
        col = g.mix(g.mul(gray, 0.75), col, (0.30, 0.275, 0.24))
        col = g.mix(crack, col, (0.022, 0.016, 0.011))
        rough, metal = g.add(0.70, g.mul(fibre, 0.2)), 0.0
        height = g.add(g.mul(fibre, 0.0004), g.mul(ring, 0.0004), g.mul(crack, -0.0016))
    elif kind == "fabric":
        w = [g.node("ShaderNodeTexWave", {"Vector": pos, "Scale": 130, "Distortion": 1.5}, bands_direction=d).outputs[1] for d in "XZ"]
        weave = g.m("MAXIMUM", *w)
        col = g.mix(weave, dark(c, 0.65), dark(c, 1.1))
        col = g.mix(g.mul(big, 0.4 * wear), col, dark(c, 0.6))
        rough, metal, height = 0.92, 0.0, g.mul(weave, 0.0004)
    elif kind == "concrete":
        pit = g.step(g.noise(pos, 45 * f, detail=3, seed=seed), 0.86, 0.97)
        col = g.mix(big, dark(c, 0.75), dark(c, 1.12))
        col = g.mix(g.mul(mid, 0.3), col, dark(c, 0.7))
        col = g.mix(pit, col, dark(c, 0.4))
        rough, metal, height = g.add(0.8, g.mul(fine, 0.15)), 0.0, g.add(g.mul(fine, 0.0006), g.mul(pit, -0.002))
    else:                                                       # rubber and plastic
        base = 0.62 if kind == "rubber" else 0.38
        col = g.mix(mid, dark(c, 0.85), dark(c, 1.1))
        pale = tuple(x * 0.6 + 0.4 * 0.32 for x in c)
        col = g.mix(g.mul(g.step(g.add(g.mul(edge, 0.7), g.mul(mid, 0.4), g.mul(fine, 0.2)), 1.05 - 0.6 * wear, 1.3 - 0.6 * wear), 0.7), col, pale)
        rough, metal, height = g.add(base + 0.2 * wear, g.mul(fine, 0.12)), 0.0, g.mul(fine, 0.00015)

    # dirt and dust settle in corners, on top and near the ground
    if dirt > 0.01:
        d = g.add(g.mul(cav, 0.62), g.mul(low, 0.62), g.mul(up, 0.16), g.mul(mid, 0.28), g.mul(g.m("SUBTRACT", drip, 0.5), 0.2))
        d = g.mul(g.step(d, 0.92 - 0.85 * dirt, 1.45 - 0.85 * dirt), 0.35 + 0.5 * dirt)
        col = g.mix(d, col, g.mix(fine, (0.070, 0.052, 0.034), (0.135, 0.108, 0.076)))
        rough, metal = g.lerp(d, rough, 0.95), g.mul(metal, g.inv(d))
    return col, rough, metal, height, bev


def unwrap(objs, size):
    for o in bpy.context.scene.objects:
        o.select_set(o in objs)
    bpy.context.view_layer.objects.active = objs[0]
    for o in objs:
        if o.data.users > 1:
            o.data = o.data.copy()
        while o.data.uv_layers:
            o.data.uv_layers.remove(o.data.uv_layers[0])
        o.data.uv_layers.new(name="UVMap")
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(60), island_margin=0, area_weight=0.6, scale_to_bounds=False)
    bpy.ops.uv.select_all(action="SELECT")
    bpy.ops.uv.average_islands_scale()
    bpy.ops.uv.pack_islands(rotate=True, margin_method="FRACTION", margin=4 / size)
    bpy.ops.object.mode_set(mode="OBJECT")


def bake(kind, img, mats, samples, wire):
    for m, g in mats:
        wire(m, g)
        n = m.node_tree.nodes["TARGET"]
        n.image = img
        m.node_tree.nodes.active = n
    s = bpy.context.scene
    s.cycles.samples = samples
    s.render.bake.margin, s.render.bake.margin_type = max(4, img.size[0] // 128), "EXTEND"
    bpy.ops.object.bake(type=kind, use_clear=True, **({"normal_space": "TANGENT"} if kind == "NORMAL" else {}))


try:
    say("getting ready")
    job = json.load(open(os.path.join(WORK, "paint.json")))
    size = int(job.get("size") or 2048)
    bpy.ops.wm.open_mainfile(filepath=os.path.join(WORK, "in.blend"), use_scripts=False)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    report["device"] = gpu_pick.use(scene)
    print("rendering on", report["device"], flush=True)
    objs = [o for o in scene.objects if o.type == "MESH" and len(o.data.polygons)]
    for o in list(scene.objects):
        if o not in objs:
            bpy.data.objects.remove(o)
    pts = [o.matrix_world @ v.co for o in objs for v in o.data.vertices]
    lo, hi = Vector([min(p[i] for p in pts) for i in range(3)]), Vector([max(p[i] for p in pts) for i in range(3)])
    dim = max(hi - lo)
    plain = bpy.data.materials.new("plain")
    for o in objs:
        if not o.data.materials:
            o.data.materials.append(plain)
        for s in o.material_slots:
            s.material = s.material or plain
        d = o.dimensions
        long = max(range(3), key=lambda i: d[i])
        o["grain"] = [0.045 if i == long else 1.0 for i in range(3)]
    clear, used = [], []
    for m in {s.material for o in objs for s in o.material_slots}:
        want = (job.get("materials") or {}).get(m.name) or {}
        m.use_nodes = True
        b = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        old = [float(x) for x in b.inputs["Base Color"].default_value[:3]] if b else [0.4, 0.4, 0.4]
        met = float(b.inputs["Metallic"].default_value) if b else 0.0
        kind = want.get("kind") if want.get("kind") in KINDS else ("bare_metal" if met > 0.6 else "plastic")
        if kind == "glass":
            clear.append(m)
        else:
            used.append((m, kind, [max(0.0, min(1.0, float(x))) for x in (want.get("color") or old)[:3]],
                         [max(0.0, min(1.0, float(want.get(k, 0.4)))) for k in ("rust", "wear", "dirt")]))
    todo = [o for o in objs if any(s.material not in clear for s in o.material_slots)]
    if not todo:
        raise RuntimeError("there is nothing to paint: everything is glass")
    say("unfolding the surface")
    unwrap(todo, size)

    say("mixing the paint")
    mats = []
    for k, (m, kind, c, amount) in enumerate(sorted(used, key=lambda x: x[0].name)):
        m.node_tree.nodes.clear()
        g = G(m)
        g.out = g.node("ShaderNodeOutputMaterial").inputs[0]
        t = g.node("ShaderNodeTexImage")
        t.name = "TARGET"
        g.col, g.rough, g.metal, height, bev = recipe(g, kind, c, amount, dim, lo.z, hi.z, 3.1 + k * 5.7)
        g.emit = g.node("ShaderNodeEmission")
        g.bsdf = g.node("ShaderNodeBsdfPrincipled")
        g.set(g.bsdf.inputs["Normal"], g.node("ShaderNodeBump", {"Height": height, "Normal": bev, "Distance": 1.0, "Strength": 1.0}).outputs[0])
        ao = g.node("ShaderNodeAmbientOcclusion", {"Distance": dim * 0.25}, samples=16).outputs["AO"]
        g.orm = g.node("ShaderNodeCombineColor", {0: ao, 1: g.rough, 2: g.metal}).outputs[0]
        mats.append((m, g))
    for m in clear:                                             # glass keeps its look, but bake needs a target
        t = m.node_tree.nodes.new("ShaderNodeTexImage")
        t.name = "TARGET"
        t.image = bpy.data.images.new("unused", 8, 8)
        m.node_tree.nodes.active = t

    def emit(what):
        def wire(m, g):
            g.set(g.emit.inputs[0], getattr(g, what))
            g.set(g.out, g.emit.outputs[0])
        return wire

    bpy.context.scene.render.bake.use_selected_to_active = False
    imgs = {}
    for n, (name, kind, samples, wire, label) in enumerate((
            ("color", "EMIT", 32, emit("col"), "baking the colour"), ("orm", "EMIT", 48, emit("orm"), "baking roughness, metal and shadows"),
            ("normal", "NORMAL", 32, lambda m, g: g.set(g.out, g.bsdf.outputs[0]), "baking the bumps"))):
        say("%s (%d of 3)" % (label, n + 1))
        imgs[name] = bpy.data.images.new(name, size, size, alpha=False)
        imgs[name].colorspace_settings.name = "sRGB" if name == "color" else "Non-Color"
        bake(kind, imgs[name], mats, samples, wire)
        imgs[name].filepath_raw, imgs[name].file_format = os.path.join(OUT, name + ".png"), "PNG"
        imgs[name].save()

    say("putting the textures on")
    final = bpy.data.materials.new("painted")
    final.use_nodes = True
    final.node_tree.nodes.clear()
    g = G(final)
    b = g.node("ShaderNodeBsdfPrincipled")
    g.set(g.node("ShaderNodeOutputMaterial").inputs[0], b.outputs[0])
    tex = {k: g.node("ShaderNodeTexImage", image=v).outputs[0] for k, v in imgs.items()}
    s = g.node("ShaderNodeSeparateColor", {0: tex["orm"]}).outputs
    g.set(b.inputs["Base Color"], tex["color"])
    g.set(b.inputs["Roughness"], s[1])
    g.set(b.inputs["Metallic"], s[2])
    g.set(b.inputs["Normal"], g.node("ShaderNodeNormalMap", {"Color": tex["normal"]}).outputs[0])
    group = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
    group.interface.new_socket("Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
    gn = g.node("ShaderNodeGroup", node_tree=group)
    g.set(gn.inputs[0], s[0])
    for o in todo:
        for slot in o.material_slots:
            if slot.material not in clear:
                slot.material = final
        if all(x.material == final for x in o.material_slots) and len(o.data.materials) > 1:
            o.data.polygons.foreach_set("material_index", np.zeros(len(o.data.polygons), dtype=np.int32))
            while len(o.data.materials) > 1:
                o.data.materials.pop()
    for m in clear:
        m.node_tree.nodes.remove(m.node_tree.nodes["TARGET"])
    bpy.ops.export_scene.gltf(filepath=os.path.join(OUT, "model.glb"), export_format="GLB", export_apply=True,
                              export_image_format="JPEG", export_image_quality=90, export_tangents=False)
    for i in imgs.values():
        i.pack()
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "model.blend"))

    say("taking pictures")
    import studio
    cam = studio.setup(scene)
    studio.shoot(cam, (lo, hi), studio.VIEWS, OUT)
    tris = 0
    for o in objs:
        o.data.calc_loop_triangles()
        tris += len(o.data.loop_triangles)
    report.update(ok=True, size_m=[round(x, 4) for x in hi - lo], triangles=tris, parts=[o.name for o in objs], texture=size)
except BaseException:
    report["error"] = traceback.format_exc()[-3000:]
with open(os.path.join(OUT, "report.json"), "w") as f:
    json.dump(report, f, indent=2)
print(json.dumps(report, indent=2))
sys.stdout.flush()
os._exit(0 if report["ok"] else 1)
