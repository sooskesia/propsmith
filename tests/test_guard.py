"""Run with: python tests/test_guard.py"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "propsmith"))
import guard

GOOD = ['''import bpy, math
from mathutils import Vector
L, W = 1.0, 0.6
def board(name, x):
    bpy.ops.mesh.primitive_cube_add(size=1, location=(x, 0, 0))
    o = bpy.context.object
    o.name = name
    o.scale = (L, W, 0.02)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    m = o.modifiers.new("bevel", "BEVEL")
    m.width = 0.003
    return o
for i in range(3): board("b%d" % i, i * 0.7)
print(f"made {3} boards", Vector((0, 0, 1)).length)''',
'''wood = mat("wood", (0.3, 0.2, 0.1), rough=0.8)
b = box("lid", (-0.5, -0.3, 0.4), (0.5, 0.3, 0.42), wood)
cut(b, cyl("hole", (0, 0, 0.3), (0, 0, 0.5), 0.02))
pts = sorted([(math.cos(a), math.sin(a)) for a in range(6)], key=lambda p: p[0])''',
'''import bmesh
me = bpy.data.meshes.new("m")
bm = bmesh.new()
v = [bm.verts.new(p) for p in ((0,0,0),(1,0,0),(0,1,0),(0,0,1))]
for f in ((0,2,1),(0,1,3),(1,2,3),(0,3,2)): bm.faces.new([v[i] for i in f])
bm.to_mesh(me); bm.free()
o = bpy.data.objects.new("o", me)
bpy.context.scene.collection.objects.link(o)
if __name__ == "__main__": pass''']
BAD = ['import os', 'import subprocess as s', 'from os import system', 'import bpy as b', 'from bpy import app', '__import__("os")', 'open("x")',
       'eval("1")', 'exec("1")', 'getattr(bpy, "app")', '().__class__.__bases__', 'x = bpy', 'y = [bpy]', 'f = lambda q: q\nf(bpy)', 'bpy.app.timers',
       'bpy.utils.register_class(1)', 'bpy.ops.wm.save_mainfile()', 'bpy.ops.wm.url_open(url="x")', 'o = bpy.ops', 'd = bpy.data', 'bpy.data.libraries.load("x")',
       'bpy.data.texts.new("x")', 'bpy.data.images.load("x")', 'bpy.context.preferences', 'bpy.context.blend_data', 'bpy.context.scene.render.filepath = "x"',
       'bpy.ops.object.bake(filepath="x")', 'bpy.ops.object.bake(**{"a": 1})', 'c = bpy.context', 'bpy.context.copy()["preferences"]', 'bpy.context.window', 'bpy.ops.object.bake_image()', 'bpy.context.object.driver_add("location")', 'box.__globals__', 'class A: pass',
       '(i for i in []).gi_frame', 'try:\n    1/0\nexcept Exception as e:\n    e.__traceback__', 'e = 1\ne.tb_frame', '"{0.__class__}".format(1)',
       'x = "_" + "_"\n"{0." .format_map({})', 'bpy.types.Operator', 'from bmesh import ops', 'import bmesh.ops', 'globals()', 'type(1)', '@print\ndef f(): pass',
       'math.__loader__', 'random.__dict__', 'random._os', 'import random\nrandom._os.system("x")', 'bpy = 1', 'del bpy', 'bpy.ops.object.volume_import(files=[])', 'bpy.ops.object.load_reference_image()']
bad = 0
for src in GOOD:
    try:
        guard.check(src)
    except Exception as e:
        bad += 1; print("SHOULD PASS:", e)
for src in BAD:
    try:
        guard.check(src); bad += 1; print("SHOULD BE REFUSED:", repr(src))
    except (guard.Refused, SyntaxError):
        pass
try:
    exec("import os", {"__builtins__": guard.builtins()}); bad += 1; print("import os got through at run time")
except ImportError:
    pass
print("%d checks, %d wrong" % (len(GOOD) + len(BAD) + 1, bad))
sys.exit(bool(bad))
