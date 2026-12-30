"""Lights, camera and the four standard pictures for painted models."""
import math, os
import bpy
from mathutils import Vector

VIEWS = {"front": (0, -1, 0), "side": (1, 0, 0), "top": (0, -0.001, 1), "corner": (1, -1.3, 0.8)}


def setup(scene):
    w = bpy.data.worlds.new("studio")
    scene.world = w
    w.use_nodes = True
    bg = next(n for n in w.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs[0].default_value, bg.inputs[1].default_value = (0.8, 0.85, 0.9, 1), 0.6
    sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
    sun.data.energy, sun.data.angle, sun.rotation_euler = 3, 0.1, (math.radians(45), 0, math.radians(35))
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    scene.collection.objects.link(sun)
    scene.collection.objects.link(cam)
    scene.camera, cam.data.angle = cam, math.radians(35)
    scene.cycles.samples, scene.cycles.use_denoising = 64, False
    scene.view_settings.view_transform = "Standard"
    scene.render.resolution_x = scene.render.resolution_y = 768
    return cam


def shoot(cam, box, views, out):
    lo, hi = Vector(box[0]), Vector(box[1])
    center, radius = (lo + hi) / 2, max((hi - lo).length / 2, 0.01)
    cam.data.clip_start, cam.data.clip_end = radius / 100, radius * 1000
    for name, d in views.items():
        d = Vector(d).normalized()
        cam.location = center + d * radius / math.sin(math.radians(17.5)) * 1.1
        cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
        bpy.context.scene.render.filepath = os.path.join(out, name + ".png")
        bpy.ops.render.render(write_still=True)
