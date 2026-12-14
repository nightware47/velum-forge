"""Headless Blender live 3D preview exporter for Velum Forge Mission Control.

Invoked inside Blender (`blender --background --python live_preview.py -- ...`)
to turn an active `.blend` or `build_*.py` script into a fast atomic binary `.glb`
plus structured live mesh/part metadata so the dashboard renders the model live
as the AI builds and refines it.

Build scripts may also call the injected global `velum_live_snapshot(label="")`
at milestone points during long builds to stream intermediate 3D snapshots live.
"""
from __future__ import annotations

import argparse
import builtins
import json
import os
import runpy
import sys
import time
import traceback
from pathlib import Path
from typing import Any


def _parse_args(argv: list[str]) -> argparse.Namespace:
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    parser = argparse.ArgumentParser(description="Velum Forge Live 3D GLB Preview Exporter")
    parser.add_argument("--asset-dir", required=True)
    parser.add_argument("--out-glb", required=True)
    parser.add_argument("--meta-json", required=True)
    parser.add_argument("--script", default="")
    parser.add_argument("--blend", default="")
    parser.add_argument("--history-dir", default="")
    return parser.parse_args(argv)


def _collect_scene_stats(bpy: Any) -> dict[str, Any]:
    """Compute world bounding box, total verts/tris, and per-part stats from current Blender scene."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    total_verts = 0
    total_tris = 0
    parts: list[dict[str, Any]] = []
    min_co = [float("inf"), float("inf"), float("inf")]
    max_co = [float("-inf"), float("-inf"), float("-inf")]
    has_bounds = False

    for obj in list(bpy.data.objects):
        if obj.type != "MESH" or obj.hide_viewport or obj.hide_render:
            continue
        try:
            eval_obj = obj.evaluated_get(depsgraph)
            mesh = eval_obj.to_mesh()
        except Exception:
            continue
        if mesh is None:
            continue
        try:
            mesh.calc_loop_triangles()
            v_cnt = len(mesh.vertices)
            t_cnt = len(mesh.loop_triangles)
            total_verts += v_cnt
            total_tris += t_cnt
            mat_name = ""
            if obj.material_slots and obj.material_slots[0].material:
                mat_name = obj.material_slots[0].material.name
            parts.append(
                {
                    "name": obj.name,
                    "verts": v_cnt,
                    "tris": t_cnt,
                    "material": mat_name,
                }
            )
            mw = eval_obj.matrix_world
            for corner in eval_obj.bound_box:
                wco = mw @ _vec3(bpy, corner)
                has_bounds = True
                for i in range(3):
                    if wco[i] < min_co[i]:
                        min_co[i] = float(wco[i])
                    if wco[i] > max_co[i]:
                        max_co[i] = float(wco[i])
        finally:
            try:
                eval_obj.to_mesh_clear()
            except Exception:
                pass

    parts.sort(key=lambda p: (-int(p["tris"]), str(p["name"]).lower()))
    if has_bounds:
        dims_m = [round(max(0.0, max_co[i] - min_co[i]), 4) for i in range(3)]
        dims_studs = [round(v * 3.5714, 2) for v in dims_m]
    else:
        dims_m = None
        dims_studs = None

    return {
        "total_verts": total_verts,
        "total_tris": total_tris,
        "object_count": len(parts),
        "parts": parts[:60],
        "dimensions_m": dims_m,
        "dimensions_studs": dims_studs,
    }


def _vec3(bpy: Any, xyz: Any) -> Any:
    from mathutils import Vector

    return Vector((xyz[0], xyz[1], xyz[2]))


def _export_atomic_glb(
    bpy: Any,
    out_glb: Path,
    meta_json: Path,
    *,
    source_file: str,
    stage_label: str,
    started_at: float,
    history_dir: Path | None = None,
) -> dict[str, Any]:
    """Export current Blender scene atomically to `out_glb` and write live metadata JSON."""
    out_glb.parent.mkdir(parents=True, exist_ok=True)
    meta_json.parent.mkdir(parents=True, exist_ok=True)

    # Ensure Object mode before exporting so evaluated modifiers & mesh data are valid
    try:
        if bpy.context.active_object and bpy.context.active_object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
    except Exception:
        pass

    stats = _collect_scene_stats(bpy)
    if stats["object_count"] == 0:
        return {"ok": False, "error": "Scene contains no visible mesh objects to preview.", **stats}

    tmp_glb = out_glb.with_suffix(".tmp.glb")
    if tmp_glb.exists():
        try:
            tmp_glb.unlink()
        except OSError:
            pass

    # Export binary GLB with Blender 3.6/4.x/5.x compatible arguments
    export_ok = False
    last_err = ""
    for kwargs in (
        {
            "filepath": str(tmp_glb),
            "export_format": "GLB",
            "use_visible": True,
            "export_apply": True,
            "export_normals": True,
            "export_materials": "EXPORT",
            "export_cameras": False,
            "export_lights": False,
        },
        {
            "filepath": str(tmp_glb),
            "export_format": "GLB",
            "export_apply": True,
        },
        {
            "filepath": str(tmp_glb),
            "export_format": "GLB",
        },
    ):
        try:
            bpy.ops.export_scene.gltf(**kwargs)
            if tmp_glb.is_file() and tmp_glb.stat().st_size > 12:
                export_ok = True
                break
        except Exception as exc:
            last_err = str(exc)

    if not export_ok:
        return {"ok": False, "error": f"Blender GLB export failed: {last_err}", **stats}

    os.replace(tmp_glb, out_glb)
    now = time.time()

    rev_num = 1
    history_entries: list[dict[str, Any]] = []
    if meta_json.is_file():
        try:
            prev_meta = json.loads(meta_json.read_text(encoding="utf-8", errors="replace"))
            rev_num = int(prev_meta.get("revision") or 0) + 1
            history_entries = list(prev_meta.get("history") or [])
        except Exception:
            pass

    rev_file: str | None = None
    if history_dir is not None:
        try:
            import shutil

            history_dir.mkdir(parents=True, exist_ok=True)
            rev_path = history_dir / f"rev_{rev_num:03d}.glb"
            shutil.copy2(out_glb, rev_path)
            rev_file = str(rev_path.resolve())
            history_entries.append(
                {
                    "revision": rev_num,
                    "path": rev_file,
                    "tris": stats["total_tris"],
                    "verts": stats["total_verts"],
                    "parts": stats["object_count"],
                    "label": stage_label,
                    "ts": now,
                }
            )
            # Keep last 12 snapshots on disk to bound storage
            if len(history_entries) > 12:
                stale = history_entries[:-12]
                history_entries = history_entries[-12:]
                for old in stale:
                    try:
                        p_old = Path(str(old.get("path") or ""))
                        if p_old.is_file():
                            p_old.unlink()
                    except OSError:
                        pass
        except Exception:
            pass

    meta = {
        "ok": True,
        "revision": rev_num,
        "model_path": str(out_glb.resolve()),
        "source_file": source_file,
        "stage_label": stage_label,
        "build_ms": int((now - started_at) * 1000),
        "updated_at": now,
        "error": "",
        "history": history_entries,
        **stats,
    }
    tmp_meta = meta_json.with_suffix(".tmp.json")
    tmp_meta.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    os.replace(tmp_meta, meta_json)
    return meta


def main(argv: list[str]) -> int:
    args = _parse_args(argv)
    import bpy  # type: ignore

    started_at = time.time()
    asset_dir = Path(args.asset_dir).resolve()
    out_glb = Path(args.out_glb).resolve()
    meta_json = Path(args.meta_json).resolve()
    history_dir = Path(args.history_dir).resolve() if args.history_dir else (out_glb.parent / "history")

    script_path = Path(args.script).resolve() if args.script else None
    blend_path = Path(args.blend).resolve() if args.blend else None

    # Allow build scripts to stream intermediate live snapshots mid-build
    snapshot_counter = [0]

    def _velum_live_snapshot(label: str = "") -> dict[str, Any]:
        snapshot_counter[0] += 1
        lbl = label.strip() or f"checkpoint {snapshot_counter[0]}"
        return _export_atomic_glb(
            bpy,
            out_glb,
            meta_json,
            source_file=str(script_path or blend_path or asset_dir),
            stage_label=lbl,
            started_at=started_at,
            history_dir=history_dir,
        )

    setattr(builtins, "velum_live_snapshot", _velum_live_snapshot)

    try:
        if script_path and script_path.is_file():
            # Reset to clean factory empty scene before executing build script
            bpy.ops.wm.read_factory_settings(use_empty=True)

            # Intercept save_as_mainfile so multi-stage scripts that save .blend stream live!
            orig_save_as = bpy.ops.wm.save_as_mainfile

            class _WrappedSaveAs:
                def __call__(self, *s_args: Any, **s_kwargs: Any) -> Any:
                    res = orig_save_as(*s_args, **s_kwargs)
                    try:
                        _velum_live_snapshot("blend saved")
                    except Exception:
                        pass
                    return res

                def __getattr__(self, name: str) -> Any:
                    return getattr(orig_save_as, name)

            try:
                bpy.ops.wm.save_as_mainfile = _WrappedSaveAs()  # type: ignore
            except Exception:
                pass

            if str(asset_dir) not in sys.path:
                sys.path.insert(0, str(asset_dir))
            prev_cwd = os.getcwd()
            os.chdir(str(asset_dir))
            try:
                runpy.run_path(str(script_path), run_name="__main__")
            finally:
                os.chdir(prev_cwd)

            res = _export_atomic_glb(
                bpy,
                out_glb,
                meta_json,
                source_file=str(script_path),
                stage_label=script_path.name,
                started_at=started_at,
                history_dir=history_dir,
            )
            print(json.dumps(res))
            return 0 if res.get("ok") else 1

        if blend_path and blend_path.is_file():
            bpy.ops.wm.open_mainfile(filepath=str(blend_path))
            res = _export_atomic_glb(
                bpy,
                out_glb,
                meta_json,
                source_file=str(blend_path),
                stage_label=blend_path.name,
                started_at=started_at,
                history_dir=history_dir,
            )
            print(json.dumps(res))
            return 0 if res.get("ok") else 1

        err_payload = {"ok": False, "error": "Neither --script nor --blend exists for live preview."}
        print(json.dumps(err_payload))
        return 1
    except Exception:
        tb = traceback.format_exc()
        err_meta = {
            "ok": False,
            "error": tb[-1600:],
            "source_file": str(script_path or blend_path or asset_dir),
            "updated_at": time.time(),
            "build_ms": int((time.time() - started_at) * 1000),
        }
        try:
            meta_json.parent.mkdir(parents=True, exist_ok=True)
            meta_json.write_text(json.dumps(err_meta, indent=2), encoding="utf-8")
        except Exception:
            pass
        print(json.dumps(err_meta), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
