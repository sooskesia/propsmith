"""Use the graphics card if Blender supports it here, otherwise the processor."""
import os
import bpy


def use(scene):
    if not os.environ.get("PROPSMITH_CPU"):
        try:
            p = bpy.context.preferences.addons["cycles"].preferences
            for kind in ("OPTIX", "CUDA", "METAL", "HIP", "ONEAPI"):
                try:
                    p.compute_device_type = kind
                    p.refresh_devices()
                except Exception:
                    continue
                cards = [d for d in p.devices if d.type == kind]
                if cards:
                    for d in p.devices:
                        d.use = d in cards
                    scene.cycles.device = "GPU"
                    return "%s (%s)" % (cards[0].name, kind)
        except Exception as e:
            print("no graphics card:", e, flush=True)
    scene.cycles.device = "CPU"
    return "processor"
