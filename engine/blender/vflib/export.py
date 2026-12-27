"""Roblox export: bake -> join per MeshPart -> studs -> palette atlas -> FBX + manifest + Studio setup.

Typical use (inside an asset build script):

    from sclib import export
    export.export_roblox("Sunrunner", out_dir, parts=[
        dict(name="Hull", objects=[...], collide=True),
        dict(name="PaintPrimary", objects=[...], role="paint"),
        dict(name="Glass", objects=[...], role="glass", transparency=0.55),
    ], primary=dict(name="Boat", center=Vector(...), size=Vector(...)), attributes={...}, tags=["Boat"])

Socket (`SOCKET_*`) and seat (`SEAT_*`) empties are picked up from `source_collection`.
"""

import json
import math
import os

import bmesh
import bpy
from mathutils import Matrix, Vector

from . import bake, core, gameready, palette, ugc

TEMPLATE = os.path.join(core.LIB_DIR, "templates", "studio_setup.luau")
TEMPLATE_UGC = os.path.join(core.LIB_DIR, "templates", "studio_setup_ugc.luau")
ROLE_DEFAULTS = {
    "solid": dict(material=None, transparency=0.0),
    "paint": dict(material="SmoothPlastic", transparency=0.0),
    "glass": dict(material="Glass", transparency=0.55),
    "neon": dict(material="Neon", transparency=0.0),
}
_VALID_UGC_SCALE_MODES = ("classic", "normal", "slender")


def _velum_forge_version() -> str:
    try:
        from . import get_velum_forge_version
        return str(get_velum_forge_version())
    except Exception:
        return "3.0.0"


def _resolve_ugc_scale_mode(scale_mode, mesh_ob=None, scene=None) -> str:
    """Resolve UGC `scale_mode` cleanly: explicit -> env -> mesh/scene prop -> dummy collection -> 'normal'."""
    for cand in (
        scale_mode,
        os.environ.get("VELUM_SCALE_MODE"),
        os.environ.get("VELUM_UGC_SCALE_MODE"),
        mesh_ob.get("vf_ugc_scale_mode") if mesh_ob is not None else None,
        scene.get("vf_ugc_scale_mode") if scene is not None else None,
    ):
        if cand is not None:
            s = str(cand).strip().lower()
            if s in _VALID_UGC_SCALE_MODES:
                return s
    dcol = bpy.data.collections.get("VF_UGC_Dummy_ref") if bpy is not None else None
    if dcol is not None:
        ds = str(dcol.get("vf_ugc_dummy_scale") or "").strip().lower()
        if ds in _VALID_UGC_SCALE_MODES:
            return ds
    return "normal"


def to_roblox(v):
    """Blender axes (X right, Y forward, Z up) -> Roblox axes (X right, Y up, -Z forward)."""
    return [round(v[0], 4), round(v[2], 4), round(-v[1], 4)]


def _frame(ob, spm):
    mw = ob.matrix_world
    rot = mw.to_3x3().normalized()
    return dict(
        position=to_roblox(mw.translation * spm),
        look=to_roblox((rot @ Vector((0, 1, 0))).normalized()),
        up=to_roblox((rot @ Vector((0, 0, 1))).normalized()),
    )


def _free_name(name, renamed_sources=None):
    """Make `name` available for an export object while tracking renames so we can restore them."""
    clash = bpy.data.objects.get(name)
    if clash is not None:
        orig_name = clash.name
        clash.name = name + "_src"
        if renamed_sources is not None:
            renamed_sources.append((clash, orig_name))
        core.log(f"temporarily renamed source object '{orig_name}' -> '{clash.name}' during export")


def parts_from_collection(col):
    """Group meshes by their `sc_part` tag -> list of part specs (role from `sc_role`)."""
    groups = {}
    for ob in core.objects_in(col):
        if bool(ob.get("vf_no_export")) or bool(ob.get("vf_ignore_qa")):
            continue
        name = ob.get("sc_part")
        if not name or ob.hide_render:
            continue
        spec = groups.setdefault(name, dict(name=name, objects=[], role=ob.get("sc_role", "solid")))
        spec["objects"].append(ob)
    return list(groups.values())


def _to_luau_texture_sets(tex_sets_manifest):
    if not tex_sets_manifest:
        return "{}"
    lines = ["{"]
    for skey in sorted(tex_sets_manifest):
        maps = tex_sets_manifest[skey] or {}
        lines.append(f'\t["{skey}"] = {{')
        for mk in ("Color", "Normal", "Roughness", "Metalness"):
            fname = os.path.basename(str(maps.get(mk, "")))
            hint = f" -- rbxassetid://... ({fname})" if fname else ""
            lines.append(f'\t\t{mk} = "",{hint}')
        lines.append("\t},")
    lines.append("}")
    return "\n".join(lines)


def _collect_bay_door_metadata(source_collection, explicit_bay_doors, spm):
    """Gather sectional bay door track metadata (meters + Roblox studs) from collection & explicit args."""
    out = []
    seen = set()

    def _enrich(raw):
        d = dict(raw)
        name = str(d.get("name") or d.get("opening_name") or f"BayDoor_{len(out) + 1:02d}")
        if name in seen:
            return
        seen.add(name)
        d["name"] = name
        s = float(spm)
        for m_key, s_key in (
            ("z_floor", "z_floor_studs"),
            ("z_bay_top", "z_bay_top_studs"),
            ("z_overhead", "z_overhead_studs"),
            ("r_elbow", "r_elbow_studs"),
            ("L_vert", "L_vert_studs"),
            ("panel_height", "panel_height_studs"),
            ("door_height", "door_height_studs"),
            ("door_width", "door_width_studs"),
            ("d_max", "d_max_studs"),
        ):
            if m_key in d and s_key not in d:
                d[s_key] = round(float(d[m_key]) * s, 4)
        if "track_origin_blender" in d and "track_origin_studs" not in d:
            orig = Vector(d["track_origin_blender"]) * s
            d["track_origin_studs"] = to_roblox(orig)
        yaw = float(d.get("yaw_rad", 0.0) or 0.0)
        if "track_right_roblox" not in d:
            d["track_right_roblox"] = to_roblox(Vector((math.cos(yaw), math.sin(yaw), 0.0)))
        if "track_out_roblox" not in d:
            d["track_out_roblox"] = to_roblox(Vector((-math.sin(yaw), math.cos(yaw), 0.0)))
        if "track_up_roblox" not in d:
            d["track_up_roblox"] = to_roblox(Vector((0.0, 0.0, 1.0)))
        out.append(d)

    for entry in (explicit_bay_doors or ()):
        if isinstance(entry, dict):
            _enrich(entry)

    if source_collection is not None:
        for ob in source_collection.all_objects:
            raw_json = ob.get("vf_bay_door_meta_json")
            if raw_json:
                try:
                    _enrich(json.loads(str(raw_json)))
                except Exception:
                    pass

    out.sort(key=lambda x: x["name"])
    return out


def export_animated_glb(
    out_glb,
    objects,
    *,
    export_animations=True,
    export_skins=True,
    export_nla_strips=True,
    export_apply=None,
):
    """Export selected meshes & armatures to 1:1m glTF 2.0 (`.glb`) preserving Blender 5.x Slotted NLA clips & v3.3 shading modifiers.

    When `export_apply is None` (default), automatically evaluates modifiers (`export_apply=True`) on
    non-skinned exports so live `VF_EdgeSplit` -> `VF_WeightedNormal` split normals bake bit-exact into `.glb`
    (while keeping `export_apply=False` on skinned Armature exports so bone weights stay intact!).
    """
    core.ensure_object_mode()
    os.makedirs(os.path.dirname(os.path.abspath(out_glb)), exist_ok=True)
    sc = bpy.context.scene
    sc_scale = core.get_scene_scale(sc)
    normalized = False
    if abs(sc_scale - 1.0) > 1e-4:
        core.scale_scene_uniform(1.0 / sc_scale, scene=sc)
        normalized = True
    saved_frame = sc.frame_current
    saved_subframe = sc.frame_subframe
    objs = [o for o in objects if o is not None]
    has_armature = any(
        o.type == "ARMATURE" or any(getattr(m, "type", "") == "ARMATURE" for m in getattr(o, "modifiers", ()))
        for o in objs
    )
    eff_apply = (not has_armature) if export_apply is None else bool(export_apply)
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    if objs:
        bpy.context.view_layer.objects.active = objs[0]
    kwargs = dict(
        filepath=str(out_glb),
        export_format="GLB",
        use_selection=True,
        export_yup=True,
        export_apply=eff_apply,
        export_animations=bool(export_animations),
        export_skins=bool(export_skins),
    )
    if export_animations:
        kwargs["export_animation_mode"] = "NLA_TRACKS"
        kwargs["export_nla_strips"] = bool(export_nla_strips)
    try:
        try:
            bpy.ops.export_scene.gltf(**kwargs)
        except TypeError:
            # Fallback if a specific Blender build omits an optional kwarg
            kwargs.pop("export_nla_strips", None)
            bpy.ops.export_scene.gltf(**kwargs)
    finally:
        for o in objs:
            o.select_set(False)
        sc.frame_set(saved_frame, subframe=saved_subframe)
        bpy.context.view_layer.update()
        if normalized:
            core.scale_scene_uniform(sc_scale, scene=sc)
    return str(out_glb)


def _is_glass_material(mat) -> bool:
    if mat is None:
        return False
    if str(mat.get("sc_role") or "").strip().lower() == "glass":
        return True
    low = mat.name.lower()
    return ("glass" in low) or ("glazing" in low) or ("window_pane" in low)


def _split_export_glass_mesh(ob, glass_name, exp_col):
    """Extract glass-material faces from a baked export mesh into a separate pure-glass Mesh object."""
    me = ob.data
    if me is None or not me.materials or len(me.polygons) == 0:
        return None, None
    glass_slots = {i for i, m in enumerate(me.materials) if _is_glass_material(m)}
    if not glass_slots:
        return None, None
    bm = bmesh.new()
    bm.from_mesh(me)
    g_faces = [f for f in bm.faces if f.material_index in glass_slots]
    if not g_faces or len(g_faces) == len(bm.faces):
        bm.free()
        return None, None

    first_glass_mat = me.materials[min(glass_slots)]
    bm_g = bmesh.new()
    src_uv = bm.loops.layers.uv.get("UVMap")
    dst_uv = bm_g.loops.layers.uv.new("UVMap") if src_uv is not None else None
    src_face_ints = [
        (lname, lay) for lname, lay in bm.faces.layers.int.items()
        if str(lname).startswith("vf_")
    ]
    dst_face_ints = [(lname, bm_g.faces.layers.int.new(lname)) for lname, _ in src_face_ints]
    vmap = {}
    for f in g_faces:
        nverts = []
        for v in f.verts:
            nv = vmap.get(v)
            if nv is None:
                nv = bm_g.verts.new(v.co)
                vmap[v] = nv
            nverts.append(nv)
        nf = bm_g.faces.new(nverts)
        nf.material_index = 0
        for (_ln, s_fl), (_dn, d_fl) in zip(src_face_ints, dst_face_ints):
            nf[d_fl] = f[s_fl]
        if src_uv is not None and dst_uv is not None:
            for slp, dlp in zip(f.loops, nf.loops):
                dlp[dst_uv].uv = slp[src_uv].uv.copy()

    bmesh.ops.delete(bm, geom=g_faces, context="FACES")
    orphan_e = [e for e in bm.edges if not e.link_faces]
    if orphan_e:
        bmesh.ops.delete(bm, geom=orphan_e, context="EDGES")
    orphan_v = [v for v in bm.verts if not v.link_faces]
    if orphan_v:
        bmesh.ops.delete(bm, geom=orphan_v, context="VERTS")

    old_mats = list(me.materials)
    keep_slots = [i for i in range(len(old_mats)) if i not in glass_slots]
    remap = {oi: ni for ni, oi in enumerate(keep_slots)}
    for f in bm.faces:
        f.material_index = remap.get(f.material_index, 0)
    me.materials.clear()
    for oi in keep_slots:
        me.materials.append(old_mats[oi])
    bm.to_mesh(me)
    bm.free()
    me.update()

    g_me = bpy.data.meshes.new(glass_name)
    bm_g.to_mesh(g_me)
    bm_g.free()
    if first_glass_mat is not None:
        g_me.materials.append(first_glass_mat)
    g_me.update()
    g_ob = bpy.data.objects.new(glass_name, g_me)
    g_ob.matrix_world = ob.matrix_world.copy()
    if ob.get("vf_zone_names") is not None:
        g_ob["vf_zone_names"] = ob.get("vf_zone_names")
    exp_col.objects.link(g_ob)
    return g_ob, first_glass_mat


def _split_export_extra_materials(ob, exp_col, renamed_sources=None):
    """Extract secondary image/baked/preserved materials from `ob` into separate 1-material export objects."""
    me = ob.data
    if me is None or not me.materials or len(me.polygons) == 0:
        return []
    old_mats = list(me.materials)
    used_slots = sorted({p.material_index for p in me.polygons if 0 <= p.material_index < len(old_mats)})
    if len(used_slots) <= 1:
        return []

    counts = {si: 0 for si in used_slots}
    for p in me.polygons:
        if p.material_index in counts:
            counts[p.material_index] += 1
    primary_idx = max(
        used_slots,
        key=lambda si: (0 if bake.is_preserved_label_material(old_mats[si]) else 1, counts[si], -si),
    )
    extra_slots = [si for si in used_slots if si != primary_idx]
    if not extra_slots:
        return []

    extra_objs = []
    used_sfx = set()
    for si in extra_slots:
        mat = old_mats[si]
        sfx = bake._material_split_suffix(mat, si)
        base_sfx = sfx
        n_try = 2
        while sfx in used_sfx:
            sfx = f"{base_sfx}_{n_try}"
            n_try += 1
        used_sfx.add(sfx)
        ex_name = f"{ob.name}_{sfx}"
        _free_name(ex_name, renamed_sources)
        ex_me = bake._extract_slot_submesh_bmesh(me, {si}, ex_name)
        ex_ob = bpy.data.objects.new(ex_name, ex_me)
        ex_ob.matrix_world = ob.matrix_world.copy()
        exp_col.objects.link(ex_ob)
        extra_objs.append((ex_ob, mat, sfx))

    # Replace primary mesh data cleanly keeping only `primary_idx`
    old_me_name = me.name
    prim_me = bake._extract_slot_submesh_bmesh(me, {primary_idx}, f"__tmp_{old_me_name}")
    ob.data = prim_me
    try:
        bpy.data.meshes.remove(me)
    except Exception:
        pass
    prim_me.name = old_me_name
    return extra_objs


def export_roblox(asset_name, out_dir, parts, *, source_collection=None, primary=None, hinges=(),
                  attributes=None, tags=(), reference=None, spm=None, palette_size=256,
                  keep=False, fbx_name=None, prebaked_material=None, prebaked_textures=None,
                  prebaked_texture_sets=None, prebaked_materials_by_set=None,
                  max_tris=gameready.ROBLOX_MAX_TRIS_PER_MESH, extra_manifest=None,
                  bay_doors=None, export_animations=False, export_glb=False,
                  target_studs_per_meter=None, split_glass=True):
    import shutil
    core.ensure_object_mode()
    sc_scale = core.get_scene_scale()
    desired_spm = (
        float(target_studs_per_meter)
        if target_studs_per_meter is not None
        else (core.ARCH_STUDS_PER_METER if abs(sc_scale - core.ARCH_SCALE) < 0.05 else core.STUDS_PER_METER)
    )
    if spm is None:
        eff_spm = desired_spm / sc_scale
        manifest_spm = desired_spm
    else:
        eff_spm = float(spm)
        manifest_spm = round(eff_spm * sc_scale, 4)
    os.makedirs(out_dir, exist_ok=True)
    tex_dir = os.path.join(out_dir, "textures")
    os.makedirs(tex_dir, exist_ok=True)
    exp_col = core.fresh_collection("EXPORT_" + asset_name)
    renamed_sources = []
    cloned_actions = []

    def _restore_renamed_sources():
        for clash, orig_name in reversed(renamed_sources):
            try:
                if clash.name in bpy.data.objects and bpy.data.objects.get(orig_name) is None:
                    clash.name = orig_name
            except ReferenceError:
                pass
        renamed_sources.clear()

    try:
        built = []  # (spec, object, game colour)
        export_armatures = []
        cloned_arm_map = {}  # src_arm -> exp_arm
        skinned_names = set()
        hinged_part_names = {h.get("part1") for h in (hinges or ()) if isinstance(h, dict) and h.get("part1")}

        def _clone_armature_scaled(src_arm):
            if src_arm in cloned_arm_map:
                return cloned_arm_map[src_arm]
            arm_orig_name = src_arm.name
            _free_name(arm_orig_name, renamed_sources)
            arm_dup = src_arm.copy()
            arm_dup.data = src_arm.data.copy()
            arm_dup.name = arm_orig_name
            arm_dup.data.name = f"{arm_orig_name}_Data_exp"
            arm_dup.location = Vector(src_arm.location) * eff_spm
            arm_dup.rotation_euler = src_arm.rotation_euler.copy()
            arm_dup.scale = Vector((1.0, 1.0, 1.0))
            exp_col.objects.link(arm_dup)

            # Bake uniform stud scale into edit bones so Armature exports at clean unit scale (1,1,1)!
            if abs(eff_spm - 1.0) > 1e-6:
                core._scale_armature_object(arm_dup, eff_spm, set())

            # Clone NLA animation clips onto `arm_dup`, scale `.location` fcurves to studs, and UNMUTE
            # tracks so Blender 5.3 FBX (`bake_anim_use_nla_strips=True`) exports every Open/Close clip!
            src_ad = getattr(src_arm, "animation_data", None)
            arm_dup.animation_data_clear()
            if src_ad is not None:
                dup_ad = arm_dup.animation_data_create()
                dup_ad.use_nla = True
                for src_tr in getattr(src_ad, "nla_tracks", ()):
                    src_strips = list(getattr(src_tr, "strips", ()))
                    if not src_strips:
                        continue
                    dup_tr = dup_ad.nla_tracks.new()
                    dup_tr.name = src_tr.name
                    dup_tr.mute = False
                    for src_st in src_strips:
                        if src_st.action is None:
                            continue
                        act_copy = src_st.action.copy()
                        act_copy.name = src_st.action.name + "__fbx"
                        cloned_actions.append(act_copy)
                        if abs(eff_spm - 1.0) > 1e-6:
                            core._scale_action_fcurves([act_copy], eff_spm)
                        dup_st = dup_tr.strips.new(src_st.name, int(round(src_st.frame_start)), act_copy)
                        if hasattr(act_copy, "slots") and len(act_copy.slots) > 0 and hasattr(dup_st, "action_slot"):
                            dup_st.action_slot = act_copy.slots[0]
                        dup_st.action_frame_start = float(src_st.action_frame_start)
                        dup_st.action_frame_end = float(src_st.action_frame_end)
                        dup_st.frame_start = float(src_st.frame_start)
                        dup_st.frame_end = float(src_st.frame_end)
                        dup_st.blend_type = "REPLACE"
                        dup_st.extrapolation = "HOLD"
                        dup_st.use_animated_influence = False
                        dup_st.influence = 1.0
                dup_ad.action = None

            # Reset pose bones to clean closed bind pose (`t = 0.0`) so Roblox Studio imports undistorted rest pose!
            if arm_dup.pose:
                for pb in arm_dup.pose.bones:
                    pb.location = (0.0, 0.0, 0.0)
                    pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
                    pb.rotation_euler = (0.0, 0.0, 0.0)
                    pb.scale = (1.0, 1.0, 1.0)

            cloned_arm_map[src_arm] = arm_dup
            export_armatures.append(arm_dup)
            return arm_dup

        for spec in parts:
            srcs = [o for o in spec["objects"] if o.type == "MESH"]
            if not srcs:
                core.log(f"part {spec['name']}: no meshes, skipped")
                continue
            spec_eff = dict(spec)
            if not spec_eff.get("weld_to") and len(srcs) == 1 and srcs[0].get("vf_parent_door_leaf"):
                spec_eff["weld_to"] = str(srcs[0]["vf_parent_door_leaf"])
            _free_name(spec_eff["name"], renamed_sources)
            arm_mod_src = next(
                (m.object for o in srcs for m in o.modifiers if m.type == "ARMATURE" and m.object is not None),
                None,
            )
            if export_animations and arm_mod_src is not None and len(srcs) == 1:
                src_ob = srcs[0]
                exp_arm = _clone_armature_scaled(arm_mod_src)
                ob = src_ob.copy()
                ob.data = src_ob.data.copy()
                ob.name = spec_eff["name"]
                ob.data.name = spec_eff["name"]
                if abs(eff_spm - 1.0) > 1e-6:
                    ob.data.transform(Matrix.Scale(eff_spm, 4))
                    ob.data.update()
                ob.parent = exp_arm
                ob.matrix_parent_inverse = Matrix.Identity(4)
                ob.location = (0.0, 0.0, 0.0)
                ob.rotation_euler = (0.0, 0.0, 0.0)
                ob.scale = (1.0, 1.0, 1.0)
                ob.lock_location = (True, True, True)
                ob.lock_rotation = (True, True, True)
                ob.lock_rotation_w = True
                ob.lock_scale = (True, True, True)
                for m in ob.modifiers:
                    if m.type == "ARMATURE":
                        m.object = exp_arm
                exp_col.objects.link(ob)
                gameready.collapse_materials(ob)
                skinned_names.add(ob.name)
                first = ob.data.materials[0] if ob.data.materials else None
                color = spec_eff.get("color") or (palette.game_values(first)[0] if first else (1, 1, 1))
                built.append((spec_eff, ob, color))
            else:
                baked = [gameready.bake_object(o, f"__{spec_eff['name']}_{i}", exp_col) for i, o in enumerate(srcs)]
                ob = gameready.join(baked, spec_eff["name"])
                g_split_ob = None
                g_split_mat = None
                if split_glass and str(spec_eff.get("role", "solid")).lower() not in ("glass", "neon"):
                    g_name = f"{spec_eff['name']}_Glass"
                    _free_name(g_name, renamed_sources)
                    g_split_ob, g_split_mat = _split_export_glass_mesh(ob, g_name, exp_col)
                extra_splits = []
                if prebaked_materials_by_set or any(
                    bake.is_preserved_label_material(s.material) for s in ob.material_slots
                ):
                    extra_splits = _split_export_extra_materials(ob, exp_col, renamed_sources=renamed_sources)
                gameready.collapse_materials(ob)
                gameready.scale_mesh(ob, eff_spm)
                first = ob.data.materials[0] if ob.data.materials else None
                color = spec_eff.get("color") or (palette.game_values(first)[0] if first else (1, 1, 1))
                built.append((spec_eff, ob, color))
                for ex_ob, ex_mat, _ex_sfx in extra_splits:
                    gameready.collapse_materials(ex_ob)
                    gameready.scale_mesh(ex_ob, eff_spm)
                    ex_color = palette.game_values(ex_mat)[0] if ex_mat else (1, 1, 1)
                    ex_tset = None
                    if prebaked_materials_by_set:
                        for sk_k, sk_m in prebaked_materials_by_set.items():
                            if sk_m is ex_mat:
                                ex_tset = sk_k
                                break
                    if ex_tset is None:
                        ex_tset = bake._infer_asset_set_from_mat(ex_mat, spec_eff.get("texture_set"))
                    ex_spec = dict(
                        name=ex_ob.name,
                        objects=[],
                        role=("solid" if ex_tset == "hero" else (f"baked_{ex_tset}" if ex_tset else spec_eff.get("role", "solid"))),
                        texture_set=ex_tset,
                        material="SmoothPlastic",
                        transparency=0.0,
                        collide=False,
                        render_fidelity=spec_eff.get("render_fidelity", "Automatic"),
                        weld_to=spec_eff["name"] if spec_eff["name"] in hinged_part_names else None,
                    )
                    built.append((ex_spec, ex_ob, ex_color))
                if g_split_ob is not None:
                    gameready.collapse_materials(g_split_ob)
                    gameready.scale_mesh(g_split_ob, eff_spm)
                    g_color = palette.game_values(g_split_mat)[0] if g_split_mat else (0.72, 0.84, 0.88)
                    g_spec = dict(
                        name=g_split_ob.name,
                        objects=[],
                        role="glass",
                        texture_set=None,
                        material="Glass",
                        transparency=0.55,
                        collide=False,
                        render_fidelity=spec_eff.get("render_fidelity", "Automatic"),
                        weld_to=spec_eff["name"] if spec_eff["name"] in hinged_part_names else None,
                    )
                    built.append((g_spec, g_split_ob, g_color))

        all_objs = [b[1] for b in built]
        tex_sets_manifest = {}
        if prebaked_texture_sets:
            for skey, maps in prebaked_texture_sets.items():
                rel_maps = {}
                for mk, src_p in (maps or {}).items():
                    if not src_p:
                        continue
                    src_str = str(src_p)
                    bname = os.path.basename(src_str)
                    dst_p = os.path.join(tex_dir, bname)
                    if os.path.exists(src_str) and os.path.abspath(src_str) != os.path.abspath(dst_p):
                        shutil.copy2(src_str, dst_p)
                    rel_maps[mk] = f"textures/{bname}"
                tex_sets_manifest[skey] = rel_maps

        if prebaked_materials_by_set or (prebaked_material is not None and prebaked_textures is not None):
            tex_dict = dict(prebaked_textures or {})
            if not tex_dict and tex_sets_manifest:
                first_key = next(iter(tex_sets_manifest))
                tex_dict = dict(tex_sets_manifest[first_key])
            mats_by_set = dict(prebaked_materials_by_set or {})
            for spec, ob, _c in built:
                role = str(spec.get("role", "solid"))
                if role == "solid" or role.startswith("baked_"):
                    tset = spec.get("texture_set") or spec.get("asset_set")
                    mat_to_use = mats_by_set.get(tset) if tset else prebaked_material
                    if mat_to_use is not None:
                        palette.assign_single(ob, mat_to_use)
        else:
            mats = palette.collect_materials(all_objs)
            rects, images = palette.build_atlas(mats, f"{asset_name}_Palette", tex_dir, palette_size)
            pmat = palette.palette_material(f"{asset_name}_Palette", images)
            for _spec, ob, _c in built:
                palette.apply_uvs(ob, rects)
                palette.assign_single(ob, pmat)
            tex_dict = {k: f"textures/{asset_name}_Palette_{k}.png" for k in ("Color", "Roughness", "Metalness")}

        reports = gameready.validate(all_objs, max_tris=max_tris, deduplicate_meshes=True)

        # FBX (preserves existing static export verbatim unless `export_animations=True`!)
        # Neutralize `unit_settings.scale_length` to 1.0 during FBX export so Project Americas `0.1/cm`
        # never shrinks Armature locations/bone translations by 10x relative to static mesh vertices!
        fbx_path = os.path.join(out_dir, (fbx_name or asset_name) + ".fbx")
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        sel_fbx = list(all_objs) + (list(export_armatures) if export_animations else [])
        for o in sel_fbx:
            o.select_set(True)
        bpy.context.view_layer.objects.active = sel_fbx[0]
        sc_cur = bpy.context.scene
        prev_scale_length = float(sc_cur.unit_settings.scale_length)
        sc_cur.unit_settings.scale_length = 1.0
        bpy.context.view_layer.update()
        try:
            if export_animations:
                bpy.ops.export_scene.fbx(
                    filepath=fbx_path,
                    use_selection=True,
                    object_types={"MESH", "ARMATURE"} if export_armatures else {"MESH"},
                    apply_scale_options="FBX_SCALE_NONE",
                    use_triangles=True,
                    mesh_smooth_type="OFF",
                    use_mesh_modifiers=bool(skinned_names),
                    add_leaf_bones=False,
                    path_mode="COPY",
                    embed_textures=False,
                    bake_anim=True,
                    bake_anim_use_all_bones=True,
                    bake_anim_use_nla_strips=True,
                    bake_anim_use_all_actions=False,
                    bake_anim_force_startend_keying=True,
                    bake_anim_simplify_factor=0.0,
                )
            else:
                bpy.ops.export_scene.fbx(
                    filepath=fbx_path,
                    use_selection=True,
                    object_types={"MESH"},
                    apply_scale_options="FBX_SCALE_NONE",
                    use_triangles=True,
                    mesh_smooth_type="OFF",
                    use_mesh_modifiers=False,
                    add_leaf_bones=False,
                    path_mode="COPY",
                    embed_textures=False,
                    bake_anim=False,
                )
        finally:
            sc_cur.unit_settings.scale_length = prev_scale_length
            for o in sel_fbx:
                o.select_set(False)
            bpy.context.view_layer.update()

        # Manifest (compute BEFORE cleaning up `exp_col` so world_bbox sees stud-scaled export meshes)
        manifest_parts = {}
        for spec, ob, color in built:
            role = spec.get("role", "solid")
            d = dict(ROLE_DEFAULTS.get(role, ROLE_DEFAULTS["solid"]))
            lo, hi = core.world_bbox([ob])
            rep = next((r for r in reports if r["name"] == ob.name), {"tris": gameready.triangle_count(ob, False)})
            tset = spec.get("texture_set") or spec.get("asset_set")
            manifest_parts[ob.name] = dict(
                role=role,
                center=to_roblox((lo + hi) / 2),
                size=[abs(c) for c in to_roblox(hi - lo)],
                tris=rep["tris"],
                collide=bool(spec.get("collide", False)),
                render_fidelity=spec.get("render_fidelity", "Precise" if ob.name in ("Hull", "PaintPrimary") else "Automatic"),
                color=[round(c, 4) for c in color],
                material=spec.get("material", d["material"]),
                transparency=spec.get("transparency", d["transparency"]),
                group=spec.get("group"),
                rename=spec.get("rename"),
                texture_set=tset,
                skinned=(ob.name in skinned_names),
                weld_to=spec.get("weld_to"),
            )

        sockets, seats = [], []
        if source_collection is not None:
            for ob in source_collection.all_objects:
                if "sc_socket" in ob:
                    s = dict(name=ob["sc_socket"], **_frame(ob, eff_spm))
                    for key in ("parent_part", "emitter", "hinge_only"):
                        if ("sc_" + key) in ob:
                            s["parent" if key == "parent_part" else key] = ob["sc_" + key]
                    sockets.append(s)
                elif "sc_seat" in ob:
                    seats.append(dict(name=ob["sc_seat"], driver=bool(ob.get("sc_driver", False)),
                                      size=list(ob.get("sc_size_studs", (2, 1, 2))), **_frame(ob, eff_spm)))
        sockets.sort(key=lambda s: s["name"])
        seats.sort(key=lambda s: (not s["driver"], s["name"]))

        bay_doors_manifest = _collect_bay_door_metadata(source_collection, bay_doors, eff_spm)

        first_part_name = built[0][1].name if built else ""
        # Clean up `exp_col` & restore canonical source names BEFORE exporting GLB so GLB has ZERO `_src` suffixes!
        if keep:
            core.set_collection_visible(exp_col, False)
        else:
            arm_datas = [a.data for a in export_armatures if a.data is not None]
            core.clear_collection(exp_col)
            bpy.data.collections.remove(exp_col)
            for ad in arm_datas:
                if ad.users == 0:
                    try:
                        bpy.data.armatures.remove(ad)
                    except ReferenceError:
                        pass
            for act_c in cloned_actions:
                try:
                    if act_c.name in bpy.data.actions:
                        bpy.data.actions.remove(act_c)
                except ReferenceError:
                    pass
            cloned_actions.clear()
            _restore_renamed_sources()

        # Optional 1:1m animated GLB export (preserves canonical object names, NLA tracks & armature skinning)
        glb_path = None
        if export_glb:
            glb_path = os.path.join(out_dir, (fbx_name or asset_name) + ".glb")
            glb_src_objs = []
            seen_src = set()
            for spec in parts:
                for o in spec["objects"]:
                    if o is not None and o not in seen_src:
                        seen_src.add(o)
                        glb_src_objs.append(o)
                        for m in o.modifiers:
                            if m.type == "ARMATURE" and m.object is not None and m.object not in seen_src:
                                seen_src.add(m.object)
                                glb_src_objs.append(m.object)
            export_animated_glb(
                glb_path,
                glb_src_objs,
                export_animations=bool(export_animations),
                export_skins=bool(export_armatures or export_animations),
            )

        prim = None
        if primary:
            c, sz = Vector(primary["center"]) * eff_spm, Vector(primary["size"]) * eff_spm
            prim = dict(name=primary.get("name", "Primary"), position=to_roblox(c), look=[0, 0, -1], up=[0, 1, 0],
                        size=[round(sz.x, 3), round(sz.z, 3), round(sz.y, 3)])

        eff_attrs = dict(attributes or {})
        eff_attrs.setdefault("VelumForgeVersion", _velum_forge_version())
        manifest = dict(
            schemaVersion=1,
            asset=asset_name,
            generator="tools/blender/sclib",
            studsPerMeter=manifest_spm,
            axes="Blender +X/+Y/+Z -> Roblox +X/-Z/+Y (Blender +Y = Roblox LookVector)",
            fbx=os.path.basename(fbx_path),
            glb=os.path.basename(glb_path) if glb_path else None,
            animated=bool(export_animations),
            textures=tex_dict,
            texture_sets=tex_sets_manifest,
            reference=reference or first_part_name,
            primary=prim,
            parts=manifest_parts,
            sockets=sockets,
            seats=seats,
            hinges=list(hinges),
            bay_doors=bay_doors_manifest,
            attributes=eff_attrs,
            tags=list(tags),
            totalTris=sum(p["tris"] for p in manifest_parts.values()),
        )
        if extra_manifest:
            manifest.update(extra_manifest)
        man_path = os.path.join(out_dir, f"{asset_name}.manifest.json")
        with open(man_path, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2)
        with open(TEMPLATE, encoding="utf-8") as fh:
            luau = (
                fh.read()
                .replace("__ASSET__", asset_name)
                .replace("__TEXTURE_SETS__", _to_luau_texture_sets(tex_sets_manifest))
                .replace("__MANIFEST__", json.dumps(manifest, indent=1))
            )
        luau_path = os.path.join(out_dir, f"{asset_name}.studio_setup.luau")
        with open(luau_path, "w", encoding="utf-8") as fh:
            fh.write(luau)

        core.log(f"exported {fbx_path} ({manifest['totalTris']} tris, {len(built)} parts)")
        res = dict(fbx=fbx_path, manifest=man_path, setup=luau_path, report=reports, data=manifest)
        if glb_path:
            res["glb"] = glb_path
        return res
    finally:
        if not keep:
            for act_c in cloned_actions:
                try:
                    if act_c.name in bpy.data.actions:
                        bpy.data.actions.remove(act_c)
                except ReferenceError:
                    pass
            _restore_renamed_sources()


def _ensure_ugc_textures_1024(asset_name, tex_dir, handle_ob, textures):
    """Collect, copy, or synthesize 1024x1024 SurfaceAppearance PBR maps (`Color`, `Normal`, `Roughness`, `Metalness`)."""
    import shutil
    import numpy as np

    out_maps = {}
    tex_keys = ("Color", "Normal", "Roughness", "Metalness")

    if isinstance(textures, dict):
        for k in tex_keys:
            src = textures.get(k) or textures.get(k.lower())
            if src and os.path.isfile(str(src)):
                bname = os.path.basename(str(src))
                dst = os.path.join(tex_dir, bname)
                if os.path.abspath(str(src)) != os.path.abspath(dst):
                    shutil.copy2(str(src), dst)
                out_maps[k] = f"textures/{bname}"

    if not out_maps and handle_ob.data.materials:
        mat0 = handle_ob.data.materials[0]
        if mat0 is not None and mat0.use_nodes and mat0.node_tree:
            for node in mat0.node_tree.nodes:
                if node.type != "TEX_IMAGE" or node.image is None:
                    continue
                img = node.image
                src_p = bpy.path.abspath(img.filepath) if img.filepath else ""
                if not src_p or not os.path.isfile(src_p):
                    continue
                low = (img.name + " " + os.path.basename(src_p)).lower()
                matched_key = None
                if "normal" in low or "_n." in low or "_nrm" in low:
                    matched_key = "Normal"
                elif "rough" in low or "_r." in low:
                    matched_key = "Roughness"
                elif "metal" in low or "_m." in low:
                    matched_key = "Metalness"
                elif "color" in low or "albedo" in low or "diffuse" in low or "_bc" in low:
                    matched_key = "Color"
                if matched_key and matched_key not in out_maps:
                    bname = os.path.basename(src_p)
                    dst = os.path.join(tex_dir, bname)
                    if os.path.abspath(src_p) != os.path.abspath(dst):
                        shutil.copy2(src_p, dst)
                    out_maps[matched_key] = f"textures/{bname}"

    if "Color" not in out_maps:
        mat0 = handle_ob.data.materials[0] if handle_ob.data.materials else None
        srgb, rough, metal = palette.game_values(mat0) if mat0 is not None else ((0.75, 0.75, 0.75), 0.5, 0.0)
        res = ugc.UGC_DEFAULT_TEX_RES
        specs = {
            "Color": ("sRGB", (float(srgb[0]), float(srgb[1]), float(srgb[2]), 1.0)),
            "Normal": ("Non-Color", (0.5, 0.5, 1.0, 1.0)),
            "Roughness": ("Non-Color", (float(rough), float(rough), float(rough), 1.0)),
            "Metalness": ("Non-Color", (float(metal), float(metal), float(metal), 1.0)),
        }
        for k, (cs, rgba) in specs.items():
            if k in out_maps:
                continue
            fname = f"T_{asset_name}_UGC_{k}.png"
            dst = os.path.join(tex_dir, fname)
            arr = np.empty((res, res, 4), dtype=np.float32)
            arr[:, :, 0] = rgba[0]
            arr[:, :, 1] = rgba[1]
            arr[:, :, 2] = rgba[2]
            arr[:, :, 3] = rgba[3]
            palette._write_image(f"{asset_name}_UGC_{k}", arr, cs, dst)
            out_maps[k] = f"textures/{fname}"

    return out_maps


def export_roblox_ugc(
    asset_name,
    out_dir,
    mesh_ob,
    *,
    ugc_type="hat",
    attachment_name=None,
    attachment_loc=(0.0, 0.0, 0.0),
    attachment_rot=(0.0, 0.0, 0.0),
    attachment_ob=None,
    dummy_obs=None,
    textures=None,
    scale_mode=None,
    spm=ugc.UGC_STUDS_PER_METER,
    export_glb=True,
    attributes=None,
    tags=(),
    keep=False,
):
    """Export a single-mesh Roblox UGC Accessory (`Handle` + `Attachment`) at exact `3.5714 studs/m`.

    Authors build UGC in `1:1 m` real physical meters (NEVER `ARCH_SCALE = 4.0x`).
    Outputs `<asset_name>.fbx` (studs), optional `<asset_name>.glb` (`1:1 m`), `1024x1024`
    `SurfaceAppearance` textures, `ugc_manifest.json`, and `<asset_name>.studio_setup.luau`.
    When `scale_mode` is omitted (`None`), cleanly inherits from `VELUM_SCALE_MODE`,
    `mesh_ob["vf_ugc_scale_mode"]`, `scene["vf_ugc_scale_mode"]`, or `VF_UGC_Dummy_ref`.
    """
    from mathutils import Euler

    core.ensure_object_mode()
    spec = ugc.get_ugc_spec(ugc_type)

    if isinstance(mesh_ob, (list, tuple)):
        if len(mesh_ob) != 1:
            raise ValueError(f"export_roblox_ugc requires exactly 1 mesh object (got {len(mesh_ob)})")
        mesh_ob = mesh_ob[0]
    if mesh_ob is None or mesh_ob.type != "MESH":
        raise ValueError(f"export_roblox_ugc requires a MESH object (got {mesh_ob!r})")

    sc_cur = bpy.context.scene
    scale_mode = _resolve_ugc_scale_mode(scale_mode, mesh_ob=mesh_ob, scene=sc_cur)
    sc_scale = core.get_scene_scale(sc_cur)
    eff_spm = float(spm) / sc_scale
    manifest_spm = round(eff_spm * sc_scale, 6)

    if attachment_ob is None and attachment_name is None and tuple(attachment_loc) == (0.0, 0.0, 0.0):
        attachment_ob = ugc._find_ugc_attachment([mesh_ob], spec=spec)

    if attachment_ob is not None:
        att_name = str(
            attachment_name
            or attachment_ob.get("vf_ugc_attachment_name")
            or attachment_ob.get("sc_socket")
            or attachment_ob.name
        )
        att_mw = attachment_ob.matrix_world.copy()
    else:
        att_name = str(attachment_name or spec["default_attachment"])
        att_mw = Matrix.Translation(Vector(attachment_loc)) @ Euler(attachment_rot, "XYZ").to_matrix().to_4x4()

    os.makedirs(out_dir, exist_ok=True)
    tex_dir = os.path.join(out_dir, "textures")
    os.makedirs(tex_dir, exist_ok=True)

    exp_col = core.fresh_collection("EXPORT_UGC_" + asset_name)
    renamed_sources = []

    def _restore_renamed():
        for clash, orig_name in reversed(renamed_sources):
            try:
                if clash.name in bpy.data.objects and bpy.data.objects.get(orig_name) is None:
                    clash.name = orig_name
            except ReferenceError:
                pass
        renamed_sources.clear()

    try:
        _free_name("Handle", renamed_sources)
        handle_ob = gameready.bake_object(mesh_ob, "Handle", exp_col)
        gameready.collapse_materials(handle_ob)
        gameready.scale_mesh(handle_ob, eff_spm)

        _free_name(att_name, renamed_sources)
        att_exp = bpy.data.objects.new(att_name, None)
        att_exp.empty_display_type = "ARROWS"
        att_exp.empty_display_size = 0.15
        att_rot_mat = att_mw.to_3x3().normalized().to_4x4()
        att_exp.matrix_world = Matrix.Translation(att_mw.translation * eff_spm) @ att_rot_mat
        att_exp.parent = handle_ob
        exp_col.objects.link(att_exp)

        reports = gameready.validate([handle_ob], max_tris=ugc.UGC_MAX_TRIS, deduplicate_meshes=False)
        tex_dict = _ensure_ugc_textures_1024(asset_name, tex_dir, handle_ob, textures)

        fbx_path = os.path.join(out_dir, f"{asset_name}.fbx")
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        handle_ob.select_set(True)
        att_exp.select_set(True)
        bpy.context.view_layer.objects.active = handle_ob

        prev_scale_length = float(sc_cur.unit_settings.scale_length)
        sc_cur.unit_settings.scale_length = 1.0
        bpy.context.view_layer.update()
        try:
            bpy.ops.export_scene.fbx(
                filepath=fbx_path,
                use_selection=True,
                object_types={"MESH", "EMPTY"},
                apply_scale_options="FBX_SCALE_NONE",
                use_triangles=True,
                mesh_smooth_type="OFF",
                use_mesh_modifiers=False,
                add_leaf_bones=False,
                path_mode="COPY",
                embed_textures=False,
                bake_anim=False,
            )
        finally:
            sc_cur.unit_settings.scale_length = prev_scale_length
            handle_ob.select_set(False)
            att_exp.select_set(False)
            bpy.context.view_layer.update()

        lo_studs, hi_studs = core.world_bbox([handle_ob])
        handle_center = 0.5 * (lo_studs + hi_studs)
        att_world_studs = att_mw.translation * eff_spm
        att_inv_rot = att_mw.to_3x3().normalized().inverted()

        rel_verts_studs = [
            att_inv_rot @ ((handle_ob.matrix_world @ v.co) - att_world_studs)
            for v in handle_ob.data.vertices
        ]
        if rel_verts_studs:
            rel_lo = (
                min(p.x for p in rel_verts_studs),
                min(p.y for p in rel_verts_studs),
                min(p.z for p in rel_verts_studs),
            )
            rel_hi = (
                max(p.x for p in rel_verts_studs),
                max(p.y for p in rel_verts_studs),
                max(p.z for p in rel_verts_studs),
            )
        else:
            rel_lo = rel_hi = (0.0, 0.0, 0.0)

        limits_check = {
            sm: ugc.check_bounds_in_studs(
                rel_lo, rel_hi, spec["subcategory"], scale_mode=sm, attachment_name=att_name
            )
            for sm in ("classic", "normal", "slender")
        }

        att_rot_m = att_mw.to_3x3().normalized()
        att_info = {
            "name": att_name,
            "offset_from_handle_center": to_roblox(att_world_studs - handle_center),
            "world_studs": to_roblox(att_world_studs),
            "look": to_roblox((att_rot_m @ Vector((0.0, 1.0, 0.0))).normalized()),
            "up": to_roblox((att_rot_m @ Vector((0.0, 0.0, 1.0))).normalized()),
        }

        tris_count = gameready.triangle_count(handle_ob, False)
        verts_count = len(handle_ob.data.vertices)
        mats_count = len(handle_ob.data.materials)
        uv_count = len(handle_ob.data.uv_layers)

        if keep:
            core.set_collection_visible(exp_col, False)
        else:
            core.clear_collection(exp_col)
            bpy.data.collections.remove(exp_col)
            _restore_renamed()

        glb_path = None
        if export_glb:
            glb_path = os.path.join(out_dir, f"{asset_name}.glb")
            export_animated_glb(glb_path, [mesh_ob], export_animations=False, export_skins=False)

        eff_dummy_obs = dummy_obs
        if eff_dummy_obs is None:
            dcol = bpy.data.collections.get("VF_UGC_Dummy_ref")
            if dcol is not None and str(dcol.get("vf_ugc_dummy_scale") or "").lower() == str(scale_mode or "").lower():
                eff_dummy_obs = [
                    o for o in dcol.objects
                    if o is not None and o.type == "MESH" and not o.get("vf_ugc_bounds_cage")
                ]
        ugc_audit = ugc.audit_ugc_compliance_and_fit(
            [mesh_ob],
            ugc_type=spec["subcategory"],
            attachment_ob=attachment_ob,
            attachment_name=att_name,
            attachment_loc=tuple(att_mw.translation),
            dummy_obs=eff_dummy_obs,
            scale_mode=scale_mode,
        )

        eff_attrs = dict(attributes or {})
        eff_attrs.setdefault("VelumForgeVersion", _velum_forge_version())
        eff_attrs.setdefault("ScaleMode", scale_mode)
        manifest = {
            "schemaVersion": 1,
            "asset": asset_name,
            "category": "ugc",
            "ugc_type": spec["subcategory"],
            "accessory_type": spec["accessory_type"],
            "scale_mode": scale_mode,
            "studsPerMeter": manifest_spm,
            "axes": "Blender +X/+Y/+Z -> Roblox +X/-Z/+Y (Blender +Y = Roblox LookVector)",
            "fbx": os.path.basename(fbx_path),
            "glb": os.path.basename(glb_path) if glb_path else None,
            "tris": int(tris_count),
            "maxTris": ugc.UGC_MAX_TRIS,
            "verts": int(verts_count),
            "materials": int(mats_count),
            "uvLayers": int(uv_count),
            "bounds_studs": {
                "center": to_roblox(handle_center),
                "size": [round(abs(c), 4) for c in to_roblox(hi_studs - lo_studs)],
                "min": to_roblox(lo_studs),
                "max": to_roblox(hi_studs),
            },
            "limits_studs": {
                "classic": list(spec["classic_max_studs"]),
                "normal": list(spec["normal_max_studs"]),
                "slender": list(spec["slender_max_studs"]),
            },
            "within_limits": {sm: res["within_bounds"] for sm, res in limits_check.items()},
            "attachment": att_info,
            "textures": tex_dict,
            "attributes": eff_attrs,
            "tags": list(tags),
            "audit": ugc_audit,
        }

        man_path = os.path.join(out_dir, "ugc_manifest.json")
        with open(man_path, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2)

        with open(TEMPLATE_UGC, encoding="utf-8") as fh:
            luau = (
                fh.read()
                .replace("__ASSET__", asset_name)
                .replace("__ATTACHMENT__", att_name)
                .replace("__ACCESSORY_TYPE__", spec["accessory_type"])
                .replace("__MANIFEST__", json.dumps(manifest, indent=1))
            )
        luau_path = os.path.join(out_dir, f"{asset_name}.studio_setup.luau")
        with open(luau_path, "w", encoding="utf-8") as fh:
            fh.write(luau)

        core.log(
            f"exported UGC {fbx_path} ({spec['subcategory']}, {tris_count} tris, "
            f"attachment={att_name}, fit_errors={len(ugc_audit['errors'])})"
        )
        res = {
            "fbx": fbx_path,
            "manifest": man_path,
            "setup": luau_path,
            "report": reports,
            "audit": ugc_audit,
            "data": manifest,
        }
        if glb_path:
            res["glb"] = glb_path
        return res
    finally:
        if not keep:
            _restore_renamed()

