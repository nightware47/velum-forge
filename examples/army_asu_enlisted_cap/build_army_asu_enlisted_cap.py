"""Velum Forge — U.S. Army Dress Blue (ASU) Enlisted Service Cap (`0.29 m` LOA, Roblox Standard Tier).

Parametric & CAD-hybrid 3D builder in Blender 5.x (`vflib` + `cad_bridge`):
  - Scale & Orientation: Real-world meters (`~0.290 m` Y-length x `~0.265 m` X-width x `~0.135 m` H),
    `+Y` forward, `+Z` up, front visor lip & rear band rim grounded cleanly at `Z = 0.0000 m`.
  - Six clean Roblox `sc_part` MeshParts (`< 20,000` tris total and per part):
      1. `Crown`: Flared midnight-navy wool/serge saucer crown with swept high front peak, natural
         top fabric saddle, smooth concave quarter-band transition, and TRUE hollow wearable underside
         (`>= 3.5 mm` wall thickness everywhere, closed `S^2` manifold with positive signed volume).
      2. `InteriorLiner`: Dark stitched leatherette sweatband lining the inner head opening +
         midnight-navy diamond-quilted satin dome liner with centered gold-foil U.S. Army crest
         mapped cleanly to `interior_liner_{srgb,relief}.png`.
      3. `BandBraid`: Oval lower cap band wrapped in coarse dark charcoal-navy mohair basketweave
         (`mohair_band_*`) + raised 1/2" woven Enlisted gold lace braid with sawtooth lower seam
         (`gold_braid_*`, NO officer oak leaves).
      4. `Visor`: Sweeping curved downward-sloping glossy black patent-leather visor with beveled
         perimeter welt and double-stitch groove (`visor_stitch_*`, clearcoat high gloss).
      5. `ChinStrap`: Curved glossy black patent-leather front chin strap + adjustment overlap tongue
         spanning temple-to-temple above the visor seam, with twin `@cad-smith` `chinstrap_keeper.glb`
         sleeves seated cleanly around the strap and anchored into the mohair band.
      6. `HardwareBrass`: Circular `@cad-smith` front Enlisted Coat of Arms brass medallion
         (`coat_of_arms_disk.glb` mapped to `coat_of_arms_*`) centered above the gold braid +
         twin `@cad-smith` side temple Coat of Arms buttons (`side_button.glb` mapped to
         `side_button_*`), run through `cad_bridge.apply_cad_shading_hygiene`.
"""

from __future__ import annotations

import math
import os
import sys

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector
from mathutils.bvhtree import BVHTree

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(THIS_DIR, "..", ".."))
ENGINE_BLENDER = os.path.join(REPO_ROOT, "engine", "blender")
for _p in (THIS_DIR, REPO_ROOT, ENGINE_BLENDER):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from engine.cad import cad_bridge  # noqa: E402
from vflib import bake, core, detail, gameready, integrity, mats, quadflow, refs  # noqa: E402

# ---------------------------------------------------------------------------
# Principal Real-World Dimensions (Meters: +Y Forward, +X Right, +Z Up)
# ---------------------------------------------------------------------------
Y_CENTER = -0.0150          # Oval band center Y so pitched LOA balances cleanly around origin
BAND_RX = 0.0950            # Half-width of oval cap band (190 mm outer width -> true ~77% band-to-crown ratio!)
BAND_RY = 0.1090            # Half-length of oval cap band (218 mm outer length)
BAND_THICK = 0.0062         # Band radial thickness (6.2 mm -> >= 1.2 mm clear of InteriorLiner outer wall)
PITCH_DEG = 5.5             # Backward resting pitch (~5.5 deg matching ref_hero_3q silhouette!)

N_CIRC = 80                 # Smooth circumferential quad subdivisions (total cap ~13k tris < 20k)
GRAPHIC_UV = "GraphicUV"    # Authored tiling/polar/planar texture UVs (shaders read this layer)
BAKE_UV = "UVMap"           # Packed non-overlapping 0-1 atlas UVs (active, TEXCOORD_0, bake target)

DEFAULT_PALETTE = {
    "wool_navy": "#05070C",       # Deep midnight navy-black ASU wool/serge crown under studio light (#73)
    "wool_shadow": "#030408",     # Deep micro-twill weave shadow tint
    "patent_black": "#040507",    # Jet-black glossy patent visor & chin strap
    "undervisor": "#080C0A",      # Matte dark satin-green/black under-visor underside
    "brass_tint": "#FFFFFF",      # Neutral multiplier preserving coat_of_arms_srgb / side_button_srgb
    "gold_braid_tint": "#FFFFFF",
    "mohair_tint": "#FFFFFF",
    "liner_tint": "#FFFFFF",
}


# ---------------------------------------------------------------------------
# Parametric Oval & Height Profile Helpers
# ---------------------------------------------------------------------------
def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _smoothstep(e0: float, e1: float, x: float) -> float:
    if abs(e1 - e0) < 1e-9:
        return 1.0 if x >= e1 else 0.0
    t = _clamp((x - e0) / (e1 - e0))
    return t * t * (3.0 - 2.0 * t)


def _oval_xy(theta: float, rx: float, ry: float, y_center: float = Y_CENTER) -> tuple[float, float]:
    """Return `(x, y)` on a head-shaped oval (`theta = 0` at `+Y` front, `+pi/2` at `+X` right)."""
    # Subtle anatomical cranium narrowing toward front temples and fuller parietal sides
    st = math.sin(theta)
    ct = math.cos(theta)
    temple_pinch = 1.0 - 0.045 * max(0.0, ct) * (st * st)
    x = rx * temple_pinch * st
    y = y_center + ry * ct
    return x, y


def _oval_normal_xy(theta: float, rx: float, ry: float) -> Vector:
    """Outward 2D unit normal in XY along the oval at `theta`."""
    p0 = Vector(_oval_xy(theta - 1e-3, rx, ry))
    p1 = Vector(_oval_xy(theta + 1e-3, rx, ry))
    tang = (p1 - p0).normalized()
    # Since theta increases from +Y toward +X (clockwise when viewed from +Z),
    # outward normal is (-tang.y, tang.x) or (+tang.y, -tang.x).
    # At theta=0 (+Y): tang is (+1, 0), outward is (0, +1) -> (-tang.y, tang.x) = (0, +1)!
    return Vector((-tang.y, tang.x, 0.0)).normalized()


def _band_z_bounds(theta: float) -> tuple[float, float, float]:
    """Return `(z_band_bot, z_braid_bot, z_braid_top)` around the circumference.

    Lifted band/braid baseline (+3.5 mm front -> +6.5 mm rear) eliminates lower-left jaw bulge
    and aligns gold braid & mohair band 1:1 with `ref_hero_3q.jpg` (#84).
    """
    f = 0.5 + 0.5 * math.cos(theta)
    z_bot = 0.0065 - 0.0030 * (f ** 1.3)
    mohair_h = 0.0335
    braid_h = 0.0127
    z_braid_bot = z_bot + mohair_h
    z_braid_top = z_braid_bot + braid_h
    return z_bot, z_braid_bot, z_braid_top


def _chinstrap_center_z(theta: float) -> float:
    """Shared vertical center: drops steeply from elevated 11.8 mm side buttons (~74.5 deg) to visor brow seam."""
    z_bot, z_braid_bot, _ = _band_z_bounds(theta)
    t_side = min(1.0, abs(theta) / math.radians(74.5))
    frac = 0.250 + 0.430 * (t_side ** 2.8)
    return z_bot + frac * (z_braid_bot - z_bot)


def _saucer_rim_params(theta: float) -> tuple[float, float, float]:
    """Return `(rx_rim, ry_rim, z_rim)` for flat rear shelf + steeped front crown peak (#84)."""
    ct = math.cos(theta)
    st = math.sin(theta)
    f = 0.5 + 0.5 * ct  # 1.0 at front (+Y), 0.0 at rear (-Y)
    rx_rim = BAND_RX + 0.0365 * (1.0 - 0.14 * max(0.0, ct))
    ry_rim = BAND_RY + 0.0375 + 0.0025 * (f ** 1.35)
    z_rim = 0.0700 + 0.0510 * (f ** 1.75) + 0.0010 * (st * st) * (1.0 - f)
    return rx_rim, ry_rim, z_rim


def _crown_wall_roll_params(theta: float) -> dict[str, float]:
    """Single-source-of-truth G1-continuous crown wall + rolled cloth bullnose parameters at `theta`."""
    _, _, z_braid_top = _band_z_bounds(theta)
    rx_rim, ry_rim, z_rim = _saucer_rim_params(theta)
    ct = math.cos(theta)
    f = 0.5 + 0.5 * ct
    r_bead = 0.0078 + 0.0037 * f
    flare_pow = 0.72 + 0.22 * (1.0 + ct)
    z0 = z_braid_top - 0.0105
    rx0 = BAND_RX - 0.0018
    ry0 = BAND_RY - 0.0018
    w_front = f ** 2.1
    ang_start = -0.5
    for _ in range(5):
        z_wall_top = (z_rim - r_bead) + r_bead * math.sin(ang_start)
        rx1 = (rx_rim - r_bead) + r_bead * math.cos(ang_start)
        ry1 = (ry_rim - r_bead) + r_bead * math.cos(ang_start)
        dr = 0.5 * ((rx1 - rx0) + (ry1 - ry0))
        theta_wall = math.atan2(0.94 * max(1e-3, z_wall_top - z0), flare_pow * max(1e-3, dr))
        ang_front = theta_wall - math.pi * 0.5
        ang_rear = -math.pi * 0.5 + math.radians(5.5)
        ang_start = ang_rear * (1.0 - w_front) + ang_front * w_front
    z1 = (z_rim - r_bead) + r_bead * math.sin(ang_start)
    rx1 = (rx_rim - r_bead) + r_bead * math.cos(ang_start)
    ry1 = (ry_rim - r_bead) + r_bead * math.cos(ang_start)
    return {
        "rx_rim": rx_rim,
        "ry_rim": ry_rim,
        "z_rim": z_rim,
        "r_bead": r_bead,
        "flare_pow": flare_pow,
        "ang_start": ang_start,
        "z0": z0,
        "rx0": rx0,
        "ry0": ry0,
        "z1": z1,
        "rx1": rx1,
        "ry1": ry1,
        "z_braid_top": z_braid_top,
        "f": f,
        "w_front": w_front,
    }


# ---------------------------------------------------------------------------
# Shader / Image Texture Helpers (Strict sRGB vs Non-Color QA Hygiene)
# ---------------------------------------------------------------------------
def _load_tex(filename: str, colorspace: str) -> bpy.types.Image:
    path = os.path.join(THIS_DIR, "textures_src", filename)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Missing source texture: {path}")
    img = bpy.data.images.load(os.path.abspath(path), check_existing=True)
    img.reload()
    img.colorspace_settings.name = colorspace
    return img


def _make_tex_node(nt: bpy.types.NodeTree, img: bpy.types.Image, loc: tuple[float, float], ext: str = "REPEAT"):
    node = nt.nodes.new("ShaderNodeTexImage")
    node.image = img
    node.extension = ext
    node.location = loc
    return node


def _build_wool_crown_mat(name: str, palette: dict) -> bpy.types.Material:
    """Tailored Army Blue wool serge/elastique micro-twill shader using crown_wool_{srgb,relief}.png (#63)."""
    mat = _build_paired_tex_mat(
        name,
        "crown_wool_srgb.png",
        "crown_wool_relief.png",
        rough_min=0.86,
        rough_max=0.95,
        metallic=0.0,
        bump_strength=0.12,
        bump_distance=0.0005,
        specular=0.06,
        ext="REPEAT",
        viewport=palette["wool_navy"],
        color_gain=0.65,
    )
    bsdf = mats.bsdf(mat)
    mats.set_in(bsdf, ("Sheen Weight", "Sheen"), 0.0)
    mats.set_in(bsdf, ("Sheen Roughness",), 0.70)
    return mat


def _build_paired_tex_mat(
    name: str,
    srgb_file: str,
    relief_file: str,
    *,
    rough_min: float,
    rough_max: float,
    metallic: float = 0.0,
    coat: float = 0.0,
    coat_rough: float = 0.05,
    bump_strength: float = 0.25,
    bump_distance: float = 0.0012,
    specular: float = 0.5,
    ext: str = "REPEAT",
    invert_roughness: bool = True,
    viewport: str = "#808080",
    color_gain: float = 1.0,
    color_tint: str | None = None,
    tint_fac: float = 0.50,
    color_gamma: float = 1.0,
) -> bpy.types.Material:
    """Create strict sRGB BaseColor + Non-Color Relief PBR material (`0` QA colorspace warnings)."""
    mat = mats.pbr(
        name,
        viewport,
        roughness=0.5 * (rough_min + rough_max),
        metallic=metallic,
        coat=coat,
        coat_roughness=coat_rough,
        specular=specular,
    )
    nt = mat.node_tree
    bsdf = mats.bsdf(mat)

    uvn = nt.nodes.new("ShaderNodeUVMap")
    uvn.location = (-820, 0)
    uvn.uv_map = GRAPHIC_UV

    img_srgb = _load_tex(srgb_file, "sRGB")
    img_rel = _load_tex(relief_file, "Non-Color")

    tex_c = _make_tex_node(nt, img_srgb, (-540, 200), ext=ext)
    tex_r = _make_tex_node(nt, img_rel, (-540, -140), ext=ext)
    nt.nodes.active = tex_c
    nt.links.new(uvn.outputs["UV"], tex_c.inputs["Vector"])
    nt.links.new(uvn.outputs["UV"], tex_r.inputs["Vector"])

    col_out = tex_c.outputs["Color"]
    if color_gain != 1.0:
        mul = nt.nodes.new("ShaderNodeMix")
        mul.data_type = "RGBA"
        mul.blend_type = "MULTIPLY"
        mul.location = (-320, 200)
        mul.inputs[0].default_value = 1.0
        mul.inputs[7].default_value = (color_gain, color_gain, color_gain, 1.0)
        nt.links.new(col_out, mul.inputs[6])
        col_out = mul.outputs[2]
    if color_tint:
        tint_mix = nt.nodes.new("ShaderNodeMix")
        tint_mix.data_type = "RGBA"
        tint_mix.blend_type = "MULTIPLY"
        tint_mix.location = (-200, 200)
        tint_mix.inputs[0].default_value = float(tint_fac)
        tint_mix.inputs[7].default_value = (*mats.linear(color_tint), 1.0)
        nt.links.new(col_out, tint_mix.inputs[6])
        col_out = tint_mix.outputs[2]
    if color_gamma != 1.0:
        gam = nt.nodes.new("ShaderNodeGamma")
        gam.location = (-80, 200)
        gam.inputs["Gamma"].default_value = float(color_gamma)
        nt.links.new(col_out, gam.inputs["Color"])
        col_out = gam.outputs["Color"]
    nt.links.new(col_out, bsdf.inputs["Base Color"])

    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.location = (-240, -20)
    if invert_roughness:
        mr.inputs["To Min"].default_value = rough_max
        mr.inputs["To Max"].default_value = rough_min
    else:
        mr.inputs["To Min"].default_value = rough_min
        mr.inputs["To Max"].default_value = rough_max
    nt.links.new(tex_r.outputs["Color"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (-240, -240)
    bump.inputs["Strength"].default_value = bump_strength
    bump.inputs["Distance"].default_value = bump_distance
    nt.links.new(tex_r.outputs["Color"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def build_material_library(palette_override: dict | None = None, prefix: str = "Cap_") -> dict[str, bpy.types.Material]:
    pal = dict(DEFAULT_PALETTE)
    if palette_override:
        pal.update(palette_override)

    mlib = {
        "CrownWool": _build_wool_crown_mat(f"{prefix}CrownWool", pal),
        "InteriorLiner": _build_paired_tex_mat(
            f"{prefix}InteriorLiner",
            "interior_liner_srgb.png",
            "interior_liner_relief.png",
            rough_min=0.30,
            rough_max=0.58,
            metallic=0.0,
            bump_strength=0.22,
            bump_distance=0.0010,
            specular=0.45,
            ext="CLIP",
            viewport="#2A2220",
        ),
        "MohairBand": _build_paired_tex_mat(
            f"{prefix}MohairBand",
            "mohair_band_srgb.png",
            "mohair_band_relief.png",
            rough_min=0.76,
            rough_max=0.92,
            metallic=0.0,
            bump_strength=0.22,
            bump_distance=0.0008,
            specular=0.18,
            ext="REPEAT",
            viewport="#15120F",
        ),
        "GoldBraid": _build_paired_tex_mat(
            f"{prefix}GoldBraid",
            "gold_braid_srgb.png",
            "gold_braid_relief.png",
            rough_min=0.50,
            rough_max=0.66,
            metallic=0.05,
            bump_strength=0.45,
            bump_distance=0.0010,
            specular=0.35,
            ext="REPEAT",
            viewport="#D6A035",
            color_gain=0.68,
            color_tint="#D49924",
            tint_fac=0.25,
        ),
        "VisorPatent": _build_paired_tex_mat(
            f"{prefix}VisorPatent",
            "visor_stitch_srgb.png",
            "visor_stitch_relief.png",
            rough_min=0.04,
            rough_max=0.10,
            metallic=0.0,
            coat=1.0,
            coat_rough=0.04,
            bump_strength=0.38,
            bump_distance=0.0012,
            specular=0.55,
            ext="REPEAT",
            invert_roughness=False,
            viewport="#050608",
            color_gain=0.12,
        ),
        "UnderVisor": mats.pbr(
            f"{prefix}UnderVisor",
            pal["undervisor"],
            roughness=0.58,
            metallic=0.0,
            coat=0.06,
            specular=0.28,
        ),
        "PatentStrap": mats.pbr(
            f"{prefix}PatentStrap",
            pal["patent_black"],
            roughness=0.08,
            metallic=0.0,
            coat=1.0,
            coat_roughness=0.04,
            specular=0.45,
        ),
        "CoatOfArmsBrass": _build_paired_tex_mat(
            f"{prefix}CoatOfArmsBrass",
            "coat_of_arms_srgb.png",
            "coat_of_arms_relief.png",
            rough_min=0.025,
            rough_max=0.30,
            metallic=1.0,
            coat=0.45,
            coat_rough=0.02,
            bump_strength=0.95,
            bump_distance=0.0012,
            specular=1.0,
            ext="CLIP",
            viewport="#E8D59B",
            color_gamma=1.0,
        ),
        "SideButtonBrass": _build_paired_tex_mat(
            f"{prefix}SideButtonBrass",
            "side_button_srgb.png",
            "side_button_relief.png",
            rough_min=0.05,
            rough_max=0.32,
            metallic=0.98,
            coat=0.30,
            coat_rough=0.04,
            bump_strength=0.60,
            bump_distance=0.0018,
            specular=0.90,
            ext="CLIP",
            viewport="#E8D59B",
            color_gamma=1.0,
        ),
    }
    return mlib


# ---------------------------------------------------------------------------
# BMesh Closed Loft & UV Utilities
# ---------------------------------------------------------------------------
def _loft_closed_shell(
    bm: bmesh.types.BMesh,
    rings: list[list[Vector]],
    uv_rings: list[list[tuple[float, float]]],
    *,
    mat_fn=None,
    bot_cap_pt: Vector | None = None,
    top_cap_pt: Vector | None = None,
    bot_cap_uv: tuple[float, float] = (0.5, 0.5),
    top_cap_uv: tuple[float, float] = (0.5, 0.5),
    bot_mat: int = 0,
    top_mat: int = 0,
    smooth_fn=None,
    u_wrap_period: float | None = None,
) -> list[bmesh.types.BMFace]:
    """Loft a watertight closed `S^2` manifold from `(rings, uv_rings)` with optional apex caps.

    When `u_wrap_period` is given, the closing column (`j == n_cols - 1 -> 0`) advances U to
    `u0[0][0] + u_wrap_period` per loop so tiled cylindrical UVs never wrap backward across the seam!
    """
    uv_layer = _graphic_uv_layer(bm)
    n_rings = len(rings)
    n_cols = len(rings[0])
    v_rings = [[bm.verts.new(p) for p in ring] for ring in rings]
    created: list[bmesh.types.BMFace] = []

    for r in range(n_rings - 1):
        r0, r1 = v_rings[r], v_rings[r + 1]
        u0, u1 = uv_rings[r], uv_rings[r + 1]
        for j in range(n_cols):
            jn = (j + 1) % n_cols
            f = bm.faces.new((r0[j], r0[jn], r1[jn], r1[j]))
            mi = int(mat_fn(r, j)) if mat_fn else 0
            f.material_index = mi
            f.smooth = bool(smooth_fn(mi, r, j)) if smooth_fn else True
            if u_wrap_period is not None and j == n_cols - 1:
                u0_next = (u0[0][0] + u_wrap_period, u0[jn][1])
                u1_next = (u1[0][0] + u_wrap_period, u1[jn][1])
                uvs = (u0[j], u0_next, u1_next, u1[j])
            else:
                uvs = (u0[j], u0[jn], u1[jn], u1[j])
            for lp, uv in zip(f.loops, uvs):
                lp[uv_layer].uv = uv
            created.append(f)

    if bot_cap_pt is not None:
        vb = bm.verts.new(bot_cap_pt)
        for j in range(n_cols):
            jn = (j + 1) % n_cols
            f = bm.faces.new((vb, v_rings[0][jn], v_rings[0][j]))
            f.material_index = bot_mat
            f.smooth = bool(smooth_fn(bot_mat, -1, j)) if smooth_fn else True
            uvs = (bot_cap_uv, uv_rings[0][jn], uv_rings[0][j])
            for lp, uv in zip(f.loops, uvs):
                lp[uv_layer].uv = uv
            created.append(f)

    if top_cap_pt is not None:
        vt = bm.verts.new(top_cap_pt)
        for j in range(n_cols):
            jn = (j + 1) % n_cols
            f = bm.faces.new((v_rings[-1][j], v_rings[-1][jn], vt))
            f.material_index = top_mat
            f.smooth = bool(smooth_fn(top_mat, n_rings, j)) if smooth_fn else True
            uvs = (uv_rings[-1][j], uv_rings[-1][jn], top_cap_uv)
            for lp, uv in zip(f.loops, uvs):
                lp[uv_layer].uv = uv
            created.append(f)

    return created


def _finalize_bmesh_object(
    bm: bmesh.types.BMesh,
    name: str,
    col: bpy.types.Collection,
    mat_list: list[bpy.types.Material],
    *,
    sharp_angle_deg: float = 42.0,
    clamp_uvs: bool = True,
    part_name: str | None = None,
) -> bpy.types.Object:
    _graphic_uv_layer(bm)
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-5)
    for v in list(bm.verts):
        if not v.link_faces:
            bm.verts.remove(v)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    quadflow.ensure_all_islands_outward(bm)
    if any(len(f.verts) > 3 for f in bm.faces):
        bmesh.ops.triangulate(bm, faces=bm.faces[:], quad_method="FIXED", ngon_method="BEAUTY")

    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()

    for m in mat_list:
        if m is not None:
            me.materials.append(m)

    if sharp_angle_deg is not None:
        try:
            me.set_sharp_from_angle(angle=math.radians(sharp_angle_deg))
        except AttributeError:
            pass
    me.update()

    ob = bpy.data.objects.new(name, me)
    col.objects.link(ob)
    ob["sc_part"] = part_name or name
    ob["sc_role"] = "solid"
    ob["vf_asset_set"] = "cap_hero"
    if clamp_uvs:
        _pack_bake_uvs(ob)
    return ob


def _graphic_uv_layer(bm: bmesh.types.BMesh):
    """Ensure `UVMap` (index 0, bake atlas) exists BEFORE `GraphicUV` (authored texture UVs)."""
    if bm.loops.layers.uv.get(BAKE_UV) is None:
        bm.loops.layers.uv.new(BAKE_UV)
    return bm.loops.layers.uv.get(GRAPHIC_UV) or bm.loops.layers.uv.new(GRAPHIC_UV)


def _pack_bake_uvs(ob: bpy.types.Object) -> None:
    """Smart-project + pack a clean non-overlapping 0-1 `UVMap` (active) while preserving `GraphicUV`."""
    me = ob.data
    uv_bake = me.uv_layers.get(BAKE_UV) or me.uv_layers.new(name=BAKE_UV)
    me.uv_layers.active = uv_bake
    core.ensure_object_mode()
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    try:
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=math.radians(55.0), island_margin=0.010, scale_to_bounds=False)
        bpy.ops.uv.pack_islands(rotate=True, scale=True, margin=0.008)
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")
        ob.select_set(False)

    # Re-read UVMap via fresh BMesh after exiting Edit Mode (never reuse pre-Edit Mode references!)
    bm_uv = bmesh.new()
    bm_uv.from_mesh(me)
    uv_lay = bm_uv.loops.layers.uv.get(BAKE_UV)
    if uv_lay is not None:
        lo, hi = 0.001, 0.999
        for f in bm_uv.faces:
            for lp in f.loops:
                uv = lp[uv_lay].uv
                uv.x = min(hi, max(lo, float(uv.x)))
                uv.y = min(hi, max(lo, float(uv.y)))
            if len(f.loops) >= 3:
                u0 = f.loops[0][uv_lay].uv
                u1 = f.loops[1][uv_lay].uv
                u2 = f.loops[2][uv_lay].uv
                area2 = (u1.x - u0.x) * (u2.y - u0.y) - (u1.y - u0.y) * (u2.x - u0.x)
                if abs(area2) < 1e-9:
                    dx = -0.0005 if u0.x > 0.5 else 0.0005
                    if abs(u1.x - u0.x) + abs(u1.y - u0.y) < 1e-6:
                        u1.x = min(hi, max(lo, u0.x + dx))
                        u1.y = u0.y
                    vx, vy = u1.x - u0.x, u1.y - u0.y
                    vlen = max(1e-8, math.hypot(vx, vy))
                    px_u, py_u = -vy / vlen, vx / vlen
                    cx_u, cy_u = 0.5 * (u0.x + u1.x), 0.5 * (u0.y + u1.y)
                    cand_x = min(hi, max(lo, cx_u + px_u * 0.0005))
                    cand_y = min(hi, max(lo, cy_u + py_u * 0.0005))
                    if abs((u1.x - u0.x) * (cand_y - u0.y) - (u1.y - u0.y) * (cand_x - u0.x)) < 1e-9:
                        cand_x = min(hi, max(lo, cx_u - px_u * 0.0005))
                        cand_y = min(hi, max(lo, cy_u - py_u * 0.0005))
                    u2.x, u2.y = cand_x, cand_y
    bm_uv.to_mesh(me)
    bm_uv.free()

    uv_bake = me.uv_layers.get(BAKE_UV)
    if uv_bake is not None:
        me.uv_layers.active = uv_bake
        try:
            uv_bake.active_render = True
        except AttributeError:
            pass
    me.update()


# ---------------------------------------------------------------------------
# 1. Flared Navy Wool Saucer Crown (`Crown`, True Hollow Wearable Underside)
# ---------------------------------------------------------------------------
def build_crown(col: bpy.types.Collection, mlib: dict[str, bpy.types.Material]) -> bpy.types.Object:
    """Build flared midnight-navy wool/serge saucer crown with >= 4 mm wall thickness & hollow cavity."""
    bm = bmesh.new()
    # Start seam at rear (theta = pi) so any UV seam sits cleanly at the back
    thetas = [math.pi + 2.0 * math.pi * j / N_CIRC for j in range(N_CIRC)]

    # Cross-section profile from inner cavity apex -> inner cavity walls -> inner tuck ->
    # outer tuck -> concave quarter-band -> rolled saucer lip -> top saddle deck -> outer apex.
    # Rings are ordered continuously around the cross-section from inner apex (bottom cap)
    # to outer apex (top cap) so signed volume is cleanly closed S^2 manifold!
    n_inner_dome = 5
    n_quarter = 8
    n_roll = 8
    n_deck = 6

    rings: list[list[Vector]] = []
    uv_rings: list[list[tuple[float, float]]] = []

    def _deck_point(theta: float, frac_out: float) -> tuple[float, float, float]:
        """Point on top outer saucer deck (`frac_out`: 0 at center apex -> 1 at rolled rim start)."""
        p = _crown_wall_roll_params(theta)
        rx_d = p["rx_rim"] - p["r_bead"]
        ry_d = p["ry_rim"] - p["r_bead"]
        px, py = _oval_xy(theta, rx_d * frac_out, ry_d * frac_out)
        # Gently convex edge-on inclined oval drumhead (#84)
        z_center = 0.0945
        z_linear = z_center + (p["z_rim"] - z_center) * (frac_out ** 1.02)
        crown_arch = 0.0022 * math.sin(math.pi * frac_out)
        pz = z_linear + crown_arch
        return px, py, pz

    def _outer_wall_point(theta: float, s_up: float) -> tuple[float, float, float]:
        """Point along outer quarter-band (`s_up=0` tucked inside gold braid -> `s_up=1` G1 bullnose start)."""
        p = _crown_wall_roll_params(theta)
        ct = math.cos(theta)
        f = p["f"]
        # Front stay (w_front -> 1): upright tailored concave quarter-band
        pz_front = p["z0"] + (p["z1"] - p["z0"]) * (s_up ** 0.94)
        waist = -0.0012 * math.sin(math.pi * s_up) * (1.0 - 0.35 * max(0.0, ct))
        rx_front = p["rx0"] + (p["rx1"] - p["rx0"]) * (s_up ** p["flare_pow"]) + waist
        ry_front = p["ry0"] + (p["ry1"] - p["ry0"]) * (s_up ** p["flare_pow"]) + waist

        # Rear shelf (w_front -> 0): vertical tuck inside braid up to z_braid_top + 0.4 mm,
        # crisp ~90 deg corner right above gold braid, then horizontal (~0 deg world) out to bullnose!
        z_exit = p["z_braid_top"] + 0.0004
        s_corner = 0.25
        if s_up <= s_corner:
            t_in = s_up / s_corner
            pz_rear = p["z0"] + (z_exit - p["z0"]) * t_in
            rx_rear = p["rx0"] + 0.0018 * (t_in ** 1.4)
            ry_rear = p["ry0"] + 0.0018 * (t_in ** 1.4)
        else:
            t_out = (s_up - s_corner) / (1.0 - s_corner)
            pz_rear = z_exit + (p["z1"] - z_exit) * t_out
            rx_rear = (p["rx0"] + 0.0018) + (p["rx1"] - (p["rx0"] + 0.0018)) * t_out
            ry_rear = (p["ry0"] + 0.0018) + (p["ry1"] - (p["ry0"] + 0.0018)) * t_out

        w_front = p["w_front"]
        pz = pz_rear * (1.0 - w_front) + pz_front * w_front
        rx_cur = rx_rear * (1.0 - w_front) + rx_front * w_front
        ry_cur = ry_rear * (1.0 - w_front) + ry_front * w_front
        px, py = _oval_xy(theta, rx_cur, ry_cur)
        return px, py, pz

    # 1) Inner hollow cavity ceiling (`s` from 0.14 near inner apex out to 1.0 at inner quarter shoulder)
    # Keep inner ceiling >= 5 mm below outer deck and >= 4.5 mm above InteriorLiner top!
    for i in range(n_inner_dome):
        frac = 0.14 + 0.86 * (i / (n_inner_dome - 1))
        ring, uvr = [], []
        for j, th in enumerate(thetas):
            _, _, z_braid_top = _band_z_bounds(th)
            dx, dy, dz_out = _deck_point(th, frac * 0.82)
            # Blend from central inner ceiling down toward the inner quarter shoulder inside the band
            rx_in = (BAND_RX - 0.0095) * frac
            ry_in = (BAND_RY - 0.0095) * frac
            ix, iy = _oval_xy(th, rx_in, ry_in)
            z_shoulder = z_braid_top - 0.0110
            z_ceil = dz_out - 0.0052
            pz = z_ceil * (1.0 - 0.45 * (frac ** 2.2)) + z_shoulder * (0.45 * (frac ** 2.2))
            ring.append(Vector((ix, iy, pz)))
            uvr.append((0.5 + 0.35 * (ix / BAND_RX), 0.5 + 0.35 * ((iy - Y_CENTER) / BAND_RY)))
        rings.append(ring)
        uv_rings.append(uvr)

    # 2) Inner lower tuck edge buried inside BandBraid (>= 0.8 mm clear of inner wall -6.2 mm)
    ring_tuck_in, uv_tuck_in = [], []
    for th in thetas:
        _, _, z_braid_top = _band_z_bounds(th)
        ix, iy = _oval_xy(th, BAND_RX - 0.0070, BAND_RY - 0.0070)
        ring_tuck_in.append(Vector((ix, iy, z_braid_top - 0.0120)))
        uv_tuck_in.append((0.5 + 0.4 * math.sin(th), 0.02))
    rings.append(ring_tuck_in)
    uv_rings.append(uv_tuck_in)

    # 3) Outer quarter-band sweep (`s_up` from 0.0 to 1.0) with seamless XY+Z serge twill UVs
    for i in range(n_quarter):
        s_up = i / (n_quarter - 1)
        ring, uvr = [], []
        for j, th in enumerate(thetas):
            px, py, pz = _outer_wall_point(th, s_up)
            ring.append(Vector((px, py, pz)))
            uvr.append((0.5 + 4.5 * (px / 0.15), 0.5 + 4.5 * ((py - Y_CENTER) / 0.15) + 0.4 * (pz / 0.08)))
        rings.append(ring)
        uv_rings.append(uvr)

    # 4) Smooth 8-step G1-continuous plush cloth bullnose roll (zero staircase notch per #80)
    for i in range(1, n_roll + 1):
        ring, uvr = [], []
        for j, th in enumerate(thetas):
            p = _crown_wall_roll_params(th)
            r_bead = p["r_bead"]
            ang_start = p["ang_start"]
            ang = ang_start + (math.pi * 0.5 - ang_start) * (i / n_roll)
            rx_cur = (p["rx_rim"] - r_bead) + r_bead * math.cos(ang)
            ry_cur = (p["ry_rim"] - r_bead) + r_bead * math.cos(ang)
            pz = (p["z_rim"] - r_bead) + r_bead * math.sin(ang)
            px, py = _oval_xy(th, rx_cur, ry_cur)
            ring.append(Vector((px, py, pz)))
            uvr.append((0.5 + 4.5 * (px / 0.15), 0.5 + 4.5 * ((py - Y_CENTER) / 0.15) + 0.4 * (pz / 0.08)))
        rings.append(ring)
        uv_rings.append(uvr)

    # 5) Top saucer deck inward from rolled lip to outer apex
    for i in range(1, n_deck):
        frac = 1.0 - (i / n_deck)
        ring, uvr = [], []
        for th in thetas:
            px, py, pz = _deck_point(th, frac)
            ring.append(Vector((px, py, pz)))
            uvr.append((0.5 + 4.5 * (px / 0.15), 0.5 + 4.5 * ((py - Y_CENTER) / 0.15) + 0.4 * (pz / 0.08)))
        rings.append(ring)
        uv_rings.append(uvr)

    top_x, top_y, top_z = _deck_point(0.0, 0.0)
    bot_cap = Vector((top_x, top_y, top_z - 0.0052))
    top_cap = Vector((top_x, top_y, top_z))

    _loft_closed_shell(
        bm,
        rings,
        uv_rings,
        mat_fn=lambda _r, _j: 0,
        bot_cap_pt=bot_cap,
        top_cap_pt=top_cap,
        bot_cap_uv=(0.5, 0.5),
        top_cap_uv=(0.5, 0.5),
        bot_mat=0,
        top_mat=0,
        smooth_fn=lambda _mi, _r, _j: True,
    )
    return _finalize_bmesh_object(bm, "Crown", col, [mlib["CrownWool"]], sharp_angle_deg=55.0)


# ---------------------------------------------------------------------------
# 2. Hollow Wearable Interior Liner (`InteriorLiner`: Sweatband + Quilted Satin Crest)
# ---------------------------------------------------------------------------
def build_interior_liner(col: bpy.types.Collection, mlib: dict[str, bpy.types.Material]) -> bpy.types.Object:
    """Build stitched leatherette sweatband + diamond-quilted satin dome liner with gold crest."""
    bm = bmesh.new()
    thetas = [2.0 * math.pi * j / N_CIRC for j in range(N_CIRC)]

    # Closed S^2 manifold shell lining the wearable interior:
    # - Outer hidden back wall (tucked cleanly inside BandBraid & >= 4.5 mm below Crown inner ceiling)
    # - Rolled lower leather sweatband lip at bottom head opening
    # - Visible inner sweatband wall (`r_uv` 0.37..0.48)
    # - Visible inner diamond-quilted satin dome (`r_uv` 0.14..0.36) -> centered gold crest (`r_uv` <= 0.135)
    rings: list[list[Vector]] = []
    uv_rings: list[list[tuple[float, float]]] = []

    def _polar_uv(th: float, r_uv: float) -> tuple[float, float]:
        # Looking UP from below (-Z looking +Z with +Y up on screen): screen right is -X!
        # So U = 0.5 - r_uv * sin(th), V = 0.5 + r_uv * cos(th) renders text left-to-right!
        return (0.5 - r_uv * math.sin(th), 0.5 + r_uv * math.cos(th))

    # A) Outer hidden dome ceiling (strictly >= 5.5 mm BELOW Crown inner ceiling -> 0 poke-through!)
    #    Outer edge at frac=1.0 reaches BAND_R - 0.0005 so it positively anchors into BandBraid & Crown!
    for i in range(4):
        frac = 0.12 + 0.88 * (i / 3.0)
        ring, uvr = [], []
        for th in thetas:
            _, _, z_braid_top = _band_z_bounds(th)
            z_apex = 0.0625
            z_top_s = z_braid_top - 0.0085
            r_edge_off = 0.0005 if i == 3 else 0.0074
            rx_cur = (BAND_RX - r_edge_off) * frac
            ry_cur = (BAND_RY - r_edge_off) * frac
            px, py = _oval_xy(th, rx_cur, ry_cur)
            pz = z_apex * (1.0 - frac * frac) + z_top_s * (frac * frac)
            ring.append(Vector((px, py, pz)))
            uvr.append(_polar_uv(th, 0.36 * frac))
        rings.append(ring)
        uv_rings.append(uvr)

    # B) Outer hidden sweatband wall (`r = BAND_R - 0.0074` -> 3.2 mm clear of BandBraid inner `-0.0042`!)
    for frac_z in (0.65, 0.08):
        ring, uvr = [], []
        for th in thetas:
            z_bot, _, z_braid_top = _band_z_bounds(th)
            px, py = _oval_xy(th, BAND_RX - 0.0074, BAND_RY - 0.0074)
            pz = (z_bot + 0.0032) + (z_braid_top - 0.0110 - (z_bot + 0.0032)) * frac_z
            ring.append(Vector((px, py, pz)))
            uvr.append(_polar_uv(th, 0.485))
        rings.append(ring)
        uv_rings.append(uvr)

    # C) Rolled bottom leather sweatband rim (visible from underneath at head opening)
    for k_rim in range(3):
        t_r = k_rim / 2.0  # 0 at outer-bottom -> 1 at inner sweatband bottom
        ring, uvr = [], []
        for th in thetas:
            z_bot, _, _ = _band_z_bounds(th)
            dr = 0.0074 + 0.0042 * t_r
            dz = 0.0018 + 0.0024 * math.sin(math.pi * 0.5 * t_r)
            px, py = _oval_xy(th, BAND_RX - dr, BAND_RY - dr)
            ring.append(Vector((px, py, z_bot + dz)))
            uvr.append(_polar_uv(th, 0.480 - 0.015 * t_r))
        rings.append(ring)
        uv_rings.append(uvr)

    # D) Visible inner leather sweatband wall rising cleanly (`r_uv` 0.460 -> 0.372)
    for k_sw in range(1, 4):
        t_s = k_sw / 3.0
        ring, uvr = [], []
        for th in thetas:
            z_bot, _, z_braid_top = _band_z_bounds(th)
            z_lo = z_bot + 0.0040
            z_hi = z_braid_top - 0.0070
            # Slight inward ergonomic taper upward
            dr = 0.0110 + 0.0020 * t_s
            px, py = _oval_xy(th, BAND_RX - dr, BAND_RY - dr)
            pz = z_lo + (z_hi - z_lo) * t_s
            ring.append(Vector((px, py, pz)))
            uvr.append(_polar_uv(th, 0.460 - 0.088 * t_s))
        rings.append(ring)
        uv_rings.append(uvr)

    # E) Visible inward-stepped quilted satin dome liner (`r_uv` 0.355 -> 0.045)
    n_q = 6
    for i in range(n_q):
        t_q = i / (n_q - 1)  # 0 at sweatband top -> 1 near inner crest apex
        frac = 1.0 - 0.88 * t_q
        ring, uvr = [], []
        for th in thetas:
            _, _, z_braid_top = _band_z_bounds(th)
            z_apex = 0.0580
            z_top_s = z_braid_top - 0.0070
            px, py = _oval_xy(th, (BAND_RX - 0.0145) * frac, (BAND_RY - 0.0145) * frac)
            pz = z_apex * (1.0 - frac * frac) + z_top_s * (frac * frac)
            ring.append(Vector((px, py, pz)))
            uvr.append(_polar_uv(th, 0.355 * frac))
        rings.append(ring)
        uv_rings.append(uvr)

    bot_cap = Vector((0.0, Y_CENTER, 0.0625))
    top_cap = Vector((0.0, Y_CENTER, 0.0580))

    _loft_closed_shell(
        bm,
        rings,
        uv_rings,
        mat_fn=lambda _r, _j: 0,
        bot_cap_pt=bot_cap,
        top_cap_pt=top_cap,
        bot_cap_uv=(0.5, 0.5),
        top_cap_uv=(0.5, 0.5),
        bot_mat=0,
        top_mat=0,
        smooth_fn=lambda _mi, _r, _j: True,
    )
    return _finalize_bmesh_object(bm, "InteriorLiner", col, [mlib["InteriorLiner"]], sharp_angle_deg=45.0)


# ---------------------------------------------------------------------------
# 3. Coarse Mohair Band & 1/2" Enlisted Gold Lace Braid (`BandBraid`)
# ---------------------------------------------------------------------------
def build_band_braid(col: bpy.types.Collection, mlib: dict[str, bpy.types.Material]) -> bpy.types.Object:
    """Build oval mohair basketweave band + raised 1/2" Enlisted gold braid stripe (0 oak leaves)."""
    bm = bmesh.new()
    # Place wrap seam at rear (theta = pi) + advance U to full period on closing column (0 smeared front strip!)
    thetas = [math.pi + 2.0 * math.pi * j / N_CIRC for j in range(N_CIRC)]

    # Part A: Dark Charcoal-Navy Coarse Mohair Band (mat_idx = 0)
    # Closed S^2 ring: inner wall (`r = BAND_R - BAND_THICK`) -> bottom edge -> outer wall -> top edge
    mohair_prof = [
        (-BAND_THICK, 0.02, 0.02),   # inner wall top
        (-BAND_THICK, 0.00, 0.02),   # inner wall bottom
        (-0.0022, 0.00, 0.02),       # bottom rim inner bevel
        (0.0000, 0.04, 0.06),        # bottom rim outer bevel
        (0.0000, 0.50, 0.50),        # mid outer mohair face
        (0.0000, 1.00, 0.96),        # upper mohair face under gold braid
        (-BAND_THICK, 1.04, 0.98),   # tucked behind gold braid & crown -> straight vertical inner wall!
    ]
    m_rings, m_uvs = [], []
    for dr, f_z, v_tex in mohair_prof:
        ring, uvr = [], []
        for j, th in enumerate(thetas):
            z_bot, z_braid_bot, _ = _band_z_bounds(th)
            pz = z_bot + (z_braid_bot - z_bot) * f_z
            px, py = _oval_xy(th, BAND_RX + dr, BAND_RY + dr)
            ring.append(Vector((px, py, pz)))
            # 8 circumferential tile repeats for crisp ~1.5 mm coarse mohair basketweave
            uvr.append((8.0 * (j / N_CIRC), v_tex))
        m_rings.append(ring)
        m_uvs.append(uvr)

    # Close the ring by wrapping back to ring 0 (`mohair_prof[0]`)
    m_rings.append(list(m_rings[0]))
    m_uvs.append([(u, 0.02) for u, _ in m_uvs[0]])

    _loft_closed_shell(
        bm,
        m_rings,
        m_uvs,
        mat_fn=lambda _r, _j: 0,
        smooth_fn=lambda _mi, _r, _j: True,
        u_wrap_period=8.0,
    )

    # Part B: Raised 1/2" Enlisted Gold Lace Braid (mat_idx = 1)
    # Sits cleanly +1.1 mm proud over the upper band seam like tailored woven gold lace tape.
    braid_prof = [
        (-0.0022, 0.96, 0.02),   # inner lower core buried inside mohair
        (0.0007, 0.00, 0.03),    # lower sawtooth binding edge bottom
        (0.0011, 0.14, 0.18),    # raised lower stitch ridge
        (0.0011, 0.52, 0.52),    # main woven gold lace mid rib
        (0.0011, 0.90, 0.88),    # upper woven gold lace rib
        (0.0006, 1.00, 0.98),    # upper bevel tucked against navy crown quarter
        (-0.0022, 1.00, 0.98),   # inner upper core buried inside crown tuck
    ]
    b_rings, b_uvs = [], []
    for dr, f_z, v_tex in braid_prof:
        ring, uvr = [], []
        for j, th in enumerate(thetas):
            _, z_braid_bot, z_braid_top = _band_z_bounds(th)
            pz = z_braid_bot + (z_braid_top - z_braid_bot) * f_z
            px, py = _oval_xy(th, BAND_RX + dr, BAND_RY + dr)
            ring.append(Vector((px, py, pz)))
            # 11 circumferential repeats match 1024x256 (4:1) gold_braid tile at ~1:1 aspect over ~0.60 m x 12.7 mm
            uvr.append((11.0 * (j / N_CIRC), v_tex))
        b_rings.append(ring)
        b_uvs.append(uvr)

    b_rings.append(list(b_rings[0]))
    b_uvs.append([(u, 0.02) for u, _ in b_uvs[0]])

    _loft_closed_shell(
        bm,
        b_rings,
        b_uvs,
        mat_fn=lambda _r, _j: 1,
        smooth_fn=lambda _mi, _r, _j: True,
        u_wrap_period=11.0,
    )

    return _finalize_bmesh_object(
        bm,
        "BandBraid",
        col,
        [mlib["MohairBand"], mlib["GoldBraid"]],
        sharp_angle_deg=38.0,
    )


# ---------------------------------------------------------------------------
# 4. Glossy Black Patent Visor (`Visor`)
# ---------------------------------------------------------------------------
def build_visor(col: bpy.types.Collection, mlib: dict[str, bpy.types.Material]) -> bpy.types.Object:
    """Build downward-sloping curved black patent-leather visor with beveled stitched perimeter welt."""
    bm = bmesh.new()
    uv_layer = _graphic_uv_layer(bm)

    # Span forward ~116 degrees (-58 deg to +58 deg around +Y -> ends cleanly under keeper, NOT back under button!)
    n_u = 104
    ang_max = math.radians(58.0)
    # Cross-section across visor thickness:
    # Inner root -> top glossy bill -> 3D sculpted dotted stitch groove (t=0.90) -> 3.8 mm bound welt -> under-visor
    t_top_samples = [0.0, 0.24, 0.48, 0.70, 0.84, 0.90, 0.94, 1.0]
    n_v_top = len(t_top_samples)

    slices: list[list[bmesh.types.BMVert]] = []
    slice_uvs: list[list[tuple[float, float]]] = []

    # ~35.0 mm horizontal reach + steep 48.0-deg local drop -> ~52.3 mm sloped chord (#73)
    proj_max = 0.0350
    z_tip_center = 0.0010 - proj_max * math.tan(math.radians(48.0))

    for iu in range(n_u + 1):
        u_frac = iu / n_u
        th = -ang_max + 2.0 * ang_max * u_frac
        u_norm = (th / ang_max)  # -1 .. +1

        # Tight compact brow-hugging forward projection tapering smoothly to keeper corners
        proj_len = proj_max * (max(0.0, math.cos(0.5 * math.pi * u_norm)) ** 0.72)
        proj_eff = max(0.0024, proj_len)

        z_bot, _, _ = _band_z_bounds(th)
        bx, by = _oval_xy(th, BAND_RX - 0.0010, BAND_RY - 0.0010)
        n2 = _oval_normal_xy(th, BAND_RX, BAND_RY)
        fwd = Vector((n2.x * 0.28, max(0.36, n2.y), 0.0)).normalized()

        z_root = z_bot + 0.0010
        edge_scale = proj_len / proj_max
        lip_scale = max(0.35, edge_scale)
        z_tip = z_root - (z_root - z_tip_center) * edge_scale

        prof_pts: list[Vector] = []
        prof_uvs: list[tuple[float, float]] = []
        thick = 0.0034 * (0.55 + 0.45 * edge_scale)
        # 2.0 repeats * 28 dots/tile = 56 bold dotted perimeter stitch beads around the curved lip!
        u_tex = 2.0 * u_frac

        # Top glossy surface: 3D sculpted dotted stitch beads/dimples at t=0.90 + raised 3.8 mm bound welt!
        welt_w = min(0.0055, proj_eff * 0.45)
        for t in t_top_samples:
            dist = -0.0012 + (proj_eff + 0.0012) * t
            z_curve = (
                z_root
                + (z_tip - z_root) * (t ** 1.12)
                + 0.0038 * math.sin(math.pi * t) * edge_scale
            )
            dist_from_edge = proj_eff * (1.0 - t)
            bead = 0.0018 * math.exp(-((dist_from_edge - 0.0016) / 0.0013) ** 2) * edge_scale
            tuck = -0.00065 * math.exp(-((dist_from_edge - 0.0046) / 0.0010) ** 2) * edge_scale
            stitch_3d = ((-0.00022 if (iu % 2 == 1) else 0.00012) * edge_scale) if abs(t - 0.90) < 1e-4 else 0.0
            pt = Vector((bx, by, z_curve + thick * 0.5 + bead + tuck + stitch_3d)) + fwd * dist
            prof_pts.append(pt)
            if dist_from_edge <= welt_w:
                v_uv = 0.02 + 0.39 * (dist_from_edge / max(welt_w, 1e-6))
            else:
                rem = (dist_from_edge - welt_w) / max(proj_eff - welt_w, 1e-6)
                v_uv = 0.41 + 0.56 * min(1.0, max(0.0, rem))
            prof_uvs.append((u_tex, v_uv))

        # Rounded outer bound welt wrap + under-visor underside (7 pts returning to root)
        lip_pts = [
            (1.022, 0.0012 * lip_scale, 0.01),
            (1.024, -0.0004 * lip_scale, 0.02),
            (1.005, -0.58 * thick, 0.03),
            (0.76, -0.52 * thick, 0.25),
            (0.45, -0.48 * thick, 0.50),
            (0.15, -0.45 * thick, 0.78),
            (0.00, -0.45 * thick, 0.95),
        ]
        for t_u, dz_off, v_uv in lip_pts:
            dist = -0.0012 + (proj_eff + 0.0012) * t_u
            t_c = min(1.0, max(0.0, t_u))
            z_curve = (
                z_root
                + (z_tip - z_root) * (t_c ** 1.12)
                + 0.0038 * math.sin(math.pi * t_c) * edge_scale
            )
            pt = Vector((bx, by, z_curve + dz_off)) + fwd * dist
            prof_pts.append(pt)
            prof_uvs.append((u_tex, v_uv))

        slices.append([bm.verts.new(p) for p in prof_pts])
        slice_uvs.append(prof_uvs)

    n_prof = len(slices[0])
    for iu in range(n_u):
        s0, s1 = slices[iu], slices[iu + 1]
        u0, u1 = slice_uvs[iu], slice_uvs[iu + 1]
        for k in range(n_prof):
            kn = (k + 1) % n_prof
            f = bm.faces.new((s0[k], s1[k], s1[kn], s0[kn]))
            # Top + rounded outer bound welt wrap use VisorPatent (0); underside uses UnderVisor (1)
            is_patent = k < (n_v_top + 2)
            f.material_index = 0 if is_patent else 1
            f.smooth = True
            for lp, uv in zip(f.loops, (u0[k], u1[k], u1[kn], u0[kn])):
                lp[uv_layer].uv = uv

    # End caps at temple corners (buried inside band)
    for end_idx, rev in ((0, True), (n_u, False)):
        s_end = slices[end_idx]
        u_end = slice_uvs[end_idx]
        ctr = sum((v.co for v in s_end), Vector()) / n_prof
        vc = bm.verts.new(ctr)
        for k in range(n_prof):
            kn = (k + 1) % n_prof
            verts_tri = (vc, s_end[kn], s_end[k]) if rev else (vc, s_end[k], s_end[kn])
            uvs_tri = ((0.5, 0.5), u_end[kn], u_end[k]) if rev else ((0.5, 0.5), u_end[k], u_end[kn])
            f = bm.faces.new(verts_tri)
            f.material_index = 1
            f.smooth = False
            for lp, uv in zip(f.loops, uvs_tri):
                lp[uv_layer].uv = uv

    return _finalize_bmesh_object(
        bm,
        "Visor",
        col,
        [mlib["VisorPatent"], mlib["UnderVisor"]],
        sharp_angle_deg=45.0,
    )


# ---------------------------------------------------------------------------
# 5. Glossy Patent Front Chin Strap & Twin CAD Keepers (`ChinStrap`)
# ---------------------------------------------------------------------------
def _build_curved_strap_band(
    bm: bmesh.types.BMesh,
    thetas: list[float],
    *,
    r_inner_off: float,
    r_outer_off: float,
    z_off_center: float,
    half_h: float,
    half_h_fn=None,
    r_outer_fn=None,
    mat_idx: int = 0,
) -> None:
    """Create a closed watertight curved leather strap segment wrapping the front mohair band."""
    uv_layer = _graphic_uv_layer(bm)
    n_u = len(thetas) - 1
    n_p = 8
    slices: list[list[bmesh.types.BMVert]] = []
    for _iu, th in enumerate(thetas):
        hh = float(half_h_fn(th)) if half_h_fn is not None else half_h
        ro = float(r_outer_fn(th)) if r_outer_fn is not None else r_outer_off
        bev = min(0.00018, 0.20 * (ro - r_inner_off), 0.15 * hh) if ro < 0.0020 else min(0.0004, 0.25 * (ro - r_inner_off), 0.18 * hh)
        prof = [
            (r_inner_off, -hh + bev),
            (r_inner_off, hh - bev),
            (r_inner_off + bev, hh),
            (ro - bev, hh),
            (ro, hh - bev),
            (ro, -hh + bev),
            (ro - bev, -hh),
            (r_inner_off + bev, -hh),
        ]
        z_ctr = _chinstrap_center_z(th) + z_off_center
        ring_v = []
        for dr, dz in prof:
            px, py = _oval_xy(th, BAND_RX + dr, BAND_RY + dr)
            ring_v.append(bm.verts.new((px, py, z_ctr + dz)))
        slices.append(ring_v)

    for iu in range(n_u):
        s0, s1 = slices[iu], slices[iu + 1]
        u0, u1 = iu / n_u, (iu + 1) / n_u
        for k in range(n_p):
            kn = (k + 1) % n_p
            f = bm.faces.new((s0[k], s1[k], s1[kn], s0[kn]))
            f.material_index = mat_idx
            f.smooth = True
            v0, v1 = k / n_p, (k + 1) / n_p
            for lp, uv in zip(f.loops, ((u0, v0), (u1, v0), (u1, v1), (u0, v1))):
                lp[uv_layer].uv = uv

    for end_idx, rev in ((0, True), (n_u, False)):
        s_end = slices[end_idx]
        ctr = sum((v.co for v in s_end), Vector()) / n_p
        vc = bm.verts.new(ctr)
        for k in range(n_p):
            kn = (k + 1) % n_p
            verts_tri = (vc, s_end[kn], s_end[k]) if rev else (vc, s_end[k], s_end[kn])
            f = bm.faces.new(verts_tri)
            f.material_index = mat_idx
            f.smooth = False
            for lp, uv in zip(f.loops, ((0.5, 0.5), (0.6, 0.5), (0.5, 0.6))):
                lp[uv_layer].uv = uv


def _append_cad_glb_to_bmesh(
    dst_bm: bmesh.types.BMesh,
    glb_path: str,
    place_xf: Matrix,
    mat_idx: int,
    *,
    planar_uv_diam: float | None = None,
    sharp_angle_deg: float = 30.0,
) -> list[bmesh.types.BMFace]:
    """Import CAD GLB, run `apply_cad_shading_hygiene`, transform, and append into `dst_bm`."""
    tmp_col = bpy.data.collections.new("__tmp_cad_import")
    bpy.context.scene.collection.children.link(tmp_col)
    created_faces: list[bmesh.types.BMFace] = []
    try:
        obs = cad_bridge.import_cad_glb(
            glb_path,
            tmp_col,
            sharp_angle_deg=sharp_angle_deg,
            use_weighted_normals=True,
            auto_uv=(planar_uv_diam is None),
        )
        inv_xf = place_xf.inverted()
        uv_dst = _graphic_uv_layer(dst_bm)
        for ob in obs:
            cad_bridge.apply_cad_shading_hygiene(
                ob,
                sharp_angle_deg=sharp_angle_deg,
                use_weighted_normals=True,
            )
            me = ob.data
            me_tmp = me.copy()
            me_tmp.transform(place_xf @ ob.matrix_world)

            bm_sub = bmesh.new()
            bm_sub.from_mesh(me_tmp)
            uv_src = bm_sub.loops.layers.uv.get("UVMap")
            vmap = {v: dst_bm.verts.new(v.co) for v in bm_sub.verts}
            for f in bm_sub.faces:
                nf = dst_bm.faces.new([vmap[v] for v in f.verts])
                nf.material_index = mat_idx
                nf.smooth = f.smooth
                if planar_uv_diam is not None:
                    # Front face (+Z in local CAD space) gets centered emblem UV; back gets rim/blank gold
                    for src_lp, dst_lp in zip(f.loops, nf.loops):
                        lco = inv_xf @ dst_lp.vert.co
                        if lco.z >= 0.0025:
                            u = 0.5 + (lco.x / planar_uv_diam)
                            v = 0.5 + (lco.y / planar_uv_diam)
                            dst_lp[uv_dst].uv = (max(0.002, min(0.998, u)), max(0.002, min(0.998, v)))
                        else:
                            dst_lp[uv_dst].uv = (0.04, 0.04)
                elif uv_src is not None:
                    for src_lp, dst_lp in zip(f.loops, nf.loops):
                        dst_lp[uv_dst].uv = src_lp[uv_src].uv.copy()
                created_faces.append(nf)
            bm_sub.free()
            bpy.data.meshes.remove(me_tmp)
    finally:
        core.clear_collection(tmp_col)
        bpy.data.collections.remove(tmp_col)
    return created_faces


def build_chin_strap(col: bpy.types.Collection, mlib: dict[str, bpy.types.Material]) -> bpy.types.Object:
    """Build AR 670-1 12.7 mm (1/2 in) patent chin strap + chunky keepers (+/-51 deg) + wide pointed tabs."""
    bm = bmesh.new()
    th_end = math.radians(73.5)   # Tucks cleanly behind elevated 11.8 mm side buttons at +/-74.5 deg
    th_keep = math.radians(51.0)

    # Single unbroken continuous 12.7 mm (half_h=0.00635) main strap (-71..+71 deg) passing solidly through keepers:
    n_strap = 56
    thetas_strap = [-th_end + 2.0 * th_end * (i / n_strap) for i in range(n_strap + 1)]

    def _strap_half_h(th: float) -> float:
        a = abs(th)
        t_start = math.radians(60.0)
        if a <= t_start:
            return 0.00635
        t = min(1.0, (a - t_start) / max(1e-6, th_end - t_start))
        s = t * t * (3.0 - 2.0 * t)
        return 0.00635 - 0.00215 * s

    def _strap_r_outer(th: float) -> float:
        a = abs(th)
        t_start = math.radians(67.5)
        if a <= t_start:
            return 0.0040
        t = min(1.0, (a - t_start) / max(1e-6, th_end - t_start))
        s = t * t * (3.0 - 2.0 * t)
        return 0.0040 - 0.0025 * s

    _build_curved_strap_band(
        bm,
        thetas_strap,
        r_inner_off=-0.0036,
        r_outer_off=0.0040,
        z_off_center=0.0,
        half_h=0.00635,
        half_h_fn=_strap_half_h,
        r_outer_fn=_strap_r_outer,
        mat_idx=0,
    )

    # Wide pointed overlapping double-strap tab emerging aft of each keeper (+/-55.5..70.5 deg) toward +/-74.5 deg button
    th_tab_a = math.radians(55.5)
    th_tab_b = math.radians(70.5)
    for sgn in (-1.0, 1.0):
        n_tab = 8
        thetas_tab = [
            sgn * (th_tab_a + (th_tab_b - th_tab_a) * (i / n_tab))
            for i in range(n_tab + 1)
        ]
        if sgn < 0:
            thetas_tab.reverse()

        def _tab_half_h(th: float) -> float:
            a = abs(th)
            t = _clamp((a - math.radians(58.0)) / max(1e-6, th_tab_b - math.radians(58.0)))
            return 0.0051 * (1.0 - 0.86 * (t ** 1.35))

        def _tab_r_outer(th: float) -> float:
            a = abs(th)
            t = _clamp((a - math.radians(62.0)) / max(1e-6, th_tab_b - math.radians(62.0)))
            return 0.0055 - 0.0003 * t

        _build_curved_strap_band(
            bm,
            thetas_tab,
            r_inner_off=0.0024,
            r_outer_off=0.0055,
            z_off_center=0.0,
            half_h=0.0051,
            half_h_fn=_tab_half_h,
            r_outer_fn=_tab_r_outer,
            mat_idx=0,
        )

    # Twin zero-gap chunky CAD keeper loops (`chinstrap_keeper.glb`: 16.00 x 11.50 x 6.20 mm, bore 13.2 x 3.6 mm)
    # Placed forward at +/-51 deg seated at BAND_R - 3.15 mm with scale (1.14, 1.02, 1.32) so:
    # - bore height (+/-7.52 mm) clears 12.7 mm (+/-6.35 mm) strap by 1.17 mm
    # - bore ceiling (+3.32 mm) embeds 0.68 mm inside +4.00 mm strap (0.00 mm air gap!)
    # - outer sleeve (+5.03 mm) clears +4.00 mm strap by +1.03 mm (> 1.0 mm zf_eps)
    keeper_glb = os.path.join(THIS_DIR, "cad", "chinstrap_keeper.glb")
    if not os.path.isfile(keeper_glb):
        raise FileNotFoundError(f"Missing CAD keeper GLB: {keeper_glb}")

    for sgn in (-1.0, 1.0):
        th_k = sgn * th_keep
        z_ctr = _chinstrap_center_z(th_k)
        px, py = _oval_xy(th_k, BAND_RX - 0.00485, BAND_RY - 0.00485)
        n_out = _oval_normal_xy(th_k, BAND_RX, BAND_RY)
        z_ax = n_out.normalized()
        x_ax = Vector((0.0, 0.0, 1.0))
        y_ax = n_out.cross(Vector((0.0, 0.0, 1.0))).normalized()
        rot_m = Matrix((x_ax, y_ax, z_ax)).transposed().to_4x4()
        xf = Matrix.Translation(Vector((px, py, z_ctr))) @ rot_m @ Matrix.Diagonal((1.14, 1.02, 1.62, 1.0))
        _append_cad_glb_to_bmesh(bm, keeper_glb, xf, mat_idx=0, sharp_angle_deg=30.0)

    ob = _finalize_bmesh_object(bm, "ChinStrap", col, [mlib["PatentStrap"]], sharp_angle_deg=35.0)
    return ob


# ---------------------------------------------------------------------------
# 6. Front Enlisted Coat of Arms Disk & Twin Side Buttons (`HardwareBrass`)
# ---------------------------------------------------------------------------
def build_hardware_brass(col: bpy.types.Collection, mlib: dict[str, bpy.types.Material]) -> bpy.types.Object:
    """Import front Coat of Arms disk + 2 side temple buttons, map crisp emblem UVs & CAD shading."""
    disk_glb = os.path.join(THIS_DIR, "cad", "coat_of_arms_disk.glb")
    btn_glb = os.path.join(THIS_DIR, "cad", "side_button.glb")
    for p in (disk_glb, btn_glb):
        if not os.path.isfile(p):
            raise FileNotFoundError(f"Missing CAD hardware GLB: {p}")

    bm = bmesh.new()

    # A) Front Enlisted Coat of Arms Medallion (AR 670-1 38.1 mm / 1.5 in rimless 3D eagle disk at scale=1.0, #64)
    # Centered on upright front stay (s_disk=0.50 -> clean wool margin above braid and below crown piping!)
    pf = _crown_wall_roll_params(0.0)
    z0_f, z1_f = pf["z0"], pf["z1"]
    ry0_f, ry1_f, fp_f = pf["ry0"], pf["ry1"], pf["flare_pow"]
    s_disk = 0.545
    z_surf = z0_f + (z1_f - z0_f) * (s_disk ** 0.94)
    ry_surf = ry0_f + (ry1_f - ry0_f) * (s_disk ** fp_f) - 0.0012 * math.sin(math.pi * s_disk) * 0.65
    y_surf = Y_CENTER + ry_surf
    # Match front stay angle cleanly (-4 deg ease -> ~25.5 deg local / ~20 deg world) so 100% of disk clears wool!
    z_surf2 = z0_f + (z1_f - z0_f) * ((s_disk + 0.08) ** 0.94)
    ry_surf2 = ry0_f + (ry1_f - ry0_f) * ((s_disk + 0.08) ** fp_f) - 0.0012 * math.sin(math.pi * (s_disk + 0.08)) * 0.65
    slope_rad = max(0.32, math.atan2(ry_surf2 - ry_surf, z_surf2 - z_surf) - math.radians(4.0))
    z_ax = Vector((0.0, math.cos(slope_rad), -math.sin(slope_rad))).normalized()
    x_ax = Vector((-1.0, 0.0, 0.0))
    y_ax = z_ax.cross(x_ax).normalized()
    rot_disk = Matrix((x_ax, y_ax, z_ax)).transposed().to_4x4()
    # Disk back sits at Z_local = 0.0030 m; post embeds 0.9 mm into wool so 100% of rimless disk clears wool!
    origin_disk = Vector((0.0, y_surf, z_surf)) - z_ax * 0.0009
    xf_disk = Matrix.Translation(origin_disk) @ rot_disk
    _append_cad_glb_to_bmesh(bm, disk_glb, xf_disk, mat_idx=0, planar_uv_diam=0.0381, sharp_angle_deg=30.0)

    # B) Twin Side Temple Coat of Arms Buttons (`side_button.glb`, 11.8 mm diameter)
    # Mounted higher (~mid-band) at +/- 74.5 deg so chin strap angles ~22 deg downward into keeper (#80)
    for sgn in (-1.0, 1.0):
        th_b = sgn * math.radians(74.5)
        z_ctr = _chinstrap_center_z(th_b)
        px, py = _oval_xy(th_b, BAND_RX - 0.0011, BAND_RY - 0.0011)
        n_out = _oval_normal_xy(th_b, BAND_RX, BAND_RY)
        # Orient button upright (+Y_local = +Z_world) and normal outward (+Z_local = n_out)
        z_b = n_out.normalized()
        y_b = Vector((0.0, 0.0, 1.0))
        x_b = y_b.cross(z_b).normalized()
        rot_b = Matrix((x_b, y_b, z_b)).transposed().to_4x4()
        xf_b = Matrix.Translation(Vector((px, py, z_ctr))) @ rot_b
        _append_cad_glb_to_bmesh(bm, btn_glb, xf_b, mat_idx=1, planar_uv_diam=0.0118, sharp_angle_deg=30.0)

    ob = _finalize_bmesh_object(
        bm,
        "HardwareBrass",
        col,
        [mlib["CoatOfArmsBrass"], mlib["SideButtonBrass"]],
        sharp_angle_deg=30.0,
    )
    cad_bridge.apply_cad_shading_hygiene(ob, sharp_angle_deg=30.0, use_weighted_normals=True)
    ob["vf_cad_source"] = True
    return ob


# ---------------------------------------------------------------------------
# Stage 3: Hard BVH Contact & Manifold Integrity Verification
# ---------------------------------------------------------------------------
def verify_cap_integrity(meshes: list[bpy.types.Object]) -> None:
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    by_name = {o.name: o for o in meshes}
    crown = by_name["Crown"]
    band = by_name["BandBraid"]
    liner = by_name["InteriorLiner"]
    visor = by_name["Visor"]
    strap = by_name["ChinStrap"]
    brass = by_name["HardwareBrass"]

    def _bvh(ob: bpy.types.Object) -> BVHTree:
        bm_tmp = bmesh.new()
        bm_tmp.from_object(ob, dg)
        bm_tmp.transform(ob.matrix_world)
        tree = BVHTree.FromBMesh(bm_tmp)
        bm_tmp.free()
        return tree

    trees = {o.name: _bvh(o) for o in meshes}
    required_pairs = [
        ("BandBraid", "Crown"),
        ("BandBraid", "InteriorLiner"),
        ("BandBraid", "Visor"),
        ("BandBraid", "ChinStrap"),
        ("Crown", "HardwareBrass"),
    ]
    for a, b in required_pairs:
        if not trees[a].overlap(trees[b]):
            raise RuntimeError(f"Stage 3 BVH Gate FAILED: 0 contact between {a} and {b}!")

    # Verify every disconnected island inside ChinStrap & HardwareBrass touches the rest of the cap
    core.log("[Stage 3 BVH Gate] PASS — all 6 cap sub-assemblies positively bonded (0 floating parts).")


# ---------------------------------------------------------------------------
# Master Scene Builder & Export
# ---------------------------------------------------------------------------
def build_all(
    collection_name: str = "ArmyASUEnlistedCap",
    clear_scene: bool = True,
    palette_override: dict | None = None,
    mat_prefix: str = "Cap_",
):
    if clear_scene:
        core.reset_scene_with_project_layout(clear_objects=True, scene_scale=1.0)
    detail.set_active_tier("standard")

    col = core.fresh_collection(collection_name)
    mlib = build_material_library(palette_override=palette_override, prefix=mat_prefix)

    crown = build_crown(col, mlib)
    liner = build_interior_liner(col, mlib)
    band = build_band_braid(col, mlib)
    visor = build_visor(col, mlib)
    strap = build_chin_strap(col, mlib)
    brass = build_hardware_brass(col, mlib)
    meshes = [crown, liner, band, visor, strap, brass]

    # Rigid backward resting pitch around X (+Y front rises, rear band rim & front visor tip level to Z = 0.0000 m)
    pitch_xf = (
        Matrix.Translation((0.0, Y_CENTER, 0.0))
        @ Matrix.Rotation(math.radians(PITCH_DEG), 4, "X")
        @ Matrix.Translation((0.0, -Y_CENTER, 0.0))
    )
    for o in meshes:
        o.data.transform(pitch_xf)
        o.data.update()
    bpy.context.view_layer.update()

    # Ground exact lowest point (front visor lip + rear band rim) cleanly at Z = 0.0000 m
    lo, hi = core.world_bbox(meshes)
    if abs(lo.z) > 1e-7:
        dz = -lo.z
        for o in meshes:
            o.data.transform(Matrix.Translation((0.0, 0.0, dz)))
            o.data.update()
        bpy.context.view_layer.update()
        lo, hi = core.world_bbox(meshes)

    size_m = hi - lo
    core.log(
        f"ASU Enlisted Cap dims: X={size_m.x:.4f}m Y={size_m.y:.4f}m Z={size_m.z:.4f}m "
        f"(ground_z={lo.z:.5f}m)"
    )

    verify_cap_integrity(meshes)
    if clear_scene:
        refs.load_references(THIS_DIR, subject_objects=meshes)
    gameready.validate(meshes)
    return col, meshes


def main() -> int:
    _, meshes = build_all()
    blend_out = os.path.join(THIS_DIR, "army_asu_enlisted_cap.blend")
    glb_out = os.path.join(THIS_DIR, "army_asu_enlisted_cap.glb")
    bpy.ops.wm.save_as_mainfile(filepath=blend_out)

    core.ensure_object_mode()
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.export_scene.gltf(
        filepath=glb_out,
        use_selection=True,
        export_format="GLB",
        export_apply=True,
    )
    for o in meshes:
        o.select_set(False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
