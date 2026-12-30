"""Building blocks the brain can use. Every one makes a closed solid with its normals facing out.

All sizes are metres, all positions are world coordinates, colours are (r, g, b) from 0 to 1.
"""
import math

import bpy                      # must come before bmesh
import bmesh
from mathutils import Matrix, Vector


def mat(name, color, rough=0.7, metal=0.0):
    m = bpy.data.materials.get(name)
    if m is None:
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        b = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        b.inputs["Base Color"].default_value = (*[max(0.0, min(1.0, float(c))) for c in color[:3]], 1)
        b.inputs["Roughness"].default_value = float(rough)
        b.inputs["Metallic"].default_value = float(metal)
        m.diffuse_color = (*color[:3], 1)
    return m


def _make(name, bm, material, smooth=False):
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    if bm.calc_volume(signed=True) < 0:
        bmesh.ops.reverse_faces(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    if smooth:
        me.shade_smooth()
        if hasattr(me, "set_sharp_from_angle"):
            me.set_sharp_from_angle(angle=math.radians(40))
    o = bpy.data.objects.new(name, me)
    if material:
        me.materials.append(material)
    bpy.context.scene.collection.objects.link(o)
    return o


def _pivot(o, at):
    """Move the object's origin without moving the object."""
    at = Vector(at)
    o.data.transform(Matrix.Translation(-at))
    o.location = at
    return o


def _bevel(bm, width, segments):
    if width > 0:
        edges = [e for e in bm.edges if len(e.link_faces) == 2 and e.calc_face_angle(0) > math.radians(30)]
        bmesh.ops.bevel(bm, geom=edges, offset=width, segments=segments, affect="EDGES", clamp_overlap=True)


def box(name, lo, hi, material=None, bevel=0.002, segments=1):
    """A block from corner lo=(x,y,z) to corner hi=(x,y,z)."""
    lo, hi = Vector([min(a, b) for a, b in zip(lo, hi)]), Vector([max(a, b) for a, b in zip(lo, hi)])
    size = hi - lo
    if min(size) <= 0:
        raise ValueError("box %r has no thickness: lo=%s hi=%s" % (name, tuple(lo), tuple(hi)))
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1, matrix=Matrix.Diagonal((*size, 1)))
    _bevel(bm, min(bevel, min(size) * 0.45), segments)
    o = _make(name, bm, material)
    o.location = (lo + hi) / 2
    return o


def cyl(name, start, end, radius, material=None, sides=24, bevel=0.0, radius_end=None):
    """A solid cylinder (or cone, with radius_end) from point start to point end."""
    a, b = Vector(start), Vector(end)
    d = b - a
    if d.length <= 0 or radius <= 0:
        raise ValueError("cyl %r needs two different points and a radius above 0" % name)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=sides, radius1=radius,
                          radius2=radius if radius_end is None else max(radius_end, 1e-5), depth=d.length)
    if bevel > 0:
        rims = [e for e in bm.edges if any(len(f.verts) > 4 for f in e.link_faces)]
        bmesh.ops.bevel(bm, geom=rims, offset=min(bevel, radius * 0.45, d.length * 0.45), segments=1, affect="EDGES")
    bm.transform(d.to_track_quat("Z", "Y").to_matrix().to_4x4())
    o = _make(name, bm, material, True)
    o.location = (a + b) / 2
    return o


def _curve(points, steps):
    """A smooth line through all the points (Catmull-Rom)."""
    p = [Vector(q) for q in points]
    if len(p) < 3 or steps <= 1:
        return p
    ext, out = [p[0] * 2 - p[1]] + p + [p[-1] * 2 - p[-2]], []
    for i in range(1, len(ext) - 2):
        a, b, c, d = ext[i - 1:i + 3]
        for k in range(steps):
            t = k / steps
            out.append(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3))
    return out + [p[-1]]


def tube(name, points, radius, material=None, sides=10, smooth_steps=6, strands=0):
    """A round bar, pipe, cable or rope that follows the points, with closed ends. points: 2 or more (x,y,z).
    smooth_steps=1 keeps sharp corners. strands=3 twists it like rope."""
    path = _curve(points, smooth_steps)
    clean = [path[0]]
    for q in path[1:]:
        if (q - clean[-1]).length > 1e-6:
            clean.append(q)
    if len(clean) < 2:
        raise ValueError("tube %r needs at least two different points" % name)
    if strands:                                      # enough rings to show the twist
        step, dense = radius * 0.7, [clean[0]]
        for a, b in zip(clean, clean[1:]):
            n = max(1, min(40, round((b - a).length / step)))
            dense += [a.lerp(b, (k + 1) / n) for k in range(n)]
        clean, sides = dense, strands * 6
    tang = []
    for i in range(len(clean)):
        t = (clean[min(i + 1, len(clean) - 1)] - clean[max(i - 1, 0)])
        tang.append(t.normalized() if t.length > 1e-9 else Vector((0, 0, 1)))
    up = tang[0].orthogonal().normalized()
    bm, rings, along = bmesh.new(), [], 0.0
    for i, (c, t) in enumerate(zip(clean, tang)):
        if i:
            up = (up - t * up.dot(t))
            up = up.normalized() if up.length > 1e-6 else t.orthogonal().normalized()
            along += (c - clean[i - 1]).length
        side, ring = t.cross(up), []
        for k in range(sides):
            ang = 2 * math.pi * k / sides
            r = radius
            if strands:
                r *= 0.74 + 0.26 * abs(math.cos((strands * ang - along / (radius * 2.6) * 2 * math.pi) / 2)) ** 0.8
            ring.append(bm.verts.new(c + (up * math.cos(ang) + side * math.sin(ang)) * r))
        rings.append(ring)
    for a, b in zip(rings, rings[1:]):
        for k in range(sides):
            bm.faces.new((a[k], a[(k + 1) % sides], b[(k + 1) % sides], b[k]))
    bm.faces.new(rings[0][::-1])
    bm.faces.new(rings[-1])
    o = _make(name, bm, material, True)
    return _pivot(o, clean[0])


def lathe(name, profile, center=(0, 0, 0), axis="Z", material=None, sides=32):
    """A turned shape: wheel, barrel, bottle, knob. profile: [(radius, height), ...] from one end to the other."""
    if len(profile) < 2:
        raise ValueError("lathe %r needs 2 or more (radius, height) pairs" % name)
    bm, rings = bmesh.new(), []
    for r, h in profile:
        if r < 1e-6:
            rings.append([bm.verts.new((0, 0, h))])
        else:
            rings.append([bm.verts.new((r * math.cos(2 * math.pi * k / sides), r * math.sin(2 * math.pi * k / sides), h))
                          for k in range(sides)])
    ends = profile[0] == profile[-1]                 # a closed loop makes a ring (tyre, washer)
    if ends:
        for v in rings.pop():
            bm.verts.remove(v)
    for a, b in zip(rings, rings[1:] + (rings[:1] if ends else [])):
        for k in range(sides):
            j = (k + 1) % sides
            f = [a[k % len(a)], a[j % len(a)], b[j % len(b)], b[k % len(b)]]
            f = [v for i, v in enumerate(f) if v not in f[:i]]
            if len(f) >= 3:
                bm.faces.new(f)
    if not ends:
        for ring in (rings[0], rings[-1]):
            if len(ring) > 1:
                bm.faces.new(ring)
    turn = {"X": Matrix.Rotation(math.radians(90), 4, "Y"), "Y": Matrix.Rotation(math.radians(-90), 4, "X"),
            "Z": Matrix.Identity(4)}[axis.upper()]
    bm.transform(turn)
    o = _make(name, bm, material, True)
    o.location = center
    return o


def extrude(name, outline, axis, start, end, material=None, bevel=0.0015, segments=1):
    """A flat outline pushed along an axis: L-brackets, plates, gussets, body panels.
    axis 'X': outline is [(y, z), ...]; 'Y': [(x, z), ...]; 'Z': [(x, y), ...]. start and end are along the axis."""
    place = {"X": lambda a, b, d: (d, a, b), "Y": lambda a, b, d: (a, d, b), "Z": lambda a, b, d: (a, b, d)}[axis.upper()]
    pts = [tuple(p) for p in outline]
    if pts[0] == pts[-1]:
        pts.pop()
    if len(pts) < 3 or start == end:
        raise ValueError("extrude %r needs 3 or more points and some depth" % name)
    bm = bmesh.new()
    a = [bm.verts.new(place(x, y, start)) for x, y in pts]
    b = [bm.verts.new(place(x, y, end)) for x, y in pts]
    bm.faces.new(a)
    bm.faces.new(b[::-1])
    for i in range(len(pts)):
        j = (i + 1) % len(pts)
        bm.faces.new((a[j], a[i], b[i], b[j]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    _bevel(bm, min(bevel, abs(end - start) * 0.45), segments)
    o = _make(name, bm, material)
    c = [sum(p[i] for p in pts) / len(pts) for i in (0, 1)]
    return _pivot(o, place(c[0], c[1], (start + end) / 2))


def cut(target, *cutters):
    """Remove the cutter objects' shape from target (holes, slots, wheel arches). The cutters are deleted."""
    for c in cutters:
        before = target.data
        m = target.modifiers.new("cut", "BOOLEAN")
        m.object, m.operation, m.solver = c, "DIFFERENCE", "EXACT"
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        new = bpy.data.meshes.new_from_object(target.evaluated_get(dg))
        target.modifiers.remove(m)
        if len(new.polygons) == 0:
            raise ValueError("cut removed everything from %r" % target.name)
        target.data = new
        bpy.data.meshes.remove(before)
        bpy.data.objects.remove(c)
    return target


def copy(obj, name, move=(0, 0, 0), mirror=None, turn=None, about=(0, 0, 0)):
    """A copy of obj, moved by move=(x,y,z). mirror='X' flips it across the plane x=0 ('Y': y=0).
    turn=('Z', 90) rotates it that many degrees around that axis through the point about."""
    bpy.context.view_layer.update()
    o = obj.copy()
    o.data = obj.data.copy()
    o.name = name
    m = obj.matrix_world.copy()
    if mirror:
        m = Matrix.Diagonal([-1 if a == mirror.upper() else 1 for a in "XYZ"] + [1]) @ m
    if turn:
        t = Matrix.Translation(Vector(about))
        m = t @ Matrix.Rotation(math.radians(turn[1]), 4, turn[0].upper()) @ t.inverted() @ m
    m = Matrix.Translation(Vector(move)) @ m
    at = m.to_translation()
    o.data.transform(Matrix.Translation(-at) @ m)
    if m.determinant() < 0:
        o.data.flip_normals()
    o.matrix_world = Matrix.Translation(at)
    bpy.context.scene.collection.objects.link(o)
    return o


HELPERS = {f.__name__: f for f in (mat, box, cyl, tube, lathe, extrude, cut, copy)}
