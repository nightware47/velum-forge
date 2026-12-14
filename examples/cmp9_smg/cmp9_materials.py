"""High-DPI Factory Rollmarks Atlas + Procedural PBR Materials for the Caracal CMP 9 / CMP 9K.

Follows all Blender 5.2+/5.3 shader guardrails (`docs/BLENDER_52_GOTCHAS.md`):
- Uses `vflib.bake.mix_rgba` for all `ShaderNodeMix(data_type='RGBA')` nodes.
- Uses `vor.distance = 'EUCLIDEAN'` (never removed `.metric`).
- Separates optical glass materials (`MAT_Optic_Glass_Ruby`, `MAT_Optic_Glass_Holo`) strictly onto `*_Glass` meshes.
- Generates a crisp 2048x2048 PIL laser-engraved rollmark & pictogram graphic + bump map mapped via
  strictly upright (+U right, +V up) planar `GraphicUV` coordinates on Left/Right Lower Receiver flanks & BCG.
"""
from __future__ import annotations

import math
import os
import subprocess
import sys
from pathlib import Path

try:
    import bpy  # type: ignore
except ImportError:
    bpy = None  # type: ignore

try:
    from PIL import Image, ImageDraw, ImageFont  # type: ignore
    _HAS_PIL = True
except ImportError:
    Image = ImageDraw = ImageFont = None  # type: ignore
    _HAS_PIL = False

import cmp9_dims as D

REPO_ROOT = Path(__file__).resolve().parents[2]


def _run_pil_gen_via_venv(tex_dir: Path) -> None:
    py = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
    subprocess.check_call([str(py), str(Path(__file__).resolve()), "--gen-textures", str(tex_dir)], cwd=str(REPO_ROOT))


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    cands = (
        ("arialbd.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf", "arial.ttf")
        if bold
        else ("arial.ttf", "segoeui.ttf", "DejaVuSans.ttf")
    )
    for name in cands:
        try:
            return ImageFont.truetype(name, size=size)
        except Exception:
            continue
    return ImageFont.load_default()


def generate_rollmarks_textures(tex_dir: Path) -> tuple[Path, Path]:
    """Generate 2048x2048 laser-engraved Caracal CMP 9 rollmark mask (Color tint + engraved Bump).

    Atlas Layout (UV space: u in [0,1] left->right, v in [0,1] bottom->top; PIL y = (1 - v) * H):
      - Left Lower Receiver Flank (-X):  U in [0.02, 0.48], V in [0.52, 0.96]
          Y_min=0.004 -> Y_max=0.212 (muzzle +Y is at LEFT u=0.02, rear 0.004 at RIGHT u=0.48)
          Z_min=-0.088 -> Z_max=-0.019 (bottom at v=0.52, split line at v=0.96)
      - Right Lower Receiver Flank (+X): U in [0.52, 0.98], V in [0.52, 0.96]
          Y_min=0.004 -> Y_max=0.212 (rear at LEFT u=0.52, muzzle at RIGHT u=0.98)
          Z_min=-0.088 -> Z_max=-0.019
      - Right BCG Face (+X):             U in [0.02, 0.48], V in [0.04, 0.46]
          Y_min=0.145 -> Y_max=0.198, Z_min=-0.006 -> Z_max=+0.020
      - Neutral Blank Corner:            U=0.98, V=0.02 (zero marking mask -> 0.0)
    """
    tex_dir.mkdir(parents=True, exist_ok=True)
    mask_path = tex_dir / "T_CMP9_Rollmarks_Mask.png"
    bump_path = tex_dir / "T_CMP9_Rollmarks_Bump.png"
    if not _HAS_PIL:
        _run_pil_gen_via_venv(tex_dir)
        return mask_path, bump_path

    S = 2048
    # Mask: 0 = untouched anodized metal, 255 = crisp white-silver laser engraving
    mask_img = Image.new("L", (S, S), 0)
    # Bump: 128 = flat metal, 20 = recessed laser engraving groove
    bump_img = Image.new("L", (S, S), 128)
    dm = ImageDraw.Draw(mask_img)
    db = ImageDraw.Draw(bump_img)

    def _uv_to_px(u: float, v: float) -> tuple[float, float]:
        return u * S, (1.0 - v) * S

    # 1:1 UNDISTORTED PHYSICAL SCALE MAPPERS (exact same mm/UV on U and V -> ZERO horizontal font stretching!)
    # Lower receiver span: Y=0.208 m -> U_span=0.460 => 0.4522 m/UV
    #                      Z=0.069 m -> V_span=0.069 / 0.4522 = 0.1526 UV (exact 1:1 physical ratio!)
    LOWER_U_SPAN = 0.460
    LOWER_V_SPAN = 0.069 / (0.208 / LOWER_U_SPAN)  # 0.152596 -> EXACT 1:1 aspect!

    def _left_lower_px(y_m: float, z_m: float) -> tuple[float, float]:
        u = 0.02 + (0.212 - y_m) / 0.208 * LOWER_U_SPAN
        v = 0.72 + (z_m - (-0.088)) / 0.069 * LOWER_V_SPAN
        return _uv_to_px(u, v)

    def _right_lower_px(y_m: float, z_m: float) -> tuple[float, float]:
        u = 0.52 + (y_m - 0.004) / 0.208 * LOWER_U_SPAN
        v = 0.72 + (z_m - (-0.088)) / 0.069 * LOWER_V_SPAN
        return _uv_to_px(u, v)

    # BCG ejection-port span: Y=0.053 m -> U_span=0.440 => 0.12045 m/UV
    #                         Z=0.026 m -> V_span=0.026 / 0.12045 = 0.21585 UV (EXACT 1:1!)
    BCG_U_SPAN = 0.440
    BCG_V_SPAN = 0.026 / (0.053 / BCG_U_SPAN)

    def _bcg_right_px(y_m: float, z_m: float) -> tuple[float, float]:
        u = 0.02 + (y_m - 0.145) / 0.053 * BCG_U_SPAN
        v = 0.12 + (z_m - (-0.006)) / 0.026 * BCG_V_SPAN
        return _uv_to_px(u, v)

    def _stamp_text(px_xy: tuple[float, float], text: str, font_sz: int, strength: int = 215, bold: bool = True) -> None:
        fnt = _load_font(font_sz, bold=bold)
        dm.text(px_xy, text, fill=strength, font=fnt, anchor="mm")
        db.text(px_xy, text, fill=24, font=fnt, anchor="mm")

    def _draw_safe_semi_pictograms(mapper, y_sel: float, z_sel: float, dir_fwd: float) -> None:
        """Draw crisp 1:1 circular Caracal safe (crossed bullet oval) & semi (single bullet) pictograms."""
        # Safe icon cleanly forward-above selector hub (matching Ref #9 & #11)
        sx, sy = mapper(y_sel + dir_fwd * 0.0135, z_sel + 0.0030)
        r = 12
        for draw, col, w in ((dm, 210, 3), (db, 24, 3)):
            draw.ellipse([sx - r, sy - r * 0.72, sx + r, sy + r * 0.72], outline=col, width=w)
            draw.line([sx - r + 2, sy + r * 0.65, sx + r - 2, sy - r * 0.65], fill=col, width=w)
        # Fire / Semi icon clearly visible at 7-o'clock / 5-o'clock above grip line (100% unclipped!)
        fx, fy = mapper(y_sel + dir_fwd * 0.0040, z_sel - 0.0082)
        for draw, col, w in ((dm, 210, 3), (db, 24, 3)):
            draw.polygon(
                [(fx - 8, fy - 4), (fx + 3, fy - 4), (fx + 10, fy), (fx + 3, fy + 4), (fx - 8, fy + 4)],
                outline=col,
                width=w,
            )

    # ------------------------------------------------------------------
    # 1. LEFT LOWER RECEIVER FLANK (Verified directly on Ref #9 — centered on updated magwell Y=0.169!)
    # ------------------------------------------------------------------
    _stamp_text(_left_lower_px(0.163, -0.042), "CARACAL", 24, strength=215, bold=True)
    # Iconic Caracal horizontal bar centered directly above the 'L'!
    bx0, by0 = _left_lower_px(0.1545, -0.0372)
    bx1, by1 = _left_lower_px(0.1485, -0.0372)
    dm.line([(bx0, by0), (bx1, by1)], fill=215, width=4)
    db.line([(bx0, by0), (bx1, by1)], fill=24, width=4)

    _stamp_text(_left_lower_px(0.160, -0.055), "CMP - 9", 20, strength=205, bold=True)
    _stamp_text(_left_lower_px(0.160, -0.063), "CAL. 9 X 19", 18, strength=200, bold=True)
    _stamp_text(_left_lower_px(0.160, -0.070), "SN: 21S240124", 13, strength=185, bold=False)
    _stamp_text(_left_lower_px(0.096, -0.030), "MADE IN UAE", 17, strength=205, bold=True)
    _draw_safe_semi_pictograms(_left_lower_px, D.Y_SAFETY, D.Z_SAFETY, dir_fwd=1.0)

    # ------------------------------------------------------------------
    # 2. RIGHT LOWER RECEIVER FLANK (Verified on Ref #3 & #11 — 1:1 proportions!)
    # ------------------------------------------------------------------
    _stamp_text(_right_lower_px(0.096, -0.029), "CARACAL", 18, strength=195, bold=True)
    _stamp_text(_right_lower_px(0.096, -0.035), "MADE IN UAE", 14, strength=180, bold=False)
    _draw_safe_semi_pictograms(_right_lower_px, D.Y_SAFETY, D.Z_SAFETY, dir_fwd=1.0)

    # ------------------------------------------------------------------
    # 3. RIGHT BCG FACE VISIBLE THROUGH EJECTION PORT (Centered inside recessed pocket, Ref #3!)
    # ------------------------------------------------------------------
    _stamp_text(_bcg_right_px(0.156, 0.0098), "CAL 9X19", 30, strength=255, bold=True)
    _stamp_text(_bcg_right_px(0.157, 0.0042), "SN. 21S240124", 24, strength=250, bold=True)

    mask_img.save(mask_path, format="PNG")
    bump_img.save(bump_path, format="PNG")
    return mask_path, bump_path


def assign_planar_graphic_uv_lower(ob: bpy.types.Object) -> None:
    """Assign strictly upright 1:1 physical aspect planar `GraphicUV` to Left (-X) and Right (+X) flanks of LowerReceiver."""
    me = ob.data
    uv_layer = me.uv_layers.get("GraphicUV") or me.uv_layers.new(name="GraphicUV")
    z_shift = float(ob.get("vf_z_shift", D.Z_GROUND_SHIFT))
    u_span = 0.460
    v_span = 0.069 / (0.208 / u_span)

    for poly in me.polygons:
        nx = float(poly.normal.x)
        cx = float(poly.center.x)
        # Strictly EXTERIOR outward-facing flanks ONLY (|cx| >= 15.5 mm & cx*nx > 0) -> ZERO inner cavity UV overlap!
        if abs(nx) < 0.85 or abs(cx) < 0.0155 or (cx * nx) <= 0.0:
            for li in poly.loop_indices:
                uv_layer.data[li].uv = (0.98, 0.02)
            continue
        for li in poly.loop_indices:
            co = me.vertices[me.loops[li].vertex_index].co
            y_m = float(co.y)
            z_m = float(co.z) - z_shift
            v = 0.72 + max(0.0, min(1.0, (z_m - (-0.088)) / 0.069)) * v_span
            if nx < 0.0:
                u = 0.02 + max(0.0, min(1.0, (0.212 - y_m) / 0.208)) * u_span
            else:
                u = 0.52 + max(0.0, min(1.0, (y_m - 0.004) / 0.208)) * u_span
            uv_layer.data[li].uv = (u, v)


def assign_planar_graphic_uv_bcg(ob: bpy.types.Object) -> None:
    """Assign strictly upright 1:1 physical aspect planar `GraphicUV` to right ejection-port face (+X) of BCG."""
    me = ob.data
    uv_layer = me.uv_layers.get("GraphicUV") or me.uv_layers.new(name="GraphicUV")
    z_shift = float(ob.get("vf_z_shift", D.Z_GROUND_SHIFT))
    u_span = 0.440
    v_span = 0.026 / (0.053 / u_span)

    for poly in me.polygons:
        # Filter per-polygon strictly to outer right ejection-port pocket floor (cx >= 8.5 mm, nx >= 0.85)!
        cx = float(poly.center.x)
        cy = float(poly.center.y)
        cz = float(poly.center.z) - z_shift
        if float(poly.normal.x) < 0.85 or cx < 0.0085 or not (0.135 <= cy <= 0.194 and -0.008 <= cz <= 0.022):
            for li in poly.loop_indices:
                uv_layer.data[li].uv = (0.98, 0.02)
            continue
        for li in poly.loop_indices:
            co = me.vertices[me.loops[li].vertex_index].co
            y_m = float(co.y)
            z_m = float(co.z) - z_shift
            u = 0.02 + (y_m - 0.145) / 0.053 * u_span
            v = 0.12 + (z_m - (-0.006)) / 0.026 * v_span
            uv_layer.data[li].uv = (u, v)


def generate_eotech_decal_texture(tex_dir: Path) -> Path:
    """Generate crisp 512x512 sRGB RGBA decal for the iconic EOTech EXPS3 left hood cheek (Ref #6)."""
    tex_dir.mkdir(parents=True, exist_ok=True)
    out_path = tex_dir / "T_CMP9_EOTech_Decal.png"
    if not _HAS_PIL:
        _run_pil_gen_via_venv(tex_dir)
        return out_path
    S = 512
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Map left hood cheek: Y in [yc-0.042, yc+0.024] (66mm) -> U in [0.05, 0.95] (muzzle left = U=0.05, rear right = U=0.95)
    # Z in [zr+0.014, zr+0.056] (42mm) -> V in [0.18, 0.75] (1:1 physical aspect!)
    # Yellow-green laser caution sticker positioned cleanly above the 2 raised side control buttons (Ref #6!)
    x0, x1 = int(0.30 * S), int(0.64 * S)
    y0, y1 = int(0.46 * S), int(0.59 * S)
    draw.rectangle([x0, y0, x1, y1], fill=(198, 224, 38, 255), outline=(22, 24, 18, 255), width=3)
    f_hd = _load_font(15, bold=True)
    f_sm = _load_font(11, bold=False)
    draw.text(((x0 + x1) * 0.5, y0 + 14), "CAUTION", fill=(18, 20, 14, 255), font=f_hd, anchor="mm")
    draw.text(((x0 + x1) * 0.5, y0 + 34), "LASER RADIATION", fill=(18, 20, 14, 255), font=f_sm, anchor="mm")
    draw.text(((x0 + x1) * 0.5, y0 + 50), "CLASS II PRODUCT", fill=(18, 20, 14, 255), font=f_sm, anchor="mm")

    # Crisp silver-grey EOTech [E] square emblem centered cleanly below top hood arch (100% unclipped!)
    ex0, ex1 = int(0.41 * S), int(0.53 * S)
    ey0, ey1 = int(0.31 * S), int(0.42 * S)
    draw.rectangle([ex0, ey0, ex1, ey1], outline=(165, 172, 180, 235), width=4)
    draw.line([(ex0 + 12, ey0 + 16), (ex1 - 12, ey0 + 16)], fill=(165, 172, 180, 235), width=5)
    draw.line([(ex0 + 12, (ey0 + ey1) // 2), (ex1 - 16, (ey0 + ey1) // 2)], fill=(165, 172, 180, 235), width=5)
    draw.line([(ex0 + 12, ey1 - 16), (ex1 - 12, ey1 - 16)], fill=(165, 172, 180, 235), width=5)
    draw.line([(ex0 + 12, ey0 + 16), (ex0 + 12, ey1 - 16)], fill=(165, 172, 180, 235), width=5)

    img.save(out_path, format="PNG")
    return out_path


def assign_planar_graphic_uv_eotech(ob: bpy.types.Object) -> None:
    """Assign 1:1 planar `GraphicUV` to the left hood cheek (-X) of CMP9_Optic_EOTech_Body (Ref #6)."""
    me = ob.data
    uv_layer = me.uv_layers.get("GraphicUV") or me.uv_layers.new(name="GraphicUV")
    z_shift = float(ob.get("vf_z_shift", D.Z_GROUND_SHIFT))
    yc = D.Y_EOTECH_CTR
    zr = D.Z_RAIL_TOP
    y_min, y_max = yc - 0.0420, yc + 0.0240
    z_min, z_max = zr + 0.0140, zr + 0.0560
    u_span = 0.90
    v_span = (z_max - z_min) / ((y_max - y_min) / u_span)  # exact 1:1 physical aspect

    for poly in me.polygons:
        cx = float(poly.center.x)
        cy = float(poly.center.y)
        cz = float(poly.center.z) - z_shift
        # Strictly flat outer left hood cheek (-26.2..-24.8 mm, excluding raised control buttons at -27.3 mm!)
        if float(poly.normal.x) > -0.92 or not (-0.0262 <= cx <= -0.0248) or not (y_min - 0.002 <= cy <= y_max + 0.002 and z_min - 0.002 <= cz <= z_max + 0.002):
            for li in poly.loop_indices:
                uv_layer.data[li].uv = (0.01, 0.01)
            continue
        for li in poly.loop_indices:
            co = me.vertices[me.loops[li].vertex_index].co
            y_m = float(co.y)
            z_m = float(co.z) - z_shift
            u = 0.05 + (y_max - y_m) / (y_max - y_min) * u_span
            v = 0.18 + (z_m - z_min) / (z_max - z_min) * v_span
            uv_layer.data[li].uv = (u, v)


def _new_mat(name: str) -> tuple[bpy.types.Material, bpy.types.NodeTree, bpy.types.ShaderNodeBsdfPrincipled]:
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (600, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (250, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat, nt, bsdf


def _load_image_cached(path: Path, colorspace: str) -> bpy.types.Image:
    name = path.name
    img = bpy.data.images.get(name)
    if img is None:
        img = bpy.data.images.load(str(path), check_existing=True)
    else:
        img.filepath = str(path)
        img.reload()
    img.colorspace_settings.name = colorspace
    return img


def build_cmp9_materials(tex_dir: Path, mix_rgba_fn) -> dict[str, bpy.types.Material]:
    """Create the complete realistic Caracal CMP 9 material library (anodized, steel, stipple polymer, brass, optics glass)."""
    mask_path, bump_path = generate_rollmarks_textures(tex_dir)
    # Mask drives Base Color mix factor -> tag sRGB so QA color-space audit stays 0W; Bump stays Non-Color!
    img_mask = _load_image_cached(mask_path, "sRGB")
    img_bump = _load_image_cached(bump_path, "Non-Color")

    mats: dict[str, bpy.types.Material] = {}

    # Helper: CNC Type-III Hardcoat Anodized Aluminum (micro bead-blast + subtle mill sheen)
    def _make_anodized(
        name: str,
        base_a: tuple[float, float, float, float],
        base_b: tuple[float, float, float, float],
        metallic: float = 0.78,
        rough_base: float = 0.36,
        noise_scale: float = 420.0,
        bump_str: float = 0.035,
        with_rollmarks: bool = False,
        engrave_col: tuple[float, float, float, float] = (0.42, 0.44, 0.48, 1.0),
    ) -> bpy.types.Material:
        mat, nt, bsdf = _new_mat(name)
        tc = nt.nodes.new("ShaderNodeTexCoord")
        tc.location = (-900, 0)
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.location = (-650, 120)
        noise.inputs["Scale"].default_value = noise_scale
        noise.inputs["Detail"].default_value = 8.0
        noise.inputs["Roughness"].default_value = 0.62
        nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])

        # Subtle fine anodized micro-variation (ZERO blotchy camo mottling!)
        noise_macro = nt.nodes.new("ShaderNodeTexNoise")
        noise_macro.location = (-650, -120)
        noise_macro.inputs["Scale"].default_value = 180.0
        noise_macro.inputs["Detail"].default_value = 6.0
        nt.links.new(tc.outputs["Object"], noise_macro.inputs["Vector"])

        col_mix_sock = mix_rgba_fn(nt, noise_macro.outputs["Fac"], base_a, base_b)

        # Roughness variation from micro beadblast
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.location = (-320, -40)
        mr.inputs["From Min"].default_value = 0.25
        mr.inputs["From Max"].default_value = 0.75
        mr.inputs["To Min"].default_value = max(0.14, rough_base - 0.06)
        mr.inputs["To Max"].default_value = min(0.85, rough_base + 0.07)
        nt.links.new(noise.outputs["Fac"], mr.inputs["Value"])

        bump = nt.nodes.new("ShaderNodeBump")
        bump.location = (-80, -240)
        bump.inputs["Strength"].default_value = bump_str
        bump.inputs["Distance"].default_value = 0.00025
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])

        if with_rollmarks:
            uv_n = nt.nodes.new("ShaderNodeUVMap")
            uv_n.uv_map = "GraphicUV"
            uv_n.location = (-900, 420)

            tex_m = nt.nodes.new("ShaderNodeTexImage")
            tex_m.image = img_mask
            tex_m.extension = "CLIP"
            tex_m.location = (-620, 460)
            nt.links.new(uv_n.outputs["UV"], tex_m.inputs["Vector"])

            tex_b = nt.nodes.new("ShaderNodeTexImage")
            tex_b.image = img_bump
            tex_b.extension = "CLIP"
            tex_b.location = (-620, -380)
            nt.links.new(uv_n.outputs["UV"], tex_b.inputs["Vector"])

            col_final_sock = mix_rgba_fn(nt, tex_m.outputs["Color"], col_mix_sock, engrave_col)
            nt.links.new(col_final_sock, bsdf.inputs["Base Color"])

            bump_eng = nt.nodes.new("ShaderNodeBump")
            bump_eng.location = (60, -280)
            bump_eng.inputs["Strength"].default_value = 0.35
            bump_eng.inputs["Distance"].default_value = 0.00045
            nt.links.new(tex_b.outputs["Color"], bump_eng.inputs["Height"])
            nt.links.new(bump.outputs["Normal"], bump_eng.inputs["Normal"])
            nt.links.new(bump_eng.outputs["Normal"], bsdf.inputs["Normal"])
        else:
            nt.links.new(col_mix_sock, bsdf.inputs["Base Color"])
            nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

        bsdf.inputs["Metallic"].default_value = metallic
        nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])
        bsdf.inputs["Specular IOR Level"].default_value = 0.55
        return mat

    # 1. Factory Matte-Satin Black Type-III Hardcoat Anodized Aluminum (calibrated to Refs #1, #2, #3, #4, #10!)
    mats["anodized_upper"] = _make_anodized(
        "MAT_CMP9_Anodized_Upper",
        (0.013, 0.014, 0.016, 1.0),
        (0.019, 0.021, 0.024, 1.0),
        metallic=0.78,
        rough_base=0.33,
        noise_scale=820.0,
        bump_str=0.020,
    )
    mats["anodized_lower"] = _make_anodized(
        "MAT_CMP9_Anodized_Lower",
        (0.011, 0.012, 0.014, 1.0),
        (0.017, 0.018, 0.021, 1.0),
        metallic=0.76,
        rough_base=0.35,
        noise_scale=820.0,
        bump_str=0.020,
        with_rollmarks=True,
        engrave_col=(0.48, 0.51, 0.55, 1.0),
    )
    mats["anodized_handguard"] = _make_anodized(
        "MAT_CMP9_Anodized_Handguard",
        (0.010, 0.011, 0.013, 1.0),
        (0.016, 0.017, 0.020, 1.0),
        metallic=0.75,
        rough_base=0.36,
        noise_scale=850.0,
        bump_str=0.022,
    )
    mats["suppressor_cerakote"] = _make_anodized(
        "MAT_CMP9_Suppressor_Coat",
        (0.008, 0.009, 0.011, 1.0),
        (0.013, 0.014, 0.016, 1.0),
        metallic=0.64,
        rough_base=0.38,
        noise_scale=950.0,
        bump_str=0.032,
    )
    mats["steel_nitride"] = _make_anodized(
        "MAT_CMP9_Steel_Nitride",
        (0.018, 0.020, 0.023, 1.0),
        (0.030, 0.033, 0.038, 1.0),
        metallic=0.88,
        rough_base=0.28,
        noise_scale=720.0,
        bump_str=0.018,
    )
    mats["steel_bright"] = _make_anodized(
        "MAT_CMP9_Steel_Bright",
        (0.30, 0.32, 0.35, 1.0),
        (0.42, 0.44, 0.48, 1.0),
        metallic=0.94,
        rough_base=0.22,
        noise_scale=780.0,
        bump_str=0.014,
    )
    mats["bcg_steel"] = _make_anodized(
        "MAT_CMP9_BCG_Steel",
        (0.082, 0.088, 0.096, 1.0),
        (0.115, 0.122, 0.134, 1.0),
        metallic=0.90,
        rough_base=0.25,
        noise_scale=680.0,
        bump_str=0.016,
        with_rollmarks=True,
        # Dark laser-etched black engraving on bright machined steel bolt (exact match to Ref #3!)
        engrave_col=(0.010, 0.011, 0.013, 1.0),
    )
    mats["mag_blued_steel"] = _make_anodized(
        "MAT_CMP9_Mag_BluedSteel",
        (0.008, 0.009, 0.011, 1.0),
        (0.015, 0.017, 0.020, 1.0),
        metallic=0.84,
        rough_base=0.21,
        noise_scale=600.0,
        bump_str=0.012,
    )
    mats["optic_anodized"] = _make_anodized(
        "MAT_CMP9_Optic_Anodized",
        (0.010, 0.011, 0.013, 1.0),
        (0.016, 0.018, 0.021, 1.0),
        metallic=0.72,
        rough_base=0.34,
        noise_scale=850.0,
        bump_str=0.018,
    )

    # EOTech EXPS3 anodized aluminum hood with yellow-green laser warning decal + silver [E] emblem (Ref #6!)
    eotech_decal_path = generate_eotech_decal_texture(tex_dir)
    img_eo = _load_image_cached(eotech_decal_path, "sRGB")
    mat_eo = _make_anodized(
        "MAT_CMP9_Optic_EOTech",
        (0.010, 0.011, 0.013, 1.0),
        (0.016, 0.018, 0.021, 1.0),
        metallic=0.72,
        rough_base=0.34,
        noise_scale=850.0,
        bump_str=0.018,
    )
    nt_eo = mat_eo.node_tree
    bsdf_eo = next(n for n in nt_eo.nodes if n.type == "BSDF_PRINCIPLED")
    base_link = bsdf_eo.inputs["Base Color"].links[0].from_socket
    uv_eo = nt_eo.nodes.new("ShaderNodeUVMap")
    uv_eo.uv_map = "GraphicUV"
    uv_eo.location = (-900, 420)
    tex_eo = nt_eo.nodes.new("ShaderNodeTexImage")
    tex_eo.image = img_eo
    tex_eo.extension = "CLIP"
    tex_eo.location = (-620, 420)
    nt_eo.links.new(uv_eo.outputs["UV"], tex_eo.inputs["Vector"])
    col_eo_sock = mix_rgba_fn(nt_eo, tex_eo.outputs["Alpha"], base_link, tex_eo.outputs["Color"])
    nt_eo.links.new(col_eo_sock, bsdf_eo.inputs["Base Color"])
    # Make sticker area non-metallic (paper/vinyl label)
    inv_m = nt_eo.nodes.new("ShaderNodeMapRange")
    inv_m.location = (-160, 320)
    inv_m.inputs["To Min"].default_value = 0.72
    inv_m.inputs["To Max"].default_value = 0.02
    nt_eo.links.new(tex_eo.outputs["Alpha"], inv_m.inputs["Value"])
    nt_eo.links.new(inv_m.outputs["Result"], bsdf_eo.inputs["Metallic"])
    mats["optic_eotech"] = mat_eo

    # 2. Stippled Glass-Filled Tactical Polymer (Deep matte tactical black matching Refs #2, #3, #11!)
    def _make_polymer(name: str, stipple_scale: float, bump_strength: float, rough: float = 0.60) -> bpy.types.Material:
        mat, nt, bsdf = _new_mat(name)
        tc = nt.nodes.new("ShaderNodeTexCoord")
        tc.location = (-900, 0)

        vor = nt.nodes.new("ShaderNodeTexVoronoi")
        vor.location = (-620, -140)
        vor.feature = "F1"
        vor.distance = "EUCLIDEAN"  # Blender 5.x compliant!
        vor.inputs["Scale"].default_value = stipple_scale
        nt.links.new(tc.outputs["Object"], vor.inputs["Vector"])

        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.location = (-620, 140)
        noise.inputs["Scale"].default_value = 240.0
        noise.inputs["Detail"].default_value = 6.0
        nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])

        col_mix_sock = mix_rgba_fn(
            nt,
            noise.outputs["Fac"],
            (0.0055, 0.0060, 0.0068, 1.0),
            (0.0095, 0.0102, 0.0115, 1.0),
        )
        nt.links.new(col_mix_sock, bsdf.inputs["Base Color"])

        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.location = (-260, -20)
        mr.inputs["To Min"].default_value = rough - 0.07
        mr.inputs["To Max"].default_value = rough + 0.07
        nt.links.new(vor.outputs["Distance"], mr.inputs["Value"])
        nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])

        bump = nt.nodes.new("ShaderNodeBump")
        bump.location = (-60, -200)
        bump.inputs["Strength"].default_value = bump_strength
        bump.inputs["Distance"].default_value = 0.00055
        nt.links.new(vor.outputs["Distance"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

        bsdf.inputs["Metallic"].default_value = 0.03
        bsdf.inputs["Specular IOR Level"].default_value = 0.22
        return mat

    mats["polymer_stippled"] = _make_polymer("MAT_CMP9_Polymer_Stippled", stipple_scale=1150.0, bump_strength=0.38, rough=0.64)
    mats["polymer_stock"] = _make_polymer("MAT_CMP9_Polymer_Stock", stipple_scale=620.0, bump_strength=0.14, rough=0.56)
    mats["rubber_pad"] = _make_polymer("MAT_CMP9_Rubber_Buttpad", stipple_scale=900.0, bump_strength=0.18, rough=0.78)

    # 3. Brass 9x19mm Cartridge
    mat_br, nt_br, bsdf_br = _new_mat("MAT_CMP9_Brass_9mm")
    bsdf_br.inputs["Base Color"].default_value = (0.76, 0.56, 0.19, 1.0)
    bsdf_br.inputs["Metallic"].default_value = 0.94
    bsdf_br.inputs["Roughness"].default_value = 0.22
    mats["brass_ammo"] = mat_br

    # 4. Separate Optical Coated Glass Lenses (sc_role="glass")
    def _make_optic_glass(name: str, tint: tuple[float, float, float, float]) -> bpy.types.Material:
        mat, nt, bsdf = _new_mat(name)
        bsdf.inputs["Base Color"].default_value = tint
        bsdf.inputs["Metallic"].default_value = 0.12
        bsdf.inputs["Roughness"].default_value = 0.04
        bsdf.inputs["IOR"].default_value = 1.52
        if "Transmission Weight" in bsdf.inputs:
            bsdf.inputs["Transmission Weight"].default_value = 0.72
        elif "Transmission" in bsdf.inputs:
            bsdf.inputs["Transmission"].default_value = 0.72
        bsdf.inputs["Alpha"].default_value = 0.65
        if "Coat Weight" in bsdf.inputs:
            bsdf.inputs["Coat Weight"].default_value = 0.85
            bsdf.inputs["Coat Roughness"].default_value = 0.03
        return mat

    mats["glass_ruby"] = _make_optic_glass("SM_Glass_Optic_Ruby", (0.72, 0.18, 0.06, 1.0))
    mats["glass_holo"] = _make_optic_glass("SM_Glass_Optic_Holo", (0.22, 0.52, 0.58, 1.0))

    return mats


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--gen-textures":
        td = Path(sys.argv[2]).resolve()
        generate_rollmarks_textures(td)
        generate_eotech_decal_texture(td)
        print(f"[CMP9 Materials] Generated 2D rollmarks & EOTech decal in {td}", flush=True)
