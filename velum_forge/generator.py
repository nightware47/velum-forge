"""Reference-driven 3D Asset Generator & AI Agent Orchestrator (`velum_forge.generator`).

Supports three seamless generation modes:
  1. `parametric` — Instant offline reference-calibrated multi-part generator (uses reference aspect ratio,
     dominant hex palette, real-world meters, and matched perspective cameras or ortho blueprints)
     + automatic 10-view QA & multi-angle `ref_comparison.png`!
  2. `claude` / `codex` / `gemini` — Drives an installed local multimodal AI CLI (`claude`, `codex`, `gemini`)
     to inspect `<asset_dir>/references/*`, write bespoke `build_<slug>.py` + `bake_lod_variants.py`,
     pass the 10-view QA gate (`0` errors, `0` warnings), optionally execute the Honest Rating
     Iteration Review Loop, and bake 2K Cycles PBR textures + LOD0-LOD3.
  3. `handoff` — Stages `asset_spec.json` + `references/` and outputs a 1-click copyable prompt for
     interactive IDE agents (Google Antigravity, Cursor, Windsurf, Claude Code).
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
from pathlib import Path
from typing import Any

from . import BLENDER_ENGINE_DIR, CAD_ENGINE_DIR, EXAMPLES_DIR, REPO_ROOT
from .brief import build_asset_brief
from .genres.registry import canonical_kind, resolve_methodology
from .genres.weapon_part_presets import render_weapon_part_guides_markdown
from .references import (
    DEFAULT_KIND_LENGTHS,
    DETAIL_TIER_PRESETS,
    normalize_detail_overrides,
    normalize_detail_tier,
    write_asset_spec,
)
from .review import get_review_config, normalize_review_config


def slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_]+", "_", name.strip().lower()).strip("_")
    return s or "custom_asset"


def pascal_case(slug: str) -> str:
    return "".join(w.capitalize() for w in slug.split("_") if w)


def detect_ai_clis() -> list[dict[str, Any]]:
    """Detect installed local AI coding CLIs (`claude`, `codex`, `gemini`) on PATH or npm global bin."""
    appdata = os.environ.get("APPDATA", "")
    home = Path.home()

    specs = [
        ("claude", "Claude Code CLI (Multimodal Reference Vision + Code)", [
            shutil.which("claude"),
            str(Path(appdata) / "npm" / "claude.cmd") if appdata else None,
            str(home / ".local" / "bin" / ("claude.exe" if platform.system() == "Windows" else "claude")),
        ]),
        ("codex", "OpenAI Codex CLI", [
            shutil.which("codex"),
            str(Path(appdata) / "npm" / "codex.cmd") if appdata else None,
        ]),
        ("gemini", "Google Gemini CLI", [
            shutil.which("gemini"),
            str(Path(appdata) / "npm" / "gemini.cmd") if appdata else None,
        ]),
    ]

    found: list[dict[str, Any]] = []
    for cid, label, cands in specs:
        exe = next((c for c in cands if c and os.path.isfile(c)), None)
        found.append({"id": cid, "label": label, "installed": exe is not None, "exe": exe})
    return found


def build_agent_handoff_prompt(
    asset_dir: Path,
    *,
    subcategory: str | None = None,
    rate_to_ten: bool | None = None,
    high_poly: bool | None = None,
    web_research: bool | None = None,
    include_botanics: bool | None = None,
    include_roads: bool | None = None,
    generate_lods: bool | None = None,
    generate_variants: bool | None = None,
    detail_tier: str | None = None,
) -> str:
    """Build a crystal-clear, copy-paste-ready prompt for Antigravity, Cursor, Claude Code, or Codex."""
    spec_file = asset_dir / "asset_spec.json"
    spec = json.loads(spec_file.read_text(encoding="utf-8-sig")) if spec_file.is_file() else {}
    slug = spec.get("slug", asset_dir.name)
    title = spec.get("title", slug)
    kind = spec.get("kind", "prop")
    prompt = spec.get("prompt", title)
    c_kind = canonical_kind(kind)
    sub_hint = subcategory or spec.get("subcategory") or (spec.get("ugc_type") if c_kind == "ugc" else None)
    methodology = resolve_methodology(kind, subcategory=sub_hint, prompt=prompt)
    length_m = spec.get("target_length_m", methodology.default_length_m)
    is_arch = c_kind == "building"
    is_ugc = c_kind == "ugc"
    is_retexture = c_kind == "retexture"
    is_weapon = c_kind == "weapon"
    hp_on = bool(spec.get("high_poly_uncapped", False)) if high_poly is None else bool(high_poly)
    bot_on = bool(spec.get("include_botanics", False)) if include_botanics is None else bool(include_botanics)
    roads_on = bool(spec.get("include_roads", False)) if include_roads is None else bool(include_roads)
    lods_on = bool(spec.get("generate_lods", False)) if generate_lods is None else bool(generate_lods)
    variants_on = bool(spec.get("generate_variants", False)) if generate_variants is None else bool(generate_variants)
    resolved_tier = normalize_detail_tier(
        detail_tier if detail_tier is not None else spec.get("detail_tier"),
        high_poly=hp_on if (detail_tier is None and "detail_tier" not in spec) else False,
    )
    tier_meta = DETAIL_TIER_PRESETS[resolved_tier]
    detail_overrides = normalize_detail_overrides(spec.get("detail_overrides"))

    ref_urls = list(spec.get("reference_urls") or [])
    web_on = bool(spec.get("allow_web_research", False) or ref_urls) if web_research is None else bool(web_research)
    if hp_on:
        qa_profile = "game"
    elif is_ugc:
        qa_profile = str(spec.get("qa_profile") or "roblox-ugc")
    else:
        qa_profile = str(spec.get("qa_profile") or ("game" if is_arch else methodology.qa_profile or "roblox"))
    bake_res = int(spec.get("bake_res", methodology.default_bake_res))
    refs = spec.get("references", [])
    pal = spec.get("extracted_palette", [])
    ortho_grid = bool(spec.get("ortho_blueprint_grid", False))
    review_cfg = normalize_review_config(spec.get("review_loop"))
    if rate_to_ten is True:
        review_cfg["enabled"] = True
    elif rate_to_ten is False:
        review_cfg["enabled"] = False
    elif spec.get("rate_to_ten") and not review_cfg["enabled"]:
        review_cfg["enabled"] = True
    review_cfg["target_score"] = 10.0
    review_cfg["strict_ten"] = True

    persp_refs = [r for r in refs if r.get("projection", "perspective") != "ortho_blueprint"]
    ortho_refs = [r for r in refs if r.get("projection") == "ortho_blueprint"]

    def _fmt_ref(r: dict[str, Any]) -> str:
        proj = r.get("projection", "perspective")
        cam = r.get("camera") or {}
        cam_hint = f", lens={cam.get('lens_mm')}mm" if proj == "perspective" and cam.get("lens_mm") else ""
        return (
            f"  - `{r['path']}` (mode=`{proj}`, view=`{r.get('view', 'hero')}`{cam_hint}, "
            f"aspect={r.get('subject_aspect_w_over_h')}, palette={r.get('dominant_palette')})"
        )

    ref_lines = "\n".join(_fmt_ref(r) for r in refs) or (
        "  - (No reference images attached — research real-world dimensions & proportions first)"
    )

    ref_ask_callout = (
        f"   - **Reference Photos Attached ({len(refs)} image(s)) — Mandatory Ask-User Check:** "
        "Unless the user's prompt already explicitly requested them, ASK the user before modeling whether to enable "
        "**Botanics** (trees/palms/planters/hedges), **Roads** (street/curbs/sidewalk apron/streetlamps/hydrants), "
        "and **Variants** (multi-palette finishes — token/compute-heavy). Keep **LODs** strictly `OFF` unless explicitly asked or toggled ON!"
        if refs
        else (
            "   - **Reference-Photo Ask-User Policy:** Whenever the user supplies reference photos without explicitly naming "
            "site extras, ASK the user before writing geometry whether to include **Botanics**, **Roads**, and **Variants** "
            "(keep **LODs** strictly `OFF` unless requested or toggled ON)."
        )
    )
    grill_me_section = (
        "0. **[PRE-BUILD GRILL-ME INTERVIEW] (MANDATORY BEFORE WRITING ANY GEOMETRY CODE):**\n"
        "   - Before writing a single line of Blender/CAD geometry, review the prompt and reference photos for ANY ambiguity "
        "(architectural style, story/parapet heights, interior rooms & equipment layout, usable hinged doors / animated sectional bay doors, "
        "target Detail Tier, and opt-in site features) and ask the user concise, focused clarifying questions (like `/grill-me`) to lock in every decision first!\n"
        f"{ref_ask_callout}\n\n"
    )

    opt_in_section = (
        "   - **[OPT-IN FEATURES]** (ALL 4 default `OFF` unless toggled ON or explicitly requested in the prompt):\n"
        f"     - `Botanics (include_botanics)`: **`{'ON' if bot_on else 'OFF'}`** — "
        + (
            "Include 3D curved botanicals (`t_half >= 0.80 mm`, `deconflict_botanical_islands`)."
            if bot_on
            else "Do NOT model trees, palms, planters, hedges, or foliage."
        )
        + "\n"
        f"     - `Roads (include_roads)`: **`{'ON' if roads_on else 'OFF'}`** — "
        + (
            "Include road/curb/sidewalk apron multi-datum (`Z_ROAD`, `Z_SW`) and street furniture as requested."
            if roads_on
            else "Building walls & foundation MUST rest flush at `Z = 0.0000 m` with ZERO apron, sidewalk slab, road, curb, streetlamp, or fire hydrant!"
        )
        + "\n"
        f"     - `LODs (generate_lods)`: **`{'ON' if lods_on else 'OFF'}`** (compute-heavy) — "
        + (
            "Generate instance-aware `LOD0–LOD3`, `lods/*.glb`, and `renders/lod_comparison_sheet.png`."
            if lods_on
            else "Skip `LOD1–LOD3` decimation, `lods/*.glb`, and `renders/lod_comparison_sheet.png` completely."
        )
        + "\n"
        f"     - `Variants (generate_variants)`: **`{'ON' if variants_on else 'OFF'}`** (token/compute-heavy) — "
        + (
            "Bake multi-palette finishes (`variants_count: 4`) and render `renders/variants_lineup.png`."
            if variants_on
            else "Bake ONLY a single primary finish (`variants_count: 1`); skip alternate color palettes and `renders/variants_lineup.png`."
        )
    )

    overrides_line = (
        f"\n     - Per-Category `detail_overrides`: `{json.dumps(detail_overrides)}`"
        if detail_overrides
        else ""
    )
    detail_cohesion_section = (
        f"\n   - **[ASSET DETAIL TIER & COHESION]** (`detail_tier = \"{resolved_tier}\"` — **{tier_meta['label']}**):\n"
        f"     - Calibrate BOTH `vflib` meshes AND `build123d` CAD (`cad_bridge.py`) to tier **`{resolved_tier}`**: "
        f"`hero_segs={tier_meta['hero_segs']}`, `tube_segs={tier_meta['tube_segs']}`, `arch_fillet_segs={tier_meta['arch_fillet_segs']}`, "
        f"`bevel_segs={tier_meta['bevel_segs']}`, CAD deflection `(lin={tier_meta['cad_linear_deflection']} m, ang={tier_meta['cad_angular_deflection']} rad)` "
        f"(cap `{tier_meta['cad_max_tris_per_prop']:,}` tris/CAD prop), `hero_rho_norm` band `{int(tier_meta['hero_rho_min'])}–{int(tier_meta['hero_rho_max'])}`, "
        f"`min_n_eff >= {tier_meta['min_n_eff']}`, `max_razor_ratio <= {int(round(tier_meta['max_razor_ratio'] * 100))}%`, "
        f"cross-asset spread `P90/P10 <= {tier_meta['max_spread_ratio']:g}x`.{overrides_line}\n"
        "     - **Hard-Surface Welded Architecture (`vflib.arch`):** Use `vflib.arch.Footprint2D`, `WallShellBuilder` (monolithic welded G1 tangent-filleted walls, stepped parapets with welded risers, mandatory `OpeningRecord` real through-wall cutouts — NEVER paste backdoors onto solid walls!, footprint-clipped single slabs), `sweep_profile_along_path` (continuous mitered plinths/belt courses/eyebrows/copings), `add_breeze_block_screen` (flush welded masonry, zero checkerboard stagger), `build_streetlight_fixture` (when Roads ON — zero pole/LED lens clipping), and `finalize_hard_surface` (`BEVEL` `MITER_ARC` + `set_sharp_from_angle` + `WEIGHTED_NORMAL`).\n"
        "     - **Usable Doors & Animated Sectional Bay Doors (`vflib.doors`):** Bind every door to a real `OpeningRecord`; use `vflib.doors.build_hinged_door_assembly(...)` for separate pivot-at-hinge swinging leaves (`3–4 mm` double-door gap + overlapping T-astragal, Roblox `HingeConstraint` / `SOCKET_Hinge_*`), and `vflib.doors.build_sectional_bay_door(...)` for rigid-chord multi-panel Armature sectional garage doors that bend smoothly around the track elbow and seal flush shut!\n"
        "     - **HARD QA Detail-Consistency Error Gate:** `qa_check.py --detail-tier "
        f"{resolved_tier}` enforces scale-normalized density (`rho_norm`), razor-edge ratio, curved-loop `N_eff`, PCA/OBB boxiness, and cross-asset `P90/P10` spread as **HARD ERRORS** blocking `PASS` — never mix hyper-dense CAD utility props next to crude box/cylinder hero props!"
    )

    if web_on:
        url_lines = (
            "\n".join(f"     - `{u}`" for u in ref_urls)
            if ref_urls
            else "     - *(No fixed URL supplied — search Google Maps / Street View, official website & spec photos for this subject)*"
        )
        web_section = (
            "   - **[WEB & LOCATION RESEARCH: ON]** — Use web search / browser tools before modeling to inspect the real-world building, site, or product:\n"
            f"{url_lines}\n"
            "     - Verify exact real-world dimensions, frontage/story heights, umbrella & awning styles/colors/branding, patio & interior seating, signage typography, lighting fixtures, rooftop/aerial HVAC & parapets, and adjacent street context.\n"
            "     - Save any additional verified photo angles into `<asset_dir>/references/` via `vforge add-ref` (so `vforge qa` checks them in `ref_comparison.png`), and when building interior wall art use `image-generator` (when available) for crisp museum-grade fine-art prints rather than flat vector cartoons."
        )
    else:
        web_section = (
            "   - *(Web & Location Research is OFF by default. Pass `--web-research` / `--ref-url \"<Google Maps or Website URL>\"` or toggle `Allow Web & Street-View Research` in Studio UI to authorize online verification of real-world dimensions, Street View, umbrellas, awnings & interiors.)*"
        )

    if persp_refs and not ortho_refs:
        ref_strategy = (
            "   - **Perspective Reference Workflow (NO Ortho Blueprint Grid):** All attached images are real perspective photos. "
            "Use matched Blender perspective cameras (`vflib.refs.load_references(THIS_DIR)` or `refs.add_perspective_ref_camera(...)` "
            "with matching focal length `28mm`/`35mm`/`50mm` and real eye-level/3-4 viewpoints) so `vforge qa` renders exact matched camera pairs in `renders/ref_comparison.png`."
        )
    elif ortho_refs and not persp_refs:
        grid_note = " with `--ortho-grid` enabled" if ortho_grid else " (optional `--ortho-grid` available)"
        ref_strategy = (
            f"   - **Ortho Blueprint Workflow:** Load 1:1m orthographic blueprint planes via `refs.load_references(THIS_DIR, show_ortho_grid={ortho_grid})`{grid_note}."
        )
    elif persp_refs and ortho_refs:
        ref_strategy = (
            "   - **Hybrid Reference Workflow:** `refs.load_references(THIS_DIR)` automatically mounts `ortho_blueprint` images on 1:1m ortho planes "
            "and spawns matched `VF_RefCam_*` perspective cameras (with camera background overlay) for all perspective photos!"
        )
    else:
        ref_strategy = "   - Call `refs.load_references(THIS_DIR)` if references are added later."

    extra_skill = (
        "`velum-in-place-retexture`, "
        if is_retexture
        else (
            "`velum-weapons-firearms`, "
            if is_weapon
            else (
                "`velum-architecture-environments`, "
                if is_arch
                else (
                    "`velum-ugc-accessories`, "
                    if is_ugc
                    else ("`velum-organic-species`, " if c_kind == "organic" else "")
                )
            )
        )
    )
    if hp_on:
        bot_hp_line = (
            "     - 3D Botanicals (`include_botanics=ON`): `20–24`-seg curved ringed palm trunks with `14–18` arching fronds × `16–22` pairs of `3`-seg curved V-folded leaflets; dense multi-branch shade trees & lush 3D hedges/bougainvillea (`40k–250k+` botanical tris expected).\n"
            if bot_on
            else "     - 3D Botanicals: `OFF` (`include_botanics=False` — do not add greenery unless opted in).\n"
        )
        budget_rule = (
            "**[HIGH-POLY UNCAPPED MODE: ON — NO 300k / 20k TRI CAP]**\n"
            "   - Use `--profile game --high-poly --max-tris 0` (unlimited BVH & geometry budget — ignore any 300k scene limit or 20k per-part limit). Keep repeating props as linked `Mesh` instances (`vf_asset_set`, `vf_instanced = True`) and split any merged multi-prop object strictly for clean 2K PBR UV texel density — NEVER decimate or slash radial segments to chase a tri limit.\n"
            f"   - **Tier-Calibrated Geometry Floors (Active Tier `{resolved_tier}` — {tier_meta['label']}):**\n"
            f"     - Hero furniture, tabletops, cushions, barstools, rings & globes: `{tier_meta['hero_segs']}` radial segments (`{tier_meta['bevel_segs']}` bevel segments); curved bentwood tubes & splayed legs: `{min(int(tier_meta['hero_segs']), max(int(tier_meta['min_n_eff']), int(tier_meta['tube_segs'])))}` segs + Centripetal Catmull-Rom smoothing (`vflib.quadflow.add_spline_tube(..., substeps={tier_meta['substeps']})`). NEVER hardcode higher radial loop counts (`24`/`32`/`36`) when a lower Detail Tier is active!\n"
            f"     - Tableware, wine glasses, cups, bottles & brass sconces: `<= {tier_meta['hero_segs']}` radial segments (`>= 80%` `Alt+J` quad recovery).\n"
            f"     - Architectural trim, window frames/sills, columns & copings: continuous welded `vflib.arch` profiles + micro-beveled edges (`{tier_meta['bevel_segs']}` bevel segments) and smooth `{tier_meta['arch_fillet_segs']}`-seg curved arches & Art Deco quatrefoil breeze blocks (`vflib.arch.add_breeze_block_screen(..., style=\"quatrefoil\")`).\n"
            f"{bot_hp_line}"
            f"     - Critic Rule: faceted low-segment cylinders (`< {tier_meta['min_n_eff']}` segs on hero props), over-segmented hardcoded loops (`> {tier_meta['hero_segs']}` segs), or un-beveled boxy trim are `[MAJOR]` defects that block `10.0 / 10`."
        )
    else:
        datum_txt = (
            "multi-datum grounding (`Z_ROAD`, `Z_SW`, `Z_FLOOR_INT`, `Z_CEILING_INT`)"
            if roads_on
            else "flush building grounding (`Z = 0.0000 m` walls with ZERO apron/road/curb, `Z_FLOOR_INT`, `Z_CEILING_INT`)"
        )
        bot_txt = ", 3D curved botanicals (`deconflict_botanical_islands`)" if bot_on else ""
        base_rule = (
            f"Real-world meter scale (`+Y` forward, `+Z` up, `ground_objects_safe`), {datum_txt}, `2D` obstacle clearances, structured `FIXED` quad-flow furniture (`>= 80%` `Alt+J` quads){bot_txt}, modular Outliner instancing + `vf_asset_set` (if any object exceeds `20k` tris because repeated/separable items like 2+ stools or chairs are joined together, split them into separate linked instances or sub-parts before reducing detail), and `--profile game --max-tris 300000`."
            if is_arch
            else (
                "Author & QA strictly in `1:1 m` real physical meters (NEVER `ARCH_SCALE = 4.0x`), `<= 4,000` tris (`1,200-3,800` target) on `1` single watertight `Handle` mesh with `1` material slot, `1` UVMap in `[0, 1]` (`uv_coverage >= 45%`), `< 2 mm` details texture-only on `1024x1024` `SurfaceAppearance`, canonical Roblox Attachment, R15+Rthro bounds/fit-cage verification (`--profile roblox-ugc`), and `export_roblox_ugc` (`3.5714` studs/m)."
                if is_ugc
                else "Real-world meter scale (`+Y` forward, `+Z` up, `ground_objects_safe`), `< 20,000` tris per `MeshPart` (`--profile roblox` — if any object exceeds `20k` tris because repeated/separable items like 2+ stools or props are joined together, split them into separate linked instances or sub-parts first instead of lowering detail), `>= 1.6 mm` wall thickness, positive signed volume normals, and `0` BVH shell breaches."
            )
        )
        budget_rule = (
            f"{base_rule}\n"
            "   - *(High-Poly Uncapped Mode is OFF by default. Pass `--high-poly`, toggle `High-Poly Photorealistic Mode` in Studio UI, or explicitly request High-Poly Uncapped Mode in your prompt to remove the 300k/20k tri caps and auto-bump `standard` detail tier to `high`.)*"
        )

    is_hospitality = is_arch and methodology.subcategory == "hospitality_cafe"
    if is_hospitality:
        arch_craft_rules = (
            "\n   - **Mandatory Architectural Craft, Lighting & Separation Rules (Hospitality / Cafe + Universal Arch):**\n"
            "     - **Patio/Bistro Chairs, Lounge Armchairs, Tables, Barstools & Banquettes (Canonical `vflib.quadflow` Primitives — ZERO Floating Legs or Boxy Bricks):** Use `vflib.quadflow.add_parisian_bistro_chair(...)`, `add_parisian_bistro_table(...)`, `add_swivel_barstool(...)`, `add_lounge_armchair(...)`, and `add_channel_tufted_banquette(...)` / `add_lofted_tube(...)` as your canonical architectural furniture helpers. When building any custom chair/seating, **mathematically lock leg-to-seat-hoop contact (`hypot(leg_x, leg_y) == R_seat`)** so all 4 curved legs sweep cleanly INTO the underside of the seat hoop & tuck inward (ZERO floating air gaps between legs and seat rim, ZERO flat chopped top stubs, circular stretcher ring penetrating legs directly with turned collars), give secondary/balcony/lobby lounge chairs smooth Catmull-Rom frames + lofted cushions (`add_lounge_armchair`, never kinked stick-wire + bricks), and NEVER build couches out of raw `add_quad_grid_box` bricks.\n"
            "     - **Never Merge Movable Furniture Into Walls/Windows:** Keep EVERY chair, balcony/lobby lounge seat, couch, stool, table, and movable planter as its own separate linked furniture instance in a furniture collection — NEVER join seating into structural wall or window meshes.\n"
            "     - **Zero Wall / Window-Reveal Holes:** Build continuous welded shells via `vflib.arch.WallShellBuilder` with real through-wall `OpeningRecord` cutouts; every window/doorway jamb, header, and sill MUST physically seal/overlap adjacent solid masonry piers and lintels (`>= 2–3 cm` overlap on all 4 sides — zero see-through air gaps and zero solid-wall backdoors!).\n"
            "     - **Separate Emissive Bulb Object (`sc_role=\"neon\"`) & Zero Ceiling/Wall Clipping on EVERY Light/Lamp:** Use `vflib.quadflow.build_pendant_with_neon_bulb_meshes` / `build_recessed_downlight_with_neon_bulb_meshes` / `spawn_fixture_with_neon_bulb` (or equivalent pair) so every pendant, chandelier, wall sconce, picture light, recessed ceiling LED, lantern, candle flame, or streetlamp keeps its glowing bulb/lens/flame as a **separate mesh object** (`<Fixture>_Bulb`, `sc_role = \"neon\"`, `vf_is_bulb = True`, excluded automatically from PBR baking by `bake.group_objects_by_asset_set`) distinct from its housing for independent Roblox `Enum.Material.Neon` assignment — and mount canopies/bezels/backplates flush (`+0.000 m`) against `Z_CEILING_INT` or wall face (verified by `vflib.integrity.audit_lighting_fixtures`, NEVER clipping upward through the ceiling slab!).\n"
            "     - **3D Stepped Framed Art, Connected Joints & Zero Sinking/Clipping:** Build framed art with stepped `vflib.quadflow.add_mitered_frame(..., front_inset=0.007, step_depth=0.009)` + brass fillet + recessed mat + realistic art prints (never flat stick cartoons); lock 4-spoke offset torus footrest rings, zero-overhang cast T-collars, bolted backrest flanges, 360°-locked woven chair backs, and downward-pitched awnings; verify `0` sinking / `0` prop clipping via `vflib.integrity.audit_grounding_and_clearances(...)`."
        )
    elif is_arch:
        arch_craft_rules = (
            f"\n   - **Mandatory Architectural Craft, Glass Separation & Lighting Rules (`{methodology.subcategory}`):**\n"
            "     - **Never Merge Movable Furniture/Equipment Into Walls/Windows & Separate `*_Glass`:** Keep EVERY prop/fixture separate from walls, keep every glass pane on a dedicated `*_Glass` mesh (`sc_role=\"glass\"`, `separate_glass=True` — zero mixed glass+opaque meshes!), and build all stocked props with sculpted textured `vflib.props` / `vflib.quadflow` / `cad_bridge` primitives (ZERO untextured boxes/cylinders and ZERO Parisian bistro leakage into non-hospitality buildings!).\n"
            "     - **Zero Wall / Window-Reveal Holes:** Build continuous welded shells via `vflib.arch.WallShellBuilder` with real through-wall `OpeningRecord` cutouts; every window/doorway jamb, header, and sill MUST physically seal/overlap adjacent solid masonry piers and lintels (`>= 2–3 cm` overlap on all 4 sides — zero see-through air gaps and zero solid-wall backdoors!).\n"
            "     - **Separate Emissive Bulb Object (`sc_role=\"neon\"`) & Zero Ceiling/Wall Clipping on EVERY Light/Lamp:** Use `vflib.quadflow.build_pendant_with_neon_bulb_meshes` / `build_recessed_downlight_with_neon_bulb_meshes` / `spawn_fixture_with_neon_bulb` so every light keeps its glowing bulb/lens as a separate `sc_role = \"neon\"`, `vf_is_bulb = True` mesh mounted flush against `Z_CEILING_INT` or wall face (verified by `vflib.integrity.audit_lighting_fixtures`)."
        )
    else:
        arch_craft_rules = "\n   - **Lighting & Part Separation Rule:** If the asset includes any light source, lamp, beacon, or emissive lens, keep the glowing bulb/lens as its own separate mesh object (`sc_role = \"neon\"`, `vf_is_bulb = True`) flush-mounted with zero clipping (and keep any transparent glass separate on `*_Glass`, `sc_role = \"glass\"`)."

    methodology_rules_txt = "\n".join(f"     - {r}" for r in methodology.construction_rules[:6])
    methodology_bans_txt = "\n".join(f"     - {b}" for b in methodology.anti_pattern_banlist[:4])
    methodology_section = (
        f"\n   - **[SUBCATEGORY METHODOLOGY: `{methodology.kind}` / `{methodology.subcategory}` — {methodology.label}]**\n"
        f"     - **Proportion Grammar Keys (`asset_brief.json`):** {', '.join(f'`{k}`' for k in methodology.proportion_grammar)}\n"
        f"     - **Enabled Audits:** {', '.join(f'`{a}`' for a in methodology.enabled_audits)}\n"
        f"     - **Construction Rules:**\n{methodology_rules_txt}\n"
        f"     - **Anti-Pattern Banlist:**\n{methodology_bans_txt}"
    )
    if is_weapon:
        methodology_section += "\n" + render_weapon_part_guides_markdown(methodology.subcategory, compact=True)

    qa_flags = f"--profile {qa_profile}"
    if hp_on:
        qa_flags += " --high-poly --max-tris 0"
    elif qa_profile == "game":
        qa_flags += " --max-tris 300000"
    elif qa_profile == "roblox-ugc":
        qa_flags += " --max-tris 4000"
    qa_flags += f" --forward-axis +Y --detail-tier {resolved_tier}"
    if ortho_grid and ortho_refs:
        qa_flags += " --ortho-grid"
    if review_cfg["enabled"]:
        qa_flags += " --snapshot-iteration"

    bake_cmd = f'vforge bake "{asset_dir / "bake_lod_variants.py"}"'
    if lods_on:
        bake_cmd += " --lods"
    if variants_on:
        bake_cmd += " --variants"

    if variants_on and lods_on:
        bake_heading = f"Bake Dedicated `{bake_res}x{bake_res}` Per-Set Cycles GPU PBR Maps, Variants & Instance-Aware `LOD0`–`LOD3`"
        bake_inspect = "`renders/variants_lineup.png`, `renders/lod_comparison_sheet.png`"
    elif variants_on:
        bake_heading = f"Bake Dedicated `{bake_res}x{bake_res}` Per-Set Cycles GPU PBR Maps & Multi-Palette Variants (LODs OFF)"
        bake_inspect = "`renders/variants_lineup.png` (skip `LOD1–LOD3` — `generate_lods=False`)"
    elif lods_on:
        bake_heading = f"Bake Dedicated `{bake_res}x{bake_res}` Per-Set Cycles GPU PBR Maps (Single Primary Finish) & Instance-Aware `LOD0`–`LOD3`"
        bake_inspect = "`renders/blender-render-check.png` and `renders/lod_comparison_sheet.png` (single primary finish — `generate_variants=False`)"
    else:
        bake_heading = f"Bake Dedicated `{bake_res}x{bake_res}` Per-Set Cycles GPU PBR Maps (Single Primary Finish — Variants & LODs OFF)"
        bake_inspect = "`renders/blender-render-check.png` (single primary finish only — skip alternate palettes & `LOD1–LOD3`)"

    macro_inspect_line = (
        "   - **Mandatory Close-Up Macro Inspection:** Before finishing or rating `10.0 / 10`, render and visually inspect close-up macro views of: (1) continuous welded walls, parapet step-downs & mitered trim, (2) real through-wall doors (hinge reveal/astragal & animated sectional bay door elbow/seal), (3) barstool, bistro/balcony chair & banquette joints + 3D framed art, (4) ceiling/wall light mount flushness + separate bulb mesh, and (5) window-to-wall reveal seams (zero wall holes)!"
        if is_arch
        else "   - Visually inspect `renders/qa_contact_material.png`, `renders/qa_contact_diagnostic.png`, and `renders/ref_comparison.png` (plus macro close-ups of joints/hardware/bulbs)!"
    )

    if review_cfg["enabled"]:
        focus_line = f"\n   - Critic Focus Notes: {review_cfg['focus_notes']}" if review_cfg.get("focus_notes") else ""
        qa_warn_req = " and `0` Warnings" if review_cfg["require_zero_qa_warnings"] else ""
        review_section = (
            f"5. **Optional Iterative Critic & Honest Rating Loop (`ENABLED` — Strict Target `10.0 / 10`, Never Proceed Below `10/10`):**\n"
            f"   - After inspecting ALL rendered views (`renders/ref_comparison.png`, `renders/qa_contact_material.png`, `renders/qa_contact_diagnostic.png`, individual `renders/refcam_*.png`, and close-up macro views) against every reference photo + `qa_report.json`:\n"
            f"   - Write a brutally honest **Iteration N Review — Honest Rating: X.X / 10** (NO grade inflation — explicitly list strengths AND categorized defects such as boxy props, detail-density disparity, wall holes, solid-wall backdoors, ceiling-clipped lights, merged furniture, disconnected joints, faceted low-segment props, buried windows, clipping props, blurry signage, floating parts, or UV overlaps).{focus_line}\n"
            f"   - **Strict Always-10/10 Rule:** Rate yourself honestly from `0` to `10` until the outcome genuinely becomes a `10 out of 10`. It should look brilliant. Do not rush, do not fake or inflate the rating, and **NEVER stop, approve, or proceed to Stage 5 baking below `10.0 / 10`** (even `9.0`, `9.5`, or `9.6` must keep iterating!).\n"
            f"   - Persist every iteration review so Velum Forge tracks progression & builds `reviews/iteration_progression.png`:\n"
            f"     `vforge review log \"{asset_dir}\" --score <X.X> --summary \"...\" --strength \"...\" --defect \"Category|major|Defect|Exact fix\"`\n"
            f"   - Keep iterating (fixing all defects and geometric QA issues) until **Honest Rating == 10.0 / 10**, `0` unresolved defects, and **QA PASS (`0` Errors{qa_warn_req})**.\n\n"
            f"6. **{bake_heading}:**\n"
            f"   - Run: `{bake_cmd}` (`isolate_for_ao=True`, Dual-UV `GraphicUV`, clean Outliner with `0` `_src` suffixes) and inspect {bake_inspect}, and `reviews/iteration_progression.png`."
        )
    else:
        review_section = (
            f"5. **{bake_heading}:**\n"
            f"   - *(Iterative Rating Review Loop is `OFF` for this asset — single-pass QA mode. Toggle it ON anytime with `vforge review config \"{asset_dir}\" --enable` — when enabled, target is always `10.0 / 10`.)*\n"
            f"   - Run: `{bake_cmd}` (`isolate_for_ao=True`, Dual-UV `GraphicUV`, clean Outliner with `0` `_src` suffixes) and inspect {bake_inspect}."
        )

    if is_retexture:
        retex_meta = spec.get("retexture") or {}
        src_b = retex_meta.get("source_blend") or "<path/to/source.blend>"
        tgt_obj = retex_meta.get("target_object") or "<active/selected MESH object>"
        tex_dir_hint = retex_meta.get("textures_out_dir") or f"{asset_dir / f'textures_{slug}'}"
        in_place_on = bool(retex_meta.get("in_place", True))
        return (
            f"Retexture, UV-unwrap, and engrave an EXISTING Blender object (`{title}` — subcategory `{methodology.subcategory}`) "
            f"DIRECTLY inside its source `.blend` using the Velum Forge `retexture` pipeline:\n"
            f"- Asset Spec: `{spec_file}` | Stage 0 Brief: `{asset_dir / 'asset_brief.json'}`\n"
            f"- Source `.blend`: `{src_b}` | Target Object: `{tgt_obj}` | Mode: `{'IN-PLACE (with automatic .pre_retexture backup)' if in_place_on else 'SIDE-CAR .blend'}`\n"
            f"- Textures Output Dir: `{tex_dir_hint}` (`{bake_res}x{bake_res}` PBR + 16-bit Height)\n"
            f"- Prompt: {prompt}\n"
            f"- Extracted Reference Palette: {pal}\n"
            f"- Reference Images:\n{ref_lines}\n\n"
            f"MANDATORY IN-PLACE RETEXTURE WORKFLOW (read `velum-in-place-retexture`, `velum-pbr-bake-lods`, and `docs/BLENDER_52_GOTCHAS.md` first):\n"
            f"1. **Live Blender MCP Hybrid & 100% Source `.blend` Preservation:** If a live `Blender` MCP server is connected (`ping` succeeds), run `vflib.retexture.build_mcp_inspect_snippet()` via `execute_code` first to read exact open `filepath`, `is_dirty`, and `active_object` (save before baking if dirty). NEVER call `core.reset_scene_with_project_layout()`, delete sibling objects/collections/scenes/workspaces, or alter project units, render engine, color management, or target transform. Wrap baking inside `with vflib.retexture.preserve_source_blend_context(sc, target_obj=ob):` and check `detect_newer_blender_autosave(source_blend)`.\n"
            f"2. **Zero-Stretch Conformal UV Unwrap:** Resolve target via `vflib.retexture.resolve_target_object(\"{tgt_obj}\")` and unwrap via `vflib.retexture.unwrap_conformal_by_regions(...)` with hero-weighted upright `+U/+V` allocation for engraved/painted faces.\n"
            f"3. **1:1 Ridge-Snapped Artwork & Typography (ZERO Dotted Photo Thresholding):** Trace reference engravings/insignia curve-for-curve via `vflib.retexture.build_ridge_field` + `trace_ridge_curve` and visually verify 3 macro-zoom red-overlay tiles (`< 0.5 px` lock) BEFORE baking.\n"
            f"4. **Power-Safe Cycles GPU Bake + Substance Painter-Parity Engraving:** Always run heavy GPU baking via `vforge run \"{asset_dir / f'retexture_{slug}.py'}\" --blend \"{src_b}\" -- --object \"{tgt_obj}\" {'--in-place' if in_place_on else '--no-in-place'}` using `build_averaged_normal_bake_cage`, `bake_selected_to_active_pass` (2x supersampled; bake high-metallic `BaseColor` via `EMIT`, never `DIFFUSE`), and `inject_substance_engraving_maps(..., gain=19.0)` (full `[0..255]` OpenGL Scharr V-carve normals + `142->0` Displacement + 16-bit `Height.png`).\n"
            f"5. **Wire, Save In-Place & Live-Reload Viewport:** Call `wire_substance_pbr_material(...)`, pass `audit_no_flat_untextured_regions(...)` + bottom render, verify via 6-panel close-up sheet, and save via `save_source_blend_safely(..., in_place={in_place_on}, backup=True)`. If `Blender` MCP is active, call `build_mcp_live_reload_snippet(\"{src_b}\")` via `execute_code` + `get_viewport_screenshot` for instant live reload (otherwise prompt user to click `File -> Revert`)."
            f"{methodology_section}"
        )

    return (
        f"Build and refine the Velum Forge 3D asset **{title}** (`{slug}`, archetype=`{kind}`, subcategory=`{methodology.subcategory}`, target_length=`{length_m} m`, detail_tier=`{resolved_tier}`) "
        f"in `{asset_dir}` following the Velum Forge v2.0 First-Try Quality Pipeline:\n\n"
        f"{grill_me_section}"
        f"1. **Stage 0 — Forensic Spec, `vforge analyze-ref` & Inspect Every Reference Image First:**\n"
        f"   - Spec JSON: `{spec_file}` | Asset Brief: `{asset_dir / 'asset_brief.json'}`\n"
        f"   - Run Stage 0: `vforge analyze-ref \"{asset_dir}\"` -> `vforge brief \"{asset_dir}\" --write-brief`\n"
        f"   - User Description: {prompt}\n"
        f"   - Extracted Reference Palette: {', '.join(pal)}\n"
        f"   - Reference Images (visually inspect EVERY image & `references/grid_*.png` before modeling!):\n{ref_lines}\n"
        f"{ref_strategy}\n"
        f"{opt_in_section}\n"
        f"{web_section}\n\n"
        f"2. **Read Velum Forge Skills & Guardrails (`{REPO_ROOT}`):**\n"
        f"   - Activate `velum-3d-workflow`, {extra_skill}`velum-cad-brep`, `velum-organic-species`, and `velum-pbr-bake-lods`.\n"
        f"   - Engine imports: `sys.path.insert(0, r\"{BLENDER_ENGINE_DIR}\")` -> `from vflib import arch, bake, core, detail, doors, export, gameready, integrity, lod, mats, props, quadflow, ref_audit, refs, ugc, weapons`.\n"
        f"   - Always save `.blend` scenes via `vflib.core.save_blend_framed(...)` so every 3D viewport frames the asset cleanly on open (never off-screen in Project Americas workspaces).\n\n"
        f"3. **Author Bespoke Geometry & Shaders (`build_{slug}.py` + `bake_lod_variants.py`):**\n"
        f"   - {budget_rule}{methodology_section}{detail_cohesion_section}{arch_craft_rules}\n\n"
        f"4. **Stage 2.5 & Stage 4 — Software-First Zero-Token Verify + Fast QA + All-Sides Macro Audit (`PASS` 0 Errors, 0 Warnings):**\n"
        f"   - Stage 2.5 Blockout Lock: `vforge verify-ref \"{asset_dir / f'build_{slug}.py'}\"` (or `vforge autofit \"{asset_dir}\" --apply` if `tunable_params` are defined — 0 LLM tokens!)\n"
        f"   - Stage 4A Software-First Verify (~90% fewer tokens): `vforge verify \"{asset_dir}\" --mode hybrid --autofix --compact` — fix all numeric `top_defects` (bevels, slivers, PBR realism, Object-ID attributed parts) WITHOUT opening PNGs while `vision_required == false`!\n"
        f"   - Stage 4A Fast Check (10 s): `vforge qa \"{asset_dir / f'build_{slug}.py'}\" {qa_flags} --fast`\n"
        f"   - Stage 4B Full Visual QA: `vforge qa \"{asset_dir / f'build_{slug}.py'}\" {qa_flags}`\n"
        f"   - Once software gates pass (`vision_required == true`), inspect `.velum_live/verify_signoff_card.jpg` (or `renders/qa_contact_material.png`, `renders/qa_contact_diagnostic.png`, and `renders/ref_comparison.png` in `full_critic` mode).\n"
        f"{macro_inspect_line}\n\n"
        f"{review_section}\n"
        f"   - Stage 6B Post-Export Verification: `vforge verify-export \"{asset_dir}\"`"
    )


def generate_parametric_scripts(
    asset_dir: Path,
    *,
    slug: str,
    title: str,
    kind: str,
    prompt: str,
    length_m: float | None = None,
    subcategory: str | None = None,
    ugc_type: str | None = None,
    references: list[dict[str, Any]],
    reference_urls: list[str] | str | None = None,
    allow_web_research: bool = False,
    profile: str = "auto",
    bake_res: int | None = None,
    ortho_blueprint_grid: bool = False,
    review_loop: dict[str, Any] | None = None,
    rate_to_ten: bool | None = None,
    high_poly_uncapped: bool = False,
    include_botanics: bool = False,
    include_roads: bool = False,
    generate_lods: bool = False,
    generate_variants: bool = False,
    detail_tier: str | None = None,
    detail_overrides: dict[str, Any] | list[str] | str | None = None,
    source_blend: str | None = None,
    target_object: str | None = None,
    in_place: bool = True,
    textures_out_dir: str | None = None,
) -> dict[str, str]:
    """Write reference-calibrated multi-part `build_<slug>.py` + `bake_lod_variants.py` + `asset_spec.json` + `asset_brief.json`."""
    asset_dir.mkdir(parents=True, exist_ok=True)
    hp_on = bool(high_poly_uncapped)
    bot_on = bool(include_botanics)
    roads_on = bool(include_roads)
    lods_on = bool(generate_lods)
    variants_on = bool(generate_variants)
    resolved_tier = normalize_detail_tier(detail_tier, high_poly=hp_on)

    c_kind = canonical_kind(kind)
    sub_hint = subcategory or (ugc_type if c_kind == "ugc" else None)
    methodology = resolve_methodology(kind, subcategory=sub_hint, prompt=prompt)
    resolved_ugc_type = (ugc_type or methodology.subcategory) if c_kind == "ugc" else None
    resolved_length_m = float(length_m) if length_m is not None else (0.35 if c_kind == "ugc" else DEFAULT_KIND_LENGTHS.get(kind, methodology.default_length_m))
    resolved_bake_res = int(bake_res) if bake_res is not None else (methodology.default_bake_res if c_kind in ("ugc", "retexture") else 2048)

    if profile == "auto":
        if c_kind == "ugc":
            resolved_profile = "roblox-ugc"
        elif hp_on or kind in ("building", "arch") or c_kind == "building":
            resolved_profile = "game"
        else:
            resolved_profile = methodology.qa_profile or "roblox"
    else:
        resolved_profile = profile
    spec_path = write_asset_spec(
        asset_dir,
        slug=slug,
        title=title,
        kind=kind,
        subcategory=methodology.subcategory,
        ugc_type=resolved_ugc_type,
        prompt=prompt,
        length_m=resolved_length_m,
        profile=resolved_profile,
        bake_res=resolved_bake_res,
        rate_to_ten=rate_to_ten,
        high_poly_uncapped=hp_on,
        include_botanics=bot_on,
        include_roads=roads_on,
        generate_lods=lods_on,
        generate_variants=variants_on,
        detail_tier=resolved_tier,
        detail_overrides=detail_overrides,
        references=references,
        reference_urls=reference_urls,
        allow_web_research=allow_web_research,
        ortho_blueprint_grid=ortho_blueprint_grid,
        review_loop=review_loop,
        source_blend=source_blend,
        target_object=target_object,
        in_place=in_place,
        textures_out_dir=textures_out_dir,
    )
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    brief_info = build_asset_brief(
        asset_dir,
        kind=kind,
        subcategory=methodology.subcategory,
        prompt=prompt,
        ugc_type=resolved_ugc_type,
        run_ref_analysis=bool(references),
    )
    length_m = resolved_length_m
    bake_res = resolved_bake_res
    pal = spec["extracted_palette"]
    c_primary = pal[0] if len(pal) > 0 else "#0E7490"
    c_secondary = pal[1] if len(pal) > 1 else "#EAB308"
    c_belly = pal[2] if len(pal) > 2 else "#F1F5F9"
    c_accent = pal[3] if len(pal) > 3 else "#1E293B"

    ref_aspect = next((r["subject_aspect_w_over_h"] for r in references if r.get("subject_aspect_w_over_h")), None)
    pascal = pascal_case(slug)
    bl_engine = str(BLENDER_ENGINE_DIR).replace("\\", "\\\\")
    cad_engine = str(CAD_ENGINE_DIR).replace("\\", "\\\\")

    build_py = asset_dir / f"build_{slug}.py"
    bake_py = asset_dir / "bake_lod_variants.py"

    if c_kind == "retexture":
        from .scaffold import scaffold_asset

        scaff = scaffold_asset(
            "retexture",
            slug,
            asset_dir.parent,
            subcategory=methodology.subcategory,
            prompt=prompt,
            detail_tier=resolved_tier,
            detail_overrides=detail_overrides,
            source_blend=source_blend,
            target_object=target_object,
            in_place=in_place,
            textures_out_dir=textures_out_dir,
        )
        # Re-write spec_path with full staged references & palettes preserved
        write_asset_spec(
            asset_dir,
            slug=slug,
            title=title,
            kind=kind,
            subcategory=methodology.subcategory,
            prompt=prompt,
            length_m=resolved_length_m,
            profile=resolved_profile,
            bake_res=resolved_bake_res,
            rate_to_ten=rate_to_ten,
            high_poly_uncapped=hp_on,
            include_botanics=bot_on,
            include_roads=roads_on,
            generate_lods=lods_on,
            generate_variants=variants_on,
            detail_tier=resolved_tier,
            detail_overrides=detail_overrides,
            references=references,
            reference_urls=reference_urls,
            allow_web_research=allow_web_research,
            ortho_blueprint_grid=ortho_blueprint_grid,
            review_loop=review_loop,
            source_blend=source_blend,
            target_object=target_object,
            in_place=in_place,
            textures_out_dir=textures_out_dir,
        )
        return {
            "slug": slug,
            "dir": str(asset_dir),
            "spec": str(spec_path),
            "brief": str(brief_info["brief_path"]),
            "build_script": scaff["retexture_script"],
            "retexture_script": scaff["retexture_script"],
            "bake_script": "",
        }

    if c_kind == "organic":
        depth_ratio = round(max(0.16, min(0.42, 0.82 / ref_aspect)), 3) if ref_aspect and ref_aspect > 1.2 else 0.24
        build_py.write_text(
            f'''"""Velum Forge Reference-Calibrated Organic Species — {title} (`{length_m} m` LOA).

Prompt: {prompt}
Reference Palette: {pal} | Calibrated Depth Ratio: {depth_ratio}
"""
from __future__ import annotations

import math
import os
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if "{bl_engine}" not in sys.path:
    sys.path.insert(0, "{bl_engine}")

from vflib import core, gameready, integrity, mats, refs  # noqa: E402

LOA = {float(length_m):.4f}
DEPTH_RATIO = {depth_ratio}
SNOUT_Y = LOA * 0.48
PEDUNCLE_Y = -LOA * 0.31
TAIL_Y = -LOA * 0.52


def clear_scene_and_setup_units() -> None:
    core.reset_scene_with_project_layout()


def _unwrap_clean(ob: bpy.types.Object) -> None:
    core.ensure_object_mode()
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(58.0), island_margin=0.012, scale_to_bounds=False)
    bpy.ops.uv.pack_islands(rotate=True, margin=0.010)
    bpy.ops.object.mode_set(mode="OBJECT")
    ob.select_set(False)


def _tube_with_caps(rings: list[list[Vector]], cap_a: Vector, cap_b: Vector) -> bmesh.types.BMesh:
    bm = bmesh.new()
    va = bm.verts.new(cap_a)
    bm_r = [[bm.verts.new(p) for p in r] for r in rings]
    vb = bm.verts.new(cap_b)
    nc = len(bm_r[0])
    for j in range(nc):
        jn = (j + 1) % nc
        bm.faces.new((va, bm_r[0][jn], bm_r[0][j]))
    for i in range(len(bm_r) - 1):
        for j in range(nc):
            jn = (j + 1) % nc
            bm.faces.new((bm_r[i][j], bm_r[i][jn], bm_r[i + 1][jn], bm_r[i + 1][j]))
    for j in range(nc):
        jn = (j + 1) % nc
        bm.faces.new((bm_r[-1][j], bm_r[-1][jn], vb))
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    integrity.ensure_positive_signed_volume(bm)
    return bm


def _make_mesh_ob(bm: bmesh.types.BMesh, name: str, col: bpy.types.Collection, mat: bpy.types.Material) -> bpy.types.Object:
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    col.objects.link(ob)
    ob["sc_part"] = name
    ob["sc_role"] = "solid"
    _unwrap_clean(ob)
    return ob


def _contours(u: float) -> tuple[float, float, float]:
    max_h = LOA * DEPTH_RATIO
    env = math.sin(math.pi * math.pow(max(0.0, min(1.0, u)), 0.62))
    half_h = max(0.014 * LOA, 0.5 * max_h * env)
    half_w = max(0.010 * LOA, 0.22 * max_h * env)
    return -half_h, half_h, half_w


def build_all(collection_name: str = "{pascal}", clear_scene: bool = True, mat_override: dict | None = None):
    if clear_scene:
        clear_scene_and_setup_units()
    col = core.fresh_collection(collection_name)

    m_body = (mat_override or {{}}).get("Body") or mats.pbr("{pascal}_Body", color="{c_primary}", roughness=0.22, metallic=0.35)
    m_fin = (mat_override or {{}}).get("Fins") or mats.pbr("{pascal}_Fins", color="{c_secondary}", roughness=0.28, metallic=0.20)
    m_eye = (mat_override or {{}}).get("Eyes") or mats.pbr("{pascal}_Eyes", color="#090D16", roughness=0.04, metallic=0.10)

    rings = []
    for i in range(1, 96):
        u = i / 96.0
        y = SNOUT_Y - u * (SNOUT_Y - PEDUNCLE_Y)
        zb, zt, hw = _contours(u)
        ring = []
        for j in range(48):
            th = (2.0 * math.pi * j) / 48.0
            zn = 0.5 * (1.0 + math.cos(th))
            z = zb + (zt - zb) * zn
            x = max(0.0012, hw * abs(math.sin(th))) * (1.0 if math.sin(th) >= 0 else -1.0)
            ring.append(Vector((x, y, z)))
        rings.append(ring)
    body = _make_mesh_ob(_tube_with_caps(rings, Vector((0, SNOUT_Y + 0.003, 0)), Vector((0, PEDUNCLE_Y - 0.003, 0))), "Body", col, m_body)

    d_rings = []
    for i in range(1, 56):
        s = i / 56.0
        u = 0.22 + s * 0.62
        y = SNOUT_Y - u * (SNOUT_Y - PEDUNCLE_Y)
        _, zt, _ = _contours(u)
        fh = LOA * 0.095 * math.sin(math.pi * math.pow(s, 0.7))
        d_rings.append([
            Vector((math.sin(2.0 * math.pi * j / 20.0) * max(0.001, 0.0025 * (1.0 - 0.6 * (0.5 * (1.0 - math.cos(2.0 * math.pi * j / 20.0))))),
                    y - 0.02 * s, zt - 0.004 + (0.5 * (1.0 - math.cos(2.0 * math.pi * j / 20.0))) * max(0.004, fh)))
            for j in range(20)
        ])
    y_d0 = SNOUT_Y - 0.22 * (SNOUT_Y - PEDUNCLE_Y)
    y_d1 = SNOUT_Y - 0.84 * (SNOUT_Y - PEDUNCLE_Y)
    dorsal = _make_mesh_ob(_tube_with_caps(d_rings, Vector((0, y_d0, _contours(0.22)[1] - 0.003)), Vector((0, y_d1, _contours(0.84)[1] - 0.003))), "DorsalFin", col, m_fin)

    c_rings = []
    span_z = LOA * DEPTH_RATIO * 0.72
    for i in range(1, 64):
        s = i / 64.0
        v = 2.0 * s - 1.0
        av = abs(v)
        y_l = PEDUNCLE_Y + 0.014 * max(0.0, 1.0 - (av / 0.2) ** 2) - (LOA * 0.16) * (av ** 1.1)
        chord = max(0.012, LOA * 0.065 * (1.0 - 0.55 * av))
        c_rings.append([
            Vector((math.sin(2.0 * math.pi * j / 20.0) * 0.0018,
                    y_l - (0.5 * (1.0 - math.cos(2.0 * math.pi * j / 20.0))) * chord,
                    v * span_z))
            for j in range(20)
        ])
    caudal = _make_mesh_ob(_tube_with_caps(c_rings, Vector((0, TAIL_Y, -span_z)), Vector((0, TAIL_Y, span_z))), "CaudalFin", col, m_fin)

    bm_e = bmesh.new()
    ey = SNOUT_Y - 0.12 * (SNOUT_Y - PEDUNCLE_Y)
    _, _, hw_e = _contours(0.12)
    for side in (-1.0, 1.0):
        bmesh.ops.create_uvsphere(bm_e, u_segments=20, v_segments=14, radius=LOA * 0.016,
                                  matrix=Matrix.Translation((side * (hw_e * 0.88), ey, LOA * 0.018)))
    bmesh.ops.triangulate(bm_e, faces=bm_e.faces[:])
    integrity.ensure_positive_signed_volume(bm_e)
    eyes = _make_mesh_ob(bm_e, "Eyes", col, m_eye)

    meshes = [body, dorsal, caudal, eyes]
    lo, _ = core.world_bbox(meshes)
    if abs(lo.z) > 1e-7:
        for o in meshes:
            o.data.transform(Matrix.Translation((0, 0, -lo.z)))
            o.data.update()

    errs = integrity.verify_socket_contact(body, meshes, forbid_medial_cross_names={{"Eyes"}})
    if errs:
        raise RuntimeError("Integrity check failed: " + "; ".join(errs))

    refs.load_references(THIS_DIR, subject_objects=meshes)
    gameready.validate(meshes)
    return col, meshes


def main() -> int:
    _, meshes = build_all()
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(THIS_DIR, "{slug}.blend"))
    bpy.ops.export_scene.gltf(filepath=os.path.join(THIS_DIR, "{slug}.glb"), export_format="GLB", export_apply=True)
    return 0


if __name__ == "__main__":
    main()
''',
            encoding="utf-8",
        )
    elif c_kind == "ugc":
        ugc_sub = resolved_ugc_type or "hat"
        build_py.write_text(
            f'''"""Velum Forge Roblox UGC Rigid Accessory — {title} (`ugc_type={ugc_sub}`, `1:1 m`, NEVER ARCH_SCALE 4x).

Prompt: {prompt}
Reference Palette: {pal}
"""
from __future__ import annotations

import os
import sys

import bmesh
import bpy

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if "{bl_engine}" not in sys.path:
    sys.path.insert(0, "{bl_engine}")

from vflib import core, detail, gameready, integrity, mats, quadflow, refs, ugc  # noqa: E402

UGC_TYPE = "{ugc_sub}"
DETAIL_TIER = "{resolved_tier}"


def clear_scene_and_setup_units() -> None:
    core.reset_scene_with_project_layout()


def build_all(collection_name: str = "{pascal}", clear_scene: bool = True, mat_override: dict | None = None):
    if clear_scene:
        clear_scene_and_setup_units()
    tier = detail.set_active_tier(DETAIL_TIER)
    col = core.fresh_collection(collection_name)

    spec_ugc = ugc.UGC_SPECS[UGC_TYPE]
    att_name = spec_ugc["attachments"][0]
    dummy_res = ugc.spawn_r15_reference_dummy(scale="normal", mount_attachment_name=att_name, mount_attachment_loc=(0.0, 0.0, 0.0))
    ugc.spawn_ugc_bounds_cage(UGC_TYPE, scale="normal", attachment_loc=(0.0, 0.0, 0.0), attachment_name=att_name)

    ov = mat_override or {{}}
    m_main = ov.get("Handle") or mats.pbr("{pascal}_Primary", color="{c_primary}", roughness=0.42, metallic=0.08)

    bm = bmesh.new()
    if UGC_TYPE in ("hat", "hair"):
        r_base = min(0.126, max(0.116, {float(length_m):.4f} * 0.34))
        h_dome = min(0.125, max(0.085, {float(length_m):.4f} * 0.28))
        profile_rz = [(r_base, -0.020), (r_base * 0.96, h_dome * 0.25), (r_base * 0.78, h_dome * 0.65), (r_base * 0.42, h_dome * 0.92), (0.0, h_dome)]
        shell_center = (0.0, 0.0, 0.0)
    elif UGC_TYPE == "back":
        profile_rz = [(0.160, -0.140), (0.155, 0.000), (0.120, 0.120), (0.0, 0.160)]
        shell_center = (0.0, -0.165, 0.0)
    elif UGC_TYPE == "front":
        profile_rz = [(0.140, -0.110), (0.135, 0.000), (0.105, 0.095), (0.0, 0.130)]
        shell_center = (0.0, 0.145, 0.0)
    else:
        profile_rz = [(0.165, -0.020), (0.160, 0.020), (0.125, 0.055), (0.0, 0.075)]
        shell_center = (0.0, 0.0, 0.0)
    ugc.add_curved_shell_with_thickness(
        bm,
        profile_rz,
        segs=max(16, tier.hero_segs),
        thickness=0.004,
        rx_scale=1.0,
        ry_scale=1.06,
        center=shell_center,
        mat_idx=0,
    )
    quadflow.ensure_all_islands_outward(bm)
    handle = quadflow.finalize_part(bm, "{pascal}_Handle", col, mats=[m_main], smooth=True, sharp_angle=42.0, asset_set="ugc_handle")
    handle["vf_detail_class"] = "hero_prop"

    att_ob = ugc.add_ugc_attachment(att_name, col, loc=(0.0, 0.0, 0.0), parent_ob=handle)

    meshes = [handle]
    refs.load_references(THIS_DIR, subject_objects=meshes)
    audit = ugc.audit_ugc_compliance_and_fit(meshes, ugc_type=UGC_TYPE, attachment_ob=att_ob, dummy_obs=dummy_res["objects"], scale_mode="normal")
    if audit["errors"]:
        raise RuntimeError("UGC audit failed: " + "; ".join(audit["errors"]))
    gameready.validate(meshes, max_tris=4000, deduplicate_meshes=False)
    return col, meshes


def main() -> int:
    _col, meshes = build_all()
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(THIS_DIR, "{slug}.blend"))
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.export_scene.gltf(filepath=os.path.join(THIS_DIR, "{slug}.glb"), use_selection=True, export_format="GLB", export_apply=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
            encoding="utf-8",
        )
        bake_py.write_text(
            f'''"""Velum Forge 1024x1024 Cycles SurfaceAppearance Baker & Roblox UGC Exporter for {title}."""
from __future__ import annotations

import json
import os
import sys

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
for _p in (THIS_DIR, "{bl_engine}"):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bpy  # noqa: E402
from vflib import bake, export, ugc  # noqa: E402
import build_{slug} as builder  # noqa: E402

BAKE_RES = {int(resolved_bake_res)}


def main() -> int:
    col, meshes = builder.build_all(clear_scene=True)
    handle = meshes[0]
    bake.enable_cycles_gpu(bpy.context.scene)
    bake.prepare_dedicated_set_uvs([handle])
    tex_dir = os.path.join(THIS_DIR, "textures")
    paths = bake.bake_pbr_set([handle], tex_dir, f"T_{pascal}_ugc", res=BAKE_RES, samples=48, isolate_for_ao=True)
    mat = bake.make_baked_pbr_material(f"Baked_{pascal}", paths)
    bake.assign_baked_and_strip_graphic_uv([handle], mat)

    att_name = ugc.UGC_SPECS[builder.UGC_TYPE]["attachments"][0]
    res = export.export_roblox_ugc(
        "{pascal}",
        os.path.join(THIS_DIR, "roblox"),
        handle,
        ugc_type=builder.UGC_TYPE,
        attachment_name=att_name,
        textures=paths,
    )
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(THIS_DIR, "{slug}_baked.blend"))
    with open(os.path.join(THIS_DIR, "variants_and_lods_report.json"), "w", encoding="utf-8") as fh:
        json.dump({{"ok": True, "asset": "{slug}", "kind": "ugc", "ugc_type": builder.UGC_TYPE, "bake_res": BAKE_RES, "export": res}}, fh, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
            encoding="utf-8",
        )
        return {
            "slug": slug,
            "dir": str(asset_dir),
            "spec": str(spec_path),
            "brief": str(brief_info["brief_path"]),
            "build_script": str(build_py),
            "bake_script": str(bake_py),
        }
    elif c_kind == "cad":
        build_py.write_text(
            f'''"""Velum Forge Reference-Calibrated B-Rep CAD Part — {title} (`{length_m} m`).

Prompt: {prompt}
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, "{cad_engine}")
from build123d import Align, Box, BuildPart, BuildSketch, Cylinder, Locations, Mode, Plane, RectangleRounded, extrude, fillet
from cad_bridge import export_cad_part

L = {float(length_m):.4f}


def build_part():
    w = L * 0.62
    h = L * 0.14
    with BuildPart() as p:
        with BuildSketch(Plane.XY):
            RectangleRounded(L, w, radius=min(L, w) * 0.12)
        extrude(amount=h)
        with BuildSketch(Plane.XY.offset(h * 0.5)):
            RectangleRounded(L * 0.52, w * 0.48, radius=min(L, w) * 0.08)
        extrude(amount=h * 1.4)
        top_e = p.edges().filter_by(lambda e: e.center().Z > h * 0.8)
        if top_e:
            fillet(top_e, radius=max(0.001, h * 0.12))
        dx, dy = L * 0.36, w * 0.32
        with Locations([(-dx, -dy, h), (dx, -dy, h), (-dx, dy, h), (dx, dy, h)]):
            Cylinder(radius=max(0.002, L * 0.028), height=h * 2.0, align=(Align.CENTER, Align.CENTER, Align.MAX), mode=Mode.SUBTRACT)
        with Locations((0, 0, -0.5)):
            Box(L * 4, L * 4, 1.0, mode=Mode.SUBTRACT)
    return p.part


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "cad"))
    ap.add_argument("--detail-tier", default=os.environ.get("VELUM_DETAIL_TIER", "{resolved_tier}"))
    args = ap.parse_args()
    res = export_cad_part(
        build_part(), args.out_dir, "{slug}", color="{c_primary}", metallic=0.85, roughness=0.24, detail_tier=args.detail_tier
    )
    print(json.dumps(res, indent=2))
    return 0 if res["inspection"]["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
''',
            encoding="utf-8",
        )
        return {"slug": slug, "dir": str(asset_dir), "spec": str(spec_path), "brief": str(brief_info["brief_path"]), "build_script": str(build_py)}
    elif c_kind == "building":
        width_m = max(6.0, float(length_m))
        depth_m = round(width_m * 0.72, 3)
        height_m = round(max(4.4, width_m * 0.52), 3)
        is_cafe = methodology.subcategory == "hospitality_cafe"
        if is_cafe:
            arch_furn_block = f'''    bm_awn = bmesh.new()
    z_awn = max(win_z1 + 0.34, z_sw + H_EXT * 0.56)
    quadflow.add_box_bounds(bm_awn, -0.43 * W_EXT - 0.03, 0.43 * W_EXT + 0.03, -0.04, 0.06, z_awn + 0.10, z_awn + 0.24, mat_idx=0, bevel=0.006, bevel_segments=tier.bevel_segs)
    quadflow.add_box(bm_awn, (0.0, 0.78, z_awn), (0.86 * W_EXT, 1.65, 0.08), mat_idx=0, rot_euler=(math.radians(-14.0), 0.0, 0.0))
    awn_ob = quadflow.finalize_part(bm_awn, "Storefront_Awning", col_arch, mats=[m_awn], smooth=False, asset_set="awnings")
    awn_ob["vf_detail_class"] = "arch_shell"

    # 2. 3D Interior Bar Counter, Speed Footrail & 45-deg Mitered Art Frame facing +Y
    y_rear_in = y0 + wall_t
    bm_bar = bmesh.new()
    bar_y = -0.20 * D_EXT
    bar_w = 0.48 * W_EXT
    quadflow.add_quad_grid_box(bm_bar, (0.0, bar_y, z_floor_int + 0.50 + 0.0016), (bar_w, 0.64, 1.00), segs=(12, 4, 4), radius=0.016, mat_idx=0)
    quadflow.add_quad_grid_box(bm_bar, (0.0, bar_y + 0.03, z_floor_int + 1.016), (bar_w + 0.12, 0.78, 0.052), segs=(12, 4, 2), radius=0.012, mat_idx=0)
    for sx_b in (-0.36 * bar_w, 0.0, 0.36 * bar_w):
        quadflow.add_cylinder(bm_bar, (sx_b, bar_y + 0.44, z_floor_int + 0.002), (sx_b, bar_y + 0.44, z_floor_int + 0.178), 0.014, 0.014, segs=tier.hero_segs, mat_idx=1)
        quadflow.add_cylinder(bm_bar, (sx_b, bar_y + 0.28, z_floor_int + 0.18), (sx_b, bar_y + 0.436, z_floor_int + 0.18), 0.014, 0.014, segs=tier.hero_segs, mat_idx=1)
    quadflow.add_spline_tube(bm_bar, [(-0.46 * bar_w, bar_y + 0.44, z_floor_int + 0.18), (0.46 * bar_w, bar_y + 0.44, z_floor_int + 0.18)], 0.020, segs=tier.hero_segs, mat_idx=1)
    bar_ob = quadflow.finalize_part(bm_bar, "Interior_Bar_Counter", col_int, mats=[m_wood, m_brass], weld_tol=1e-5, asset_set="interior_bar")
    bar_ob["vf_detail_class"] = "arch_shell"

    bm_art = bmesh.new()
    quadflow.add_mitered_frame(bm_art, (0.0, y_rear_in + 0.016, z_floor_int + 1.85), 1.35, 0.92, facing_axis="+Y", mat_idx=0, front_inset=0.007, step_depth=0.009)
    quadflow.add_uv_mapped_sign_plate(bm_art, (0.0, y_rear_in + 0.016, z_floor_int + 1.85), 1.26, 0.83, thickness=0.018, facing_axis="+Y", mat_front=1, mat_back=0)
    art_ob = quadflow.finalize_part(bm_art, "Interior_Mitered_Artwork", col_int, mats=[m_brass, m_art], asset_set="interior_art")

    # 2A. Sculpted Lofted Channel-Tufted Interior Banquette (standalone object, NEVER blocky bricks or merged with walls!)
    bm_banq = bmesh.new()
    quadflow.add_channel_tufted_banquette(bm_banq, (0.0, y_rear_in + 0.44, z_floor_int + 0.0014), min(2.6, 0.36 * W_EXT), facing_axis="+Y", mat_wood=0, mat_leather=1, mat_brass=2, detail_tier=tier)
    banq_ob = quadflow.finalize_part(bm_banq, "Interior_Banquette_01", col_int, mats=[m_wood, m_leather, m_brass], asset_set="interior_banquette")

    # 2B. Ceiling Pendant flush to Z_CEILING_INT (0.000 m ceiling clipping) + Separate sc_role="neon" Bulb Object
    pend_mesh, bulb_mesh = quadflow.build_pendant_with_neon_bulb_meshes("Interior_Pendant", m_brass, m_bulb, segs=tier.hero_segs)
    pend_ob, bulb_ob = quadflow.spawn_fixture_with_neon_bulb("Interior_Pendant_01", pend_mesh, bulb_mesh, col_lit, loc=(0.0, -0.20 * D_EXT, z_ceiling_int - 0.0010), asset_set="interior_lighting")

    # 3. Canonical CAD-Locked Quad-Flow Bistro Table & Chair Prototype Meshes (linked instances, ZERO floating leg gaps!)
    bm_tbl = bmesh.new()
    quadflow.add_parisian_bistro_table(bm_tbl, (0.0, 0.0, 0.0), mat_iron=0, mat_marble=1, mat_brass=2, detail_tier=tier)
    tbl_mesh = quadflow.finalize_mesh_data(bm_tbl, "BistroTable_QuadFlow", mats=[m_wood, m_marble, m_brass])

    bm_chr = bmesh.new()
    quadflow.add_parisian_bistro_chair(bm_chr, (0.0, 0.0, 0.0), mat_frame=0, mat_weave=1, mat_brass=2, detail_tier=tier)
    chr_mesh = quadflow.finalize_mesh_data(bm_chr, "BistroChair_QuadFlow", mats=[m_wood, m_weave, m_brass])

    # 4. Deterministic Obstacle Clearances & Front (+Y) Patio Placement
    obstacles = [(-0.42 * W_EXT, 0.05, 0.35), (0.42 * W_EXT, 0.05, 0.35)]
    meshes.extend([sh_ob, door_res["frame"], *door_res["leaves"], *door_res.get("glass_leaves", []), *win_obs, plinth_ob, coping_ob, awn_ob, bar_ob, art_ob, banq_ob, pend_ob, bulb_ob])
    n_sets = max(2, min(5, int(W_EXT // 2.8)))
    z_patio_seat = (z_sw + 0.0014) if include_roads else 0.0000
    for i in range(n_sets):
        tx = -0.32 * W_EXT + (i / max(1, n_sets - 1)) * (0.64 * W_EXT)
        ty = 0.28 * D_EXT
        if _clear_obstacles((tx, ty), 0.75, obstacles):
            obstacles.append((tx, ty, 0.75))
            meshes.append(quadflow.spawn_instance(f"Patio_Table_{{i+1}}", tbl_mesh, col_patio, loc=(tx, ty, z_patio_seat), asset_set="patio_tables"))
            meshes.append(quadflow.spawn_instance(f"Patio_Chair_{{i+1}}L", chr_mesh, col_patio, loc=(tx - 0.56, ty, z_patio_seat), rot=(0, 0, -0.5 * math.pi), asset_set="patio_chairs"))
            meshes.append(quadflow.spawn_instance(f"Patio_Chair_{{i+1}}R", chr_mesh, col_patio, loc=(tx + 0.56, ty, z_patio_seat), rot=(0, 0, 0.5 * math.pi), asset_set="patio_chairs"))'''
        else:
            arch_furn_block = f'''    # 2. Ceiling Pendant flush to Z_CEILING_INT (0.000 m ceiling clipping) + Separate sc_role="neon" Bulb Object
    # Populate `{methodology.subcategory}` interior props/equipment into `col_int` via `vflib.props` / `vflib.quadflow` / `cad_bridge` per asset_brief.json.
    pend_mesh, bulb_mesh = quadflow.build_pendant_with_neon_bulb_meshes("Interior_Pendant", m_brass, m_bulb, segs=tier.hero_segs)
    pend_ob, bulb_ob = quadflow.spawn_fixture_with_neon_bulb("Interior_Pendant_01", pend_mesh, bulb_mesh, col_lit, loc=(0.0, -0.20 * D_EXT, z_ceiling_int - 0.0010), asset_set="interior_lighting")

    meshes.extend([sh_ob, door_res["frame"], *door_res["leaves"], *door_res.get("glass_leaves", []), *win_obs, plinth_ob, coping_ob, pend_ob, bulb_ob])'''

        build_py.write_text(
            f'''"""Velum Forge Architectural / Landmark Builder — {title} (`kind={kind}`, `subcategory={methodology.subcategory}`, `{width_m} m` frontage).

Prompt: {prompt}
Reference Palette: {pal}
"""
from __future__ import annotations

import math
import os
import sys

import bmesh
import bpy
from mathutils import Vector

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if "{bl_engine}" not in sys.path:
    sys.path.insert(0, "{bl_engine}")

from vflib import arch, core, detail, doors, gameready, integrity, mats, props, quadflow, refs  # noqa: E402

# Opt-in site feature defaults (from asset_spec.json) & multi-datum elevation constants (meters, +Y forward, +Z up)
SUBCATEGORY = "{methodology.subcategory}"
INCLUDE_BOTANICS = {bot_on}
INCLUDE_ROADS = {roads_on}
DETAIL_TIER = "{resolved_tier}"

Z_ROAD = 0.000
Z_SW = 0.152 if INCLUDE_ROADS else 0.000
Z_FLOOR_INT = Z_SW + 0.025
W_EXT = {width_m:.4f}
D_EXT = {depth_m:.4f}
H_EXT = {height_m:.4f}
Z_CEILING_INT = Z_SW + H_EXT * 0.62  # True ceiling underside (zero upward lamp clipping)


def clear_scene_and_setup_units() -> None:
    core.reset_scene_with_project_layout()


def _clear_obstacles(xy: tuple[float, float], r_item: float, obstacles: list[tuple[float, float, float]], margin: float = 0.12) -> bool:
    return all(((xy[0] - ox) ** 2 + (xy[1] - oy) ** 2) ** 0.5 >= (r_item + orad + margin) for ox, oy, orad in obstacles)


def build_all(
    collection_name: str = "{pascal}",
    clear_scene: bool = True,
    mat_override: dict | None = None,
    include_botanics: bool = INCLUDE_BOTANICS,
    include_roads: bool = INCLUDE_ROADS,
):
    if clear_scene:
        clear_scene_and_setup_units()
    tier = detail.set_active_tier(DETAIL_TIER)
    z_sw = 0.152 if include_roads else 0.000
    z_floor_int = z_sw + 0.025
    z_ceiling_int = z_sw + H_EXT * 0.62
    z_parapet = z_sw + H_EXT
    wall_t = 0.300

    root_col = core.fresh_collection(collection_name)
    col_arch = quadflow.sub_collection("Architecture_Shell", root_col)
    col_int = quadflow.sub_collection("Interior_Fixtures", root_col)
    col_lit = quadflow.sub_collection("Interior_Lighting", root_col)
    col_patio = quadflow.sub_collection("Patio_Furniture", root_col) if SUBCATEGORY == "hospitality_cafe" else None
    col_bot = quadflow.sub_collection("Botanicals", root_col) if include_botanics else None

    ov = mat_override or {{}}
    m_stucco = ov.get("Facade") or mats.pbr("{pascal}_Facade", color="{c_belly}", roughness=0.72, metallic=0.0)
    m_trim = ov.get("Trim") or mats.pbr("{pascal}_Trim", color="#E7DFD3", roughness=0.64, metallic=0.0)
    m_plinth = ov.get("Plinth") or mats.pbr("{pascal}_Plinth", color="#8B857C", roughness=0.78, metallic=0.0)
    m_metal = ov.get("Metal") or mats.pbr("{pascal}_MetalFrame", color="{c_accent}", roughness=0.32, metallic=0.82)
    m_glass = ov.get("Glass") or mats.pbr("{pascal}_Glass", color="#CFE4F2", roughness=0.06, metallic=0.05)
    m_sw = ov.get("Sidewalk") or mats.pbr("{pascal}_Sidewalk", color="#C4B6AA", roughness=0.84, metallic=0.0)
    m_awn = ov.get("Awning") or mats.pbr("{pascal}_Awning", color="{c_primary}", roughness=0.86, metallic=0.0)
    if m_awn.node_tree is not None:
        bsdf = m_awn.node_tree.nodes.get("Principled BSDF")
        if bsdf and "Specular IOR Level" in bsdf.inputs:
            bsdf.inputs["Specular IOR Level"].default_value = 0.07
    m_wood = ov.get("Furniture") or mats.pbr("{pascal}_Wood", color="#5B3922", roughness=0.42, metallic=0.0)
    m_weave = ov.get("Weave") or mats.pbr("{pascal}_Weave", color="#B3844D", roughness=0.55, metallic=0.0)
    m_leather = ov.get("Leather") or mats.pbr("{pascal}_Leather", color="#6E1D1B", roughness=0.40, metallic=0.0)
    m_marble = ov.get("Marble") or mats.pbr("{pascal}_Marble", color="#F2EFE9", roughness=0.18, metallic=0.0)
    m_brass = ov.get("Brass") or mats.pbr("{pascal}_Brass", color="{c_secondary}", roughness=0.22, metallic=0.92)
    m_bulb = ov.get("Bulb") or mats.pbr("{pascal}_WarmBulb", color="#FFF1D6", roughness=0.22, metallic=0.0, emission="#FFE4B5", emission_strength=6.0, role="neon", roblox_material="Neon")
    m_art = ov.get("Art") or mats.pbr("{pascal}_Art", color="#1E293B", roughness=0.38, metallic=0.05)
    m_leaf = ov.get("Botanical") or mats.pbr("{pascal}_Botanical", color="#2B6130", roughness=0.52, metallic=0.0)
    m_bloom = mats.pbr("{pascal}_Bloom", color="#C22564", roughness=0.55, metallic=0.0)

    meshes = []

    # 1. Opt-In Sidewalk & Curb Base (ONLY when include_roads=True; when OFF, walls rest flush at Z=0.0000 m with ZERO apron!)
    if include_roads:
        bm_sw = bmesh.new()
        quadflow.add_box_bounds(bm_sw, -0.58 * W_EXT, 0.58 * W_EXT, -0.55 * D_EXT, 0.65 * D_EXT, Z_ROAD, z_sw, mat_idx=0)
        sw_ob = quadflow.finalize_part(bm_sw, "Sidewalk_Terrace", col_arch, mats=[m_sw], smooth=False, asset_set="street_curbs")
        meshes.append(sw_ob)

    # 1B. Monolithic Welded Architectural Shell (`Footprint2D` + `WallShellBuilder` with Real Front Door & Storefront Windows)
    z_base = (z_sw - 0.010) if include_roads else 0.000
    x0, x1 = -0.45 * W_EXT, 0.45 * W_EXT
    y0, y1 = -0.48 * D_EXT, 0.0
    fp = arch.Footprint2D.from_corners(
        [(x0, y0, 0.0), (x1, y0, 0.0), (x1, y1, 0.0), (x0, y1, 0.0)],
        closed=True,
        detail_tier=tier,
        wall_ids=["rear", "east", "front", "west"],
    )
    ws = arch.WallShellBuilder(
        fp,
        wall_t=wall_t,
        z_bot=z_base,
        z_top=z_parapet,
        mat_ext=0,
        mat_int=0,
        mat_reveal=1,
        mat_top=0,
        mat_bot=0,
    )
    l_front = x1 - x0
    door_double = l_front >= 7.2
    door_w = 1.70 if door_double else 1.04
    door_h = min(2.25, max(1.95, z_ceiling_int - z_floor_int - 0.35))
    s_d0 = 0.5 * (l_front - door_w)
    s_d1 = 0.5 * (l_front + door_w)
    op_entry = ws.add_opening("front", s_d0, s_d1, z_floor_int, z_floor_int + door_h, kind="door", name="Front_Entry_Door")

    win_z0 = z_floor_int + 0.55
    win_z1 = min(z_floor_int + 2.45, z_ceiling_int - 0.25)
    win_ops = []
    if s_d0 >= 1.65:
        win_ops.append(("Front_Storefront_Window_E", ws.add_opening("front", 0.55, s_d0 - 0.35, win_z0, win_z1, kind="window", name="Front_Storefront_Window_E")))
    if (l_front - s_d1) >= 1.65:
        win_ops.append(("Front_Storefront_Window_W", ws.add_opening("front", s_d1 + 0.35, l_front - 0.55, win_z0, win_z1, kind="window", name="Front_Storefront_Window_W")))

    bm_sh = bmesh.new()
    ws.build(bm_sh)
    fp.extrude_slab(bm_sh, z_base + 0.004, z_floor_int, inset=wall_t - 0.04, mat_top=1, mat_bot=1, mat_side=1)
    fp.extrude_slab(bm_sh, z_ceiling_int, z_ceiling_int + 0.28, inset=wall_t - 0.04, mat_top=1, mat_bot=1, mat_side=1)
    sh_ob = quadflow.finalize_part(
        bm_sh, "Building_Facade_Shell", col_arch, mats=[m_stucco, m_trim],
        smooth=True, sharp_angle=35.0, triangulate=False, asset_set="facade",
    )
    arch.finalize_hard_surface(sh_ob, bevel_width=0.0, sharp_angle_deg=35.0, detail_tier=tier, triangulate=False, triangulate_ngons_only=True)
    sh_ob["vf_arch_role"] = "wall_shell"
    sh_ob["vf_detail_class"] = "arch_shell"

    # Usable hinged front entry door (separate *_Glass), gap-free storefront windows, grounded base plinth & parapet coping
    door_res = doors.build_hinged_door_assembly(
        col_arch,
        op_entry,
        "Front_Entry_Door",
        style="glazed",
        double=door_double,
        swing_dir=1,
        mats={{"frame": m_metal, "leaf": m_metal, "glass": m_glass, "hardware": m_brass}},
        detail_tier=tier,
        animate=True,
        asset_set="facade_openings",
    )
    win_obs = []
    for w_name, w_op in win_ops:
        w_cols = max(1, int(round(w_op.width / 1.35)))
        w_ob = arch.add_window_assembly(
            col_arch, w_op, w_name,
            mats=[m_metal, m_glass], mullion_cols=w_cols, detail_tier=tier, asset_set="facade_openings",
            separate_glass=True,
        )
        win_obs.extend(arch.collect_glass_objects([w_ob]))
    plinth_ob = arch.add_plinth(
        col_arch, ws, "Base_Plinth",
        ground_z=z_sw, height=0.34, projection=0.055, embed_wall=0.020,
        embed_below=(0.010 if include_roads else 0.0), mat=m_plinth, margin=None, asset_set="facade",
    )
    coping_ob, _cop_info = arch.build_parapet_coping(
        col_arch, ws, "Parapet_Coping", mat=m_metal, asset_set="facade",
    )

{arch_furn_block}

    # 5. Opt-In 3D Curved Planter Botanicals (ONLY when include_botanics=True!)
    if include_botanics and col_bot is not None:
        bm_bot = bmesh.new()
        for px in (-0.43 * W_EXT, 0.43 * W_EXT):
            py = 0.15 * D_EXT
            quadflow.add_revolved_profile(bm_bot, [(0.0, z_sw + 0.004), (0.18, z_sw + 0.004), (0.215, z_sw), (0.22, z_sw + 0.004), (0.28, z_sw + 0.48), (0.25, z_sw + 0.48), (0.21, z_sw + 0.42), (0.0, z_sw + 0.42)], segs=tier.hero_segs, center=(px, py, 0.0), mat_idx=0)
            quadflow.add_cylinder(bm_bot, (px, py, z_sw + 0.40), (px, py, z_sw + 0.72), 0.025, 0.012, segs=tier.resolve_segs("minor"), mat_idx=0)
            for k in range(7):
                ang = (2.0 * math.pi * k) / 7.0
                lz = z_sw + 0.45 + 0.024 * k
                quadflow.add_curved_leaf(bm_bot, (px + 0.008 * math.cos(ang), py + 0.008 * math.sin(ang), lz), (math.cos(ang), math.sin(ang), 0.38), length=0.40, width=0.075, mat_idx=0)
            quadflow.add_bougainvillea_cluster(bm_bot, (px, py, z_sw + 0.70), radius=0.05, bract_mat_idx=1, stamen_mat_idx=1)
        bot_ob = quadflow.finalize_part(bm_bot, "Corner_Planters_3D_Botanicals", col_bot, mats=[m_leaf, m_bloom], asset_set="botanicals")
        meshes.append(bot_ob)

    quadflow.ground_objects_safe(meshes, target_z=Z_ROAD)
    lit_errs = integrity.audit_lighting_fixtures(meshes, ceiling_z=z_ceiling_int)
    if lit_errs:
        raise RuntimeError("Lighting audit failed: " + "; ".join(lit_errs))
    refs.load_references(THIS_DIR, subject_objects=meshes)
    gameready.validate(meshes, max_tris={2_000_000 if hp_on else 300000}, deduplicate_meshes=True)
    return root_col, meshes


def main() -> int:
    from vflib import bake as vf_bake

    _, meshes = build_all()
    meshes = vf_bake.split_objects_by_material(meshes, only_materials=vf_bake.is_preserved_label_material)
    bpy.ops.export_scene.gltf(filepath=os.path.join(THIS_DIR, "{slug}.glb"), export_format="GLB", export_apply=True)
    core.scale_scene_uniform(core.ARCH_SCALE)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(THIS_DIR, "{slug}.blend"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
            encoding="utf-8",
        )
        bake_py.write_text(
            f'''"""Velum Forge Dedicated {int(bake_res)}x{int(bake_res)} Per-Set Cycles Bake (+ Opt-In Variants & Instance LOD0-LOD3) for {title}."""
from __future__ import annotations

import json
import os
import sys

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
for _p in (THIS_DIR, "{bl_engine}"):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402
from vflib import bake, core, export, lod, mats, render  # noqa: E402
import build_{slug} as builder  # noqa: E402

BAKE_RES = {int(bake_res)}
DEFAULT_GENERATE_LODS = {lods_on}
DEFAULT_GENERATE_VARIANTS = {variants_on}
VARIANTS = [
    ("reference_match", "{c_primary}", "{c_secondary}"),
    ("ocean_dr_mint", "#7BB59D", "#D4AF37"),
    ("sunset_coral_deco", "#E07A5F", "#F2CC8F"),
    ("midnight_bistro", "#1D3557", "#E6B86A"),
]


def _load_spec() -> dict:
    sp = os.path.join(THIS_DIR, "asset_spec.json")
    if os.path.isfile(sp):
        try:
            with open(sp, "r", encoding="utf-8-sig") as fh:
                return json.load(fh)
        except Exception:
            return {{}}
    return {{}}


def _resolve_opt_in(env_key: str, spec_val, default_val: bool) -> bool:
    raw = os.environ.get(env_key)
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if spec_val is not None:
        return bool(spec_val)
    return bool(default_val)


def main() -> int:
    spec = _load_spec()
    gen_lods = _resolve_opt_in("VELUM_GENERATE_LODS", spec.get("generate_lods"), DEFAULT_GENERATE_LODS)
    gen_variants = _resolve_opt_in("VELUM_GENERATE_VARIANTS", spec.get("generate_variants"), DEFAULT_GENERATE_VARIANTS)
    active_variants = VARIANTS if gen_variants else VARIANTS[:1]

    builder.clear_scene_and_setup_units()
    col, meshes = builder.build_all(clear_scene=False)
    bake.enable_cycles_gpu(bpy.context.scene)

    solid_meshes = [o for o in meshes if o.get("sc_role") not in ("neon", "glass") and not o.get("vf_is_bulb")]
    groups = bake.rebalance_atlas_groups_by_texel_density(
        bake.group_objects_by_asset_set(solid_meshes, exclude_neon=True, exclude_glass=True),
        res=BAKE_RES,
    )
    tex_dir = os.path.join(THIS_DIR, "textures")
    os.makedirs(tex_dir, exist_ok=True)

    # Single-pack UVs once per vf_asset_set so all variants and LODs share exact UVs
    for _skey, g_objs in groups.items():
        bake.prepare_dedicated_set_uvs(g_objs)

    flagship_tex_sets = {{}}
    flagship_mats_by_set = {{}}
    variant_reports = {{}}
    re_bake_variant_sets = {{"facade", "facade_2", "facade_openings", "awnings", "interior_bar", "patio_tables"}}

    for vidx, (vid, c1, c2) in enumerate(active_variants):
        v_tex_sets = {{}}
        for skey, g_objs in groups.items():
            if vidx > 0 and not (skey in re_bake_variant_sets or skey.startswith("facade")):
                v_tex_sets[skey] = dict(flagship_tex_sets[skey])
                continue
            for o in bake.unique_mesh_reps(g_objs):
                for m in o.data.materials:
                    if m and m.node_tree is not None:
                        bsdf = m.node_tree.nodes.get("Principled BSDF")
                        if bsdf and ("Awning" in m.name or "Facade" in m.name):
                            mats.set_in(bsdf, "Base Color", mats.linear(c1 if "Awning" in m.name else "{c_belly}"))
                        elif bsdf and "Brass" in m.name:
                            mats.set_in(bsdf, "Base Color", mats.linear(c2))
            shared_nc = flagship_tex_sets.get(skey) if vidx > 0 else None
            paths = bake.bake_pbr_set(
                g_objs, tex_dir, f"T_{pascal}_{{vid}}_{{skey}}",
                res=BAKE_RES, samples=32, isolate_for_ao=True, cooldown_s=0.4,
                shared_non_color=shared_nc,
            )
            v_tex_sets[skey] = paths
            if vidx == 0:
                mat = bake.make_baked_pbr_material(f"Baked_{pascal}_{{skey}}", paths)
                flagship_tex_sets[skey] = paths
                flagship_mats_by_set[skey] = mat
        variant_reports[vid] = {{"color": c1, "accent": c2, "textures": v_tex_sets}}

    for skey, g_objs in groups.items():
        bake.assign_baked_and_strip_graphic_uv(g_objs, flagship_mats_by_set[skey])
    meshes = bake.split_objects_by_material(meshes)

    lod_summary = {{}}
    if gen_lods:
        lod_summary = lod.build_lod_chain(
            meshes, os.path.join(THIS_DIR, "lods"), "{slug}",
            collection_prefix="{pascal}", planar_sets={{"facade", "awnings", "street_curbs"}},
        )
    specs = [
        dict(
            name=o.name,
            objects=[o],
            role="neon" if (o.get("sc_role") == "neon" or o.get("vf_is_bulb")) else ("glass" if o.get("sc_role") == "glass" else "baked_solid"),
            material="Neon" if (o.get("sc_role") == "neon" or o.get("vf_is_bulb")) else ("Glass" if o.get("sc_role") == "glass" else "SmoothPlastic"),
            texture_set=None if (o.get("sc_role") == "neon" or o.get("vf_is_bulb") or o.get("sc_role") == "glass") else o.get("vf_asset_set"),
        )
        for o in meshes
    ]
    export.export_roblox(
        "{pascal}", os.path.join(THIS_DIR, "roblox"), specs,
        source_collection=col, spm=core.ARCH_STUDS_PER_METER,
        prebaked_texture_sets=flagship_tex_sets,
        prebaked_materials_by_set=flagship_mats_by_set, max_tris={2_000_000 if hp_on else 300000},
    )

    if gen_lods:
        for l_idx in (1, 2, 3):
            lc = bpy.data.collections.get(f"{pascal}_LOD{{l_idx}}")
            if lc:
                lc.hide_render = True
                lc.hide_viewport = True

    sc = bpy.context.scene
    sc.cycles.samples = 64
    st = render.setup_studio(meshes, backdrop="outdoor")
    lo, hi = core.world_bbox(meshes)
    ctr = (lo + hi) * 0.5
    rad = max((hi - lo).length * 0.5, 1.0)
    cd = bpy.data.cameras.new("VF_HeroCam")
    cm = bpy.data.objects.new("VF_HeroCam", cd)
    st.objects.link(cm)
    sc.camera = cm
    sc.render.resolution_x, sc.render.resolution_y = 1600, 900
    cm.location = ctr + Vector((rad * 1.15, rad * 1.55, rad * 0.45))
    cm.data.lens = 35.0
    cm.rotation_euler = (ctr - cm.location).to_track_quat("-Z", "Y").to_euler()
    os.makedirs(os.path.join(THIS_DIR, "renders"), exist_ok=True)
    out_hero = os.path.join(THIS_DIR, "renders", "blender-render-check.png")
    bake.render_still_safe(sc, out_hero)
    core.clear_collection(st)
    bpy.data.collections.remove(st)

    core.scale_scene_uniform(core.ARCH_SCALE)
    master_blend = os.path.join(THIS_DIR, "{slug}_variants_lods.blend")
    bpy.ops.wm.save_as_mainfile(filepath=master_blend)
    rep = {{
        "ok": True,
        "asset": "{slug}",
        "kind": "{kind}",
        "subcategory": builder.SUBCATEGORY,
        "bake_res": BAKE_RES,
        "generate_lods": gen_lods,
        "generate_variants": gen_variants,
        "lods": lod_summary,
        "variants": variant_reports,
    }}
    with open(os.path.join(THIS_DIR, "variants_and_lods_report.json"), "w", encoding="utf-8") as fh:
        json.dump(rep, fh, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
            encoding="utf-8",
        )
        return {
            "slug": slug,
            "dir": str(asset_dir),
            "spec": str(spec_path),
            "brief": str(brief_info["brief_path"]),
            "build_script": str(build_py),
            "bake_script": str(bake_py),
        }
    else:
        beam_ratio = 0.34 if kind == "boat" else 0.58
        height_ratio = 0.28 if kind == "boat" else 0.48
        build_py.write_text(
            f'''"""Velum Forge Reference-Calibrated 3D Asset — {title} (`{length_m} m`, `kind={kind}`).

Prompt: {prompt}
Reference Palette: {pal}
"""
from __future__ import annotations

import math
import os
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if "{bl_engine}" not in sys.path:
    sys.path.insert(0, "{bl_engine}")

from vflib import core, gameready, integrity, mats, refs  # noqa: E402

LOA = {float(length_m):.4f}
BEAM = LOA * {beam_ratio}
HEIGHT = LOA * {height_ratio}


def clear_scene_and_setup_units() -> None:
    core.reset_scene_with_project_layout()


def _unwrap_clean(ob: bpy.types.Object) -> None:
    core.ensure_object_mode()
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(58.0), island_margin=0.012, scale_to_bounds=False)
    bpy.ops.uv.pack_islands(rotate=True, margin=0.010)
    bpy.ops.object.mode_set(mode="OBJECT")
    ob.select_set(False)


def _make_part(bm: bmesh.types.BMesh, name: str, col: bpy.types.Collection, mat: bpy.types.Material) -> bpy.types.Object:
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    integrity.ensure_positive_signed_volume(bm)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    col.objects.link(ob)
    ob["sc_part"] = name
    ob["sc_role"] = "solid"
    _unwrap_clean(ob)
    return ob


def build_all(collection_name: str = "{pascal}", clear_scene: bool = True, mat_override: dict | None = None):
    if clear_scene:
        clear_scene_and_setup_units()
    col = core.fresh_collection(collection_name)
    m_hull = (mat_override or {{}}).get("Hull") or mats.pbr("{pascal}_Primary", color="{c_primary}", roughness=0.18, metallic=0.12)
    m_deck = (mat_override or {{}}).get("Deck") or mats.pbr("{pascal}_Secondary", color="{c_belly}", roughness=0.35, metallic=0.05)
    m_acc = (mat_override or {{}}).get("Accent") or mats.pbr("{pascal}_Accent", color="{c_accent}", roughness=0.22, metallic=0.65)

    bm_h = bmesh.new()
    rings = []
    for i in range(1, 56):
        t = i / 56.0
        y = -0.5 * LOA + t * LOA
        w_t = 0.5 * BEAM * math.pow(math.sin(math.pi * min(1.0, (1.0 - t) * 1.15 if t > 0.35 else 0.72 + 0.28 * (t / 0.35))), 0.65)
        w_t = max(0.01 * LOA, w_t)
        z_keel = HEIGHT * 0.28 * (max(0.0, (t - 0.55) / 0.45) ** 2.0)
        z_sheer = HEIGHT * (0.76 + 0.24 * (t ** 1.4))
        ring = []
        for j in range(32):
            th = (2.0 * math.pi * j) / 32.0
            zn = 0.5 * (1.0 + math.cos(th))
            x = w_t * math.sin(th) * (0.55 + 0.45 * zn)
            z = z_keel + (z_sheer - z_keel) * zn
            ring.append(bm_h.verts.new(Vector((x, y, z))))
        rings.append(ring)
    va = bm_h.verts.new(Vector((0, -0.5 * LOA - 0.01, HEIGHT * 0.45)))
    vb = bm_h.verts.new(Vector((0, 0.5 * LOA + 0.01, HEIGHT * 0.96)))
    for j in range(32):
        jn = (j + 1) % 32
        bm_h.faces.new((va, rings[0][jn], rings[0][j]))
        bm_h.faces.new((rings[-1][j], rings[-1][jn], vb))
    for i in range(len(rings) - 1):
        for j in range(32):
            jn = (j + 1) % 32
            bm_h.faces.new((rings[i][j], rings[i][jn], rings[i + 1][jn], rings[i + 1][j]))
    hull = _make_part(bm_h, "Hull", col, m_hull)

    bm_c = bmesh.new()
    bmesh.ops.create_cube(bm_c, size=1.0)
    bmesh.ops.scale(bm_c, vec=Vector((BEAM * 0.42, LOA * 0.22, HEIGHT * 0.65)), verts=bm_c.verts[:])
    bmesh.ops.translate(bm_c, vec=Vector((0.0, LOA * 0.04, HEIGHT * 0.92)), verts=bm_c.verts[:])
    bmesh.ops.bevel(bm_c, geom=bm_c.edges[:], offset=min(BEAM, HEIGHT) * 0.05, segments=3, affect="EDGES")
    console = _make_part(bm_c, "Console", col, m_deck)

    bm_m = bmesh.new()
    bmesh.ops.create_cube(bm_m, size=1.0)
    bmesh.ops.scale(bm_m, vec=Vector((BEAM * 0.22, LOA * 0.10, HEIGHT * 0.58)), verts=bm_m.verts[:])
    bmesh.ops.translate(bm_m, vec=Vector((0.0, -0.5 * LOA - LOA * 0.03, HEIGHT * 0.65)), verts=bm_m.verts[:])
    bmesh.ops.bevel(bm_m, geom=bm_m.edges[:], offset=min(BEAM, HEIGHT) * 0.04, segments=3, affect="EDGES")
    motor = _make_part(bm_m, "Hardware", col, m_acc)

    meshes = [hull, console, motor]
    lo, _ = core.world_bbox(meshes)
    if abs(lo.z) > 1e-7:
        for o in meshes:
            o.data.transform(Matrix.Translation((0, 0, -lo.z)))
            o.data.update()

    refs.load_references(THIS_DIR, subject_objects=meshes)
    gameready.validate(meshes)
    return col, meshes


def main() -> int:
    _, meshes = build_all()
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(THIS_DIR, "{slug}.blend"))
    bpy.ops.export_scene.gltf(filepath=os.path.join(THIS_DIR, "{slug}.glb"), export_format="GLB", export_apply=True)
    return 0


if __name__ == "__main__":
    main()
''',
            encoding="utf-8",
        )

    # Write Cycles Bake + Opt-In Multi-Variant & LOD0-LOD3 Showcase Renderer script (`bake_lod_variants.py`)
    bake_py.write_text(
        f'''"""Velum Forge Cycles Showcase, Opt-In Multi-Variant & Opt-In LOD0-LOD3 Generator for {title}."""
from __future__ import annotations

import json
import os
import shutil
import sys

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
for _p in (THIS_DIR, "{bl_engine}"):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402
from vflib import bake, core, lod, mats, render  # noqa: E402
import build_{slug} as builder  # noqa: E402

DEFAULT_GENERATE_LODS = {lods_on}
DEFAULT_GENERATE_VARIANTS = {variants_on}
VARIANTS = [
    ("reference_match", "{c_primary}", "{c_secondary}"),
    ("cobalt_edition", "#0F4C81", "#38BDF8"),
    ("crimson_sport", "#881337", "#F59E0B"),
    ("gold_legendary", "#D97706", "#FEF08A"),
]


def _load_spec() -> dict:
    sp = os.path.join(THIS_DIR, "asset_spec.json")
    if os.path.isfile(sp):
        try:
            with open(sp, "r", encoding="utf-8-sig") as fh:
                return json.load(fh)
        except Exception:
            return {{}}
    return {{}}


def _resolve_opt_in(env_key: str, spec_val, default_val: bool) -> bool:
    raw = os.environ.get(env_key)
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if spec_val is not None:
        return bool(spec_val)
    return bool(default_val)


def main() -> int:
    spec = _load_spec()
    gen_lods = _resolve_opt_in("VELUM_GENERATE_LODS", spec.get("generate_lods"), DEFAULT_GENERATE_LODS)
    gen_variants = _resolve_opt_in("VELUM_GENERATE_VARIANTS", spec.get("generate_variants"), DEFAULT_GENERATE_VARIANTS)
    active_variants = VARIANTS if gen_variants else VARIANTS[:1]

    builder.clear_scene_and_setup_units()
    variant_cols = {{}}
    flagship_parts = {{}}
    lod_summary = {{}}

    for idx, (vid, c1, c2) in enumerate(active_variants):
        m_ov = {{
            "Body": mats.pbr(f"{{vid}}_body", color=c1, roughness=0.22, metallic=0.32),
            "Fins": mats.pbr(f"{{vid}}_fins", color=c2, roughness=0.28, metallic=0.22),
            "Hull": mats.pbr(f"{{vid}}_hull", color=c1, roughness=0.18, metallic=0.15),
            "Deck": mats.pbr(f"{{vid}}_deck", color="{c_belly}", roughness=0.34, metallic=0.05),
            "Accent": mats.pbr(f"{{vid}}_accent", color=c2, roughness=0.22, metallic=0.65),
        }}
        vcol, meshes = builder.build_all(collection_name=f"Variant_{{vid}}", clear_scene=False, mat_override=m_ov)
        for o in meshes:
            o.name = f"{pascal}_{{vid}}_{{o['sc_part']}}"
            o.data.name = o.name
        p_objs = {{o["sc_part"]: o for o in meshes}}
        variant_cols[vid] = vcol

        v_dir = os.path.join(THIS_DIR, "variants", vid)
        os.makedirs(v_dir, exist_ok=True)
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        for o in meshes:
            o.select_set(True)
        bpy.context.view_layer.objects.active = meshes[0]
        bpy.ops.export_scene.gltf(filepath=os.path.join(v_dir, f"{slug}_{{vid}}.glb"), use_selection=True, export_format="GLB", export_apply=True)
        for o in meshes:
            o.select_set(False)

        if idx == 0:
            flagship_parts = p_objs
            if gen_lods:
                lod_summary = lod.build_lod_chain(flagship_parts, os.path.join(THIS_DIR, "lods"), "{slug}", collection_prefix="{pascal}")

    lo, hi = core.world_bbox(list(flagship_parts.values()))
    span_x = max((hi.x - lo.x) * 2.25, (hi.y - lo.y) * 0.42, 0.25)
    all_m = []
    center_offset = (len(variant_cols) - 1) * 0.5
    for idx, (vid, vcol) in enumerate(variant_cols.items()):
        dx = (idx - center_offset) * span_x
        for o in vcol.objects:
            o.location.x += dx
            if o.type == "MESH":
                all_m.append(o)
    bpy.context.view_layer.update()

    if gen_lods:
        for l_idx in (1, 2, 3):
            lc = bpy.data.collections.get(f"{pascal}_LOD{{l_idx}}")
            if lc:
                lc.hide_render = True
                lc.hide_viewport = True

    sc = bpy.context.scene
    bake.enable_cycles_gpu(sc)
    sc.cycles.samples = 64
    sc.cycles.use_denoising = True
    st = render.setup_studio(all_m, backdrop="product")
    lo_all, hi_all = core.world_bbox(all_m)
    ctr = (lo_all + hi_all) * 0.5
    rad = max((hi_all - lo_all).length * 0.5, 0.3)
    cd = bpy.data.cameras.new("VF_LineupCam")
    cm = bpy.data.objects.new("VF_LineupCam", cd)
    st.objects.link(cm)
    sc.camera = cm
    sc.render.resolution_x = 1800
    sc.render.resolution_y = 1012
    cm.location = ctr + Vector((rad * 1.15, rad * 1.75, rad * 0.68))
    cm.data.lens = 35.0
    cm.rotation_euler = (ctr - cm.location).to_track_quat("-Z", "Y").to_euler()
    os.makedirs(os.path.join(THIS_DIR, "renders"), exist_ok=True)
    out_img = os.path.join(THIS_DIR, "renders", "variants_lineup.png" if gen_variants else "blender-render-check.png")
    bake.render_still_safe(sc, out_img)
    core.clear_collection(st)
    bpy.data.collections.remove(st)

    core.scale_scene_uniform(core.ARCH_SCALE)
    master_blend = os.path.join(THIS_DIR, "{slug}_variants_lods.blend")
    bpy.ops.wm.save_as_mainfile(filepath=master_blend)
    os.makedirs(core.DESIGN_OUTPUT_DIR, exist_ok=True)
    shutil.copy2(master_blend, os.path.join(core.DESIGN_OUTPUT_DIR, "{slug}.blend"))
    shutil.copy2(out_img, os.path.join(core.DESIGN_OUTPUT_DIR, "blender-render-check.png"))

    rep = {{
        "ok": True,
        "asset": "{slug}",
        "bake_res": {int(bake_res)},
        "generate_lods": gen_lods,
        "generate_variants": gen_variants,
        "lods": lod_summary,
        "variants": {{vid: {{"color": c1, "accent": c2}} for vid, c1, c2 in active_variants}},
    }}
    with open(os.path.join(THIS_DIR, "variants_and_lods_report.json"), "w", encoding="utf-8") as fh:
        json.dump(rep, fh, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
        encoding="utf-8",
    )

    return {
        "slug": slug,
        "dir": str(asset_dir),
        "spec": str(spec_path),
        "brief": str(brief_info["brief_path"]),
        "build_script": str(build_py),
        "bake_script": str(bake_py),
    }


def build_ai_cli_invocation(engine_id: str, asset_dir: Path, *, next_iteration: bool = False) -> list[str] | None:
    """Return non-interactive command line to run `claude`, `codex`, or `gemini` on `<asset_dir>`."""
    clis = {c["id"]: c for c in detect_ai_clis()}
    if engine_id == "auto":
        chosen = next((c for c in detect_ai_clis() if c["installed"]), None)
    else:
        c_item = clis.get(engine_id)
        chosen = c_item if (c_item and c_item["installed"]) else None

    if not chosen or not chosen["exe"]:
        return None

    if next_iteration:
        from .review import build_next_iteration_prompt

        brief = build_next_iteration_prompt(asset_dir)
    else:
        brief = build_agent_handoff_prompt(asset_dir)

    exe = str(chosen["exe"])
    cid = chosen["id"]

    if cid == "claude":
        return [exe, "-p", brief, "--dangerously-skip-permissions"]
    if cid == "codex":
        return [exe, "exec", "--full-auto", brief]
    if cid == "gemini":
        return [exe, "-p", brief, "-y"]
    return None
