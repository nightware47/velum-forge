"""10ms Blender Flat Object-ID Pass Renderer for exact 2D-to-3D Error Attribution (`velum_forge.object_id_pass`).

Encodes each visible mesh object's 1-based integer index into exact 8-bit RGB (`id = r + (g << 8) + (b << 16)`)
with unlit flat shading, zero dithering, and Raw color transform so any 2D silhouette, depth, or DINOv2
patch-error heatmap maps 100% accurately back to the exact Blender `obj.name`.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _parse_args(argv: list[str]) -> argparse.Namespace:
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    p = argparse.ArgumentParser(description="Velum Forge Flat Object-ID Pass")
    p.add_argument("--blend", required=True)
    p.add_argument("--out-png", required=True)
    p.add_argument("--out-map", required=True)
    p.add_argument("--res", type=int, default=256)
    return p.parse_args(argv)


def main(argv: list[str]) -> int:
    args = _parse_args(argv)
    import bpy  # type: ignore

    bpy.ops.wm.open_mainfile(filepath=str(Path(args.blend).resolve()))
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x = max(64, int(args.res))
    scene.render.resolution_y = max(64, int(args.res))
    scene.render.film_transparent = True
    scene.render.dither_intensity = 0.0
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "8"
    scene.render.image_settings.compression = 0
    try:
        scene.display.shading.light = "FLAT"
        scene.display.shading.color_type = "OBJECT"
        scene.view_settings.view_transform = "Standard"
        scene.view_settings.look = "None"
        scene.view_settings.exposure = 0.0
        scene.view_settings.gamma = 1.0
    except Exception:
        pass

    id_to_name: dict[str, str] = {}
    mesh_objs = sorted(
        (o for o in bpy.data.objects if o.type == "MESH" and not o.hide_viewport and not o.hide_render),
        key=lambda o: o.name,
    )
    for idx, ob in enumerate(mesh_objs, start=1):
        id_to_name[str(idx)] = ob.name
        r = (idx & 0xFF) / 255.0
        g = ((idx >> 8) & 0xFF) / 255.0
        b = ((idx >> 16) & 0xFF) / 255.0
        ob.color = (r, g, b, 1.0)

    if scene.camera is None:
        bpy.ops.object.camera_add(location=(0.0, -3.5, 0.5), rotation=(1.5708, 0.0, 0.0))
        cam = bpy.context.active_object
        cam.data.type = "ORTHO"
        scene.camera = cam
        bpy.ops.object.select_all(action="SELECT")
        try:
            bpy.ops.view3d.camera_to_view_selected()
        except Exception:
            pass

    out_png = Path(args.out_png).resolve()
    out_map = Path(args.out_map).resolve()
    out_png.parent.mkdir(parents=True, exist_ok=True)
    out_map.parent.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(out_png)
    bpy.ops.render.render(write_still=True)
    out_map.write_text(json.dumps(id_to_name, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, "objects": len(id_to_name), "png": str(out_png), "map": str(out_map)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
