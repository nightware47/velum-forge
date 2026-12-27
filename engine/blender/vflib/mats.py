"""PBR material library.

Every material made here stores its flat game values as custom properties
(`sc_srgb`, `sc_roughness`, `sc_metallic`, `sc_role`, `sc_alpha`) so `palette.py` can bake a
game-ready texture atlas without parsing node trees. Procedural micro-detail (bump noise) is
render-only and never leaks into exports.

Roles: "solid" (palette textured), "paint" (recolorable plain MeshPart in Roblox),
"glass" (transparent Glass), "neon" (emissive Neon).
"""

from __future__ import annotations

from typing import Any, Mapping

try:
    import bpy
except ImportError:  # Pure-Python import / unit test inspection outside Blender
    bpy = None  # type: ignore[assignment]

import numpy as np


def srgb_to_linear(c):
    c = float(c)
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def linear_to_srgb(c):
    c = max(0.0, min(1.0, float(c)))
    return c * 12.92 if c <= 0.0031308 else 1.055 * (c ** (1.0 / 2.4)) - 0.055


def parse_color(color):
    """'#RRGGBB' or (r, g, b) in 0..1 sRGB -> sRGB tuple."""
    if isinstance(color, str):
        h = color.lstrip("#")
        return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return tuple(float(c) for c in color[:3])


def linear(color):
    return tuple(srgb_to_linear(c) for c in parse_color(color))


def bsdf(mat):
    return next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")


def output_node(mat):
    return next(n for n in mat.node_tree.nodes if n.type == "OUTPUT_MATERIAL")


def sock(node, *keys, output=False):
    socks = node.outputs if output else node.inputs
    for k in keys:
        for s in socks:
            if s.identifier == k or s.name == k:
                return s
    return None


def set_in(node, keys, value):
    if isinstance(keys, str):
        keys = (keys,)
    s = sock(node, *keys)
    if s is None or not hasattr(s, "default_value"):
        return False
    try:
        cur = s.default_value
        if hasattr(cur, "__len__") and not isinstance(value, (int, float)):
            n = len(cur)
            value = tuple(value)[:n] + (1.0,) * max(0, n - len(value))
        s.default_value = value
        return True
    except (TypeError, ValueError):
        return False


def _new_node_material(name):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    if getattr(mat, "node_tree", None) is None:
        try:
            mat.use_nodes = True  # deprecated (always on) in Blender 5.x (Gotcha #27)
        except (AttributeError, TypeError):
            pass
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (400, 0)
    b = nt.nodes.new("ShaderNodeBsdfPrincipled")
    b.location = (0, 0)
    nt.links.new(sock(b, "BSDF", output=True), sock(out, "Surface"))
    return mat, b


def _set_blend(mat, blended):
    for attr, val in (("surface_render_method", "BLENDED" if blended else "DITHERED"),
                      ("blend_method", "BLEND" if blended else "OPAQUE")):
        try:
            setattr(mat, attr, val)
        except (AttributeError, TypeError):
            pass


def pbr(name, color="#FFFFFF", roughness=0.5, metallic=0.0, *, coat=0.0, coat_roughness=0.05,
        transmission=0.0, ior=1.45, alpha=1.0, emission=None, emission_strength=0.0,
        specular=0.5, role="solid", roblox_material=None):
    """Create (or rebuild in place) a Principled material and record its game values."""
    mat, b = _new_node_material(name)
    srgb = parse_color(color)
    lin = tuple(srgb_to_linear(c) for c in srgb)
    set_in(b, "Base Color", lin + (1.0,))
    set_in(b, "Roughness", roughness)
    set_in(b, "Metallic", metallic)
    set_in(b, ("Specular IOR Level", "Specular"), specular)
    set_in(b, ("Coat Weight", "Clearcoat"), coat)
    set_in(b, ("Coat Roughness", "Clearcoat Roughness"), coat_roughness)
    set_in(b, ("Transmission Weight", "Transmission"), transmission)
    set_in(b, "IOR", ior)
    set_in(b, "Alpha", alpha)
    if emission is not None:
        set_in(b, ("Emission Color", "Emission"), linear(emission) + (1.0,))
        set_in(b, "Emission Strength", emission_strength)
    _set_blend(mat, alpha < 1.0 or transmission > 0.0)
    mat.diffuse_color = lin + (alpha,)
    mat.roughness = roughness
    mat.metallic = metallic
    mat["sc_srgb"] = list(srgb)
    mat["sc_roughness"] = float(roughness)
    mat["sc_metallic"] = float(metallic)
    mat["sc_alpha"] = float(alpha)
    mat["sc_role"] = role
    if roblox_material:
        mat["sc_roblox_material"] = roblox_material
    return mat


def add_bump_noise(mat, scale=150.0, strength=0.25, distance=0.002, kind="noise", detail=4.0,
                   roughness_variation=0.0):
    """Render-only micro detail: procedural bump (noise / voronoi) in object space."""
    nt = mat.node_tree
    b = bsdf(mat)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-900, -300)
    if kind == "voronoi":
        tex = nt.nodes.new("ShaderNodeTexVoronoi")
        height = sock(tex, "Distance", output=True)
    else:
        tex = nt.nodes.new("ShaderNodeTexNoise")
        set_in(tex, "Detail", detail)
        height = sock(tex, "Fac", output=True)
    tex.location = (-650, -300)
    set_in(tex, "Scale", scale)
    nt.links.new(sock(tc, "Object", output=True), sock(tex, "Vector"))
    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (-300, -300)
    set_in(bump, "Strength", strength)
    set_in(bump, "Distance", distance)
    nt.links.new(height, sock(bump, "Height"))
    nt.links.new(sock(bump, "Normal", output=True), sock(b, "Normal"))
    if roughness_variation > 0:
        base_r = mat.get("sc_roughness", 0.5)
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.location = (-300, -50)
        set_in(mr, "To Min", max(0.0, base_r - roughness_variation))
        set_in(mr, "To Max", min(1.0, base_r + roughness_variation))
        nt.links.new(height, sock(mr, "Value"))
        nt.links.new(sock(mr, "Result", output=True), sock(b, "Roughness"))
    return mat


# Flat game values. `detail` entries only affect renders.
PRESETS = {
    "gelcoat_white": dict(color="#F3F3EF", roughness=0.16, coat=0.7, roblox_material="SmoothPlastic"),
    "gelcoat_offwhite": dict(color="#E4E1D8", roughness=0.3, coat=0.3),
    "hull_bottom": dict(color="#EDEDE8", roughness=0.28, coat=0.4),
    "antifoul": dict(color="#1C2633", roughness=0.75),
    "paint_primary": dict(color="#00A6B4", roughness=0.14, coat=1.0, role="paint", roblox_material="SmoothPlastic"),
    "paint_accent": dict(color="#E8197D", roughness=0.14, coat=1.0, role="paint", roblox_material="SmoothPlastic"),
    "liner": dict(color="#ECEAE3", roughness=0.35, coat=0.2),
    "nonskid": dict(color="#D9D7CF", roughness=0.8,
                    detail=dict(kind="voronoi", scale=220.0, strength=0.35, distance=0.0015)),
    "vinyl_white": dict(color="#F2EFE7", roughness=0.42,
                        detail=dict(scale=420.0, strength=0.12, distance=0.0008, roughness_variation=0.06)),
    "vinyl_accent": dict(color="#00A6B4", roughness=0.42,
                         detail=dict(scale=420.0, strength=0.12, distance=0.0008)),
    "vinyl_dark": dict(color="#2A2D33", roughness=0.5,
                       detail=dict(scale=420.0, strength=0.12, distance=0.0008)),
    "piping": dict(color="#1E2024", roughness=0.45),
    "chrome": dict(color="#E9EBEE", roughness=0.07, metallic=1.0, roblox_material="Metal"),
    "stainless": dict(color="#C6CACE", roughness=0.24, metallic=1.0, roblox_material="Metal"),
    "black_plastic": dict(color="#1B1C1F", roughness=0.42),
    "dash_black": dict(color="#141518", roughness=0.75),
    "rubber": dict(color="#121212", roughness=0.85),
    "rubrail": dict(color="#2C2E33", roughness=0.4),
    "glass_tint": dict(color="#33474D", roughness=0.03, transmission=0.85, alpha=0.4, role="glass",
                       roblox_material="Glass"),
    "screen": dict(color="#06121A", roughness=0.08, emission="#103A55", emission_strength=1.5),
    "gauge_face": dict(color="#0E1013", roughness=0.25),
    "gauge_ring": dict(color="#D8DADC", roughness=0.12, metallic=1.0),
    "nav_red": dict(color="#FF2020", roughness=0.1, emission="#FF2020", emission_strength=6.0, role="neon",
                    roblox_material="Neon"),
    "nav_green": dict(color="#20FF50", roughness=0.1, emission="#20FF50", emission_strength=6.0, role="neon",
                      roblox_material="Neon"),
    "nav_white": dict(color="#FFFFFF", roughness=0.1, emission="#FFFFFF", emission_strength=6.0, role="neon",
                      roblox_material="Neon"),
    "teak": dict(color="#9A6A3D", roughness=0.62,
                 detail=dict(scale=60.0, strength=0.15, distance=0.001)),
    "drive_grey": dict(color="#2A2C30", roughness=0.32, metallic=0.4),
    "prop_steel": dict(color="#B9BCC0", roughness=0.2, metallic=1.0),
    "carbon": dict(color="#1F2124", roughness=0.3),
    "decal_dark": dict(color="#1A1D22", roughness=0.3),
}


def preset(key, name=None, **overrides):
    """Material from `PRESETS[key]`; any pbr() kwarg can be overridden (e.g. color=)."""
    kw = dict(PRESETS[key])
    detail = kw.pop("detail", None)
    kw.update(overrides)
    mat = pbr(name or ("SC_" + key), **kw)
    if detail:
        add_bump_noise(mat, **detail)
    return mat


def library(keys, prefix="SC_", **per_key_overrides):
    """Build several presets at once -> dict key -> material.

    library(["chrome", "paint_primary"], paint_primary=dict(color="#FF0000"))
    """
    out = {}
    for k in keys:
        out[k] = preset(k, prefix + k, **per_key_overrides.get(k, {}))
    return out


def assign(ob, mats):
    """Append material(s) to the mesh's slots (mesh-level so they survive joins/exports)."""
    if not isinstance(mats, (list, tuple)):
        mats = [mats]
    for m in mats:
        if m is not None:
            ob.data.materials.append(m)
    return ob


def make_wall_aligned_coords(nt, tex_coord_node=None, *, source="Object"):
    """Build world/object wall-aligned `(U = X + Y, V = Z, 0)` coordinates for 2D procedural shaders.

    Prevents the classic Blender `ShaderNodeTexBrick` / `ShaderNodeTexChecker` vertical-wall bug where
    raw XY `Object`/`Generated` coords produce vertical stripes on `±X` walls and flat solid smears
    on `±Y` walls. Works seamlessly on North/South (`±Y`), East/West (`±X`), and L-corner walls!
    """
    tc = tex_coord_node if tex_coord_node is not None else nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(sock(tc, source, output=True), sock(sep, "Vector"))
    add_xy = nt.nodes.new("ShaderNodeMath")
    add_xy.operation = "ADD"
    nt.links.new(sock(sep, "X", output=True), add_xy.inputs[0])
    nt.links.new(sock(sep, "Y", output=True), add_xy.inputs[1])
    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(sock(add_xy, "Value", output=True), sock(comb, "X"))
    nt.links.new(sock(sep, "Z", output=True), sock(comb, "Y"))
    return sock(comb, "Vector", output=True)


def wall_subway_tile(
    name,
    col_a="#F2EDE4",
    col_b="#E7E0D4",
    col_grout="#A8A094",
    *,
    scale=3.2,
    brick_width=0.72,
    row_height=0.24,
    mortar_size=0.016,
    mortar_smooth=0.18,
    roughness=0.20,
    coat=0.65,
    bump_strength=0.14,
):
    """Universal horizontal staggered ceramic subway-tile / masonry wall PBR material.

    Uses `make_wall_aligned_coords()` so horizontal brick courses wrap cleanly around every
    `±X` and `±Y` wall without vertical striping or flat-wall smearing.
    """
    mat, b = _new_node_material(name)
    nt = mat.node_tree
    vec_out = make_wall_aligned_coords(nt, source="Object")

    brick = nt.nodes.new("ShaderNodeTexBrick")
    brick.offset = 0.5
    set_in(brick, "Scale", scale)
    set_in(brick, "Brick Width", brick_width)
    set_in(brick, "Row Height", row_height)
    set_in(brick, "Mortar Size", mortar_size)
    set_in(brick, "Mortar Smooth", mortar_smooth)
    set_in(brick, "Color1", linear(col_a) + (1.0,))
    set_in(brick, "Color2", linear(col_b) + (1.0,))
    set_in(brick, "Mortar", linear(col_grout) + (1.0,))
    nt.links.new(vec_out, sock(brick, "Vector"))

    nt.links.new(sock(brick, "Color", output=True), sock(b, "Base Color"))
    set_in(b, "Roughness", roughness)
    set_in(b, ("Coat Weight", "Clearcoat"), coat)
    set_in(b, ("Coat Roughness", "Clearcoat Roughness"), 0.08)

    bump = nt.nodes.new("ShaderNodeBump")
    set_in(bump, "Strength", bump_strength)
    set_in(bump, "Distance", 0.003)
    nt.links.new(sock(brick, "Fac", output=True), sock(bump, "Height"))
    nt.links.new(sock(bump, "Normal", output=True), sock(b, "Normal"))

    srgb = parse_color(col_a)
    mat["sc_srgb"] = list(srgb)
    mat["sc_roughness"] = float(roughness)
    mat["sc_metallic"] = 0.0
    mat["sc_role"] = "solid"
    mat["vf_wall_aligned_tile"] = True
    return mat


def _srgb_to_linear_np(arr: np.ndarray) -> np.ndarray:
    a = np.clip(np.asarray(arr, dtype=np.float32), 0.0, 1.0)
    return np.where(a <= 0.04045, a / 12.92, np.power(np.maximum((a + 0.055) / 1.055, 1e-8), 2.4)).astype(np.float32)


def _linear_to_srgb_np(arr: np.ndarray) -> np.ndarray:
    a = np.clip(np.asarray(arr, dtype=np.float32), 0.0, 1.0)
    return np.where(a <= 0.0031308, a * 12.92, 1.055 * np.power(np.maximum(a, 1e-8), 1.0 / 2.4) - 0.055).astype(np.float32)


def _calib_field(calib_entry: Mapping[str, Any] | Any, key: str, default: Any = None) -> Any:
    if isinstance(calib_entry, Mapping):
        return calib_entry.get(key, default)
    return getattr(calib_entry, key, default)


def apply_pbr_calibration(
    mat_or_array: Any,
    calib_entry: Mapping[str, Any] | Any,
    *,
    strength: float = 1.0,
    input_is_srgb: bool = False,
) -> Any:
    """Apply closed-loop AgX/EEVEE PBR calibration multipliers to a Blender Material or NumPy RGB/RGBA array.

    Blender `bpy.types.Material` path:
      - Linked `Base Color`: inserts unclamped HDR `ShaderNodeVectorMath(operation="MULTIPLY")` (`[0.18, 4.5]`,
        immune to Blender 5.2+ `ShaderNodeMix` Gotcha #1 socket collision!) + `MAXIMUM (0, 0, 0)` +
        dielectric `MINIMUM (0.85, 0.85, 0.85)`. Re-calling updates the tagged node idempotently.
      - Unlinked `Base Color`: scales scene-linear socket values in-place, enforces physical dielectric
        `[0.0018, 0.85]` or metallic `[0.0, 0.98]` bounds, and syncs `mat.diffuse_color` & `mat["sc_srgb"]`.
      - `Roughness` / `Metallic` / `Specular IOR Level` (Gotcha #12 matte sky-glare): adjusts cleanly
        within `[0.04, 0.98]` roughness and bimodal metallic (`<=0.08` or `>=0.85`).

    Pure-Python `np.ndarray` path:
      - Scales RGB in scene-linear space (preserving any alpha channel), enforces dielectric `[0.0018, 0.85]`
        or metallic `[0.0, 0.98]` caps, and encodes once via IEC 61966-2-1 sRGB when `dtype == uint8` or
        `input_is_srgb=True`.
    """
    s = max(0.0, min(1.0, float(strength)))
    raw_mult = _calib_field(calib_entry, "base_color_mult", (1.0, 1.0, 1.0))
    if isinstance(raw_mult, (int, float)):
        raw_mult = (float(raw_mult), float(raw_mult), float(raw_mult))
    elif raw_mult is None or len(raw_mult) < 3:
        raw_mult = (1.0, 1.0, 1.0)
    clamped_m = tuple(max(0.18, min(4.5, float(raw_mult[i]))) for i in range(3))
    eff_m = tuple(float(m ** s) for m in clamped_m)

    r_delta_raw = _calib_field(calib_entry, "roughness_delta", None)
    r_target_raw = _calib_field(calib_entry, "roughness_target", None)
    m_target_raw = _calib_field(calib_entry, "metallic_target", None)
    spec_ior_raw = _calib_field(calib_entry, "specular_ior_level", None)
    explicit_metal = _calib_field(calib_entry, "is_metallic", None)

    # 1. Pure-Python NumPy RGB / RGBA array path
    if isinstance(mat_or_array, np.ndarray):
        arr = mat_or_array
        if arr.ndim < 1 or arr.shape[-1] < 3:
            raise ValueError(f"apply_pbr_calibration expects an RGB/RGBA ndarray (got shape {arr.shape})")
        was_u8 = arr.dtype == np.uint8
        use_srgb = bool(input_is_srgb or was_u8)
        rgb = (arr[..., :3].astype(np.float32) / 255.0) if was_u8 else arr[..., :3].astype(np.float32)
        lin = _srgb_to_linear_np(rgb) if use_srgb else np.maximum(rgb, 0.0)

        is_metal = (
            bool(explicit_metal)
            if explicit_metal is not None
            else (m_target_raw is not None and float(m_target_raw) >= 0.5)
        )
        mul_vec = np.array(eff_m, dtype=np.float32).reshape((1,) * (lin.ndim - 1) + (3,))
        lin_cal = np.maximum(lin * mul_vec, 0.0)
        if is_metal:
            lin_cal = np.minimum(lin_cal, 0.98)
        else:
            # Dielectric energy conservation: non-black pixels clamped into [0.0018, 0.85]
            nz_mask = np.max(lin, axis=-1, keepdims=True) > 1e-6
            lin_cal = np.minimum(lin_cal, 0.85)
            lin_cal = np.where(nz_mask, np.maximum(lin_cal, 0.0018), lin_cal)

        out_rgb = _linear_to_srgb_np(lin_cal) if use_srgb else lin_cal.astype(np.float32)
        if was_u8:
            out_rgb_u8 = np.clip(out_rgb * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
            if arr.shape[-1] > 3:
                return np.concatenate([out_rgb_u8, arr[..., 3:].copy()], axis=-1)
            return out_rgb_u8
        if arr.shape[-1] > 3:
            return np.concatenate([out_rgb.astype(arr.dtype, copy=False), arr[..., 3:].copy()], axis=-1)
        return out_rgb.astype(np.float32, copy=False)

    # 2. Blender Material path (Principled BSDF node tree)
    mat = mat_or_array
    if getattr(mat, "node_tree", None) is None:
        try:
            mat.use_nodes = True  # Gotcha #27 safe guard
        except (AttributeError, TypeError):
            pass
    nt = getattr(mat, "node_tree", None)
    if nt is None:
        raise ValueError("apply_pbr_calibration requires a Blender Material with a node_tree or a NumPy array")
    b = bsdf(mat)
    bc_sock = sock(b, "Base Color")
    r_sock = sock(b, "Roughness")
    m_sock = sock(b, "Metallic")
    sp_sock = sock(b, "Specular IOR Level", "Specular")

    if explicit_metal is not None:
        is_metal = bool(explicit_metal)
    elif m_target_raw is not None:
        is_metal = float(m_target_raw) >= 0.5
    elif m_sock is not None and not getattr(m_sock, "is_linked", False):
        is_metal = float(m_sock.default_value) >= 0.5
    else:
        is_metal = float(mat.get("sc_metallic", 0.0)) >= 0.5

    # Base Color calibration (HDR VectorMath MULTIPLY on linked sockets; linear scale on unlinked)
    if bc_sock is not None and any(abs(m - 1.0) > 1e-4 for m in eff_m):
        if getattr(bc_sock, "is_linked", False):
            existing_mul = nt.nodes.get("VF_Calib_ColorMul")
            if existing_mul is not None and getattr(existing_mul, "operation", None) == "MULTIPLY":
                existing_mul.inputs[1].default_value = eff_m
                lo_node = nt.nodes.get("VF_Calib_ColorMinZero")
                hi_node = nt.nodes.get("VF_Calib_ColorDielectricCap")
                if lo_node is not None:
                    lo_out = sock(lo_node, "Vector", output=True) or lo_node.outputs[0]
                    if is_metal:
                        for lk in list(bc_sock.links):
                            nt.links.remove(lk)
                        nt.links.new(lo_out, bc_sock)
                    else:
                        if hi_node is None:
                            hi_node = nt.nodes.new("ShaderNodeVectorMath")
                            hi_node.name = "VF_Calib_ColorDielectricCap"
                            hi_node.operation = "MINIMUM"
                            hi_node.inputs[1].default_value = (0.85, 0.85, 0.85)
                            hi_node.location = (b.location[0] - 120, b.location[1] + 220)
                        for lk in list(hi_node.inputs[0].links):
                            nt.links.remove(lk)
                        for lk in list(bc_sock.links):
                            nt.links.remove(lk)
                        nt.links.new(lo_out, hi_node.inputs[0])
                        nt.links.new(sock(hi_node, "Vector", output=True) or hi_node.outputs[0], bc_sock)
            else:
                src_sock = bc_sock.links[0].from_socket
                for lk in list(bc_sock.links):
                    nt.links.remove(lk)
                mul = nt.nodes.new("ShaderNodeVectorMath")
                mul.name = "VF_Calib_ColorMul"
                mul.operation = "MULTIPLY"
                mul.inputs[1].default_value = eff_m
                mul.location = (b.location[0] - 460, b.location[1] + 220)

                lo_clip = nt.nodes.new("ShaderNodeVectorMath")
                lo_clip.name = "VF_Calib_ColorMinZero"
                lo_clip.operation = "MAXIMUM"
                lo_clip.inputs[1].default_value = (0.0, 0.0, 0.0)
                lo_clip.location = (b.location[0] - 290, b.location[1] + 220)

                nt.links.new(src_sock, mul.inputs[0])
                nt.links.new(sock(mul, "Vector", output=True) or mul.outputs[0], lo_clip.inputs[0])
                lo_out = sock(lo_clip, "Vector", output=True) or lo_clip.outputs[0]

                if not is_metal:
                    hi_clip = nt.nodes.new("ShaderNodeVectorMath")
                    hi_clip.name = "VF_Calib_ColorDielectricCap"
                    hi_clip.operation = "MINIMUM"
                    hi_clip.inputs[1].default_value = (0.85, 0.85, 0.85)
                    hi_clip.location = (b.location[0] - 120, b.location[1] + 220)
                    nt.links.new(lo_out, hi_clip.inputs[0])
                    nt.links.new(sock(hi_clip, "Vector", output=True) or hi_clip.outputs[0], bc_sock)
                else:
                    nt.links.new(lo_out, bc_sock)
        else:
            cur = tuple(float(c) for c in bc_sock.default_value)
            lo_cap = 0.0 if is_metal else 0.0018
            hi_cap = 0.98 if is_metal else 0.85
            scaled = [
                max(lo_cap if cur[i] > 1e-6 else 0.0, min(hi_cap, cur[i] * eff_m[i]))
                for i in range(3)
            ]
            alpha = cur[3] if len(cur) >= 4 else 1.0
            bc_sock.default_value = (scaled[0], scaled[1], scaled[2], alpha)
            try:
                mat.diffuse_color = (scaled[0], scaled[1], scaled[2], alpha)
            except Exception:
                pass
            mat["sc_srgb"] = [linear_to_srgb(scaled[0]), linear_to_srgb(scaled[1]), linear_to_srgb(scaled[2])]

    # Roughness calibration
    if r_sock is not None and (r_delta_raw is not None or r_target_raw is not None):
        if getattr(r_sock, "is_linked", False):
            if r_delta_raw is not None:
                r_delta_eff = float(r_delta_raw) * s
            else:
                base_r = float(mat.get("sc_roughness", 0.5))
                r_delta_eff = (float(r_target_raw) - base_r) * s
            if abs(r_delta_eff) > 1e-4:
                r_add = nt.nodes.get("VF_Calib_RoughAdd")
                if r_add is not None and getattr(r_add, "operation", None) == "ADD":
                    r_add.inputs[1].default_value = r_delta_eff
                else:
                    src_r = r_sock.links[0].from_socket
                    for lk in list(r_sock.links):
                        nt.links.remove(lk)
                    r_add = nt.nodes.new("ShaderNodeMath")
                    r_add.name = "VF_Calib_RoughAdd"
                    r_add.operation = "ADD"
                    r_add.inputs[1].default_value = r_delta_eff
                    r_add.location = (b.location[0] - 320, b.location[1] - 40)

                    r_clamp = nt.nodes.new("ShaderNodeClamp")
                    r_clamp.name = "VF_Calib_RoughClamp"
                    r_clamp.clamp_type = "MINMAX"
                    set_in(r_clamp, "Min", 0.04)
                    set_in(r_clamp, "Max", 0.98)
                    r_clamp.location = (b.location[0] - 140, b.location[1] - 40)

                    nt.links.new(src_r, r_add.inputs[0])
                    nt.links.new(sock(r_add, "Value", output=True) or r_add.outputs[0], sock(r_clamp, "Value") or r_clamp.inputs[0])
                    nt.links.new(sock(r_clamp, "Result", output=True) or r_clamp.outputs[0], r_sock)
        else:
            cur_r = float(r_sock.default_value)
            if r_delta_raw is not None:
                new_r = cur_r + float(r_delta_raw) * s
            else:
                new_r = cur_r * (1.0 - s) + float(r_target_raw) * s
            new_r = max(0.04, min(0.98, new_r))
            r_sock.default_value = new_r
            try:
                mat.roughness = new_r
            except Exception:
                pass
            mat["sc_roughness"] = float(new_r)

    # Metallic bimodal-safe calibration (unlinked only to avoid breaking metalness mask textures)
    if m_sock is not None and m_target_raw is not None and not getattr(m_sock, "is_linked", False):
        mt = float(m_target_raw)
        bimodal_m = max(0.85, min(1.0, mt)) if mt >= 0.5 else max(0.0, min(0.08, mt))
        cur_m = float(m_sock.default_value)
        new_m = bimodal_m if s >= 0.5 else cur_m
        m_sock.default_value = new_m
        try:
            mat.metallic = new_m
        except Exception:
            pass
        mat["sc_metallic"] = float(new_m)

    # Specular IOR Level (Gotcha #12 matte fabric sky-glare guard)
    if sp_sock is not None and spec_ior_raw is not None and not getattr(sp_sock, "is_linked", False):
        cur_sp = float(sp_sock.default_value)
        tgt_sp = max(0.0, min(1.0, float(spec_ior_raw)))
        sp_sock.default_value = cur_sp * (1.0 - s) + tgt_sp * s

    mat["vf_pbr_calibrated"] = True
    return mat


def build_architectural_glass_material(
    name: str,
    *,
    tint: tuple[float, float, float, float] | tuple[float, float, float] | str = (0.86, 0.93, 0.96, 1.0),
    min_reflect: float = 0.05,
    max_reflect: float = 0.30,
    blend: float = 0.22,
    roughness: float = 0.015,
    shadow_bypass: bool = True,
) -> Any:
    """Build crystal-clear architectural thin-slab glass immune to Blender 5.x grazing-angle backface TIR.

    Why NOT `ShaderNodeFresnel`? On double-sided thin architectural glass slabs (balustrades, sneeze
    shields, turnstile gates, panoramic glazing), `ShaderNodeFresnel` evaluates `1/IOR` on interior
    backfaces and hits Total Internal Reflection (`1.0` pitch-black mirror) at grazing angles!

    Uses symmetric `ShaderNodeLayerWeight` (`Facing`, `Blend=blend`) clamped strictly via
    `ShaderNodeMath(MAXIMUM, min_reflect)` -> `ShaderNodeMath(MINIMUM, max_reflect)` driving
    `ShaderNodeMixShader(Transparent BSDF, Glossy BSDF)` plus optional `ShaderNodeLightPath -> Is Shadow Ray`
    bypass so exterior sunlight streams cleanly into interiors with zero milky fog or grazing black-out.
    """
    if bpy is None:
        raise RuntimeError("build_architectural_glass_material requires running inside Blender.")

    if isinstance(tint, str):
        srgb = parse_color(tint)
        lin_rgb = tuple(srgb_to_linear(c) for c in srgb)
        tint_rgba = (lin_rgb[0], lin_rgb[1], lin_rgb[2], 1.0)
    else:
        t_vals = tuple(float(c) for c in tint)
        if len(t_vals) >= 4:
            tint_rgba = (t_vals[0], t_vals[1], t_vals[2], t_vals[3])
        elif len(t_vals) == 3:
            tint_rgba = (t_vals[0], t_vals[1], t_vals[2], 1.0)
        else:
            raise ValueError(f"tint must be an RGB/RGBA tuple or '#RRGGBB' string, got {tint!r}")
        srgb = tuple(linear_to_srgb(c) for c in tint_rgba[:3])

    lo_r = max(0.0, min(1.0, float(min_reflect)))
    hi_r = max(lo_r, min(1.0, float(max_reflect)))
    bl = max(0.001, min(0.999, float(blend)))
    rgh = max(0.0, min(1.0, float(roughness)))

    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    if getattr(mat, "node_tree", None) is None:
        try:
            mat.use_nodes = True  # Gotcha #27 safe guard
        except (AttributeError, TypeError):
            pass
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (760, 0)

    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    tr.location = (-20, 140)
    set_in(tr, "Color", tint_rgba)

    gl = nt.nodes.new("ShaderNodeBsdfGlossy")
    gl.location = (-20, -100)
    set_in(gl, "Color", (1.0, 1.0, 1.0, 1.0))
    set_in(gl, "Roughness", rgh)

    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.location = (-480, 260)
    set_in(lw, "Blend", bl)

    # Strictly clamp symmetric Layer Weight (Facing) into [min_reflect, max_reflect] -> ZERO backface TIR!
    m_max = nt.nodes.new("ShaderNodeMath")
    m_max.operation = "MAXIMUM"
    m_max.location = (-260, 260)
    m_max.inputs[1].default_value = lo_r
    nt.links.new(sock(lw, "Facing", output=True), m_max.inputs[0])

    m_min = nt.nodes.new("ShaderNodeMath")
    m_min.operation = "MINIMUM"
    m_min.location = (-60, 260)
    m_min.inputs[1].default_value = hi_r
    nt.links.new(sock(m_max, "Value", output=True), m_min.inputs[0])

    mix_vis = nt.nodes.new("ShaderNodeMixShader")
    mix_vis.location = (240, 40)
    nt.links.new(sock(m_min, "Value", output=True), mix_vis.inputs[0])
    nt.links.new(sock(tr, "BSDF", output=True), mix_vis.inputs[1])
    nt.links.new(sock(gl, "BSDF", output=True), mix_vis.inputs[2])

    if shadow_bypass:
        lp = nt.nodes.new("ShaderNodeLightPath")
        lp.location = (220, 260)
        mix_shd = nt.nodes.new("ShaderNodeMixShader")
        mix_shd.location = (500, 40)
        nt.links.new(sock(lp, "Is Shadow Ray", output=True), mix_shd.inputs[0])
        nt.links.new(sock(mix_vis, "Shader", output=True), mix_shd.inputs[1])
        nt.links.new(sock(tr, "BSDF", output=True), mix_shd.inputs[2])
        nt.links.new(sock(mix_shd, "Shader", output=True), sock(out, "Surface"))
    else:
        nt.links.new(sock(mix_vis, "Shader", output=True), sock(out, "Surface"))

    _set_blend(mat, True)
    alpha_est = max(0.12, min(0.65, 0.5 * (lo_r + hi_r)))
    try:
        mat.diffuse_color = (tint_rgba[0], tint_rgba[1], tint_rgba[2], alpha_est)
        mat.roughness = rgh
        mat.metallic = 0.0
    except Exception:
        pass
    mat["sc_srgb"] = list(srgb)
    mat["sc_roughness"] = float(rgh)
    mat["sc_metallic"] = 0.0
    mat["sc_alpha"] = float(alpha_est)
    mat["sc_role"] = "glass"
    mat["sc_roblox_material"] = "Glass"
    mat["vf_arch_glass"] = True
    return mat


def build_woven_linen_material(
    name: str = "Interior_Linen_Ivory",
    *,
    base_color: tuple[float, float, float] | str = (0.86, 0.83, 0.77),
    weave_scale: float = 420.0,
    roughness: float = 0.84,
    sheen: float = 0.45,
    bump_strength: float = 0.06,
    specular_ior: float = 0.25,
) -> Any:
    """Create a physically accurate high-frequency woven Belgian linen cloth material (v3.2).

    Uses orthogonal X/Y warp-weft `ShaderNodeTexWave` bands + subtle yarn slub noise driving
    micro-bump and Principled BSDF `Sheen Weight`, keeping `Roughness` matte (`~0.80..0.88`)
    so folded dining napkins read as authentic woven cloth instead of glossy leather or plastic.
    """
    if bpy is None:
        raise RuntimeError("build_woven_linen_material requires running inside Blender.")

    srgb = parse_color(base_color)
    lin = tuple(srgb_to_linear(c) for c in srgb)
    lin_dark = tuple(max(0.0, c * 0.92) for c in lin)
    lin_light = tuple(min(1.0, c * 1.04) for c in lin)

    rgh = max(0.0, min(1.0, float(roughness)))
    shn = max(0.0, min(1.0, float(sheen)))
    bst = max(0.0, min(1.0, float(bump_strength)))
    w_scl = max(10.0, float(weave_scale))
    spec = max(0.0, min(1.0, float(specular_ior)))

    mat, b = _new_node_material(name)
    nt = mat.node_tree

    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-980, 0)

    # Warp (X) and Weft (Y) orthogonal thread bands
    wx = nt.nodes.new("ShaderNodeTexWave")
    wx.location = (-720, 180)
    wx.wave_type = "BANDS"
    wx.bands_direction = "X"
    wx.wave_profile = "SIN"
    set_in(wx, "Scale", w_scl)
    set_in(wx, "Distortion", 1.1)
    set_in(wx, "Detail", 2.0)
    nt.links.new(sock(tc, "Object", output=True), sock(wx, "Vector"))

    wy = nt.nodes.new("ShaderNodeTexWave")
    wy.location = (-720, -120)
    wy.wave_type = "BANDS"
    wy.bands_direction = "Y"
    wy.wave_profile = "SIN"
    set_in(wy, "Scale", w_scl)
    set_in(wy, "Distortion", 1.1)
    set_in(wy, "Detail", 2.0)
    nt.links.new(sock(tc, "Object", output=True), sock(wy, "Vector"))

    # Combine orthogonal warp + weft into woven height field
    weave_mix = nt.nodes.new("ShaderNodeMath")
    weave_mix.operation = "MULTIPLY_ADD"
    weave_mix.location = (-460, 40)
    nt.links.new(sock(wx, "Fac", output=True), weave_mix.inputs[0])
    weave_mix.inputs[1].default_value = 0.55
    nt.links.new(sock(wy, "Fac", output=True), weave_mix.inputs[2])

    # Subtle macro yarn slub noise for organic woven variation
    slub = nt.nodes.new("ShaderNodeTexNoise")
    slub.location = (-720, -400)
    set_in(slub, "Scale", w_scl * 0.12)
    set_in(slub, "Detail", 4.0)
    set_in(slub, "Roughness", 0.65)
    nt.links.new(sock(tc, "Object", output=True), sock(slub, "Vector"))

    height_add = nt.nodes.new("ShaderNodeMath")
    height_add.operation = "MULTIPLY_ADD"
    height_add.location = (-280, -80)
    nt.links.new(sock(slub, "Fac", output=True), height_add.inputs[0])
    height_add.inputs[1].default_value = 0.25
    nt.links.new(sock(weave_mix, "Value", output=True), height_add.inputs[2])

    # Subtle base-color yarn shade modulation (Gotcha #1: Mix data_type='RGBA')
    col_mix = nt.nodes.new("ShaderNodeMix")
    col_mix.data_type = "RGBA"
    col_mix.location = (-220, 220)
    nt.links.new(sock(weave_mix, "Value", output=True), col_mix.inputs[0])
    col_mix.inputs[6].default_value = lin_dark + (1.0,)
    col_mix.inputs[7].default_value = lin_light + (1.0,)
    nt.links.new(col_mix.outputs[2], sock(b, "Base Color"))

    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (-160, -140)
    set_in(bump, "Strength", bst)
    set_in(bump, "Distance", 0.0008)
    nt.links.new(sock(height_add, "Value", output=True), sock(bump, "Height"))
    nt.links.new(sock(bump, "Normal", output=True), sock(b, "Normal"))

    set_in(b, "Roughness", rgh)
    set_in(b, "Metallic", 0.0)
    set_in(b, ("Specular IOR Level", "Specular"), spec)
    set_in(b, ("Sheen Weight", "Sheen"), shn)
    set_in(b, "Sheen Roughness", 0.55)

    _set_blend(mat, False)
    try:
        mat.diffuse_color = lin + (1.0,)
        mat.roughness = rgh
        mat.metallic = 0.0
    except Exception:
        pass
    mat["sc_srgb"] = list(srgb)
    mat["sc_roughness"] = rgh
    mat["sc_metallic"] = 0.0
    mat["sc_alpha"] = 1.0
    mat["sc_role"] = "solid"
    mat["sc_roblox_material"] = "Fabric"
    mat["vf_material_role"] = "linen"
    return mat


def build_glazed_porcelain_material(
    name: str = "Interior_Porcelain_Ivory",
    *,
    base_color: tuple[float, float, float] | str = (0.95, 0.93, 0.89),
    roughness: float = 0.10,
    coat_weight: float = 0.85,
    coat_roughness: float = 0.04,
    subsurface_weight: float = 0.08,
    specular_ior: float = 0.52,
    ior: float = 1.52,
) -> Any:
    """Create a kiln-glazed fine bone-china porcelain material with subtle clearcoat & SSS (v3.2)."""
    if bpy is None:
        raise RuntimeError("build_glazed_porcelain_material requires running inside Blender.")

    srgb = parse_color(base_color)
    lin = tuple(srgb_to_linear(c) for c in srgb)
    rgh = max(0.0, min(1.0, float(roughness)))
    cw = max(0.0, min(1.0, float(coat_weight)))
    crgh = max(0.0, min(1.0, float(coat_roughness)))
    sss = max(0.0, min(1.0, float(subsurface_weight)))
    spec = max(0.0, min(1.0, float(specular_ior)))

    mat, b = _new_node_material(name)
    nt = mat.node_tree

    set_in(b, "Base Color", lin + (1.0,))
    set_in(b, "Roughness", rgh)
    set_in(b, "Metallic", 0.0)
    set_in(b, "IOR", float(ior))
    set_in(b, ("Specular IOR Level", "Specular"), spec)
    set_in(b, ("Coat Weight", "Clearcoat"), cw)
    set_in(b, ("Coat Roughness", "Clearcoat Roughness"), crgh)
    set_in(b, ("Subsurface Weight", "Subsurface"), sss)
    set_in(b, "Subsurface Scale", 0.004)

    # Subtle kiln-glaze micro-ripple so bright specular highlights feel organic ceramic
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-620, -180)
    ns = nt.nodes.new("ShaderNodeTexNoise")
    ns.location = (-400, -180)
    set_in(ns, "Scale", 38.0)
    set_in(ns, "Detail", 3.0)
    set_in(ns, "Roughness", 0.45)
    nt.links.new(sock(tc, "Object", output=True), sock(ns, "Vector"))

    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (-180, -180)
    set_in(bump, "Strength", 0.008)
    set_in(bump, "Distance", 0.0003)
    nt.links.new(sock(ns, "Fac", output=True), sock(bump, "Height"))
    nt.links.new(sock(bump, "Normal", output=True), sock(b, "Normal"))

    _set_blend(mat, False)
    try:
        mat.diffuse_color = lin + (1.0,)
        mat.roughness = rgh
        mat.metallic = 0.0
    except Exception:
        pass
    mat["sc_srgb"] = list(srgb)
    mat["sc_roughness"] = rgh
    mat["sc_metallic"] = 0.0
    mat["sc_alpha"] = 1.0
    mat["sc_role"] = "solid"
    mat["sc_roblox_material"] = "SmoothPlastic"
    mat["vf_material_role"] = "porcelain"
    return mat
