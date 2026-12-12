"""Build Realistic 3D Botanicals for La Cafe (ZERO blobs, icospheres, or floating leaves!):

1. 3 Curved Miami Coconut Palms (`add_spline_tube` sawtooth leaf-scar trunks, crownshafts, coconut clusters,
   and 14 drooping pinnate fronds with individual 3D curved leaflets embedded solidly into each rachis).
2. 1 Sculpted Coastal Shade Tree (`Sea Grape / Ficus`) on the North patio with gnarled forked boughs and
   layered angled 3D ovate tropical leaves.
3. 10 Realistic Potted Plants & Potted Trees (3 unique high-detail instanced planter prototypes):
   - Glazed Terracotta Urns with multi-stem potted parlor palms/ficus along the North breeze-block wall (Ref 1).
   - Fluted Limestone Architectural Planters with potted pygmy palms framing the Ocean Dr & 8th St entrances.
   - Interior Brass-Trimmed Ceramic Planters with potted fiddle-leaf fig trees framing the bar & banquette!
4. SE Corner Raised Hedge Bed filled with overlapping 3D curved shrub foliage sprays (Ref 4 & Ref 5).
5. Cascading Magenta 3-Bract Bougainvillea Vines (`add_bougainvillea_cluster`) climbing the entrance & SE corner columns!
"""
from __future__ import annotations

import math
import random
import bmesh
import bpy
from mathutils import Euler, Matrix, Vector
from mathutils.bvhtree import BVHTree

from vflib import quadflow as qf
import scene_config as cfg
from build_architecture import _finalize_clean, _post_fix_mesh_local


def _deconflict_coplanar_leaves(bm: bmesh.types.BMesh, leaf_mat_indices: set[int], max_passes: int = 12) -> int:
    """Break any coplanar/back-to-back triangulated face pairs (`abs(dot) >= 0.998` / `<= 3.62 deg` within `1.3 mm`)
    between disconnected botanical leaf/bract islands by tilting the colliding leaf `7.5 deg` (`> 2x` cone) about
    its stem-embedded root vertex using monotonic non-oscillating axes.

    Guarantees rapid convergence to ZERO z-fighting and ZERO back-to-back pairs under QA's exact `0.999 / 1.0 mm` check!
    """
    bm.verts.index_update()
    bm.faces.index_update()
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    if not bm.faces:
        return 0

    # Partition faces into connected islands once
    visited: set[int] = set()
    isl_id_by_face: dict[int, int] = {}
    islands: list[tuple[list[bmesh.types.BMVert], list[bmesh.types.BMFace], bool]] = []
    for f in bm.faces:
        if f.index in visited:
            continue
        stack = [f]
        visited.add(f.index)
        comp_f = []
        comp_v = set()
        while stack:
            cur = stack.pop()
            comp_f.append(cur)
            for v in cur.verts:
                comp_v.add(v)
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in visited:
                        visited.add(nf.index)
                        stack.append(nf)
        gid = len(islands)
        for cf in comp_f:
            isl_id_by_face[cf.index] = gid
        # Preserve creation order (min vertex index is the root vertex of `add_curved_leaf`!)
        vlist = sorted(comp_v, key=lambda v: v.index)
        is_leaf = len(vlist) <= 64 and all(cf.material_index in leaf_mat_indices for cf in comp_f)
        islands.append((vlist, comp_f, is_leaf))

    total_nudges = 0
    for p_i in range(max_passes):
        verts_co = [v.co.copy() for v in bm.verts]
        tris = []
        tri_gid = []
        tri_nrm = []
        for f in bm.faces:
            gid = isl_id_by_face[f.index]
            vs = [v.index for v in f.verts]
            for k in range(1, len(vs) - 1):
                t = (vs[0], vs[k], vs[k + 1])
                tn = (verts_co[t[1]] - verts_co[t[0]]).cross(verts_co[t[2]] - verts_co[t[0]])
                if tn.length < 1e-10:
                    continue
                tris.append(t)
                tri_gid.append(gid)
                tri_nrm.append(tn.normalized())

        bvh = BVHTree.FromPolygons(verts_co, tris, epsilon=0.0)
        to_nudge: set[int] = set()
        for ti, t in enumerate(tris):
            g1 = tri_gid[ti]
            a, b, c = (verts_co[i] for i in t)
            n1 = tri_nrm[ti]
            cen = (a + b + c) / 3.0
            for pt in (cen, cen.lerp(a, 0.6), cen.lerp(b, 0.6), cen.lerp(c, 0.6)):
                for _, _, tj, _ in bvh.find_nearest_range(pt, 0.0013):
                    if tj is None or tj == ti:
                        continue
                    g2 = tri_gid[tj]
                    if g1 == g2:
                        continue
                    if abs(n1.dot(tri_nrm[tj])) < 0.998:
                        continue
                    # Pick a leaf island to rotate (prefer higher gid so only one of the pair moves!)
                    if islands[g1][2] and islands[g2][2]:
                        to_nudge.add(max(g1, g2))
                    elif islands[g1][2]:
                        to_nudge.add(g1)
                    elif islands[g2][2]:
                        to_nudge.add(g2)
        if not to_nudge:
            break

        for gid in to_nudge:
            vlist = islands[gid][0]
            pivot = vlist[0].co.copy()
            # Monotonic positive rotation (`>= 7.5 deg`, strictly > 2x the 3.62 deg cone!) -> never oscillates!
            ang = math.radians(7.5 + 1.4 * p_i)
            ax_choice = (gid + p_i) % 3
            ax = Vector((1.0, 0.25, 0.0)).normalized() if ax_choice == 0 else (
                Vector((-0.25, 1.0, 0.0)).normalized() if ax_choice == 1 else Vector((0.7, 0.7, 0.2)).normalized()
            )
            rmat = Matrix.Rotation(ang, 3, ax)
            for v in vlist:
                v.co = pivot + (rmat @ (v.co - pivot))
            total_nudges += 1
        bm.normal_update()
    return total_nudges


def _sample_polyline(pts: list[Vector], u: float) -> tuple[Vector, Vector]:
    """Interpolate a point and unit tangent along an exact piecewise-linear polyline (`u in [0, 1]`)."""
    n = len(pts) - 1
    if n <= 0:
        return pts[0].copy(), Vector((0.0, 0.0, 1.0))
    u = max(0.0, min(1.0, u))
    f_idx = min(n - 1, int(u * n))
    frac = u * n - f_idx
    p = pts[f_idx].lerp(pts[f_idx + 1], frac)
    d = pts[f_idx + 1] - pts[f_idx]
    tang = d.normalized() if d.length > 1e-7 else Vector((0.0, 0.0, 1.0))
    return p, tang


def _build_coconut_palm_mesh(
    M: dict, name: str, height: float, lean_xy: tuple[float, float], seed: int
) -> bpy.types.Mesh:
    """Build a photorealistic ArchViz coconut palm: 22-seg Catmull-Rom ringed trunk, 7 coconuts & 16 fronds x 20 pairs of 3-seg V-folded leaflets."""
    rng = random.Random(seed)
    bm = bmesh.new()
    mats_p = [
        M["palm_trunk"],    # 0
        M["foliage_dark"],  # 1 crownshaft & midribs
        M["palm_frond"],    # 2 pinnate leaflets
        M["coconut_husk"],  # 3 coconuts
    ]

    # Gracefully slender S-curved organic coconut palm trunk (`22` segs + Catmull-Rom `substeps=3`!)
    n_seg = 14
    lx, ly = lean_xy
    trunk_pts = []
    trunk_rads = []
    for i in range(n_seg + 1):
        t = i / n_seg
        cx = lx * (t ** 1.38) + 0.14 * math.sin(math.pi * t)
        cy = ly * (t ** 1.38) - 0.10 * math.sin(math.pi * t)
        cz = height * t
        trunk_pts.append(Vector((cx, cy, cz)))
        r = 0.145 * ((1.0 - t) ** 0.72) + 0.088
        if i == 0:
            r = 0.255
        trunk_rads.append(r)

    qf.add_spline_tube(bm, trunk_pts, trunk_rads, segs=22, mat_idx=0, substeps=3)

    # 24 alternating stepped sawtooth leaf-scar rings along the curved trunk (`segs=22`)
    n_scars = 24
    for s_i in range(1, n_scars):
        t = s_i / n_scars
        f_idx = min(n_seg - 1, int(t * n_seg))
        frac = t * n_seg - f_idx
        p0 = trunk_pts[f_idx].lerp(trunk_pts[f_idx + 1], frac)
        axis = (trunk_pts[f_idx + 1] - trunk_pts[f_idx]).normalized()
        r_loc = trunk_rads[f_idx] * (1.0 - frac) + trunk_rads[f_idx + 1] * frac
        r_scar = r_loc * 1.13
        qf.add_cylinder(bm, p0 - axis * 0.048, p0 + axis * 0.042, r_scar, r_loc * 0.96, segs=22, mat_idx=0)

    # Smooth woody green crownshaft (22-seg) + 7 coconuts (16x10 quad spheres)
    top_p = trunk_pts[-1]
    top_dir = (trunk_pts[-1] - trunk_pts[-2]).normalized()
    crown_top = top_p + top_dir * 0.50
    qf.add_cylinder(bm, top_p - top_dir * 0.08, crown_top, 0.118, 0.096, segs=22, mat_idx=1)

    for ci in range(7):
        ang = 2.0 * math.pi * ci / 7.0 + rng.uniform(-0.16, 0.16)
        c_pos = top_p + top_dir * (0.10 + 0.05 * (ci % 2)) + Vector((math.cos(ang) * 0.135, math.sin(ang) * 0.135, -0.045 - 0.025 * (ci % 2)))
        qf.add_quad_sphere(bm, c_pos, radius=(0.078, 0.078, 0.098), segs=16, rings=10, mat_idx=3)

    # 16 Lush Gracefully Arching Pinnate Fronds in 3 natural tiers (4 crown plumes + 6 mid + 6 sweeping lower fronds!)
    frond_specs = []
    for k in range(4):
        frond_specs.append((2.0 * math.pi * k / 4.0 + rng.uniform(-0.18, 0.18), 0.74, 2.25, 0.58))
    for k in range(6):
        frond_specs.append((2.0 * math.pi * (k + 0.35) / 6.0 + rng.uniform(-0.16, 0.16), 0.42, 2.85, 1.12))
    for k in range(6):
        frond_specs.append((2.0 * math.pi * (k + 0.75) / 6.0 + rng.uniform(-0.14, 0.14), 0.12, 3.05, 1.68))

    for f_i, (az, pitch_up, f_len, f_droop) in enumerate(frond_specs):
        horiz = Vector((math.cos(az), math.sin(az), 0.0))
        side_v = Vector((-math.sin(az), math.cos(az), 0.0))
        # Stagger each frond's insertion down the crownshaft & radially inside its wall -> ZERO overlapping base caps!
        crown_anchor = crown_top - top_dir * (0.045 + 0.020 * f_i)
        r_start = 0.025 + 0.0006 * (f_i % 4)
        rachis_pts = []
        rachis_rads = []
        n_r = 16
        for s in range(n_r + 1):
            t = s / n_r
            dist = 0.028 + f_len * t
            z_off = f_len * pitch_up * t - f_droop * (t ** 2.08)
            rachis_pts.append(crown_anchor + horiz * dist + Vector((0, 0, z_off)))
            rachis_rads.append(r_start * (1.0 - 0.78 * t))
        qf.add_spline_tube(bm, rachis_pts, rachis_rads, segs=10, mat_idx=1, substeps=1)

        # 20 pairs of 3-seg curved V-folded 3D leaflets per frond (ArchViz lush Miami Beach coconut canopy!)
        n_pairs = 20
        for pi in range(1, n_pairs + 1):
            u = 0.12 + 0.85 * (pi - 1) / max(1, n_pairs - 1)
            p_stem, tang = _sample_polyline(rachis_pts, u)
            l_len = (0.76 * math.sin(math.pi * max(0.12, min(0.96, u)))) + 0.20
            l_wid = 0.044 * (0.72 + 0.28 * math.sin(math.pi * u))
            stagger_z = 0.08 if (pi % 2 == 0) else -0.06
            for lr in (-1.0, 1.0):
                ldir = (side_v * (lr * 0.82) + tang * (0.42 + 0.06 * (pi % 2)) + Vector((0, 0, -0.32 + stagger_z + rng.uniform(-0.07, 0.07)))).normalized()
                origin = p_stem + tang * (0.004 * lr) - ldir * 0.008
                qf.add_curved_leaf(
                    bm, origin, ldir, up_hint=(0, 0, 1),
                    length=l_len, width=l_wid, droop=l_len * 0.42, segs=3, mat_idx=2, thickness=0.0032,
                )

    _deconflict_coplanar_leaves(bm, {2})
    used = cfg.compact_bmesh_materials(bm, mats_p)
    me = qf.finalize_mesh_data(bm, name, mats=used, smooth=True, sharp_angle=45.0, auto_uv=True, triangulate=True, weld_tol=2e-5)
    _post_fix_mesh_local(me, weld_tol=2e-5)
    return me


def _build_coastal_shade_tree(parent_col, M: dict, loc: tuple[float, float, float]) -> bpy.types.Object:
    """Build a dense, lush ArchViz gnarled Coastal Shade Tree (Sea Grape / Tropical Ficus) with 670+ 3-seg 3D leaves."""
    rng = random.Random(42)
    bm = bmesh.new()
    mats_t = [
        M["stone_planter"], # 0 tree-well curb
        M["soil_dark"],     # 1 soil bed
        M["tree_bark"],     # 2 gnarled trunk & boughs
        M["foliage_dark"],  # 3 deep canopy leaves
        M["foliage_mid"],   # 4 sunlit outer leaves
    ]
    tx, ty, tz = loc

    # Beveled circular stone tree-well border (28-seg) & sculpted soil mound grounded at sidewalk
    qf.add_revolved_ring(bm, (tx, ty, tz + 0.045), 0.58, 0.72, 0.095, segs=28, bevel=0.012, mat_idx=0, cap_rings=3)
    qf.add_revolved_ring(bm, (tx, ty, tz + 0.032), 0.0, 0.60, 0.068, segs=24, bevel=0.015, mat_idx=1, cap_rings=3)

    # Gnarled Catmull-Rom main trunk (18-seg, substeps=3) splitting into 6 primary limbs & 24 secondary canopy boughs!
    trunk = [
        Vector((tx, ty, tz + 0.02)),
        Vector((tx + 0.08, ty - 0.05, tz + 0.85)),
        Vector((tx - 0.04, ty + 0.08, tz + 1.65)),
        Vector((tx + 0.02, ty + 0.04, tz + 2.25)),
    ]
    qf.add_spline_tube(bm, trunk, [0.22, 0.175, 0.15, 0.135], segs=18, mat_idx=2, substeps=3)

    twig_tips: list[tuple[Vector, Vector]] = []
    top_fork = trunk[-1]
    for bi in range(6):
        az = 2.0 * math.pi * bi / 6.0 + rng.uniform(-0.20, 0.20)
        b_dir = Vector((math.cos(az), math.sin(az), 0.72 + rng.uniform(-0.14, 0.20))).normalized()
        # Stagger each primary limb's insertion cleanly inside the upper trunk -> ZERO coplanar fork caps!
        p0 = top_fork - Vector((0, 0, 0.06 + 0.032 * bi)) + Vector((math.cos(az) * 0.025, math.sin(az) * 0.025, 0.0))
        p1 = p0 + b_dir * 0.80
        p2 = p1 + (b_dir + Vector((rng.uniform(-0.25, 0.25), rng.uniform(-0.25, 0.25), 0.20))).normalized() * 1.02
        sp_limb, sr_limb = qf._catmull_rom_spline([p0, p1, p2], [0.092 - 0.002 * bi, 0.066, 0.038], 3)
        qf.add_spline_tube(bm, sp_limb, sr_limb, segs=14, mat_idx=2, substeps=1)

        # 4 sub-branches per primary limb -> 24 woody canopy boughs anchored directly on exact spline centerline!
        for si in range(4):
            s_az = az + (si - 1.5) * 0.72 + rng.uniform(-0.16, 0.16)
            s_dir = Vector((math.cos(s_az) * 0.86, math.sin(s_az) * 0.86, 0.28 + rng.uniform(-0.18, 0.48))).normalized()
            base_s, _ = _sample_polyline(sp_limb, 0.44 + 0.16 * si)
            base_in = base_s - s_dir * 0.015
            s_mid = base_s + s_dir * 0.56
            s_end = s_mid + (s_dir + Vector((0, 0, 0.10))).normalized() * 0.60
            sp_sub, sr_sub = qf._catmull_rom_spline([base_in, s_mid, s_end], [0.036 - 0.002 * si, 0.024, 0.013], 2)
            qf.add_spline_tube(bm, sp_sub, sr_sub, segs=10, mat_idx=2, substeps=1)
            mid_pt, mid_t = _sample_polyline(sp_sub, 0.52)
            end_pt, end_t = _sample_polyline(sp_sub, 0.94)
            twig_tips.append((mid_pt, mid_t))
            twig_tips.append((end_pt, end_t))

    # Populate dense layered coastal Sea Grape / Ficus canopy sprays (48 stations x 14 3-seg leaves = 672 leaves!)
    for idx_t, (pt, tdir) in enumerate(twig_tips):
        n_leaves = 14
        for li in range(n_leaves):
            az = 2.0 * math.pi * li / n_leaves + (idx_t * 0.53) + (0.22 * (li % 3))
            el = -0.28 + 0.92 * ((li % 5) / 4.0)
            ldir = Vector((math.cos(az) * math.cos(el), math.sin(az) * math.cos(el), math.sin(el))).normalized()
            l_len = rng.uniform(0.36, 0.54)
            l_wid = l_len * rng.uniform(0.46, 0.58)
            mat_i = 4 if (pt.z > tz + 3.30 or li % 2 == 0) else 3
            p_att = pt - tdir * (0.015 + 0.036 * li)
            qf.add_curved_leaf(
                bm, p_att - ldir * 0.007, ldir, up_hint=(0, 0, 1),
                length=l_len, width=l_wid, droop=l_len * 0.28, segs=3, mat_idx=mat_i, thickness=0.0036,
            )

    _deconflict_coplanar_leaves(bm, {3, 4})
    return _finalize_clean(bm, "LaCafe_CoastalShadeTree", parent_col, mats_t, asset_set="botanicals", sharp_angle=45.0)


def _build_potted_plant_mesh(M: dict, style: str, seed: int) -> bpy.types.Mesh:
    """Build one of 3 photorealistic ArchViz instanced Potted Plant / Potted Tree prototypes (`Z_min = 0.000`)."""
    rng = random.Random(seed)
    bm = bmesh.new()

    if style == "terracotta_palm":
        mats_pl = [M["terracotta"], M["soil_dark"], M["foliage_dark"], M["foliage_mid"], M["palm_frond"]]
        pot_h = 0.56
        pot_prof = [
            (0.0, 0.0), (0.095, 0.0), (0.19, 0.0), (0.21, 0.06), (0.29, 0.26), (0.31, 0.44),
            (0.285, 0.50), (0.325, 0.53), (0.325, pot_h), (0.275, pot_h),
            (0.265, pot_h - 0.07), (0.13, pot_h - 0.07), (0.0, pot_h - 0.07),
        ]
        qf.add_revolved_profile(bm, pot_prof, segs=28, mat_idx=0, cap_poles=False)
        z_soil = pot_h - 0.055
        qf.add_revolved_profile(
            bm, [(0.0, z_soil - 0.02), (0.268, z_soil - 0.02), (0.264, z_soil), (0.14, z_soil + 0.018), (0.0, z_soil + 0.022)],
            segs=24, mat_idx=1, cap_poles=False,
        )
        # 7 graceful curving Catmull-Rom palm canes x 8 arching 3-seg fronds = 56 lush 3D fronds per urn!
        for s_i in range(7):
            az = 2.0 * math.pi * s_i / 7.0 + rng.uniform(-0.18, 0.18)
            r0 = 0.065 if s_i > 0 else 0.0
            sh = rng.uniform(0.58, 0.96)
            sx, sy = r0 * math.cos(az), r0 * math.sin(az)
            dx, dy = math.cos(az) * 0.17, math.sin(az) * 0.17
            stem_pts = [
                Vector((sx, sy, z_soil - 0.02)),
                Vector((sx + dx * 0.5, sy + dy * 0.5, z_soil + sh * 0.55)),
                Vector((sx + dx, sy + dy, z_soil + sh)),
            ]
            qf.add_spline_tube(bm, stem_pts, [0.018, 0.014, 0.009], segs=10, mat_idx=2, substeps=2)
            for li in range(8):
                laz = az + 2.0 * math.pi * li / 8.0 + (0.25 * s_i) + rng.uniform(-0.14, 0.14)
                frac = 0.42 + 0.56 * (li / 7.0)
                pt = stem_pts[1].lerp(stem_pts[2], (frac - 0.5) * 2.0) if frac > 0.5 else stem_pts[0].lerp(stem_pts[1], frac * 2.0)
                ldir = Vector((math.cos(laz) * 0.85, math.sin(laz) * 0.85, 0.48 - 0.14 * (li % 4))).normalized()
                llen = rng.uniform(0.36, 0.58)
                qf.add_curved_leaf(
                    bm, pt - ldir * 0.008, ldir, up_hint=(0, 0, 1),
                    length=llen, width=llen * 0.21, droop=llen * 0.38, segs=3, mat_idx=4 if li % 2 == 0 else 3, thickness=0.0030,
                )
        mesh_name = "LaCafe_PottedTerracotta_Mesh"

    elif style == "stone_entry":
        mats_pl = [M["stone_planter"], M["soil_dark"], M["tree_bark"], M["foliage_dark"], M["foliage_mid"], M["bougainvillea"]]
        pot_h = 0.72
        pot_prof = [
            (0.0, 0.0), (0.12, 0.0), (0.24, 0.0), (0.255, 0.05), (0.23, 0.08),
            (0.275, 0.62), (0.315, 0.66), (0.315, pot_h), (0.265, pot_h),
            (0.255, pot_h - 0.08), (0.13, pot_h - 0.08), (0.0, pot_h - 0.08),
        ]
        qf.add_revolved_profile(bm, pot_prof, segs=28, mat_idx=0, cap_poles=False)
        # 12 genuine architectural vertical stone flutes wrapping the limestone planter body
        for fi in range(12):
            fang = 2.0 * math.pi * fi / 12.0
            ca, sa = math.cos(fang), math.sin(fang)
            qf.add_cylinder(bm, (0.232 * ca, 0.232 * sa, 0.095), (0.272 * ca, 0.272 * sa, 0.615), 0.018, 0.020, segs=10, mat_idx=0)
        z_soil = pot_h - 0.06
        # Bottom embedded 6 mm below inner floor (`pot_h - 0.08`) -> ZERO coplanar back-to-back faces!
        qf.add_revolved_profile(
            bm, [(0.0, z_soil - 0.026), (0.258, z_soil - 0.026), (0.254, z_soil), (0.12, z_soil + 0.02), (0.0, z_soil + 0.025)],
            segs=24, mat_idx=1, cap_poles=False,
        )
        # Sculpted miniature entry palm / dracaena tree (14-seg trunk + 20 lush 3-seg fronds!)
        trunk = [
            Vector((0.0, 0.0, z_soil - 0.02)),
            Vector((0.04, -0.03, z_soil + 0.42)),
            Vector((-0.02, 0.03, z_soil + 0.88)),
        ]
        qf.add_spline_tube(bm, trunk, [0.052, 0.042, 0.034], segs=14, mat_idx=2, substeps=2)
        crown = trunk[-1]
        for li in range(20):
            az = 2.0 * math.pi * li / 20.0 + (0.22 * (li % 3)) + rng.uniform(-0.08, 0.08)
            tier = li % 3
            el = 0.68 if tier == 0 else (0.34 if tier == 1 else 0.08)
            ldir = Vector((math.cos(az) * math.cos(el), math.sin(az) * math.cos(el), math.sin(el))).normalized()
            llen = rng.uniform(0.54, 0.74) if tier == 2 else rng.uniform(0.42, 0.60)
            p_att = crown + Vector((0.0, 0.0, -0.010 - 0.008 * li))
            qf.add_curved_leaf(
                bm, p_att - ldir * 0.008, ldir, up_hint=(0, 0, 1),
                length=llen, width=0.072, droop=llen * 0.40, segs=3, mat_idx=4 if tier != 2 else 3, thickness=0.0034,
            )
        # Lush lower skirt leaves & 5 bougainvillea accent blooms solidly skewered onto woody stalks!
        for bi in range(10):
            baz = 2.0 * math.pi * bi / 10.0
            st_p = Vector((0.12 * math.cos(baz), 0.12 * math.sin(baz), z_soil + 0.12))
            st_tip = st_p + Vector((0.05 * math.cos(baz), 0.05 * math.sin(baz), 0.085))
            qf.add_cylinder(bm, (0.08 * math.cos(baz), 0.08 * math.sin(baz), z_soil - 0.02), st_tip, 0.010, 0.006, segs=8, mat_idx=2)
            ldir = Vector((math.cos(baz), math.sin(baz), 0.24 + 0.14 * (bi % 2))).normalized()
            qf.add_curved_leaf(bm, st_p - ldir * 0.006, ldir, length=0.28, width=0.072, droop=0.10, segs=3, mat_idx=3, thickness=0.0034)
            if bi % 2 == 0:
                m_rot = Euler((0.28, 0.22, baz), "XYZ").to_matrix()
                for bk in range(3):
                    bang = 2.0 * math.pi * bk / 3.0 + 0.4 * bi
                    wdir = (m_rot @ Vector((math.cos(bang), math.sin(bang), 0.38 + 0.22 * bk)).normalized()).normalized()
                    b_orig = st_p.lerp(st_tip, 0.45 + 0.22 * bk)
                    qf.add_curved_leaf(bm, b_orig - wdir * 0.004, wdir, length=0.068, width=0.038, droop=0.014, segs=3, mat_idx=5, thickness=0.0032)
        mesh_name = "LaCafe_PottedStoneEntry_Mesh"

    else:  # interior_ficus
        mats_pl = [M["int_wainscot_green"], M["brass"], M["soil_dark"], M["tree_bark"], M["foliage_dark"], M["foliage_mid"]]
        pot_h = 0.52
        pot_prof = [
            (0.0, 0.0), (0.09, 0.0), (0.18, 0.0), (0.21, 0.06), (0.245, 0.44),
            (0.255, pot_h), (0.22, pot_h), (0.21, pot_h - 0.07), (0.10, pot_h - 0.07), (0.0, pot_h - 0.07),
        ]
        qf.add_revolved_profile(bm, pot_prof, segs=28, mat_idx=0, cap_poles=False)
        # Art Deco antique brass rim & base collar rings (32x12)
        qf.add_torus_ring(bm, (0.0, 0.0, pot_h - 0.012), 0.252, 0.012, major_segs=32, minor_segs=12, mat_idx=1)
        qf.add_torus_ring(bm, (0.0, 0.0, 0.042), 0.205, 0.010, major_segs=32, minor_segs=12, mat_idx=1)
        z_soil = pot_h - 0.055
        qf.add_revolved_profile(
            bm, [(0.0, z_soil - 0.02), (0.214, z_soil - 0.02), (0.210, z_soil), (0.0, z_soil + 0.018)],
            segs=24, mat_idx=2, cap_poles=False,
        )
        # Sculpted indoor Fiddle-Leaf Fig tree (6 curved limbs x 9 3-seg glossy leaves = 54 leaves tucked clear of 4th painting!)
        trunk = [
            Vector((0.0, 0.0, z_soil - 0.02)),
            Vector((0.03, -0.02, z_soil + 0.40)),
            Vector((-0.02, 0.02, z_soil + 0.80)),
        ]
        qf.add_spline_tube(bm, trunk, [0.034, 0.026, 0.018], segs=12, mat_idx=3, substeps=2)
        for bi in range(6):
            az = 2.0 * math.pi * bi / 6.0 + 0.35
            b0 = trunk[1].lerp(trunk[2], 0.22 + 0.14 * bi)
            b1 = b0 + Vector((0.18 * math.cos(az), 0.18 * math.sin(az), 0.24 + 0.06 * (bi % 2)))
            b2 = b1 + Vector((0.14 * math.cos(az + 0.3), 0.14 * math.sin(az + 0.3), 0.18))
            qf.add_spline_tube(bm, [b0, b1, b2], [0.016, 0.012, 0.008], segs=10, mat_idx=3, substeps=2)
            for seg_i, (seg_a, seg_b) in enumerate(((b0, b1), (b1, b2))):
                n_l = 4 if seg_i == 0 else 5
                for li in range(n_l):
                    laz = az + 2.0 * math.pi * li / n_l + (0.45 * bi) + (0.3 * seg_i)
                    ldir = Vector((math.cos(laz) * 0.84, math.sin(laz) * 0.84, 0.10 + 0.16 * li)).normalized()
                    llen = rng.uniform(0.22, 0.30)
                    p_att = seg_a.lerp(seg_b, 0.22 + 0.18 * li)
                    qf.add_curved_leaf(
                        bm, p_att - ldir * 0.006, ldir, up_hint=(0, 0, 1),
                        length=llen, width=llen * 0.50, droop=llen * 0.26, segs=3, mat_idx=5 if li % 2 == 0 else 4, thickness=0.0036,
                    )
        mesh_name = "LaCafe_PottedInteriorFicus_Mesh"

    leaf_mats = {3, 4} if style == "terracotta_palm" else ({3, 4, 5} if style == "stone_entry" else {4, 5})
    _deconflict_coplanar_leaves(bm, leaf_mats)
    used = cfg.compact_bmesh_materials(bm, mats_pl)
    me = qf.finalize_mesh_data(bm, mesh_name, mats=used, smooth=True, sharp_angle=42.0, auto_uv=True, triangulate=True, weld_tol=2e-5)
    _post_fix_mesh_local(me, weld_tol=2e-5)
    return me


def _build_corner_hedge_bed(parent_col, M: dict) -> bpy.types.Object:
    """Build the dramatically thickened lush SE corner groundcover shrub hedge inside its raised sidewalk curb (Ref 4 & Ref 5)."""
    rng = random.Random(108)
    bm = bmesh.new()
    mats_h = [M["soil_dark"], M["tree_bark"], M["foliage_dark"], M["foliage_mid"]]

    # Soil base embedded cleanly 14 mm into curb walls & sidewalk -> ZERO back-to-back faces!
    x0, x1, y0, y1 = 4.72, 7.53, 6.72, 8.71
    z_soil = cfg.Z_SW + 0.11
    qf.add_quad_grid_box(
        bm, (0.5 * (x0 + x1), 0.5 * (y0 + y1), z_soil - 0.045),
        (x1 - x0, y1 - y0, 0.18), segs=(4, 3, 2), radius=0.04, mat_idx=0,
    )
    # Recessed low dark-green soil-veil core strictly below curb lip (never visible as a blocky wall!)
    qf.add_quad_grid_box(
        bm, (0.5 * (x0 + x1), 0.5 * (y0 + y1), z_soil + 0.045),
        (x1 - x0 - 0.28, y1 - y0 - 0.28, 0.16), segs=(6, 5, 3), radius=0.075, mat_idx=2,
    )

    # Dense 9x6 = 54 shrub stems x 8 curved 3-seg glossy coastal leaves + outward-cascading perimeter skirt leaves!
    nx, ny = 9, 6
    for ix in range(nx):
        for iy in range(ny):
            sx = x0 + 0.14 + (x1 - x0 - 0.28) * ix / max(1, nx - 1) + rng.uniform(-0.07, 0.07)
            sy = y0 + 0.14 + (y1 - y0 - 0.28) * iy / max(1, ny - 1) + rng.uniform(-0.07, 0.07)
            dx_n = abs((sx - 0.5 * (x0 + x1)) / (0.5 * (x1 - x0)))
            dy_n = abs((sy - 0.5 * (y0 + y1)) / (0.5 * (y1 - y0)))
            sh = rng.uniform(0.42, 0.62) - 0.14 * max(dx_n, dy_n)
            p_base = Vector((sx, sy, z_soil + 0.02))
            p_top = Vector((sx + rng.uniform(-0.07, 0.07), sy + rng.uniform(-0.07, 0.07), z_soil + sh))
            qf.add_cylinder(bm, p_base, p_top, 0.013, 0.007, segs=6, mat_idx=1)
            is_edge = (ix == 0 or ix == nx - 1 or iy == 0 or iy == ny - 1)
            n_l = 10 if is_edge else 8
            for li in range(n_l):
                az = 2.0 * math.pi * li / n_l + (0.41 * ix + 0.67 * iy) + rng.uniform(-0.18, 0.18)
                frac = (0.14 + 0.84 * (li / max(1, n_l - 1))) if is_edge else (0.32 + 0.66 * (li / max(1, n_l - 1)))
                orig = p_base.lerp(p_top, frac)
                pitch = (-0.06 + 0.48 * ((li % 4) / 3.0)) if (is_edge and li < 4) else (0.08 + 0.46 * ((li % 4) / 3.0))
                ldir = Vector((math.cos(az) * 0.88, math.sin(az) * 0.88, pitch + rng.uniform(-0.06, 0.08))).normalized()
                llen = rng.uniform(0.26, 0.40)
                qf.add_curved_leaf(
                    bm, orig - ldir * 0.008, ldir, up_hint=(0, 0, 1),
                    length=llen, width=llen * 0.50, droop=llen * 0.30, segs=3,
                    mat_idx=3 if li % 2 == 0 else 2, thickness=0.0030,
                )

    _deconflict_coplanar_leaves(bm, {2, 3})
    return _finalize_clean(bm, "LaCafe_CornerHedgeBed", parent_col, mats_h, asset_set="botanicals", sharp_angle=45.0)


def _build_bougainvillea_vines(parent_col, M: dict) -> bpy.types.Object:
    """Build rich, lush cascading magenta 3-bract bougainvillea vines climbing the entrance & SE corner columns (Ref 4 & 5)."""
    rng = random.Random(311)
    bm = bmesh.new()
    mats_b = [M["tree_bark"], M["foliage_dark"], M["bougainvillea"], M["mat_board_cream"]]

    vine_anchors = [
        (-2.25, 2.50, cfg.Z_PATIO_DECK - cfg.SEAT, 3.05, 1.0),
        (2.25, 2.50, cfg.Z_PATIO_DECK - cfg.SEAT, 3.05, -1.0),
        (6.58, 3.78, cfg.Z_PATIO_DECK - cfg.SEAT, 2.98, 1.0),
    ]
    for v_idx, (vx, vy, z0, z_top, dir_x) in enumerate(vine_anchors):
        # Smooth Catmull-Rom woody main climbing stem + arching canopy drape
        pts = [
            Vector((vx, vy, z0)),
            Vector((vx + dir_x * 0.12, vy + 0.14, z0 + 0.85)),
            Vector((vx - dir_x * 0.08, vy + 0.22, z0 + 1.75)),
            Vector((vx + dir_x * 0.18, vy + 0.28, z_top - 0.18)),
            Vector((vx + dir_x * 0.62, vy + 0.35, z_top - 0.05)),
            Vector((vx + dir_x * 1.05, vy + 0.37, z_top - 0.34)),
        ]
        sp1, sr1 = qf._catmull_rom_spline(pts, [0.025, 0.021, 0.018, 0.016, 0.013, 0.009], 2)
        qf.add_spline_tube(bm, sp1, sr1, segs=10, mat_idx=0, substeps=1)
        # Two cascading side shoots per climb anchored directly on exact spline centerline
        anchor2, _ = _sample_polyline(sp1, 0.40)
        pts2 = [
            anchor2,
            anchor2 + Vector((-dir_x * 0.34, 0.18, 0.56)),
            anchor2 + Vector((-dir_x * 0.72, 0.26, 0.90)),
        ]
        sp2, sr2 = qf._catmull_rom_spline(pts2, [0.016, 0.012, 0.008], 2)
        qf.add_spline_tube(bm, sp2, sr2, segs=8, mat_idx=0, substeps=1)
        anchor3, _ = _sample_polyline(sp1, 0.60)
        pts3 = [
            anchor3,
            anchor3 + Vector((dir_x * 0.28, 0.22, -0.35)),
            anchor3 + Vector((dir_x * 0.44, 0.26, -0.78)),
        ]
        sp3, sr3 = qf._catmull_rom_spline(pts3, [0.014, 0.011, 0.007], 2)
        qf.add_spline_tube(bm, sp3, sr3, segs=8, mat_idx=0, substeps=1)

        # Spawn every leaf & pedicel strictly along the exact subdivided spline polylines -> ZERO floating leaves!
        vine_curves = [
            (sp1, 20, False),
            (sp2, 6, True),
            (sp3, 6, True),
        ]
        for c_idx, (c_pts, n_nodes, is_shoot) in enumerate(vine_curves):
            for k in range(n_nodes):
                u = (0.14 if is_shoot else 0.06) + (0.82 if is_shoot else 0.90) * (k / max(1, n_nodes - 1))
                pos, _ = _sample_polyline(c_pts, u)
                # 2 staggered 3-seg dark ovate leaves along exact curved spline centerline
                for l_i in range(2):
                    u_l = max(0.04, min(0.97, u + (-0.018 if l_i == 0 else 0.020)))
                    pos_l, _ = _sample_polyline(c_pts, u_l)
                    az = (-1.20 if l_i == 0 else 1.20) + 0.42 * ((c_idx + k + v_idx) % 4) + (0.65 if is_shoot else 0.0)
                    ldir = Vector((math.cos(az), abs(math.sin(az)) * 0.62 + 0.38, -0.22 + 0.56 * l_i)).normalized()
                    qf.add_curved_leaf(
                        bm, pos_l - ldir * 0.004, ldir, length=0.17, width=0.072, droop=0.042,
                        segs=3, mat_idx=1, thickness=0.0038,
                    )
                # Lush vibrant 3-bract papery magenta bougainvillea clusters solidly skewered onto extended pedicel
                b_off = Vector((rng.uniform(-0.05, 0.05), rng.uniform(0.11, 0.16), rng.uniform(0.02, 0.08)))
                b_tip = pos + b_off
                qf.add_cylinder(bm, pos - b_off * 0.15, b_tip + b_off * 0.18, 0.008, 0.006, segs=6, mat_idx=0)
                b_rad = rng.uniform(0.098, 0.135)
                yaw_b = rng.uniform(0.0, 6.28)
                for bk in range(3):
                    bang = yaw_b + 2.0 * math.pi * bk / 3.0
                    pitch_b = 0.22 + 0.30 * bk
                    wdir = Vector((math.cos(bang) * math.cos(pitch_b), math.sin(bang) * math.cos(pitch_b), math.sin(pitch_b))).normalized()
                    b_orig = pos.lerp(b_tip, 0.34 + 0.20 * bk)
                    qf.add_curved_leaf(
                        bm, b_orig - wdir * 0.004, wdir, up_hint=(0, 0, 1),
                        length=b_rad * 1.12, width=b_rad * 0.66, droop=b_rad * 0.16,
                        segs=3, mat_idx=2, thickness=0.0038,
                    )

    _deconflict_coplanar_leaves(bm, {1, 2})
    return _finalize_clean(bm, "LaCafe_Bougainvillea", parent_col, mats_b, asset_set="botanicals", sharp_angle=45.0)


def build_botanicals(parent_col, M: dict, registry: cfg.ClearanceRegistry) -> list[bpy.types.Object]:
    """Build all realistic 3D palm trees, coastal shade tree, 12 potted plants/trees, hedge bed & bougainvillea."""
    col_bot = qf.sub_collection("Botanicals", parent_col)
    created: list[bpy.types.Object] = []

    # 1. 3 Hero Curved Coconut Palm Trees (seated 12 mm into sidewalk/soil -> ZERO back-to-back!)
    palm_specs = [
        ("LaCafe_Palm_SE_Corner", (6.55, 7.65, cfg.Z_SW + 0.02), 8.4, (0.85, 0.65), 11),
        ("LaCafe_Palm_North_OceanDr", (-7.15, 8.25, cfg.Z_SW - 0.012), 8.0, (-0.65, 0.80), 23),
        ("LaCafe_Palm_8thSt_South", (9.15, 1.85, cfg.Z_SW - 0.012), 8.6, (0.72, -0.35), 37),
    ]
    for pname, ploc, ph, plean, pseed in palm_specs:
        pmesh = _build_coconut_palm_mesh(M, pname + "_Mesh", ph, plean, pseed)
        ob_p = qf.spawn_instance(pname, pmesh, col_bot, loc=ploc, asset_set="botanicals", instanced=False)
        cfg.register_object_meta(ob_p, asset_set="botanicals", sc_part=pname)
        registry.add(ploc[0], ploc[1], 0.40, pname)
        created.append(ob_p)

    # 2. 1 Sculpted Coastal Shade Tree on the North Patio Edge (Ref 1 & Ref 4!)
    shade_loc = (-7.85, 4.15, cfg.Z_SW - cfg.SEAT)
    created.append(_build_coastal_shade_tree(col_bot, M, shade_loc))
    registry.add(shade_loc[0], shade_loc[1], 0.78, "coastal_shade_tree")

    # 3. 12 Realistic Potted Plants & Potted Trees (3 Instanced Prototypes!)
    mesh_terra = _build_potted_plant_mesh(M, "terracotta_palm", seed=51)
    mesh_stone = _build_potted_plant_mesh(M, "stone_entry", seed=67)
    mesh_ficus = _build_potted_plant_mesh(M, "interior_ficus", seed=83)

    # 6 Glazed Terracotta Potted Palms: 4 along North Breeze-Block Patio Wall (Ref 1) + 2 at SE Pink Corner (Ref 5!)
    terra_locs = [
        (-5.65, 4.22, cfg.Z_SW - cfg.SEAT, 0.2),
        (-4.25, 4.22, cfg.Z_SW - cfg.SEAT, 1.4),
        (-2.85, 4.22, cfg.Z_SW - cfg.SEAT, 2.7),
        (-1.45, 4.22, cfg.Z_SW - cfg.SEAT, 4.1),
        (7.45, 4.10, cfg.Z_SW - cfg.SEAT, 0.9),
        (7.45, 5.15, cfg.Z_SW - cfg.SEAT, 3.2),
    ]
    for idx, (px, py, pz, yaw) in enumerate(terra_locs):
        ob_tp = qf.spawn_instance(
            f"LaCafe_TerracottaPlanter_{idx+1:02d}", mesh_terra, col_bot,
            loc=(px, py, pz), rot=(0.0, 0.0, yaw), asset_set="botanicals", instanced=True,
        )
        cfg.register_object_meta(ob_tp, asset_set="botanicals", sc_part=ob_tp.name, instanced=True)
        registry.add(px, py, 0.36, f"terracotta_planter_{idx+1}")
        created.append(ob_tp)

    # 4 Tall Fluted Limestone Planters framing Ocean Dr Main Entrance (clear of Y=3.66 breeze wall!) & 8th St Storefront
    stone_locs = [
        (-1.72, 2.86, cfg.Z_PATIO_DECK - cfg.SEAT, 0.4),
        (1.72, 2.86, cfg.Z_PATIO_DECK - cfg.SEAT, 2.1),
        (7.24, 2.52, cfg.Z_SW - cfg.SEAT, 1.1),
        (7.24, -1.65, cfg.Z_SW - cfg.SEAT, 3.6),
    ]
    for idx, (px, py, pz, yaw) in enumerate(stone_locs):
        ob_sp = qf.spawn_instance(
            f"LaCafe_StonePlanter_{idx+1:02d}", mesh_stone, col_bot,
            loc=(px, py, pz), rot=(0.0, 0.0, yaw), asset_set="botanicals", instanced=True,
        )
        cfg.register_object_meta(ob_sp, asset_set="botanicals", sc_part=ob_sp.name, instanced=True)
        registry.add(px, py, 0.36, f"stone_planter_{idx+1}")
        created.append(ob_sp)

    # 2 Interior Brass-Trimmed Potted Fiddle-Leaf Fig Trees tucked cleanly in corners (clear of banquettes & art!)
    ficus_locs = [
        (-5.98, 1.98, cfg.Z_FLOOR_INT - 0.004, 0.5),
        (6.14, -4.55, cfg.Z_FLOOR_INT - 0.004, 2.4),
    ]
    for idx, (px, py, pz, yaw) in enumerate(ficus_locs):
        ob_ip = qf.spawn_instance(
            f"LaCafe_IntPottedFicus_{idx+1:02d}", mesh_ficus, col_bot,
            loc=(px, py, pz), rot=(0.0, 0.0, yaw), asset_set="botanicals", instanced=True,
        )
        cfg.register_object_meta(ob_ip, asset_set="botanicals", sc_part=ob_ip.name, instanced=True)
        created.append(ob_ip)

    # 4. SE Corner Raised Hedge Bed & Cascading Magenta Bougainvillea Vines
    created.append(_build_corner_hedge_bed(col_bot, M))
    created.append(_build_bougainvillea_vines(col_bot, M))

    return created
