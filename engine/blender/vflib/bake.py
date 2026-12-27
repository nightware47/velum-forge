"""Hardware-Safe Cycles GPU (`OPTIX`/`CUDA`) 2K/4K PBR Texture Baker & Blender 5.2+ Helpers (`vflib.bake`).

Protects workstations against simultaneous GPU + all-core CPU power spikes by:
- Enabling STRICTLY GPU devices (`d.use = (d.type == dev_type)`) — NEVER Hybrid GPU + CPU!
- Enabling GPU denoising (`OPTIX` denoiser or `OPENIMAGEDENOISE` with `denoising_use_gpu = True`)
  so post-render denoising never fires an all-core AVX2 CPU spike on top of a hot GPU!
- Capping Blender CPU threads (`FIXED` <= 8 by default, configurable via `VELUM_BLENDER_THREADS`).
- Using safe tiled Cycles baking/rendering (`tile_size = 512`, `VELUM_CYCLES_TILE_SIZE`).
- Inserting a brief thermal/VRM cooldown pause (`VELUM_BAKE_COOLDOWN`, default 1.0s) between passes.
"""
from __future__ import annotations

import argparse
import ast
import gc
import json
import math
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Mapping, Sequence

try:
    import bmesh
    import bpy
except ImportError:  # Pure-Python import / unit test inspection outside Blender
    bmesh = None  # type: ignore[assignment]
    bpy = None  # type: ignore[assignment]

import numpy as np

if bpy is not None:
    from . import core, mats
else:
    core = None  # type: ignore[assignment]
    mats = None  # type: ignore[assignment]

_LAST_COOLDOWN_TS = 0.0


def _safe_thread_count(threads: int | None = None) -> int:
    if threads is not None and int(threads) > 0:
        return int(threads)
    for var in ("VELUM_BLENDER_THREADS", "VELUM_BAKE_THREADS"):
        env_t = os.environ.get(var, "").strip()
        if env_t.isdigit() and int(env_t) > 0:
            return int(env_t)
    cpus = os.cpu_count() or 8
    return min(8, max(2, cpus // 2))


def _safe_tile_size(tile_size: int | None = None) -> int:
    if tile_size is not None and int(tile_size) >= 64:
        return int(tile_size)
    for var in ("VELUM_CYCLES_TILE_SIZE", "VELUM_BAKE_TILE_SIZE"):
        env_ts = os.environ.get(var, "").strip()
        if env_ts.isdigit() and int(env_ts) >= 64:
            return int(env_ts)
    return 512


def _safe_cooldown_sec(seconds: float | None = None) -> float:
    if seconds is not None:
        return max(0.0, float(seconds))
    raw = os.environ.get("VELUM_BAKE_COOLDOWN", "1.0").strip()
    try:
        return max(0.0, float(raw))
    except ValueError:
        return 1.0


def thermal_cooldown(seconds: float | None = None, *, min_gap: float = 0.45) -> None:
    """Brief GC + cooldown pause between heavy Cycles GPU passes to avoid back-to-back PSU transient spikes."""
    global _LAST_COOLDOWN_TS
    sec = _safe_cooldown_sec(seconds)
    now = time.monotonic()
    if sec <= 0.0:
        gc.collect()
        return
    if (now - _LAST_COOLDOWN_TS) < min_gap:
        return
    gc.collect()
    time.sleep(sec)
    _LAST_COOLDOWN_TS = time.monotonic()


cooldown = thermal_cooldown


def configure_safe_threads(sc: bpy.types.Scene, threads: int | None = None) -> int:
    """Cap Blender CPU thread count (`FIXED`) so CPU denoising / BVH builds never spike all cores."""
    t = _safe_thread_count(threads)
    try:
        sc.render.threads_mode = "FIXED"
        sc.render.threads = t
    except Exception:
        pass
    return t


def configure_safe_denoising(sc: bpy.types.Scene, backend: str, use_denoising: bool = True) -> None:
    """Configure GPU-accelerated Cycles denoising so OIDN never triggers an all-core CPU AVX2 spike."""
    sc.cycles.use_denoising = bool(use_denoising)
    if not use_denoising:
        return

    b = (backend or "CPU").upper()
    if b != "CPU":
        try:
            sc.cycles.denoising_use_gpu = True
        except (TypeError, AttributeError):
            pass
    if b == "OPTIX":
        # Prefer pure RT-core OptiX denoiser; fall back to GPU OpenImageDenoise
        try:
            sc.cycles.denoiser = "OPTIX"
            return
        except (TypeError, AttributeError):
            pass

    try:
        sc.cycles.denoiser = "OPENIMAGEDENOISE"
    except (TypeError, AttributeError):
        pass

    if b != "CPU":
        try:
            sc.cycles.denoising_use_gpu = True
        except (TypeError, AttributeError):
            pass
    else:
        try:
            sc.cycles.denoising_use_gpu = False
        except (TypeError, AttributeError):
            pass


def enable_cycles_gpu(
    sc: bpy.types.Scene,
    *,
    device: str | None = None,
    threads: int | None = None,
    max_threads: int | None = None,
    tile_size: int | None = None,
    use_denoising: bool = True,
    allow_cpu_hybrid: bool = False,
) -> str:
    """Activate Cycles strictly on GPU-only (never Hybrid GPU+CPU) with safe GPU denoising, tiling & thread caps."""
    try:
        import addon_utils

        if "cycles" not in bpy.context.preferences.addons:
            addon_utils.enable("cycles", default_set=False, persistent=False)
    except Exception:
        pass

    sc.render.engine = "CYCLES"
    configure_safe_threads(sc, threads=threads if threads is not None else max_threads)

    ts = _safe_tile_size(tile_size)
    try:
        sc.cycles.use_auto_tile = True
        sc.cycles.tile_size = ts
    except (TypeError, AttributeError):
        pass

    raw_dev = device or os.environ.get("VELUM_CYCLES_DEVICE") or os.environ.get("VELUM_BAKE_DEVICE") or "auto"
    req = raw_dev.strip().lower()
    if req == "cpu":
        try:
            prefs = bpy.context.preferences.addons["cycles"].preferences
            prefs.get_devices()
            for d in prefs.devices:
                d.use = (d.type == "CPU")
        except Exception:
            pass
        sc.cycles.device = "CPU"
        configure_safe_denoising(sc, "CPU", use_denoising=use_denoising)
        return "CPU"

    if req in ("optix", "cuda", "hip", "oneapi", "metal"):
        order = (req.upper(),)
    else:
        order = ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL")

    chosen = "CPU"
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for dev_type in order:
            try:
                prefs.compute_device_type = dev_type
                prefs.get_devices()
                devs = [d for d in prefs.devices if d.type == dev_type]
                if devs:
                    # CRITICAL: STRICT GPU-ONLY unless allow_cpu_hybrid=True explicitly requested!
                    for d in prefs.devices:
                        d.use = (d.type == dev_type) or (allow_cpu_hybrid and d.type == "CPU")
                    sc.cycles.device = "GPU"
                    chosen = dev_type
                    break
            except Exception:
                continue
    except Exception:
        pass

    if chosen == "CPU":
        sc.cycles.device = "CPU"

    configure_safe_denoising(sc, chosen, use_denoising=use_denoising)
    return chosen


def lin_arr_to_srgb(arr: np.ndarray) -> np.ndarray:
    """Convert linear `[0, 1]` float buffer to sRGB before `Image.pixels.foreach_set` on 8-bit PNGs."""
    a = np.clip(arr, 0.0, 1.0)
    return np.where(a <= 0.0031308, a * 12.92, 1.055 * np.power(np.maximum(a, 1e-8), 1.0 / 2.4) - 0.055)


def mix_rgba(nt: bpy.types.NodeTree, fac, col_a, col_b) -> bpy.types.NodeSocket:
    """Blender 5.2-safe `ShaderNodeMix(data_type='RGBA')` binding explicit socket indices (0, 6, 7 -> out 2)."""
    mx = nt.nodes.new("ShaderNodeMix")
    mx.data_type = "RGBA"
    mx.clamp_factor = True
    if isinstance(fac, bpy.types.NodeSocket):
        nt.links.new(fac, mx.inputs[0])
    else:
        mx.inputs[0].default_value = float(fac)
    if isinstance(col_a, bpy.types.NodeSocket):
        nt.links.new(col_a, mx.inputs[6])
    else:
        mx.inputs[6].default_value = col_a
    if isinstance(col_b, bpy.types.NodeSocket):
        nt.links.new(col_b, mx.inputs[7])
    else:
        mx.inputs[7].default_value = col_b
    return mx.outputs[2]


def split_material_border_uv_islands(objs: list[bpy.types.Object], angle_deg: float = 58.0, margin: float = 0.006) -> None:
    """Split multi-material border edges prior to UV packing (then re-weld 3D verts) for zero-staircase stripes.

    Never alters vertex topology on skinned `ARMATURE` meshes so bone vertex-group weights stay 100% intact.
    """
    import math

    core.ensure_object_mode()
    for ob in objs:
        if is_skinned_mesh(ob):
            continue
        bm = bmesh.new()
        bm.from_mesh(ob.data)
        border_edges = [e for e in bm.edges if len({f.material_index for f in e.link_faces}) > 1]
        if border_edges:
            bmesh.ops.split_edges(bm, edges=border_edges)
        bm.to_mesh(ob.data)
        bm.free()

    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(angle_deg), island_margin=margin, scale_to_bounds=False)
    bpy.ops.uv.pack_islands(rotate=True, scale=True, margin=margin)
    bpy.ops.uv.seams_from_islands()
    bpy.ops.object.mode_set(mode="OBJECT")
    for o in objs:
        o.select_set(False)

    for ob in objs:
        if is_skinned_mesh(ob):
            uv_layer = ob.data.uv_layers.get("UVMap") or ob.data.uv_layers.active
            if uv_layer is not None:
                for loop_uv in uv_layer.data:
                    loop_uv.uv.x = max(0.001, min(0.999, loop_uv.uv.x))
                    loop_uv.uv.y = max(0.001, min(0.999, loop_uv.uv.y))
            ob.data.update()
            continue
        bm_w = bmesh.new()
        bm_w.from_mesh(ob.data)
        bmesh.ops.remove_doubles(bm_w, verts=bm_w.verts[:], dist=1e-6)
        bm_w.to_mesh(ob.data)
        bm_w.free()
        ob.data.update()


def _atomic_copy_fsync(src_path: str, dst_path: str, retries: int = 6) -> None:
    """Copy `src_path` -> sibling temp file, fsync to disk, then atomically replace `dst_path` with retry.

    Prevents both OneDrive/cloud-sync `OpenImageIO` write locks and zero-filled (`0x00`) or 0-byte
    corrupted files if system power is unexpectedly interrupted before the OS NTFS write cache flushes.
    Refuses to commit any missing or 0-byte (`st_size == 0`) source/destination file.
    """
    if not os.path.isfile(src_path):
        raise RuntimeError(f"Missing bake/render source file before atomic swap: {src_path}")
    src_size = os.stat(src_path).st_size
    if src_size <= 0:
        raise RuntimeError(f"Zero-byte (0 B) bake/render source file refused before atomic swap: {src_path}")

    abs_dst = os.path.abspath(dst_path)
    dst_dir = os.path.dirname(abs_dst)
    os.makedirs(dst_dir, exist_ok=True)
    staged = os.path.join(dst_dir, f".__vf_stage_{os.getpid()}_{os.path.basename(abs_dst)}")
    try:
        shutil.copy2(src_path, staged)
        try:
            with open(staged, "rb+") as fh:
                fh.flush()
                os.fsync(fh.fileno())
        except OSError:
            pass
        staged_size = os.stat(staged).st_size if os.path.isfile(staged) else 0
        if staged_size <= 0 or staged_size != src_size:
            raise RuntimeError(
                f"Corrupted staged bake/render file after copy/fsync (src={src_size} B, staged={staged_size} B): {staged}"
            )
        for attempt in range(retries):
            try:
                os.replace(staged, abs_dst)
                break
            except PermissionError:
                if attempt == retries - 1:
                    raise
                time.sleep(0.4)
        dst_size = os.stat(abs_dst).st_size if os.path.isfile(abs_dst) else 0
        if dst_size <= 0:
            raise RuntimeError(f"Zero-byte (0 B) destination file detected after atomic swap: {abs_dst}")
    finally:
        if os.path.exists(staged):
            try:
                os.remove(staged)
            except OSError:
                pass


def render_still_safe(
    sc: bpy.types.Scene,
    dst_path: str,
    retries: int = 6,
    cooldown: float | None = None,
    cooldown_sec: float | None = None,
) -> str:
    """Render to local temp directory first, fsync + atomically replace destination, and apply thermal cooldown."""
    os.makedirs(os.path.dirname(os.path.abspath(dst_path)), exist_ok=True)
    if sc.render.engine == "CYCLES":
        enable_cycles_gpu(sc, use_denoising=bool(sc.cycles.use_denoising))
    else:
        configure_safe_threads(sc)
    tmp_p = os.path.join(tempfile.gettempdir(), f"__vf_rnd_{os.getpid()}_{os.path.basename(dst_path)}")
    sc.render.filepath = tmp_p
    bpy.ops.render.render(write_still=True)
    try:
        _atomic_copy_fsync(tmp_p, dst_path, retries=retries)
    finally:
        try:
            os.remove(tmp_p)
        except OSError:
            pass
    if sc.render.engine == "CYCLES":
        eff_cd = cooldown if cooldown is not None else cooldown_sec
        thermal_cooldown(eff_cd)
    return dst_path


def save_png_8bit(rgba: np.ndarray, path: str, colorspace: str) -> bpy.types.Image:
    """Save a `[H, W, 4]` float32 array in `[0, 1]` to an 8-bit PNG safely via fsync'd atomic replace."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    h, w, _ = rgba.shape
    iname = os.path.basename(path)
    old = bpy.data.images.get(iname)
    if old is not None:
        bpy.data.images.remove(old)
    img = bpy.data.images.new(iname, width=w, height=h, alpha=False, float_buffer=False)
    img.colorspace_settings.name = colorspace
    img.pixels.foreach_set(np.clip(rgba, 0.0, 1.0).astype(np.float32).ravel())
    tmp_p = os.path.join(tempfile.gettempdir(), f"__vf_tex_{os.getpid()}_{iname}")
    img.filepath_raw = tmp_p
    img.file_format = "PNG"
    img.save()
    try:
        _atomic_copy_fsync(tmp_p, path, retries=6)
    finally:
        try:
            os.remove(tmp_p)
        except OSError:
            pass
    img.filepath = path
    img.reload()
    img.colorspace_settings.name = colorspace
    return img


# ---------------------------------------------------------------------------
# Dedicated Multi-Set 2048x2048 Cycles PBR Baking & Dual-UV Helpers
# ---------------------------------------------------------------------------

def unique_mesh_reps(objs):
    """Return one representative object per unique `ob.data` pointer."""
    reps = []
    seen = set()
    for o in objs:
        if o is None or o.type != "MESH" or o.data is None:
            continue
        ptr = o.data.as_pointer()
        if ptr not in seen:
            seen.add(ptr)
            reps.append(o)
    return reps


def is_skinned_mesh(ob) -> bool:
    """Return True if `ob` is a rigged/skinned mesh driven by an `ARMATURE` modifier."""
    if ob is None or ob.type != "MESH":
        return False
    return any(md.type == "ARMATURE" for md in ob.modifiers)


def verify_skinned_meshes_intact(objs) -> list[str]:
    """Verify every skinned `ARMATURE` mesh kept its modifier, bone weights, identity MPI, and locked child transforms."""
    from mathutils import Matrix

    issues: list[str] = []
    for o in objs or ():
        if o is None or o.type != "MESH" or o.data is None or not is_skinned_mesh(o):
            continue
        arm_mods = [md for md in o.modifiers if md.type == "ARMATURE" and md.object is not None]
        if not arm_mods:
            issues.append(f"{o.name}: ARMATURE modifier has no target armature")
            continue
        arm = arm_mods[0].object
        if o.parent == arm and not o.matrix_parent_inverse.is_identity:
            o.matrix_parent_inverse = Matrix.Identity(4)
        vg_names = {g.name for g in o.vertex_groups}
        bone_names = {b.name for b in arm.data.bones if b.use_deform and b.name.lower() != "root"}
        valid_gids = {o.vertex_groups[bn].index for bn in (vg_names & bone_names)}
        if not valid_gids:
            issues.append(f"{o.name}: 0 vertex groups matching deform bones of {arm.name}")
            continue
        unw = sum(1 for v in o.data.vertices if not any(g.group in valid_gids and g.weight > 0.1 for g in v.groups))
        if unw > 0:
            issues.append(f"{o.name}: {unw} unweighted vertices after UV/bake processing")
    return issues


def is_neon_bulb(ob) -> bool:
    """Return True if `ob` is a standalone emissive light bulb/lens/flame excluded from PBR texture baking."""
    if ob is None or ob.type != "MESH":
        return False
    return str(ob.get("sc_role") or "").lower() == "neon" or bool(ob.get("vf_is_bulb"))


def is_glass_object(ob) -> bool:
    """Return True if `ob` is a pure transparent glass mesh excluded from opaque PBR baking."""
    if ob is None or ob.type != "MESH":
        return False
    if str(ob.get("sc_role") or "").strip().lower() == "glass":
        return True
    if str(ob.get("vf_window_role") or "").strip().lower() == "glass":
        return True
    mats = [s.material for s in getattr(ob, "material_slots", ()) if s.material is not None]
    return bool(mats) and all(_is_glass_mat(m) for m in mats)


def group_objects_by_asset_set(objs, default_set="main", *, exclude_neon=True, exclude_glass=True):
    """Group mesh objects by `ob.get('vf_asset_set', default_set)`, excluding neon bulbs and glass by default."""
    groups = {}
    for o in objs:
        if o is None or o.type != "MESH":
            continue
        if exclude_neon and is_neon_bulb(o):
            continue
        if exclude_glass and is_glass_object(o):
            continue
        skey = str(o.get("vf_asset_set") or default_set)
        groups.setdefault(skey, []).append(o)
    return groups


def estimate_atlas_texel_density(objs, *, res: int = 2048, pack_eff: float = 0.70) -> tuple[float, float]:
    """Return `(total_surface_area_m2, est_px_per_m)` for a bake set at `res x res`."""
    total_area = 0.0
    seen: set[int] = set()
    for o in (objs or ()):
        if o is None or o.type != "MESH" or o.data is None:
            continue
        ptr = o.data.as_pointer()
        if ptr in seen:
            continue
        seen.add(ptr)
        total_area += sum(float(p.area) for p in o.data.polygons)
    if total_area <= 1e-6:
        return 0.0, float(res)
    px_per_m = math.sqrt((float(res) * float(res) * float(pack_eff)) / total_area)
    return round(total_area, 3), round(px_per_m, 1)


def rebalance_atlas_groups_by_texel_density(
    groups: dict[str, list[bpy.types.Object]],
    *,
    res: int = 2048,
    min_px_per_m: float = 80.0,
    pack_eff: float = 0.70,
) -> dict[str, list[bpy.types.Object]]:
    """Automatically split multi-object atlas groups when total UV surface area would degrade texel density.

    Single meshes larger than the threshold stay intact; overcrowded multi-object sets are bucketed into
    `<set>`, `<set>_2`, ... so small crisp hardware/trim/door objects never get crushed alongside giant walls.
    """
    max_area = (float(res) * float(res) * float(pack_eff)) / max(1.0, float(min_px_per_m) ** 2)
    out: dict[str, list[bpy.types.Object]] = {}
    for skey, gobjs in (groups or {}).items():
        if len(gobjs) <= 1:
            out[skey] = list(gobjs)
            continue
        area_total, _ = estimate_atlas_texel_density(gobjs, res=res, pack_eff=pack_eff)
        if area_total <= max_area:
            out[skey] = list(gobjs)
            continue
        # Group shared Mesh datablocks together so linked instances stay in the same texture set!
        by_mesh: dict[int, tuple[float, list[bpy.types.Object]]] = {}
        for o in gobjs:
            if o is None or o.data is None:
                continue
            ptr = o.data.as_pointer()
            if ptr not in by_mesh:
                a_o = sum(float(p.area) for p in o.data.polygons)
                by_mesh[ptr] = (a_o, [o])
            else:
                by_mesh[ptr][1].append(o)
        buckets: list[tuple[float, list[bpy.types.Object]]] = []
        # Pack largest mesh groups first (first-fit decreasing) into max_area bins
        for a_m, m_obs in sorted(by_mesh.values(), key=lambda item: -item[0]):
            placed = False
            for idx_b, (b_area, b_obs) in enumerate(buckets):
                if b_area + a_m <= max_area:
                    buckets[idx_b] = (b_area + a_m, b_obs + m_obs)
                    placed = True
                    break
            if not placed:
                buckets.append((a_m, list(m_obs)))
        if len(buckets) <= 1:
            out[skey] = list(gobjs)
        else:
            for idx_b, (_ba, b_obs) in enumerate(buckets, start=1):
                sub_key = skey if idx_b == 1 else f"{skey}_{idx_b}"
                for o in b_obs:
                    o["vf_asset_set"] = sub_key
                out[sub_key] = b_obs
    return out


def split_multi_mat_edges(ob):
    """Split UV/edge boundaries where adjacent faces use different material slots (skips skinned ARMATURE meshes)."""
    if is_skinned_mesh(ob):
        return
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bm.edges.ensure_lookup_table()
    seam_edges = [
        e for e in bm.edges
        if len(e.link_faces) == 2 and e.link_faces[0].material_index != e.link_faces[1].material_index
    ]
    if seam_edges:
        bmesh.ops.split_edges(bm, edges=seam_edges)
        bm.to_mesh(ob.data)
        ob.data.update()
    bm.free()


def reweld_and_clamp_uvs(objs, margin=0.001, weld_dist=1e-6):
    """Re-weld split seam vertices, clamp UVs to `[margin, 1-margin]` FIRST, then nudge degenerate 2D UV triangles.

    On skinned `ARMATURE` meshes, clamps UVs directly on `Mesh.uv_layers` without calling `remove_doubles` or
    `bm.to_mesh` so 100% of bone vertex-group weights and indices remain untouched.
    """
    import bmesh
    lo, hi = float(margin), 1.0 - float(margin)
    for o in unique_mesh_reps(objs):
        if is_skinned_mesh(o):
            uv_layer = o.data.uv_layers.get("UVMap") or o.data.uv_layers.active
            if uv_layer is not None:
                for item in uv_layer.data:
                    item.uv.x = min(hi, max(lo, item.uv.x))
                    item.uv.y = min(hi, max(lo, item.uv.y))
            o.data.update()
            continue
        bm = bmesh.new()
        bm.from_mesh(o.data)
        if weld_dist and weld_dist > 0.0:
            bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=float(weld_dist))
        uv_layer = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.active
        if uv_layer is not None:
            for f in bm.faces:
                for lp in f.loops:
                    uv = lp[uv_layer].uv
                    uv.x = min(hi, max(lo, uv.x))
                    uv.y = min(hi, max(lo, uv.y))
            for f in bm.faces:
                if len(f.loops) < 3:
                    continue
                u0 = f.loops[0][uv_layer].uv
                area2 = 0.0
                for k in range(1, len(f.loops) - 1):
                    ua = f.loops[k][uv_layer].uv
                    ub = f.loops[k + 1][uv_layer].uv
                    area2 += (ua.x - u0.x) * (ub.y - u0.y) - (ua.y - u0.y) * (ub.x - u0.x)
                if abs(area2) < 4e-9:
                    du = 0.00035 if u0.x < 0.5 else -0.00035
                    dv = 0.00035 if u0.y < 0.5 else -0.00035
                    u1 = f.loops[1][uv_layer].uv
                    u2 = f.loops[2][uv_layer].uv
                    u1.x = min(hi, max(lo, u0.x + du))
                    u1.y = min(hi, max(lo, u0.y))
                    u2.x = min(hi, max(lo, u0.x))
                    u2.y = min(hi, max(lo, u0.y + dv))
        bm.to_mesh(o.data)
        o.data.update()
        bm.free()


def pack_into_rect(objs, rect=(0.0, 0.0, 1.0, 1.0), uv_name="UVMap"):
    """Scale and translate packed `UVMap` islands inside `(u0, v0, u1, v1)`."""
    u0, v0, u1, v1 = rect
    du, dv = u1 - u0, v1 - v0
    for o in unique_mesh_reps(objs):
        uv_layer = o.data.uv_layers.get(uv_name) or o.data.uv_layers.active
        if uv_layer is None:
            continue
        for item in uv_layer.data:
            item.uv.x = u0 + item.uv.x * du
            item.uv.y = v0 + item.uv.y * dv
        o.data.update()


def pack_face_subset_into_rect(ob, face_indices, rect, uv_name="UVMap"):
    """Pack a specific subset of polygon UVs into `rect=(u0, v0, u1, v1)`."""
    uv_layer = ob.data.uv_layers.get(uv_name) or ob.data.uv_layers.active
    if uv_layer is None or not face_indices:
        return
    u0, v0, u1, v1 = rect
    du, dv = u1 - u0, v1 - v0
    us, vs = [], []
    for fi in face_indices:
        poly = ob.data.polygons[fi]
        for li in poly.loop_indices:
            uv = uv_layer.data[li].uv
            us.append(uv.x)
            vs.append(uv.y)
    mnu, mxu = min(us), max(us)
    mnv, mxv = min(vs), max(vs)
    span_u = max(1e-6, mxu - mnu)
    span_v = max(1e-6, mxv - mnv)
    for fi in face_indices:
        poly = ob.data.polygons[fi]
        for li in poly.loop_indices:
            uv = uv_layer.data[li].uv
            uv.x = u0 + ((uv.x - mnu) / span_u) * du
            uv.y = v0 + ((uv.y - mnv) / span_v) * dv
    ob.data.update()


def prepare_dedicated_set_uvs(objs, margin=0.002, downweight_parts=None, downweight_scale=0.35):
    """Unwrap & pack `objs` onto a single non-overlapping `UVMap`, weighting tiny parts down."""
    reps = unique_mesh_reps(objs)
    if not reps:
        return
    down_set = set(downweight_parts or ())
    core.ensure_object_mode()
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in reps:
        split_multi_mat_edges(o)
        if "UVMap" not in o.data.uv_layers:
            o.data.uv_layers.new(name="UVMap")
        o.data.uv_layers.active = o.data.uv_layers["UVMap"]
        o.select_set(True)
    bpy.context.view_layer.objects.active = reps[0]
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=margin)
    if down_set:
        bpy.ops.object.mode_set(mode="OBJECT")
        for o in reps:
            if o.name in down_set or any(d in o.name for d in down_set):
                uv_layer = o.data.uv_layers["UVMap"]
                for item in uv_layer.data:
                    item.uv.x = 0.5 + (item.uv.x - 0.5) * downweight_scale
                    item.uv.y = 0.5 + (item.uv.y - 0.5) * downweight_scale
        bpy.context.view_layer.objects.active = reps[0]
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.pack_islands(margin=margin)
    bpy.ops.uv.seams_from_islands()
    bpy.ops.object.mode_set(mode="OBJECT")
    for o in reps:
        o.select_set(False)
    reweld_and_clamp_uvs(reps)


def prepare_sign_fixture_uvs(objs, graphic_uv_name="GraphicUV", sign_rect=(0.02, 0.02, 0.62, 0.98),
                             frame_rect=(0.64, 0.02, 0.98, 0.98)):
    """Pack Dual-UV signs/frames: preserve `GraphicUV` artwork faces into `sign_rect`, rest in `frame_rect`."""
    reps = unique_mesh_reps(objs)
    prepare_dedicated_set_uvs(reps)
    for o in reps:
        guv = o.data.uv_layers.get(graphic_uv_name)
        uv = o.data.uv_layers.get("UVMap")
        if guv is None or uv is None:
            continue
        sign_faces, other_faces = [], []
        for poly in o.data.polygons:
            us = [guv.data[li].uv.x for li in poly.loop_indices]
            vs = [guv.data[li].uv.y for li in poly.loop_indices]
            if max(us) - min(us) > 0.02 or max(vs) - min(vs) > 0.02:
                sign_faces.append(poly.index)
                for li in poly.loop_indices:
                    uv.data[li].uv = guv.data[li].uv.copy()
            else:
                other_faces.append(poly.index)
        if sign_faces:
            pack_face_subset_into_rect(o, sign_faces, sign_rect, "UVMap")
        if other_faces:
            pack_face_subset_into_rect(o, other_faces, frame_rect, "UVMap")
    reweld_and_clamp_uvs(reps)


def _shelf_pack_rects(
    items: list[tuple[int, float, float]],
    u0: float,
    v0: float,
    u1: float,
    v1: float,
    pad: float = 0.006,
) -> dict[int, tuple[float, float, float, float]]:
    """Deterministic shelf-packer fitting `(key, aspect_w, aspect_h)` inside `[u0, u1] x [v0, v1]` with exact aspect ratio."""
    if not items:
        return {}
    W = max(1e-4, u1 - u0)
    H = max(1e-4, v1 - v0)
    ordered = sorted(items, key=lambda it: (-it[2], -it[1]))

    def _try_layout(scale: float) -> dict[int, tuple[float, float, float, float]] | None:
        placed: dict[int, tuple[float, float, float, float]] = {}
        cx = u0 + pad
        cy = v0 + pad
        row_h = 0.0
        for key, aw, ah in ordered:
            rw = aw * scale
            rh = ah * scale
            if rw + 2.0 * pad > W or rh + 2.0 * pad > H:
                return None
            if cx + rw + pad > u1:
                cx = u0 + pad
                cy += row_h + pad
                row_h = 0.0
            if cy + rh + pad > v1:
                return None
            placed[key] = (cx, cy, cx + rw, cy + rh)
            cx += rw + pad
            row_h = max(row_h, rh)
        return placed

    max_w = max(it[1] for it in ordered)
    max_h = max(it[2] for it in ordered)
    hi_s = min(W / max(1e-5, max_w), H / max(1e-5, max_h))
    lo_s = 1e-5
    best: dict[int, tuple[float, float, float, float]] | None = None
    for _ in range(28):
        mid = 0.5 * (lo_s + hi_s)
        lay = _try_layout(mid)
        if lay is not None:
            best = lay
            lo_s = mid
        else:
            hi_s = mid
    if best is None:
        # Fallback uniform grid if extreme aspect ratios
        n = len(ordered)
        cols = max(1, math.ceil(math.sqrt(n)))
        rows = max(1, math.ceil(n / cols))
        cw, ch = W / cols, H / rows
        best = {}
        for idx, (key, _aw, _ah) in enumerate(ordered):
            r, c = divmod(idx, cols)
            best[key] = (u0 + c * cw + pad, v0 + r * ch + pad, u0 + (c + 1) * cw - pad, v0 + (r + 1) * ch - pad)
    return best


def prepare_mixed_graphic_atlas_uvs(
    objs,
    *,
    continuous_graphic_mats: dict[str, tuple[float, float]] | None = None,
    reserved_unbaked_mats: set[str] | None = None,
    graphic_uv_name: str = "GraphicUV",
    angle_deg: float = 58.0,
    margin: float = 0.004,
    zone_specs: Sequence[Any] | None = None,
    use_hero_packer: bool = False,
    hero_res: int = 2048,
    hero_gutter_px: int = 6,
    hero_isolation_strict: bool = False,
    zone_resolver=None,
):
    """Zero-collapse Dual-UV packer separating continuous artwork signs, regular baked geometry & reserved glass/label mats.

    Prevents the classic `ZERO_UV` scale-crushing bug caused by calling `uv.pack_islands(scale=True)` on
    mixed giant continuous artwork islands (`su = 3..4`) alongside regular bevels or shrunk glass/label faces:
      1. Packs ONLY regular baked faces via `smart_project` + `pack_islands` into their own non-overlapping band.
      2. Shelf-packs continuous `GraphicUV` artwork islands (`continuous_graphic_mats`) at exact aspect ratio into
         a dedicated top band (`v in [v_split..0.99]`) so every sign stays razor-sharp without squishing regular geometry.
      3. Parks `reserved_unbaked_mats` (transparent glass + preserved dedicated 2K label/dial atlases) in a tiny
         non-overlapping reserved corner `[0.003..0.023]` during baking so Cycles never bakes them onto regular texels;
         callers restore glass & full-res `GraphicUV` label UVs immediately when assigning baked materials.
      4. When opt-in `use_hero_packer=True`: delegates layout to `vflib.uv.pack_hero_weighted_atlas` +
         `apply_packed_atlas_to_meshes(..., preserve_existing_uv_layout=True)` using explicit `zone_specs`
         (or auto-measured zone areas), preserving upright `GraphicUV` signage, conformal unwraps, and
         skinned `ARMATURE` meshes while returning the `PackedUVAtlas` result.
    """
    reps = unique_mesh_reps(objs)
    if not reps:
        return None
    cont_map = dict(continuous_graphic_mats or {})
    res_set = set(reserved_unbaked_mats or ())

    if use_hero_packer:
        from . import uv as vf_uv

        core.ensure_object_mode()
        # Only unwrap non-skinned meshes that currently have NO valid UVMap span; preserve existing conformal UVs!
        need_unwrap = []
        for o in reps:
            me = o.data
            if "UVMap" not in me.uv_layers:
                me.uv_layers.new(name="UVMap")
            uv_m = me.uv_layers["UVMap"]
            me.uv_layers.active = uv_m
            me.uv_layers.active_index = list(me.uv_layers).index(uv_m)
            if not is_skinned_mesh(o):
                us = [item.uv.x for item in uv_m.data]
                vs = [item.uv.y for item in uv_m.data]
                if not us or ((max(us) - min(us)) <= 1e-4 and (max(vs) - min(vs)) <= 1e-4):
                    need_unwrap.append(o)
        if need_unwrap:
            for o in bpy.context.view_layer.objects:
                o.select_set(False)
            for o in need_unwrap:
                split_multi_mat_edges(o)
                o.select_set(True)
            bpy.context.view_layer.objects.active = need_unwrap[0]
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.uv.smart_project(angle_limit=math.radians(angle_deg), island_margin=margin, scale_to_bounds=False)
            bpy.ops.object.mode_set(mode="OBJECT")
            for o in need_unwrap:
                o.select_set(False)

        eff_specs = (
            list(zone_specs)
            if zone_specs is not None
            else vf_uv.build_zone_specs_from_meshes(
                reps,
                zone_resolver=zone_resolver,
                graphic_zones=set(cont_map.keys()),
                reserved_zones=res_set,
            )
        )
        packed = vf_uv.pack_hero_weighted_atlas(
            eff_specs,
            res=int(hero_res),
            gutter_px=int(hero_gutter_px),
            isolation_strict=bool(hero_isolation_strict),
        )
        vf_uv.apply_packed_atlas_to_meshes(
            reps,
            packed,
            zone_resolver=zone_resolver,
            preserve_existing_uv_layout=True,
            graphic_uv_name=graphic_uv_name,
        )
        return packed

    core.ensure_object_mode()
    for o in reps:
        me = o.data
        if "UVMap" not in me.uv_layers:
            me.uv_layers.new(name="UVMap")
        uv_m = me.uv_layers["UVMap"]
        me.uv_layers.active = uv_m
        me.uv_layers.active_index = list(me.uv_layers).index(uv_m)
        split_multi_mat_edges(o)

    # Pass 1: Initial smart_project on ALL faces so even sign side-bevels & glass start with valid non-zero UVs
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in reps:
        o.select_set(True)
    bpy.context.view_layer.objects.active = reps[0]
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(angle_deg), island_margin=margin, scale_to_bounds=False)
    bpy.ops.object.mode_set(mode="OBJECT")

    # Classify faces across all reps: continuous graphic islands vs reserved (glass/preserved-label) vs regular baked
    cont_islands: list[tuple[bpy.types.Object, list[int], float, float, tuple[float, float, float, float]]] = []
    skip_faces_by_ptr: dict[int, set[int]] = {}
    reserved_faces_by_ptr: dict[int, list[int]] = {}
    has_reserved = False

    for ob in reps:
        if is_skinned_mesh(ob):
            continue
        me = ob.data
        ptr = me.as_pointer()
        skip_faces_by_ptr[ptr] = set()
        reserved_faces_by_ptr[ptr] = []

        bm = bmesh.new()
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        bm.faces.index_update()
        uv_g = bm.loops.layers.uv.get(graphic_uv_name)

        cont_slots = {
            idx: cont_map[mat.name]
            for idx, mat in enumerate(me.materials)
            if mat is not None and mat.name in cont_map
        }
        res_slots = {
            idx
            for idx, mat in enumerate(me.materials)
            if mat is not None and mat.name in res_set
        }

        for f in bm.faces:
            if f.material_index in res_slots:
                skip_faces_by_ptr[ptr].add(f.index)
                reserved_faces_by_ptr[ptr].append(f.index)
                has_reserved = True

        if uv_g is not None and cont_slots:
            visited: set[int] = set()
            for f in bm.faces:
                if f.index in visited or f.material_index not in cont_slots:
                    continue
                stack = [f]
                comp = []
                visited.add(f.index)
                while stack:
                    cur = stack.pop()
                    comp.append(cur)
                    for e in cur.edges:
                        for nf in e.link_faces:
                            if nf.index not in visited and nf.material_index == f.material_index:
                                visited.add(nf.index)
                                stack.append(nf)
                # Keep only artwork faces with non-degenerate GraphicUV span inside the continuous island;
                # thin bevel/edge faces fall back to regular baked packing!
                art_faces = []
                for cf in comp:
                    fus = [l[uv_g].uv.x for l in cf.loops]
                    fvs = [l[uv_g].uv.y for l in cf.loops]
                    if (max(fus) - min(fus)) > 0.002 or (max(fvs) - min(fvs)) > 0.002:
                        art_faces.append(cf)
                if art_faces:
                    g_us = [l[uv_g].uv.x for cf in art_faces for l in cf.loops]
                    g_vs = [l[uv_g].uv.y for cf in art_faces for l in cf.loops]
                    span_u = max(g_us) - min(g_us)
                    span_v = max(g_vs) - min(g_vs)
                    if span_u > 0.02 and span_v > 0.02:
                        su, sv = cont_slots[f.material_index]
                        f_idxs = [cf.index for cf in art_faces]
                        for fi in f_idxs:
                            skip_faces_by_ptr[ptr].add(fi)
                        cont_islands.append((ob, f_idxs, float(su), float(sv), (min(g_us), min(g_vs), max(g_us), max(g_vs))))
        bm.free()

    # Pass 2: Select ONLY regular baked faces and run smart_project + pack_islands cleanly in [0, 1] x [0, 1]
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in reps:
        o.select_set(True)
    bpy.context.view_layer.objects.active = reps[0]
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_mode(type="FACE")
    bpy.ops.mesh.select_all(action="DESELECT")

    has_regular = False
    for ob in reps:
        if is_skinned_mesh(ob):
            continue
        bm = bmesh.from_edit_mesh(ob.data)
        bm.faces.ensure_lookup_table()
        bm.faces.index_update()
        sk = skip_faces_by_ptr.get(ob.data.as_pointer(), set())
        for f in bm.faces:
            sel = f.index not in sk
            f.select = sel
            if sel:
                has_regular = True
        bm.select_flush(True)
        bmesh.update_edit_mesh(ob.data)

    if has_regular:
        bpy.ops.uv.smart_project(angle_limit=math.radians(angle_deg), island_margin=margin, scale_to_bounds=False)
        bpy.ops.uv.pack_islands(rotate=True, scale=True, margin=margin)
        bpy.ops.uv.seams_from_islands()

    bpy.ops.object.mode_set(mode="OBJECT")
    for o in reps:
        o.select_set(False)

    # Determine clean non-overlapping UV layout bands
    reg_u0 = 0.032 if has_reserved else 0.010
    reg_u1 = 0.990
    if cont_islands:
        v_split = 0.66 if len(cont_islands) <= 2 else 0.54
        reg_v0, reg_v1 = 0.010, v_split - 0.010
        art_u0, art_v0, art_u1, art_v1 = 0.010, v_split + 0.008, 0.990, 0.990
    else:
        reg_v0, reg_v1 = 0.010, 0.990
        art_u0 = art_v0 = art_u1 = art_v1 = 0.0

    # Remap regular faces cleanly into [reg_u0..reg_u1, reg_v0..reg_v1] and park reserved faces in [0.003..0.023]
    du_reg, dv_reg = (reg_u1 - reg_u0), (reg_v1 - reg_v0)
    for ob in reps:
        if is_skinned_mesh(ob):
            continue
        me = ob.data
        ptr = me.as_pointer()
        uv_layer = me.uv_layers.get("UVMap")
        if uv_layer is None:
            continue
        sk = skip_faces_by_ptr.get(ptr, set())
        res_idxs = set(reserved_faces_by_ptr.get(ptr, []))
        for poly in me.polygons:
            if poly.index not in sk:
                for li in poly.loop_indices:
                    uv = uv_layer.data[li].uv
                    uv.x = reg_u0 + max(0.0, min(1.0, uv.x)) * du_reg
                    uv.y = reg_v0 + max(0.0, min(1.0, uv.y)) * dv_reg
            elif poly.index in res_idxs:
                for li in poly.loop_indices:
                    uv = uv_layer.data[li].uv
                    uv.x = 0.003 + max(0.0, min(1.0, uv.x)) * 0.020
                    uv.y = 0.003 + max(0.0, min(1.0, uv.y)) * 0.020
        me.update()

    # Pass 3: Shelf-pack continuous artwork islands into [art_u0..art_u1, art_v0..art_v1] preserving exact aspect ratio!
    if cont_islands:
        pack_items = [(idx, item[2], item[3]) for idx, item in enumerate(cont_islands)]
        rects = _shelf_pack_rects(pack_items, art_u0, art_v0, art_u1, art_v1, pad=0.006)
        for idx, (ob, f_idxs, _su, _sv, (gu0, gv0, gu1, gv1)) in enumerate(cont_islands):
            ru0, rv0, ru1, rv1 = rects[idx]
            me = ob.data
            uv_m = me.uv_layers.get("UVMap")
            uv_g = me.uv_layers.get(graphic_uv_name)
            if uv_m is None or uv_g is None:
                continue
            span_u = max(1e-6, gu1 - gu0)
            span_v = max(1e-6, gv1 - gv0)
            rw, rh = (ru1 - ru0), (rv1 - rv0)
            for fi in f_idxs:
                poly = me.polygons[fi]
                for li in poly.loop_indices:
                    guv = uv_g.data[li].uv
                    uv_m.data[li].uv.x = ru0 + ((guv.x - gu0) / span_u) * rw
                    uv_m.data[li].uv.y = rv0 + ((guv.y - gv0) / span_v) * rh
            me.update()

    reweld_and_clamp_uvs(reps)


def prepare_continuous_graphic_atlas_uvs(objs, graphic_uv_name="GraphicUV"):
    """Tile multiple continuous artwork/poster faces cleanly into a grid on `UVMap` while preserving `GraphicUV`."""
    reps = unique_mesh_reps(objs)
    prepare_dedicated_set_uvs(reps)
    n = max(1, len(reps))
    cols = max(1, math.ceil(math.sqrt(n)))
    rows = max(1, math.ceil(n / cols))
    cw, ch = 1.0 / cols, 1.0 / rows
    pad = 0.015
    for idx, o in enumerate(reps):
        r = idx // cols
        c = idx % cols
        rect = (
            c * cw + pad * cw,
            r * ch + pad * ch,
            (c + 1) * cw - pad * cw,
            (r + 1) * ch - pad * ch,
        )
        guv = o.data.uv_layers.get(graphic_uv_name)
        uv = o.data.uv_layers.get("UVMap")
        if guv is not None and uv is not None:
            for li in range(len(uv.data)):
                uv.data[li].uv = guv.data[li].uv.copy()
        pack_into_rect([o], rect, "UVMap")
    reweld_and_clamp_uvs(reps)


def _ensure_bake_target_nodes(mats_list, img):
    added = []
    for m in mats_list:
        if m is None or m.node_tree is None:
            continue
        nt = m.node_tree
        node = nt.nodes.new("ShaderNodeTexImage")
        node.name = "VF_BakeTarget"
        node.image = img
        nt.nodes.active = node
        node.select = True
        added.append((nt, node))
    return added


def _clear_bake_target_nodes(added):
    for nt, node in added:
        if node.name in nt.nodes:
            nt.nodes.remove(node)


def _mat_local_coord_requirements(mat) -> tuple[bool, bool]:
    """Return `(uses_generated, uses_object)` for `ShaderNodeTexCoord` links on `mat`."""
    uses_gen = False
    uses_obj = False
    nt = getattr(mat, "node_tree", None)
    if nt is None:
        return False, False
    for n in nt.nodes:
        if n.type == "TEX_COORD":
            sg = n.outputs.get("Generated")
            if sg is not None and sg.is_linked:
                uses_gen = True
            so = n.outputs.get("Object")
            if so is not None and so.is_linked:
                uses_obj = True
    return uses_gen, uses_obj


def _is_near_identity_matrix(mat4, tol: float = 1e-4) -> bool:
    for r in range(4):
        for c in range(4):
            target = 1.0 if r == c else 0.0
            if abs(float(mat4[r][c]) - target) > tol:
                return False
    return True


def _build_joined_bake_proxy(reps: list[bpy.types.Object], name_prefix: str):
    """Build a single temporary world-space joined mesh proxy for `reps` so Cycles bakes a multi-object
    atlas in 1 OptiX session + 1 margin fill per pass instead of `len(reps)` sequential sessions!"""
    from mathutils import Matrix

    dg = bpy.context.evaluated_depsgraph_get()
    copies: list[bpy.types.Object] = []
    temp_meshes: list[bpy.types.Mesh] = []
    try:
        for idx, ob in enumerate(reps):
            ev_ob = ob.evaluated_get(dg)
            me_tmp = bpy.data.meshes.new_from_object(ev_ob, preserve_all_data_layers=True, depsgraph=dg)
            me_tmp.transform(ob.matrix_world)
            temp_meshes.append(me_tmp)
            cp = bpy.data.objects.new(f"__vf_bake_proxy_{name_prefix}_{idx}", me_tmp)
            cp.matrix_world = Matrix.Identity(4)
            bpy.context.scene.collection.objects.link(cp)
            copies.append(cp)

        if not copies:
            return None
        core.ensure_object_mode()
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        for cp in copies:
            cp.select_set(True)
        bpy.context.view_layer.objects.active = copies[0]
        if len(copies) > 1:
            bpy.ops.object.join()
        proxy = bpy.context.view_layer.objects.active
        # Ensure active UVMap is selected on the joined proxy
        if proxy and proxy.data and proxy.data.uv_layers:
            uv_main = proxy.data.uv_layers.get("UVMap") or proxy.data.uv_layers[0]
            proxy.data.uv_layers.active = uv_main
            uv_main.active_render = True
        # Clean up any leftover orphan meshes from joined secondary copies
        keep_mesh = proxy.data if proxy is not None else None
        for me in temp_meshes:
            if me is not keep_mesh and me.users == 0:
                try:
                    bpy.data.meshes.remove(me)
                except ReferenceError:
                    pass
        return proxy
    except Exception:
        for cp in copies:
            try:
                if cp.name in bpy.data.objects:
                    bpy.data.objects.remove(cp, do_unlink=True)
            except ReferenceError:
                pass
        for me in temp_meshes:
            try:
                if me.name in bpy.data.meshes and me.users == 0:
                    bpy.data.meshes.remove(me)
            except ReferenceError:
                pass
        return None


def bake_pbr_set(objs, out_dir, prefix, *, res=2048, samples=64, isolate_for_ao=True,
                 cooldown_s=1.0, shared_non_color=None, use_joined_proxy=True):
    """Bake a 6-map `res x res` Cycles PBR texture set (`Color`, `Normal`, `Roughness`, `Metalness`, `AO`, `ORM`).

    When `shared_non_color` is provided (dict with `Normal`, `Roughness`, `Metalness`, `AO`, `ORM` paths from
    an earlier variant using the identical UV layout), only the variant `Color` pass is re-baked and composited
    with the cached `AO` map (5x faster multi-variant builds!).

    Performance architecture (v3.0):
      - Static multi-object sets (`len(reps) > 1`, non-skinned, coordinate-safe) bake through a single
        temporary world-space joined proxy (`5` Cycles sessions instead of `5 * N`!).
      - Deterministic shader passes (`DIFFUSE COLOR`, `NORMAL`, `ROUGHNESS`, `EMIT`) run with `<= 4` AA
        samples and non-target scene meshes hidden from BVH, while raytraced `AO` runs at full `samples`.
    """
    os.makedirs(out_dir, exist_ok=True)
    reps = unique_mesh_reps(objs)
    if not reps:
        return {}

    sc = bpy.context.scene
    enable_cycles_gpu(sc)
    full_samples = max(1, int(samples))
    det_samples = min(full_samples, 4)
    sc.cycles.samples = full_samples
    all_mats = list({slot.material for o in reps for slot in o.material_slots if slot.material is not None})

    # Determine whether a single temporary joined world-space bake proxy is 100% shader-coordinate-safe
    proxy_ob = None
    if bool(use_joined_proxy) and len(reps) > 1 and not any(is_skinned_mesh(o) for o in reps):
        any_gen = False
        any_obj = False
        for m in all_mats:
            ug, uo = _mat_local_coord_requirements(m)
            any_gen = any_gen or ug
            any_obj = any_obj or uo
        coords_safe = (
            (not any_gen)
            and all(float(o.matrix_world.determinant()) > 1e-9 for o in reps)
            and ((not any_obj) or all(_is_near_identity_matrix(o.matrix_world) for o in reps))
        )
        if coords_safe:
            proxy_ob = _build_joined_bake_proxy(reps, prefix)

    bake_targets = [proxy_ob] if proxy_ob is not None else list(reps)
    target_set = set(bake_targets)

    # Helper to execute one bake pass safely into an Image datablock
    def _run_pass(pass_type, colorspace, target_path, bake_filter=None):
        img = bpy.data.images.new(
            f"__vf_bake_{pass_type}_{os.path.basename(target_path)}",
            width=res, height=res, alpha=False, float_buffer=True,
        )
        # CRITICAL (Blender 5.3+): Keep temporary float32 bake target in "Non-Color" (scene-linear) so
        # `bpy.ops.object.bake(type="DIFFUSE")` writes pure scene-linear floats into `img.pixels`
        # instead of pre-encoding sRGB (which would double-gamma-wash dark surfaces when `lin_arr_to_srgb` runs!).
        img.colorspace_settings.name = "Non-Color"
        added = _ensure_bake_target_nodes(all_mats, img)
        hidden_restore = []
        saved_metals = []
        is_ao_pass = (pass_type == "AO")
        try:
            sc.cycles.samples = full_samples if is_ao_pass else det_samples
            if pass_type == "DIFFUSE":
                for m in all_mats:
                    if m.node_tree is None:
                        continue
                    bsdf = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
                    if bsdf is None or "Metallic" not in bsdf.inputs:
                        continue
                    met_in = bsdf.inputs["Metallic"]
                    links = list(met_in.links)
                    saved_metals.append((m.node_tree, met_in, [lk.from_socket for lk in links], float(met_in.default_value)))
                    for lk in links:
                        m.node_tree.links.remove(lk)
                    met_in.default_value = 0.0
            core.ensure_object_mode()
            for o in bpy.context.view_layer.objects:
                o.select_set(False)
            for o in bake_targets:
                o.select_set(True)
            bpy.context.view_layer.objects.active = bake_targets[0]
            # Hide non-target scene meshes on ALL deterministic passes (zero lighting rays!) and on
            # isolated AO passes; when using a joined proxy on non-isolated AO, ALWAYS hide the
            # original `reps` so the proxy never self-occludes against its own duplicates!
            hide_others = (not is_ao_pass) or bool(isolate_for_ao)
            rep_set = set(reps)
            for scene_ob in bpy.context.scene.objects:
                if scene_ob.type != "MESH" or scene_ob in target_set or scene_ob.hide_render:
                    continue
                if hide_others or (proxy_ob is not None and scene_ob in rep_set):
                    hidden_restore.append(scene_ob)
                    scene_ob.hide_render = True
            sc.render.bake.use_pass_direct = False
            sc.render.bake.use_pass_indirect = False
            sc.render.bake.use_pass_color = True
            sc.render.bake.margin = 16
            kwargs = {"type": pass_type}
            if bake_filter:
                kwargs["pass_filter"] = bake_filter
            bpy.ops.object.bake(**kwargs)
            buf = np.empty(res * res * 4, dtype=np.float32)
            img.pixels.foreach_get(buf)
            arr = buf.reshape((res, res, 4)).copy()
            save_arr = lin_arr_to_srgb(arr) if colorspace == "sRGB" else arr
            saved_img = save_png_8bit(save_arr, target_path, colorspace)
            if saved_img is not None and saved_img != img:
                try:
                    bpy.data.images.remove(saved_img)
                except ReferenceError:
                    pass
            return arr
        finally:
            sc.cycles.samples = full_samples
            for nt, met_in, from_socks, orig_val in saved_metals:
                met_in.default_value = orig_val
                for fs in from_socks:
                    nt.links.new(fs, met_in)
            for scene_ob in hidden_restore:
                scene_ob.hide_render = False
            _clear_bake_target_nodes(added)
            try:
                if img.name in bpy.data.images:
                    bpy.data.images.remove(img)
            except ReferenceError:
                pass
            cooldown(cooldown_s if is_ao_pass else min(float(cooldown_s), 0.25))

    paths = {
        "Color": os.path.join(out_dir, f"{prefix}_Color.png"),
        "Normal": os.path.join(out_dir, f"{prefix}_Normal.png"),
        "Roughness": os.path.join(out_dir, f"{prefix}_Roughness.png"),
        "Metalness": os.path.join(out_dir, f"{prefix}_Metalness.png"),
        "AO": os.path.join(out_dir, f"{prefix}_AO.png"),
        "ORM": os.path.join(out_dir, f"{prefix}_ORM.png"),
    }

    try:
        diff_buf = _run_pass("DIFFUSE", "sRGB", paths["Color"], bake_filter={"COLOR"})

        can_reuse = bool(
            shared_non_color
            and all(shared_non_color.get(k) and os.path.isfile(shared_non_color[k]) for k in ("Normal", "Roughness", "Metalness", "AO", "ORM"))
        )
        if can_reuse:
            for k in ("Normal", "Roughness", "Metalness", "AO", "ORM"):
                paths[k] = shared_non_color[k]
            ao_img = bpy.data.images.load(paths["AO"], check_existing=False)
            try:
                ao_img.colorspace_settings.name = "Non-Color"
                ao_flat = np.empty(res * res * 4, dtype=np.float32)
                ao_img.pixels.foreach_get(ao_flat)
                ao_buf = ao_flat.reshape((res, res, 4)).copy()
            finally:
                bpy.data.images.remove(ao_img)
            comp_color = diff_buf.copy()
            comp_color[..., :3] *= np.clip(ao_buf[..., :3] * 0.72 + 0.28, 0.0, 1.0)
            comp_img = save_png_8bit(lin_arr_to_srgb(comp_color), paths["Color"], "sRGB")
            if comp_img is not None:
                bpy.data.images.remove(comp_img)
            return paths

        _run_pass("NORMAL", "Non-Color", paths["Normal"])
        rough_buf = _run_pass("ROUGHNESS", "Non-Color", paths["Roughness"])
        ao_buf = _run_pass("AO", "Non-Color", paths["AO"])

        # Bake Metallic via temporary emission wiring from Principled BSDF Metallic input
        saved_links = []
        for m in all_mats:
            if m.node_tree is None:
                continue
            nt = m.node_tree
            bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
            out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
            if bsdf and out:
                old_surf = next((lk for lk in nt.links if lk.to_node == out and lk.to_socket.name == "Surface"), None)
                if old_surf:
                    saved_links.append((nt, old_surf.from_socket, old_surf.to_socket))
                    nt.links.remove(old_surf)
                emit = nt.nodes.new("ShaderNodeEmission")
                emit.name = "VF_TempMetalEmit"
                met_in = bsdf.inputs["Metallic"]
                if met_in.is_linked:
                    nt.links.new(met_in.links[0].from_socket, emit.inputs["Color"])
                else:
                    v = float(met_in.default_value)
                    emit.inputs["Color"].default_value = (v, v, v, 1.0)
                nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
        try:
            met_buf = _run_pass("EMIT", "Non-Color", paths["Metalness"])
        finally:
            for nt, from_s, to_s in saved_links:
                emit = nt.nodes.get("VF_TempMetalEmit")
                if emit:
                    nt.nodes.remove(emit)
                nt.links.new(from_s, to_s)

        # Composite Color * AO (in linear space before sRGB) and ORM (R=AO, G=Roughness, B=Metalness)
        comp_color = diff_buf.copy()
        comp_color[..., :3] *= np.clip(ao_buf[..., :3] * 0.72 + 0.28, 0.0, 1.0)
        comp_img = save_png_8bit(lin_arr_to_srgb(comp_color), paths["Color"], "sRGB")
        if comp_img is not None:
            bpy.data.images.remove(comp_img)

        orm = np.ones((res, res, 4), dtype=np.float32)
        orm[..., 0] = ao_buf[..., 0]
        orm[..., 1] = rough_buf[..., 0]
        orm[..., 2] = met_buf[..., 0]
        orm_img = save_png_8bit(orm, paths["ORM"], "Non-Color")
        if orm_img is not None:
            bpy.data.images.remove(orm_img)
        return paths
    finally:
        if proxy_ob is not None:
            proxy_me = proxy_ob.data
            try:
                if proxy_ob.name in bpy.data.objects:
                    bpy.data.objects.remove(proxy_ob, do_unlink=True)
            except ReferenceError:
                pass
            try:
                if proxy_me is not None and proxy_me.name in bpy.data.meshes and proxy_me.users == 0:
                    bpy.data.meshes.remove(proxy_me)
            except ReferenceError:
                pass


def make_baked_pbr_material(name, tex_paths):
    """Create a clean Principled PBR material wired to `tex_paths` (`UVMap`)."""
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    if m.node_tree is None:
        m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    def _load(key, cs):
        p = tex_paths.get(key)
        if not p or not os.path.exists(p):
            return None
        img = bpy.data.images.load(p, check_existing=True)
        img.colorspace_settings.name = cs
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = img
        return tex

    t_col = _load("Color", "sRGB")
    if t_col:
        nt.links.new(t_col.outputs["Color"], bsdf.inputs["Base Color"])
    t_rgh = _load("Roughness", "Non-Color")
    if t_rgh:
        nt.links.new(t_rgh.outputs["Color"], bsdf.inputs["Roughness"])
    t_met = _load("Metalness", "Non-Color")
    if t_met:
        nt.links.new(t_met.outputs["Color"], bsdf.inputs["Metallic"])
    t_nrm = _load("Normal", "Non-Color")
    if t_nrm:
        nmap = nt.nodes.new("ShaderNodeNormalMap")
        nt.links.new(t_nrm.outputs["Color"], nmap.inputs["Color"])
        nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
    return m


def assign_baked_and_strip_graphic_uv(objs, mat, graphic_uv_name="GraphicUV"):
    """Assign baked PBR `mat` to `objs` and strip temporary `GraphicUV` layers."""
    for o in unique_mesh_reps(objs):
        o.data.materials.clear()
        o.data.materials.append(mat)
        guv = o.data.uv_layers.get(graphic_uv_name)
        if guv is not None:
            o.data.uv_layers.remove(guv)
        o.data.update()


def is_preserved_label_material(mat: bpy.types.Material | None) -> bool:
    """Return True if `mat` is a dedicated printed label/packaging/carton/dial atlas that should not merge into low-res fixture atlases."""
    if mat is None:
        return False
    if bool(mat.get("vf_product_label_mat")) or bool(mat.get("vf_preserved_label")):
        return True
    low = mat.name.lower()
    return any(
        k in low
        for k in ("product_label", "deli_packaging", "shipping_carton", "scale_dial", "label_atlas")
    )


def _is_glass_mat(mat: bpy.types.Material | None) -> bool:
    if mat is None:
        return False
    if str(mat.get("sc_role") or "").strip().lower() == "glass":
        return True
    low = mat.name.lower()
    return ("glass" in low) or ("glazing" in low) or ("window_pane" in low)


def _material_split_suffix(mat: bpy.types.Material | None, slot_idx: int) -> str:
    """Return a clean human-readable object suffix for a material split child."""
    if mat is None:
        return f"Mat{slot_idx + 1}"
    if _is_glass_mat(mat):
        return "Glass"
    if str(mat.get("sc_role") or "").strip().lower() == "neon" or "neon" in mat.name.lower():
        return "Neon"
    low = mat.name.lower()
    if "product_label" in low or ("product" in low and "label" in low):
        return "Labels"
    if "deli_packaging" in low:
        return "Deli_Packaging"
    if "shipping_carton" in low or "carton" in low:
        return "Shipping_Cartons"
    if "scale_dial" in low or "dial" in low:
        return "Dial"
    cleaned = mat.name
    for pref in ("M_SolMarket_", "SM_", "M_", "VF_"):
        if cleaned.startswith(pref):
            cleaned = cleaned[len(pref) :]
            break
    if cleaned.endswith("_Baked"):
        cleaned = cleaned[:-6]
    cleaned = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in cleaned).strip("_")
    return cleaned[:24] or f"Mat{slot_idx + 1}"


def _infer_asset_set_from_mat(mat: bpy.types.Material | None, fallback: str | None) -> str | None:
    if mat is None:
        return fallback
    if mat.get("vf_asset_set"):
        return str(mat["vf_asset_set"])
    low = mat.name.lower()
    if "product_label" in low:
        return "product_labels"
    if "deli_packaging" in low:
        return "deli_packaging"
    if "shipping_carton" in low:
        return "shipping_carton"
    if "scale_dial" in low:
        return "produce_scale_dial"
    if _is_glass_mat(mat):
        return "pure_glass"
    if str(mat.get("sc_role") or "").strip().lower() == "neon":
        return "neon_bulbs"
    return fallback


def _extract_slot_submesh_bmesh(
    src_me: bpy.types.Mesh,
    keep_slots: set[int],
    new_name: str,
) -> bpy.types.Mesh:
    """Copy faces matching `keep_slots` from `src_me` into a new `Mesh`, preserving UVs, sharp/seam flags & deform weights."""
    old_mats = list(src_me.materials)
    ordered_keep = sorted(keep_slots)
    remap = {oi: ni for ni, oi in enumerate(ordered_keep)}

    bm_src = bmesh.new()
    bm_src.from_mesh(src_me)
    bm_src.verts.ensure_lookup_table()
    bm_src.edges.ensure_lookup_table()
    bm_src.faces.ensure_lookup_table()

    bm_dst = bmesh.new()
    uv_names = [u.name for u in src_me.uv_layers]
    src_uvs = [bm_src.loops.layers.uv.get(un) for un in uv_names]
    dst_uvs = [bm_dst.loops.layers.uv.new(un) for un in uv_names]
    src_deform = bm_src.verts.layers.deform.active
    dst_deform = bm_dst.verts.layers.deform.new() if src_deform is not None else None
    src_face_ints = [
        (lname, lay) for lname, lay in bm_src.faces.layers.int.items()
        if str(lname).startswith("vf_")
    ]
    dst_face_ints = [(lname, bm_dst.faces.layers.int.new(lname)) for lname, _ in src_face_ints]

    vmap: dict[bmesh.types.BMVert, bmesh.types.BMVert] = {}
    kept_faces = [f for f in bm_src.faces if f.material_index in keep_slots]
    src_edges_seen: set[bmesh.types.BMEdge] = set()

    for f in kept_faces:
        nverts = []
        for v in f.verts:
            nv = vmap.get(v)
            if nv is None:
                nv = bm_dst.verts.new(v.co)
                if src_deform is not None and dst_deform is not None:
                    for vg_i, w in v[src_deform].items():
                        nv[dst_deform][vg_i] = w
                vmap[v] = nv
            nverts.append(nv)
        nf = bm_dst.faces.new(nverts)
        nf.smooth = f.smooth
        nf.material_index = remap.get(f.material_index, 0)
        for (_ln, s_fl), (_dn, d_fl) in zip(src_face_ints, dst_face_ints):
            nf[d_fl] = f[s_fl]
        for slp, dlp in zip(f.loops, nf.loops):
            for suv, duv in zip(src_uvs, dst_uvs):
                if suv is not None:
                    dlp[duv].uv = slp[suv].uv.copy()
        for e in f.edges:
            src_edges_seen.add(e)

    bm_dst.edges.ensure_lookup_table()
    for e in src_edges_seen:
        nv0 = vmap.get(e.verts[0])
        nv1 = vmap.get(e.verts[1])
        if nv0 is not None and nv1 is not None:
            de = bm_dst.edges.get((nv0, nv1))
            if de is not None:
                de.smooth = e.smooth
                de.seam = e.seam

    dst_me = bpy.data.meshes.new(new_name)
    bm_dst.to_mesh(dst_me)
    bm_src.free()
    bm_dst.free()

    for oi in ordered_keep:
        if 0 <= oi < len(old_mats) and old_mats[oi] is not None:
            dst_me.materials.append(old_mats[oi])

    active_uv = src_me.uv_layers.active.name if src_me.uv_layers.active else None
    if active_uv and active_uv in dst_me.uv_layers:
        dst_me.uv_layers.active = dst_me.uv_layers[active_uv]
    dst_me.update()
    return dst_me


def _unique_obj_name(base: str) -> str:
    if bpy.data.objects.get(base) is None:
        return base
    idx = 2
    while bpy.data.objects.get(f"{base}_{idx}") is not None:
        idx += 1
    return f"{base}_{idx}"


def split_objects_by_material(
    objs: list[bpy.types.Object],
    *,
    only_materials: set[str] | object = None,
    suffix_resolver=None,
    set_resolver=None,
) -> list[bpy.types.Object]:
    """Ensure every mesh object uses strictly 1 material (or separate specified slots pre-bake).

    Preserves shared instanced Mesh datablocks (`vf_instanced`), collections, parent rigs,
    `ARMATURE` modifiers/vertex groups, UV layers, and sharp edge flags.

    Args:
        objs: Scene mesh objects to process.
        only_materials: Optional predicate `fn(mat) -> bool` or set of material names to peel off
            into separate objects while keeping the remaining materials combined on the primary object
            (used pre-bake so procedural materials still bake together while dedicated label/glass
            atlases are already separate objects). When `None`, splits ALL multi-material objects
            so every object has strictly 1 material slot.
        suffix_resolver: Optional `fn(mat, slot_idx) -> str`.
        set_resolver: Optional `fn(mat, parent_ob) -> str | None`.

    Returns:
        Updated list containing primary objects and all newly created split sibling objects.
    """
    if only_materials is None:
        match_fn = None
    elif callable(only_materials):
        match_fn = only_materials
    else:
        name_set = set(only_materials)
        match_fn = lambda m: (m is not None and m.name in name_set)  # noqa: E731

    by_mesh: dict[int, list[bpy.types.Object]] = {}
    ordered_ptrs: list[int] = []
    out_objs: list[bpy.types.Object] = []

    for ob in objs:
        if ob is None or ob.type != "MESH" or ob.data is None or len(ob.data.polygons) == 0:
            if ob is not None:
                out_objs.append(ob)
            continue
        out_objs.append(ob)
        ptr = ob.data.as_pointer()
        if ptr not in by_mesh:
            by_mesh[ptr] = []
            ordered_ptrs.append(ptr)
        by_mesh[ptr].append(ob)

    for ptr in ordered_ptrs:
        group_obs = by_mesh[ptr]
        rep = group_obs[0]
        src_me = rep.data
        old_mats = list(src_me.materials)
        used_indices = sorted({p.material_index for p in src_me.polygons if 0 <= p.material_index < len(old_mats)})

        if len(used_indices) <= 1:
            # Prune unused material slots in-place without touching vertices or ARMATURE deform weights
            if used_indices and len(old_mats) > 1:
                keep_idx = used_indices[0]
                keep_mat = old_mats[keep_idx]
                src_me.polygons.foreach_set("material_index", [0] * len(src_me.polygons))
                src_me.materials.clear()
                if keep_mat is not None:
                    src_me.materials.append(keep_mat)
                src_me.update()
            continue

        # Collapse duplicate references to the exact same Material datablock onto the lowest slot
        unique_by_ptr: dict[int, int] = {}
        dup_remap: dict[int, int] = {}
        has_dup_slots = False
        for si in used_indices:
            m = old_mats[si]
            mkey = m.as_pointer() if m is not None else -1
            if mkey not in unique_by_ptr:
                unique_by_ptr[mkey] = si
                dup_remap[si] = si
            else:
                dup_remap[si] = unique_by_ptr[mkey]
                has_dup_slots = True
        if has_dup_slots:
            compact_slots = sorted(set(dup_remap.values()))
            compact_pos = {old_s: new_p for new_p, old_s in enumerate(compact_slots)}
            cur_idx = [0] * len(src_me.polygons)
            src_me.polygons.foreach_get("material_index", cur_idx)
            new_idx = [compact_pos.get(dup_remap.get(i, compact_slots[0]), 0) for i in cur_idx]
            src_me.materials.clear()
            for os_i in compact_slots:
                if old_mats[os_i] is not None:
                    src_me.materials.append(old_mats[os_i])
            src_me.polygons.foreach_set("material_index", new_idx)
            src_me.update()
            old_mats = list(src_me.materials)
            used_indices = sorted({p.material_index for p in src_me.polygons if 0 <= p.material_index < len(old_mats)})
            if len(used_indices) <= 1:
                continue

        if match_fn is not None:
            split_slots = [si for si in used_indices if match_fn(old_mats[si])]
            primary_slots = {si for si in used_indices if si not in split_slots}
            if not split_slots or not primary_slots:
                continue
        else:
            # Keep largest-face-count non-glass/non-preserved slot as primary (ties favor lowest index, e.g. slot 0)
            counts = {si: 0 for si in used_indices}
            for p in src_me.polygons:
                if p.material_index in counts:
                    counts[p.material_index] += 1
            primary_idx = max(
                used_indices,
                key=lambda si: (
                    0 if (_is_glass_mat(old_mats[si]) or is_preserved_label_material(old_mats[si])) else 1,
                    counts[si],
                    -si,
                ),
            )
            primary_slots = {primary_idx}
            split_slots = [si for si in used_indices if si != primary_idx]

        # Build shared submeshes once per unique Mesh datablock to keep instancing intact!
        primary_me = _extract_slot_submesh_bmesh(src_me, primary_slots, f"__tmp_primary_{src_me.name}")
        split_submeshes: dict[int, tuple[bpy.types.Material | None, str, bpy.types.Mesh]] = {}
        used_suffixes: set[str] = set()
        for si in split_slots:
            mat = old_mats[si]
            sfx = suffix_resolver(mat, si) if suffix_resolver else _material_split_suffix(mat, si)
            base_sfx = sfx
            n_try = 2
            while sfx in used_suffixes:
                sfx = f"{base_sfx}_{n_try}"
                n_try += 1
            used_suffixes.add(sfx)
            sub_me = _extract_slot_submesh_bmesh(src_me, {si}, f"{src_me.name}_{sfx}")
            split_submeshes[si] = (mat, sfx, sub_me)

        old_me_name = src_me.name
        for ob in group_obs:
            ob.data = primary_me
        try:
            bpy.data.meshes.remove(src_me)
        except Exception:
            pass
        primary_me.name = old_me_name

        for ob in group_obs:
            parent_vgs = [vg.name for vg in ob.vertex_groups]
            arm_mods = [(md.name, md.object) for md in ob.modifiers if md.type == "ARMATURE"]
            for si in split_slots:
                mat, sfx, sub_me = split_submeshes[si]
                new_name = _unique_obj_name(f"{ob.name}_{sfx}")
                new_ob = bpy.data.objects.new(new_name, sub_me)
                new_ob.matrix_world = ob.matrix_world.copy()
                if ob.parent is not None:
                    new_ob.parent = ob.parent
                    new_ob.matrix_parent_inverse = ob.matrix_parent_inverse.copy()
                    new_ob.location = ob.location.copy()
                    new_ob.rotation_mode = ob.rotation_mode
                    new_ob.rotation_euler = ob.rotation_euler.copy()
                    new_ob.rotation_quaternion = ob.rotation_quaternion.copy()
                    new_ob.scale = ob.scale.copy()
                    new_ob.lock_location = tuple(ob.lock_location)
                    new_ob.lock_rotation = tuple(ob.lock_rotation)
                    new_ob.lock_rotation_w = bool(ob.lock_rotation_w)
                    new_ob.lock_scale = tuple(ob.lock_scale)

                if parent_vgs:
                    for vgn in parent_vgs:
                        new_ob.vertex_groups.new(name=vgn)
                for md_name, md_arm in arm_mods:
                    am = new_ob.modifiers.new(md_name, "ARMATURE")
                    am.object = md_arm

                linked = False
                for col in ob.users_collection:
                    col.objects.link(new_ob)
                    linked = True
                if not linked:
                    bpy.context.scene.collection.objects.link(new_ob)

                is_gl = _is_glass_mat(mat)
                is_lbl = is_preserved_label_material(mat)
                fallback_set = str(ob.get("vf_asset_set")) if ob.get("vf_asset_set") else None
                eff_set = (
                    set_resolver(mat, ob)
                    if set_resolver is not None
                    else _infer_asset_set_from_mat(mat, fallback_set)
                )
                new_ob["sc_part"] = new_ob.name
                new_ob["sc_role"] = "glass" if is_gl else (
                    "neon" if (mat and str(mat.get("sc_role") or "").lower() == "neon") else "solid"
                )
                if eff_set:
                    new_ob["vf_asset_set"] = eff_set
                if ob.get("vf_instanced") is not None:
                    new_ob["vf_instanced"] = bool(ob.get("vf_instanced"))
                if is_lbl:
                    new_ob["vf_detail_class"] = "secondary_prop"
                    new_ob["vf_has_products"] = True
                    new_ob["vf_preserved_label"] = True
                elif ob.get("vf_detail_class"):
                    new_ob["vf_detail_class"] = str(ob.get("vf_detail_class"))
                for prop_k in (
                    "vf_bay_door_id",
                    "vf_bay_role",
                    "vf_bay_door_part",
                    "vf_door_leaf",
                    "vf_door_frame",
                    "vf_door_id",
                    "vf_opening_id",
                    "vf_cad_source",
                    "vf_movable",
                    "weld_to",
                    "vf_assembly_mode",
                    "vf_assembly_role",
                    "vf_ugc_type",
                    "vf_seated_subparts_json",
                    "vf_dynamic_hero_segs",
                    "vf_dynamic_min_hw_segs",
                    "vf_dynamic_density_version",
                    "vf_dynamic_plan_json",
                    "vf_budget_max_tris",
                    "vf_budget_scope",
                    "vf_ref_curved_frac",
                    "vf_zone_names",
                ):
                    if ob.get(prop_k) is not None and new_ob.get(prop_k) is None:
                        new_ob[prop_k] = ob.get(prop_k)
                new_ob["vf_split_from"] = ob.name
                out_objs.append(new_ob)

    return out_objs


# ---------------------------------------------------------------------------
# Universal Bake Context Hygiene & Spec Inheritance (Pure-Python Safe)
# ---------------------------------------------------------------------------

_VALID_SCALE_MODES = ("classic", "normal", "slender")
_VALID_DETAIL_TIERS = ("low", "standard", "high", "ultra")
_VALID_LIGHTING_MODES = ("studio_negative_fill", "daylight_outdoor", "source_blend_actual")


def _get_canonical_vf_version() -> str:
    """Resolve `get_velum_forge_version()` cleanly in both package-import and standalone pure-Python modes."""
    try:
        from . import get_velum_forge_version  # type: ignore[attr-defined]
        return str(get_velum_forge_version())
    except Exception:
        pass
    try:
        init_p = Path(__file__).resolve().with_name("__init__.py")
        if init_p.is_file():
            tree = ast.parse(init_p.read_text(encoding="utf-8"), filename=str(init_p))
            for node in tree.body:
                if isinstance(node, ast.Assign):
                    for tgt in node.targets:
                        if isinstance(tgt, ast.Name) and tgt.id == "__version__":
                            val = ast.literal_eval(node.value)
                            if isinstance(val, str) and val.strip():
                                return val.strip()
    except Exception:
        pass
    return "3.0.0"


def _canonical_bake_kind(raw_kind: str | None) -> str:
    k = str(raw_kind or "").strip().lower()
    if k in ("arch", "building"):
        return "building"
    if k in ("boat", "vehicle"):
        return "vehicle"
    if k in ("fish", "organic"):
        return "organic"
    if k in ("ugc", "weapon", "prop", "cad", "retexture"):
        return k
    return "prop"


def _parse_optional_bool(val: Any) -> bool | None:
    if val is None:
        return None
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return None


def _parse_optional_int(val: Any, *, lo: int = 1, hi: int = 16384) -> int | None:
    if val is None or str(val).strip() == "":
        return None
    try:
        iv = int(round(float(val)))
        return max(lo, min(hi, iv))
    except (TypeError, ValueError):
        return None


def _builder_attr(builder_module: Any, *names: str) -> Any:
    if builder_module is None:
        return None
    for n in names:
        val = getattr(builder_module, n, None)
        if val is not None and val != "":
            return val
    return None


def _json_safe(obj: Any) -> Any:
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, Mapping):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    if isinstance(obj, set):
        return sorted(_json_safe(v) for v in obj)
    return obj


class BakeContext:
    """Single source of truth for bake scripts (eliminating stale hardcoded scale/version/pose constants)."""

    def __init__(
        self,
        *,
        asset_dir: Path,
        slug: str,
        kind: str,
        subcategory: str,
        ugc_type: str | None,
        scale_mode: str,
        detail_tier: str,
        bake_res: int,
        samples: int,
        generate_lods: bool,
        generate_variants: bool,
        variants_count: int,
        hero_pose: dict[str, Any],
        lighting_mode: str,
        apply_arch_scale_4x: bool,
        velum_forge_version: str,
        spec: dict[str, Any] | None = None,
        sources: dict[str, str] | None = None,
    ) -> None:
        self.asset_dir = Path(asset_dir)
        self.slug = str(slug)
        self.kind = str(kind)
        self.subcategory = str(subcategory)
        self.ugc_type = ugc_type
        self.scale_mode = str(scale_mode)
        self.detail_tier = str(detail_tier)
        self.bake_res = int(bake_res)
        self.samples = int(samples)
        self.generate_lods = bool(generate_lods)
        self.generate_variants = bool(generate_variants)
        self.variants_count = int(variants_count)
        self.hero_pose = dict(hero_pose)
        self.lighting_mode = str(lighting_mode)
        self.apply_arch_scale_4x = bool(apply_arch_scale_4x)
        self.velum_forge_version = str(velum_forge_version)
        self.spec = dict(spec or {})
        self.sources = dict(sources or {})

    def __repr__(self) -> str:
        return (
            f"BakeContext(slug={self.slug!r}, kind={self.kind!r}, scale_mode={self.scale_mode!r}, "
            f"detail_tier={self.detail_tier!r}, bake_res={self.bake_res}, "
            f"lighting_mode={self.lighting_mode!r}, velum_forge_version={self.velum_forge_version!r})"
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset_dir": str(self.asset_dir),
            "slug": self.slug,
            "kind": self.kind,
            "subcategory": self.subcategory,
            "ugc_type": self.ugc_type,
            "scale_mode": self.scale_mode,
            "detail_tier": self.detail_tier,
            "bake_res": int(self.bake_res),
            "samples": int(self.samples),
            "generate_lods": bool(self.generate_lods),
            "generate_variants": bool(self.generate_variants),
            "variants_count": int(self.variants_count),
            "hero_pose": dict(self.hero_pose),
            "lighting_mode": self.lighting_mode,
            "apply_arch_scale_4x": bool(self.apply_arch_scale_4x),
            "velum_forge_version": self.velum_forge_version,
            "sources": dict(self.sources),
        }


def resolve_bake_context(
    asset_dir: str | Path,
    *,
    builder_module: Any = None,
    argv: Sequence[str] | None = None,
    ref_index: int | None = None,
    env: Mapping[str, str] | None = None,
) -> BakeContext:
    """Resolve `BakeContext` via strict 5-tier precedence: `CLI -> VELUM_* env -> asset_spec.json -> builder -> defaults`.

    100% pure-Python runnable (zero `bpy` requirement) so bake scripts and unit tests inherit identical
    `scale_mode`, `detail_tier`, `bake_res`, `generate_lods`, `generate_variants`, `hero_pose`,
    `lighting_mode`, `apply_arch_scale_4x`, and canonical `velum_forge_version`.
    """
    ad = Path(asset_dir).resolve()
    env_map = os.environ if env is None else env

    # 1. Load asset_spec.json if present
    spec: dict[str, Any] = {}
    spec_path = ad / "asset_spec.json"
    if spec_path.is_file():
        try:
            loaded = json.loads(spec_path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                spec = loaded
        except Exception:
            spec = {}

    # 2. Parse optional CLI overrides cleanly (unknown script flags ignored)
    if argv is None:
        raw_argv = list(sys.argv[sys.argv.index("--") + 1 :]) if "--" in sys.argv else []
    else:
        raw_argv = [str(a) for a in argv]

    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--kind", default=None)
    ap.add_argument("--scale-mode", default=None)
    ap.add_argument("--detail-tier", default=None)
    ap.add_argument("--bake-res", "--res", dest="bake_res", type=int, default=None)
    ap.add_argument("--samples", type=int, default=None)
    ap.add_argument("--lods", dest="generate_lods", action=argparse.BooleanOptionalAction, default=None)
    ap.add_argument("--variants", dest="generate_variants", action=argparse.BooleanOptionalAction, default=None)
    ap.add_argument("--variants-count", type=int, default=None)
    ap.add_argument("--lighting-mode", default=None)
    ap.add_argument("--ref-index", type=int, default=None)
    cli_ns, _unknown = ap.parse_known_args(raw_argv)

    sources: dict[str, str] = {}

    def _pick(field_name: str, cli_val: Any, env_val: Any, spec_val: Any, builder_val: Any, default_val: Any) -> Any:
        for src_name, val in (
            ("cli", cli_val),
            ("env", env_val),
            ("asset_spec", spec_val),
            ("builder", builder_val),
            ("default", default_val),
        ):
            if val is not None:
                sources[field_name] = src_name
                return val
        sources[field_name] = "default"
        return default_val

    # Kind / slug / subcategory / ugc_type
    raw_kind = _pick(
        "kind",
        str(cli_ns.kind).strip().lower() if cli_ns.kind else None,
        (env_map.get("VELUM_ASSET_KIND") or "").strip().lower() or None,
        str(spec.get("kind")).strip().lower() if spec.get("kind") else None,
        str(_builder_attr(builder_module, "ASSET_KIND", "KIND")).strip().lower()
        if _builder_attr(builder_module, "ASSET_KIND", "KIND")
        else ("ugc" if _builder_attr(builder_module, "UGC_TYPE") else None),
        "prop",
    )
    c_kind = _canonical_bake_kind(raw_kind)

    slug = str(
        spec.get("slug")
        or _builder_attr(builder_module, "SLUG", "ASSET_SLUG")
        or ad.name
        or "asset"
    ).strip()
    subcategory = str(
        spec.get("subcategory")
        or _builder_attr(builder_module, "SUBCATEGORY", "UGC_TYPE")
        or ""
    ).strip()
    ugc_type_raw = spec.get("ugc_type") or _builder_attr(builder_module, "UGC_TYPE")
    ugc_type = str(ugc_type_raw).strip().lower() if (ugc_type_raw and c_kind == "ugc") else None

    # scale_mode
    def _clean_scale(v: Any) -> str | None:
        if v is None:
            return None
        sv = str(v).strip().lower()
        return sv if sv in _VALID_SCALE_MODES else None

    scale_mode = _pick(
        "scale_mode",
        _clean_scale(cli_ns.scale_mode),
        _clean_scale(env_map.get("VELUM_SCALE_MODE") or env_map.get("VELUM_UGC_SCALE_MODE")),
        _clean_scale(spec.get("scale_mode")),
        _clean_scale(_builder_attr(builder_module, "SCALE_MODE", "DEFAULT_SCALE_MODE", "UGC_SCALE_MODE")),
        "normal",
    )

    # detail_tier
    def _clean_tier(v: Any) -> str | None:
        if v is None:
            return None
        tv = str(v).strip().lower()
        return tv if tv in _VALID_DETAIL_TIERS else None

    detail_tier = _pick(
        "detail_tier",
        _clean_tier(cli_ns.detail_tier),
        _clean_tier(env_map.get("VELUM_DETAIL_TIER")),
        _clean_tier(spec.get("detail_tier")),
        _clean_tier(_builder_attr(builder_module, "DETAIL_TIER", "DEFAULT_DETAIL_TIER")),
        "standard",
    )

    # bake_res & samples
    default_res = 1024 if c_kind in ("ugc", "retexture") else 2048
    bake_res = int(
        _pick(
            "bake_res",
            _parse_optional_int(cli_ns.bake_res, lo=128, hi=8192),
            _parse_optional_int(env_map.get("VELUM_BAKE_RES"), lo=128, hi=8192),
            _parse_optional_int(spec.get("bake_res"), lo=128, hi=8192),
            _parse_optional_int(_builder_attr(builder_module, "BAKE_RES", "FINAL_RES", "DEFAULT_BAKE_RES"), lo=128, hi=8192),
            default_res,
        )
    )
    samples = int(
        _pick(
            "samples",
            _parse_optional_int(cli_ns.samples, lo=1, hi=1024),
            _parse_optional_int(env_map.get("VELUM_BAKE_SAMPLES"), lo=1, hi=1024),
            _parse_optional_int(spec.get("bake_samples"), lo=1, hi=1024),
            _parse_optional_int(_builder_attr(builder_module, "BAKE_SAMPLES", "DEFAULT_BAKE_SAMPLES"), lo=1, hi=1024),
            48,
        )
    )

    # generate_lods / generate_variants / variants_count
    generate_lods = bool(
        _pick(
            "generate_lods",
            cli_ns.generate_lods,
            _parse_optional_bool(env_map.get("VELUM_GENERATE_LODS")),
            _parse_optional_bool(spec.get("generate_lods")),
            _parse_optional_bool(_builder_attr(builder_module, "DEFAULT_GENERATE_LODS", "GENERATE_LODS")),
            False,
        )
    )
    generate_variants = bool(
        _pick(
            "generate_variants",
            cli_ns.generate_variants,
            _parse_optional_bool(env_map.get("VELUM_GENERATE_VARIANTS")),
            _parse_optional_bool(spec.get("generate_variants")),
            _parse_optional_bool(_builder_attr(builder_module, "DEFAULT_GENERATE_VARIANTS", "GENERATE_VARIANTS")),
            False,
        )
    )
    variants_count = int(
        _pick(
            "variants_count",
            _parse_optional_int(cli_ns.variants_count, lo=1, hi=32),
            _parse_optional_int(env_map.get("VELUM_VARIANTS_COUNT"), lo=1, hi=32),
            _parse_optional_int(spec.get("variants_count"), lo=1, hi=32),
            _parse_optional_int(_builder_attr(builder_module, "VARIANTS_COUNT", "DEFAULT_VARIANTS_COUNT"), lo=1, hi=32),
            4 if generate_variants else 1,
        )
    )

    # lighting_mode
    def _clean_lighting(v: Any) -> str | None:
        if v is None:
            return None
        lv = str(v).strip().lower()
        return lv if lv in _VALID_LIGHTING_MODES else None

    default_lighting = (
        "daylight_outdoor"
        if c_kind == "building"
        else ("source_blend_actual" if c_kind == "retexture" else "studio_negative_fill")
    )
    lighting_mode = _pick(
        "lighting_mode",
        _clean_lighting(cli_ns.lighting_mode),
        _clean_lighting(env_map.get("VELUM_LIGHTING_MODE")),
        _clean_lighting(spec.get("lighting_mode")),
        _clean_lighting(_builder_attr(builder_module, "LIGHTING_MODE")),
        default_lighting,
    )

    # apply_arch_scale_4x (NEVER True for UGC, weapon, or retexture!)
    if c_kind in ("ugc", "weapon", "retexture"):
        apply_arch_scale_4x = False
        sources["apply_arch_scale_4x"] = "default"
    else:
        apply_arch_scale_4x = bool(
            _pick(
                "apply_arch_scale_4x",
                None,
                _parse_optional_bool(env_map.get("VELUM_APPLY_ARCH_SCALE_4X")),
                _parse_optional_bool(spec.get("apply_arch_scale_4x")),
                _parse_optional_bool(_builder_attr(builder_module, "APPLY_ARCH_SCALE_4X")),
                c_kind == "building",
            )
        )

    # hero_pose from asset_spec references (prefer explicit ref_index -> canonical_studio/primary role -> solved azimuth -> refs[0])
    eff_ref_idx = cli_ns.ref_index if cli_ns.ref_index is not None else ref_index
    refs = list(spec.get("references") or [])
    hero_pose: dict[str, Any] = {}
    chosen_ref: dict[str, Any] | None = None
    chosen_idx: int | None = None
    if refs:
        if eff_ref_idx is not None and 0 <= int(eff_ref_idx) < len(refs):
            chosen_idx = int(eff_ref_idx)
            chosen_ref = refs[chosen_idx]
        else:
            for idx, r in enumerate(refs):
                if isinstance(r, Mapping) and str(r.get("role") or "").strip().lower() in ("canonical_studio", "primary"):
                    chosen_idx = idx
                    chosen_ref = dict(r)
                    break
            if chosen_ref is None:
                for idx, r in enumerate(refs):
                    if isinstance(r, Mapping) and isinstance(r.get("camera"), Mapping) and r["camera"].get("azimuth_deg") is not None:
                        chosen_idx = idx
                        chosen_ref = dict(r)
                        break
            if chosen_ref is None and isinstance(refs[0], Mapping):
                chosen_idx = 0
                chosen_ref = dict(refs[0])
    if chosen_ref is not None and isinstance(chosen_ref.get("camera"), Mapping):
        hero_pose = dict(chosen_ref["camera"])
        if chosen_idx is not None:
            hero_pose.setdefault("ref_index", chosen_idx)
        if chosen_ref.get("filename"):
            hero_pose.setdefault("ref_filename", str(chosen_ref["filename"]))
        sources["hero_pose"] = "cli" if cli_ns.ref_index is not None else "asset_spec"
    elif isinstance(_builder_attr(builder_module, "HERO_POSE", "DEFAULT_HERO_POSE"), Mapping):
        hero_pose = dict(_builder_attr(builder_module, "HERO_POSE", "DEFAULT_HERO_POSE"))
        sources["hero_pose"] = "builder"
    else:
        hero_pose = {
            "type": "PERSP",
            "azimuth_deg": 35.0,
            "elevation_deg": 16.0,
            "lens_mm": 50.0,
            "distance_scale": 1.15,
        }
        sources["hero_pose"] = "default"

    return BakeContext(
        asset_dir=ad,
        slug=slug,
        kind=raw_kind,
        subcategory=subcategory,
        ugc_type=ugc_type,
        scale_mode=scale_mode,
        detail_tier=detail_tier,
        bake_res=bake_res,
        samples=samples,
        generate_lods=generate_lods,
        generate_variants=generate_variants,
        variants_count=variants_count,
        hero_pose=hero_pose,
        lighting_mode=lighting_mode,
        apply_arch_scale_4x=apply_arch_scale_4x,
        velum_forge_version=_get_canonical_vf_version(),
        spec=spec,
        sources=sources,
    )


def build_bake_report(
    ctx: BakeContext,
    *,
    textures: Mapping[str, Any] | None = None,
    lods: Mapping[str, Any] | None = None,
    variants: Mapping[str, Any] | None = None,
    export: Mapping[str, Any] | None = None,
    calibration: Mapping[str, Any] | None = None,
    extra: Mapping[str, Any] | None = None,
    out_path: str | Path | None = None,
) -> dict[str, Any]:
    """Construct (and optionally atomically write) a standardized Velum Forge bake report from `BakeContext`."""
    rep: dict[str, Any] = {
        "ok": True,
        "velum_forge_version": ctx.velum_forge_version,
        "asset": ctx.slug,
        "kind": ctx.kind,
        "subcategory": ctx.subcategory,
        "ugc_type": ctx.ugc_type,
        "scale_mode": ctx.scale_mode,
        "detail_tier": ctx.detail_tier,
        "bake_res": int(ctx.bake_res),
        "samples": int(ctx.samples),
        "lighting_mode": ctx.lighting_mode,
        "apply_arch_scale_4x": bool(ctx.apply_arch_scale_4x),
        "hero_pose": _json_safe(ctx.hero_pose),
        "generate_lods": bool(ctx.generate_lods),
        "generate_variants": bool(ctx.generate_variants),
        "variants_count": int(ctx.variants_count),
        "lods": _json_safe(lods or {}),
        "variants": _json_safe(variants or {}),
        "textures": _json_safe(textures or {}),
        "export": _json_safe(export or {}),
        "calibration": _json_safe(calibration or {}),
        "context_sources": dict(ctx.sources),
    }
    if extra:
        for k, v in extra.items():
            rep[str(k)] = _json_safe(v)

    if out_path is not None:
        p = Path(out_path).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f".__vf_rep_{os.getpid()}_{p.name}")
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(rep, indent=2) + "\n")
                fh.flush()
                try:
                    os.fsync(fh.fileno())
                except OSError:
                    pass
            for attempt in range(6):
                try:
                    os.replace(tmp, p)
                    break
                except PermissionError:
                    if attempt == 5:
                        raise
                    time.sleep(0.25)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
    return rep
