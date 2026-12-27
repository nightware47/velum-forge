"""Unified `vforge` CLI for Velum Forge (Generate, Perspective/Ortho Refs, QA, Optional Review Loop, Bake & Studio)."""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import BLENDER_ENGINE_DIR, CAD_ENGINE_DIR, EXAMPLES_DIR, REPO_ROOT, __version__
from .bake_guard import (
    build_safe_blender_bake_cmd,
    build_safe_cycles_env,
    default_safe_threads,
    gpu_bake_lock,
    windows_creationflags,
)
from .brief import (
    DEFAULT_NANOBANANA_IMAGE_MODEL,
    ReferenceGateError,
    analyze_references_dir,
    build_asset_brief,
    synthesize_nanobanana_reference_sheet,
)
from .doctor import find_blender_exe, find_venv_python, install_ai_integrations, run_doctor, set_custom_blender_exe
from .genres.registry import canonical_kind, resolve_methodology
from .generator import build_agent_handoff_prompt, build_ai_cli_invocation, generate_parametric_scripts, slugify
from .glb_audit import audit_asset_glb
from .pbr_audit import audit_asset_pbr
from .references import (
    VALID_DETAIL_TIERS,
    VALID_KINDS,
    add_references_from_web_research,
    analyze_reference_image,
    normalize_detail_overrides,
    normalize_detail_tier,
    stage_local_reference_files,
    sync_references_into_spec,
)
from .review import (
    build_next_iteration_prompt,
    compute_active_display_iteration,
    get_active_session_status,
    get_review_config,
    load_review_history,
    record_iteration_review,
    set_review_config,
    snapshot_iteration_renders,
    start_new_review_session,
)
from .scaffold import scaffold_asset
from .studio_server import launch_studio


_QA_SUPPORTED_EXTS = (".blend", ".py", ".glb", ".gltf", ".fbx", ".step", ".stp", ".obj", ".stl")


def _resolve_qa_input_path(asset_path: str | Path) -> Path:
    """Resolve a file OR asset directory passed to `vforge qa` into a concrete supported asset file.

    Allows calling `vforge qa examples/cmp9_smg` cleanly instead of failing with
    `Unsupported --input extension: ` when given an asset folder.
    """
    p = Path(asset_path).resolve()
    if p.is_file():
        return p
    if not p.is_dir():
        return p

    spec_slug = ""
    spec_p = p / "asset_spec.json"
    if spec_p.is_file():
        try:
            spec_slug = str(json.loads(spec_p.read_text(encoding="utf-8-sig")).get("slug") or "").strip()
        except Exception:
            spec_slug = ""

    # 1. Exact primary `<slug>.blend` or `<dir.name>.blend`
    preferred_stems = [s for s in (spec_slug, p.name) if s]
    for stem in preferred_stems:
        cand = p / f"{stem}.blend"
        if cand.is_file():
            return cand

    # 2. Primary non-baked, non-backup `.blend` in asset folder
    blends = sorted(f for f in p.glob("*.blend") if f.is_file())
    primary_blends = [
        f
        for f in blends
        if not f.stem.endswith(("_baked", "_on", "_off")) and ".pre_retexture" not in f.name
    ]
    if primary_blends:
        return primary_blends[0]
    if blends:
        return blends[0]

    # 3. Builder script `build_<slug>.py` / `build_*.py`
    for stem in preferred_stems:
        cand_py = p / f"build_{stem}.py"
        if cand_py.is_file():
            return cand_py
    build_pys = sorted(f for f in p.glob("build_*.py") if f.is_file())
    if build_pys:
        return build_pys[0]

    # 4. Mesh/CAD exports (`.glb`, `.fbx`, `.step`, `.stp`)
    for ext in (".glb", ".fbx", ".step", ".stp"):
        files = sorted(f for f in p.glob(f"*{ext}") if f.is_file() and "_lod" not in f.stem.lower())
        if files:
            return files[0]

    raise FileNotFoundError(
        f"No QA-supported asset file ({', '.join(_QA_SUPPORTED_EXTS)}) found inside directory: {p}"
    )


def _run_qa_cli(
    asset_path: str,
    profile: str = "auto",
    forward_axis: str = "+Y",
    ref_path: str = "",
    fast: bool = False,
    siblings: bool = False,
    include_hidden: bool = False,
    ortho_grid: bool = False,
    snapshot_iteration: bool = False,
    threads: int | None = None,
    device: str = "auto",
    user_addons: bool = False,
    max_tris: int | None = None,
    high_poly: bool = False,
    detail_tier: str | None = None,
) -> int:
    t_count = max(1, int(threads if threads is not None else default_safe_threads()))
    try:
        asset_p = _resolve_qa_input_path(asset_path)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    asset_dir = asset_p.parent
    spec: dict = {}
    if (asset_dir / "asset_spec.json").is_file():
        try:
            spec = json.loads((asset_dir / "asset_spec.json").read_text(encoding="utf-8-sig"))
        except Exception:
            spec = {}

    is_high_poly = bool(high_poly or spec.get("high_poly_uncapped", False))
    resolved_detail_tier = normalize_detail_tier(
        detail_tier if detail_tier is not None else spec.get("detail_tier"),
        high_poly=is_high_poly if (detail_tier is None and "detail_tier" not in spec) else False,
    )
    if profile == "auto":
        resolved_profile = str(spec.get("qa_profile") or ("game" if is_high_poly else "roblox"))
        if is_high_poly and resolved_profile == "roblox":
            resolved_profile = "game"
    else:
        resolved_profile = profile

    if max_tris is not None:
        resolved_max_tris = int(max_tris)
    elif is_high_poly:
        resolved_max_tris = 0
    elif resolved_profile == "roblox-ugc":
        resolved_max_tris = int(spec.get("qa_max_tris") or 4000)
    elif spec.get("qa_max_tris") is not None:
        resolved_max_tris = int(spec["qa_max_tris"])
    else:
        resolved_max_tris = 300000

    if platform.system() == "Windows":
        ps_exe = shutil.which("powershell") or "powershell.exe"
        cmd = [
            ps_exe,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(CAD_ENGINE_DIR / "run_qa.ps1"),
            "-Asset",
            str(asset_p),
            "-Profile",
            resolved_profile,
            "-MaxTris",
            str(resolved_max_tris),
            "-ForwardAxis",
            forward_axis,
            "-DetailTier",
            resolved_detail_tier,
            "-Threads",
            str(t_count),
            "-Device",
            device,
        ]
        if is_high_poly:
            cmd.append("-HighPoly")
        if ref_path:
            cmd.extend(["-Ref", ref_path])
        if fast:
            cmd.append("-Fast")
        if siblings:
            cmd.append("-Siblings")
        if include_hidden:
            cmd.append("-IncludeHidden")
        if ortho_grid:
            cmd.append("-OrthoGrid")
        if snapshot_iteration:
            cmd.append("-SnapshotIteration")
        if user_addons:
            cmd.append("-UserAddons")
        return subprocess.call(cmd, cwd=str(REPO_ROOT), creationflags=windows_creationflags())

    # Cross-platform macOS / Linux path: run Blender QA pipeline + compose_sheet.py + optional snapshot
    qa_start_ts = time.time()
    active_iter = compute_active_display_iteration(asset_dir, for_new_snapshot=snapshot_iteration)
    blender_exe = find_blender_exe() or "blender"
    out_d = REPO_ROOT / ".qa-out" / asset_p.stem
    out_d.mkdir(parents=True, exist_ok=True)
    safe_env = build_safe_cycles_env(
        threads=t_count, device=device, cooldown=0.0, tile_size=512, detail_tier=resolved_detail_tier
    )

    b_cmd = [blender_exe, "-b"]
    if not user_addons:
        b_cmd.append("--factory-startup")
    b_cmd.extend([
        "-t",
        str(t_count),
        "--python-exit-code",
        "1",
        "-P",
        str(REPO_ROOT / "engine" / "blender" / "qa_pipeline.py"),
        "--",
        "--input",
        str(asset_p),
        "--out-dir",
        str(out_d),
        "--profile",
        resolved_profile,
        "--max-tris",
        str(resolved_max_tris),
        "--forward-axis",
        forward_axis,
        "--detail-tier",
        resolved_detail_tier,
    ])
    if is_high_poly:
        b_cmd.append("--high-poly")
    if fast:
        b_cmd.append("--fast")
    if siblings:
        b_cmd.append("--siblings")
    if include_hidden:
        b_cmd.append("--include-hidden")
    if ortho_grid:
        b_cmd.append("--ortho-grid")
    if (asset_dir / "asset_spec.json").is_file():
        b_cmd.extend(["--spec", str(asset_dir / "asset_spec.json")])

    rc = subprocess.call(b_cmd, cwd=str(REPO_ROOT), env=safe_env, creationflags=windows_creationflags())
    if rc != 0:
        return rc

    if (not fast) and (out_d / "render_manifest.json").is_file():
        py = find_venv_python()
        c_cmd = [
            py,
            str(CAD_ENGINE_DIR / "compose_sheet.py"),
            "--manifest",
            str(out_d / "render_manifest.json"),
            "--qa-json",
            str(out_d / "qa_report.json"),
            "--out-material",
            str(out_d / "contact_sheet_material.png"),
            "--out-diagnostic",
            str(out_d / "contact_sheet_diagnostic.png"),
            "--out-ref",
            str(out_d / "ref_comparison.png"),
        ]
        if ortho_grid:
            c_cmd.append("--ortho-grid")
        if ref_path:
            c_cmd.extend(["--ref", str(Path(ref_path).resolve())])
        if (asset_dir / "references").is_dir():
            c_cmd.extend(["--ref-dir", str(asset_dir / "references")])
        if (asset_dir / "reviews" / "review_history.json").is_file():
            c_cmd.extend(["--review-history", str(asset_dir / "reviews" / "review_history.json")])
        if active_iter > 0:
            c_cmd.extend(["--iteration", str(active_iter)])

        rc_c = subprocess.call(c_cmd, cwd=str(REPO_ROOT))
        if rc_c != 0:
            return rc_c

    renders_dir = asset_dir / "renders"
    renders_dir.mkdir(parents=True, exist_ok=True)
    for src_name, dst_name in (
        ("contact_sheet_material.png", "qa_contact_material.png"),
        ("contact_sheet_diagnostic.png", "qa_contact_diagnostic.png"),
        ("contact_sheet_topology.png", "qa_contact_topology.png"),
        ("contact_sheet_seam_macros.png", "qa_contact_seam_macros.png"),
        ("contact_sheet_seam_macros.png", "contact_sheet_seam_macros.png"),
        ("contact_sheet_arch_audit.png", "contact_sheet_arch_audit.png"),
        ("contact_sheet_ugc_audit.png", "contact_sheet_ugc_audit.png"),
        ("contact_sheet_surface_audit.png", "contact_sheet_surface_audit.png"),
        ("contact_sheet_normal_audit.png", "qa_contact_normal_audit.png"),
        ("ref_comparison.png", "ref_comparison.png"),
        ("qa_report.json", "qa_report.json"),
    ):
        sp = out_d / src_name
        if sp.is_file():
            shutil.copy2(sp, renders_dir / dst_name)
    for rc_tile in out_d.glob("tile_refcam_*.png"):
        shutil.copy2(rc_tile, renders_dir / rc_tile.name.replace("tile_", "", 1))

    if snapshot_iteration:
        snapshot_iteration_renders(asset_dir, iteration=active_iter, fresh_since_ts=qa_start_ts, qa_out_dir=out_d)
    return 0


def _parse_rubric_kv(items: list[str]) -> dict[str, float]:
    out: dict[str, float] = {}
    for item in items:
        if "=" not in item:
            continue
        k, v = item.split("=", 1)
        try:
            out[k.strip()] = float(v.strip())
        except ValueError:
            continue
    return out


def _split_script_argv(argv: list[str] | None) -> tuple[list[str] | None, list[str]]:
    """Split CLI flags from trailing `-- <extra_args...>` for `vforge bake` and `vforge run`."""
    if argv is None:
        raw = sys.argv[1:]
        use_sys = True
    else:
        raw = list(argv)
        use_sys = False
    if "--" in raw and raw and raw[0] in ("bake", "run"):
        idx = raw.index("--")
        return raw[:idx], raw[idx + 1 :]
    return (None if use_sys else raw), []


def _run_safe_blender_script(
    script: str,
    *,
    blend_file: str | None = None,
    threads: int | None = None,
    device: str = "auto",
    cooldown: float = 1.0,
    tile_size: int = 512,
    lods: bool | None = None,
    variants: bool | None = None,
    detail_tier: str | None = None,
    fast_geometry_only: bool | None = None,
    no_lock: bool = False,
    user_addons: bool = False,
    extra_script_args: list[str] | None = None,
) -> int:
    blender_exe = find_blender_exe()
    if not blender_exe:
        print("ERROR: Blender 5.2+ executable not found.", file=sys.stderr)
        return 1
    cmd = build_safe_blender_bake_cmd(
        blender_exe,
        script,
        blend_file=blend_file,
        threads=threads,
        user_addons=user_addons,
        extra_script_args=extra_script_args or None,
    )
    env = build_safe_cycles_env(
        threads=threads,
        device=device,
        cooldown=cooldown,
        tile_size=tile_size,
        generate_lods=lods,
        generate_variants=variants,
        detail_tier=detail_tier,
        fast_geometry_only=fast_geometry_only,
    )
    with gpu_bake_lock(enabled=not no_lock, label=Path(script).parent.name):
        return subprocess.call(cmd, env=env, creationflags=windows_creationflags())


def _build_parser() -> tuple[argparse.ArgumentParser, argparse.ArgumentParser]:
    parser = argparse.ArgumentParser(
        prog="vforge",
        description="Velum Forge — Perspective & Ortho Reference 3D CAD, Cycles PBR Baking, Optional Rating Reviews & Studio",
    )
    parser.add_argument("--version", action="version", version=f"velum-forge {__version__}")
    sub = parser.add_subparsers(dest="cmd")

    # 1. GENERATE
    p_gen = sub.add_parser("generate", help="Generate a 3D asset from a prompt + optional reference images!")
    p_gen.add_argument("name", help="Asset name or slug (e.g. 'red_snapper', 'ocean_dr_800', or 'army_asu_cap')")
    p_gen.add_argument("--prompt", default="", help="Detailed natural-language description of proportions, parts & materials")
    p_gen.add_argument("--kind", default="prop", choices=list(VALID_KINDS), help="3D archetype")
    p_gen.add_argument("--subcategory", default=None, help="Genre subcategory (e.g. commercial_retail, hospitality_cafe, industrial_bay, hat, hair, back)")
    p_gen.add_argument("--ugc-type", default=None, help="Explicit Roblox UGC accessory slot (hat, hair, face, neck, shoulder, front, back, waist)")
    p_gen.add_argument("--length", type=float, default=None, help="Target real-world length/frontage in meters (auto-defaults per kind, 0.35 m for ugc)")
    p_gen.add_argument("--profile", default="auto", choices=["auto", "roblox", "roblox-ugc", "game", "render", "print"], help="QA profile ('auto' uses 'game' for building/arch, 'roblox-ugc' for ugc, 'roblox' otherwise)")
    p_gen.add_argument("--bake-res", type=int, default=None, help="Per-set PBR bake resolution (default: 1024 for ugc, 2048 otherwise)")
    p_gen.add_argument("--ref", action="append", default=[], help="Reference image path(s) — repeat --ref for multiple angles")
    p_gen.add_argument("--ref-url", action="append", default=[], help="Reference URL(s) (Google Maps, Street View, official website) — repeatable; enables web research")
    p_gen.add_argument("--web-research", action="store_true", help="Opt-in Web & Street-View Research (authorize online reference & dimension verification)")
    p_gen.add_argument("--ref-view", default="auto", help="Reference view tag (auto, hero, street_view, closeup, ortho_side, ortho_front, ortho_top)")
    p_gen.add_argument("--ortho-grid", action="store_true", help="Enable optional metric blueprint grid (strictly for ortho blueprints)")
    p_gen.add_argument("--iterate", action="store_true", help="Enable optional Iterative Critic & Honest Rating Review Loop (always 10.0/10 target)")
    p_gen.add_argument("--rate-to-10", action="store_true", help="Enable Strict 10/10 Honest Rating Loop (do not rush or fake score)")
    p_gen.add_argument("--high-poly", action="store_true", help="Opt-in High-Poly Uncapped Mode (no 300k/20k tri caps + ArchViz segment floors)")
    p_gen.add_argument("--botanics", action="store_true", help="Opt-in: include 3D trees, palms, planters & botanicals (default: OFF)")
    p_gen.add_argument("--roads", action="store_true", help="Opt-in: include roads, curbs, sidewalk apron, streetlamps & hydrants (default: OFF — building flush at Z=0)")
    p_gen.add_argument("--lods", action="store_true", help="Opt-in (compute-heavy): generate LOD1-LOD3 & lod_comparison_sheet.png (default: OFF)")
    p_gen.add_argument("--variants", action="store_true", help="Opt-in (token/compute-heavy): bake 4 palette variants & variants_lineup.png (default: OFF — 1 primary finish)")
    p_gen.add_argument("--detail-tier", default=None, choices=list(VALID_DETAIL_TIERS), help="Asset detail tier: low (8 segs, 1 bevel), standard (16 segs, 2 bevels, default), high (24 segs, 3 bevels), ultra (32 segs, 4 bevels)")
    p_gen.add_argument("--detail-override", action="append", default=[], help="Optional per-category segment override as 'category=segs' (repeatable)")
    p_gen.add_argument("--target-score", type=float, default=10.0, help="Target honest rating (locked at 10.0/10 strict)")
    p_gen.add_argument("--max-iterations", type=int, default=0, help="Iteration cap when --iterate is enabled (0 = unlimited until 10.0/10)")
    p_gen.add_argument("--allow-qa-warnings", action="store_true", help="Do not cap rating on QA warnings during iterative review")
    p_gen.add_argument("--focus-notes", default="", help="Optional review critic focus instructions")
    p_gen.add_argument("--engine", default="parametric", choices=["parametric", "claude", "codex", "gemini", "handoff"], help="Generation engine")
    p_gen.add_argument("--source-blend", default=None, help="[retexture] Path to existing source .blend file")
    p_gen.add_argument("--object", default=None, help="[retexture] Target MESH object name inside source .blend (defaults to active/selected MESH)")
    p_gen.add_argument("--textures-dir", default=None, help="[retexture] Output folder for baked PBR + Height/Displacement maps")
    p_gen.add_argument("--in-place", action=argparse.BooleanOptionalAction, default=True, help="[retexture] Save directly into source .blend with automatic safety backup (default: True)")
    p_gen.add_argument("--dir", default=str(EXAMPLES_DIR), help="Parent output directory")

    # 1B. RETEXTURE (Dedicated In-Place UV Unwrap, Texturing, Engraving & Baking on Existing .blend Objects)
    p_ret = sub.add_parser("retexture", help="UV unwrap, texture, engrave & bake an EXISTING object directly inside its source .blend")
    p_ret.add_argument("source_blend", help="Path to the existing source .blend file (e.g. 'D:\\Blender\\Blender Saves\\Project Americas9.blend')")
    p_ret.add_argument("--object", default="", help="Target MESH object name (defaults to the active/selected MESH inside the .blend)")
    p_ret.add_argument("--name", default="", help="Optional project slug/name (defaults to target object or blend stem)")
    p_ret.add_argument("--subcategory", default="stone_engraving", choices=["stone_engraving", "painted_decal", "sculpt_bake", "pbr_resurface"], help="Retexture methodology subcategory")
    p_ret.add_argument("--prompt", default="", help="Reference/material/engraving description")
    p_ret.add_argument("--ref", action="append", default=[], help="Reference photo path(s) — repeatable")
    p_ret.add_argument("--textures-dir", default=None, help="Output folder for baked PBR + 16-bit Height maps")
    p_ret.add_argument("--bake-res", type=int, default=None, help="Final PBR map resolution (default: 1024 for stone_engraving, 2048 otherwise)")
    p_ret.add_argument("--in-place", action=argparse.BooleanOptionalAction, default=True, help="Save directly into source .blend with timestamped .pre_retexture backup (default: True)")
    p_ret.add_argument("--out-blend", default="", help="Optional explicit output .blend path instead of modifying source in-place")
    p_ret.add_argument("--engine", default="handoff", choices=["handoff", "parametric", "claude", "codex", "gemini"], help="Execution mode (default: handoff AI prompt; parametric runs baseline in-place unwrap+bake immediately)")
    p_ret.add_argument("--dir", default=str(EXAMPLES_DIR), help="Parent workspace directory for staging scripts/references")
    p_ret.add_argument("--threads", type=int, default=None)
    p_ret.add_argument("--device", default="auto", choices=["auto", "gpu", "optix", "cuda", "hip", "oneapi", "metal", "cpu"])
    p_ret.add_argument("--user-addons", action="store_true")

    # 2. ADD-REF, SYNTH-REF, ANALYZE-REF & BRIEF
    p_ref = sub.add_parser("add-ref", help="Attach local reference image(s) OR fetch verified web photos (`--web-research`)")
    p_ref.add_argument("asset_dir", help="Target asset directory")
    p_ref.add_argument("images", nargs="*", default=[], help="Zero or more local PNG/JPG/WebP reference images")
    p_ref.add_argument("--view", default="auto", help="View type (auto, hero, street_view, closeup, ortho_side, ortho_front, ortho_top)")
    p_ref.add_argument("--views", default="", help="Comma-separated view tags for web research (e.g. hero,3q,interior_hero,macro_detail)")
    p_ref.add_argument("--projection", default="auto", choices=["auto", "perspective", "ortho_blueprint"])
    p_ref.add_argument("--lens", type=float, default=None, help="Optional focal length in mm for perspective photos (e.g. 28, 35, 50)")
    p_ref.add_argument("--web-research", action="store_true", help="Discover and download verified real-world photo references into references/real_photos/")
    p_ref.add_argument("--query", default="", help="Search query for --web-research (e.g. 'Berliner Fernsehturm Sphere restaurant interior')")
    p_ref.add_argument("--ref-url", action="append", default=[], help="Direct reference image URL(s) to download & validate (repeatable)")
    p_ref.add_argument("--max-images", "--count", dest="max_images", type=int, default=6, help="Maximum images to download with --web-research (default: 6)")
    p_ref.add_argument("--min-short-edge", type=int, default=640, help="Minimum short-edge pixel dimension for web photos (default: 640)")
    p_ref.add_argument("--kind", default=None, choices=list(VALID_KINDS), help="Optional asset kind tag for reference manifest")

    p_sref = sub.add_parser("synth-ref", help="Synthesize multi-angle studio/architectural & macro reference sheets via Nano Banana 3 (or emit offline manifest)")
    p_sref.add_argument("asset_dir", help="Target asset directory")
    p_sref.add_argument("--prompt", default="", help="Subject/scene prompt for reference synthesis")
    p_sref.add_argument("--kind", default=None, choices=list(VALID_KINDS), help="Asset category (building, arch, prop, weapon, ugc, vehicle, organic, cad)")
    p_sref.add_argument("--views", default="", help="Comma-separated views (default: hero,ortho,macro,joinery for arch or front_3q,side_profile,rear_3q,macro_detail)")
    p_sref.add_argument("--parts", default="", help="Comma-separated per-part macro cards to synthesize (e.g. dining_chair,place_setting,balustrade_joint)")
    p_sref.add_argument("--style", default="photorealistic_studio", choices=["photorealistic_studio", "architectural_editorial"], help="Reference visual style")
    p_sref.add_argument("--nanobanana", action=argparse.BooleanOptionalAction, default=True, help="Invoke Nano Banana 3 API when GEMINI_API_KEY is available (default: True)")
    p_sref.add_argument("--nanobanana-model", default=DEFAULT_NANOBANANA_IMAGE_MODEL, help=f"Nano Banana image model (default: {DEFAULT_NANOBANANA_IMAGE_MODEL})")
    p_sref.add_argument("--auto-analyze", action=argparse.BooleanOptionalAction, default=True, help="Automatically run Stage 0 analyze-ref after synthesis (default: True)")

    p_anref = sub.add_parser("analyze-ref", help="Stage 0 foreground segmentation, 20px grids, Nano Banana 3 depth/normal maps, per-part feature cards & cross-ref reconciliation")
    p_anref.add_argument("asset_dir", help="Target asset directory")
    p_anref.add_argument("--kind", default=None, choices=list(VALID_KINDS), help="Optional category override for per-part feature decomposition")
    p_anref.add_argument("--nanobanana", action="store_true", help="Generate Nano Banana 3 OpenGL Normal maps (Normal-First default) + Gemini 4 per-part analysis")
    p_anref.add_argument("--nanobanana-model", default="gemini-3-pro-image", help="Nano Banana image model (default: gemini-3-pro-image; also supports gemini-nano-banana-2.1, gemini-3.1-flash-lite-image)")
    p_anref.add_argument("--include-depth", action="store_true", help="Opt-in: also generate/display Nano Banana 3 Depth Map panel (default: OFF — Normal-First per A/B benchmark)")
    p_anref.add_argument("--depth-backend", default="auto", choices=["auto", "nanobanana", "local_onnx", "integrated"], help="Depth source backend: auto (default), nanobanana, local_onnx (optional Depth-Anything-V2-Small ONNX), or integrated (Mirror-DCT normal height)")
    p_anref.add_argument("--turnaround", action="store_true", help="With --nanobanana, also synthesize a clean studio orthographic turnaround sheet")
    p_anref.add_argument("--import-depth", action="append", default=[], help="Opt-in: import an externally generated Nano Banana depth map as 'ref_stem=/path/to/depth.png' (repeatable)")
    p_anref.add_argument("--import-normal", action="append", default=[], help="Import an externally generated Nano Banana OpenGL normal map as 'ref_stem=/path/to/normal.png' (repeatable)")

    p_rver = sub.add_parser("roblox-verify", help="Generate matched-perspective Roblox Studio reference verification camera script (<Slug>_RobloxVerifyCam.luau)")
    p_rver.add_argument("asset_dir", help="Target asset directory containing asset_spec.json")
    p_rver.add_argument("--model-name", default="", help="Model name inside Roblox Workspace (default: asset slug)")
    p_rver.add_argument("--studs-per-meter", type=float, default=3.0, help="Roblox export scale in studs/m (default: 3.0; 4.0 for ARCH_SCALE buildings)")
    p_rver.add_argument("--out", default="", help="Optional explicit output .luau path")

    p_brf = sub.add_parser("brief", help="Print AI Agent Handoff Prompt or build Stage 0 asset_brief.json + PROPORTION_SHEET.md")
    p_brf.add_argument("asset_dir", help="Target asset directory")
    p_brf.add_argument("--kind", default=None, choices=list(VALID_KINDS), help="Override/set asset archetype when building brief")
    p_brf.add_argument("--subcategory", default=None, help="Override/set genre subcategory")
    p_brf.add_argument("--ugc-type", default=None, help="Explicit UGC accessory type (hat, hair, face, neck, shoulder, front, back, waist)")
    p_brf.add_argument("--prompt", default="", help="Optional prompt text for brief generation")
    p_brf.add_argument("--write-brief", action="store_true", help="Write/refresh asset_brief.json & PROPORTION_SHEET.md")
    p_brf.add_argument("--allow-no-refs", "--allow-no-ref", dest="allow_no_refs", action="store_true", help="Explicitly bypass Hard Reference Gate when 0 references exist (stamps reference_grounded=false & caps review <= 7.5/10)")
    p_brf.add_argument("--json", action="store_true", help="Output asset_brief.json payload instead of handoff prompt text")
    p_brf.add_argument("--next-iteration", action="store_true", help="Print the targeted Next-Iteration Defect Fix prompt instead")
    p_brf.add_argument("--rate-to-10", action=argparse.BooleanOptionalAction, default=None, help="Include or suppress strict 10/10 rating loop in printed brief")
    p_brf.add_argument("--high-poly", action=argparse.BooleanOptionalAction, default=None, help="Include or suppress High-Poly Uncapped Mode (no 300k cap) in printed brief")
    p_brf.add_argument("--web-research", action=argparse.BooleanOptionalAction, default=None, help="Include or suppress opt-in Web & Street-View Research in printed brief")
    p_brf.add_argument("--botanics", action=argparse.BooleanOptionalAction, default=None, help="Override Botanics opt-in status in printed brief")
    p_brf.add_argument("--roads", action=argparse.BooleanOptionalAction, default=None, help="Override Roads & Site Apron opt-in status in printed brief")
    p_brf.add_argument("--lods", action=argparse.BooleanOptionalAction, default=None, help="Override LOD1-LOD3 generation opt-in status in printed brief")
    p_brf.add_argument("--variants", action=argparse.BooleanOptionalAction, default=None, help="Override Multi-Palette Variants opt-in status in printed brief")
    p_brf.add_argument("--detail-tier", default=None, choices=list(VALID_DETAIL_TIERS), help="Override Detail Tier in printed brief")

    p_vref = sub.add_parser("verify-ref", help="Stage 2.5 automated camera-pose solver & 4-panel Ghost/Diff reference check (whole asset OR per-part macro)")
    p_vref.add_argument("target", help="Path to build_*.py script or .blend file")
    p_vref.add_argument("--ref", default="", help="Reference image path (auto-reads asset_spec.json when omitted)")
    p_vref.add_argument("--out-dir", default="", help="Output directory for diff sheet & metrics JSON")
    p_vref.add_argument("--solve-pose", action="store_true", help="Run 2-stage coarse->fine camera pose search")
    p_vref.add_argument("--update-spec", action="store_true", help="Persist solved camera pose back into asset_spec.json")
    p_vref.add_argument("--ref-index", type=int, default=0, help="Reference index inside asset_spec.json")
    p_vref.add_argument("--target-objects", default="", help="Comma-separated Blender object names to isolate for per-part 1:1 verification")
    p_vref.add_argument("--target-pattern", default="", help="Glob pattern matching Blender object names to isolate (e.g. 'SphereRest_DiningSet_01*')")
    p_vref.add_argument("--macro-part", default="", help="Semantic part/zone tag (`vf_part_role` or `vf_zone_id`) for tight 1.15x close-up verification")
    p_vref.add_argument("--interior-elevation", action="store_true", help="Enable interior lighting rig & inside-room camera clip bounds so outer shell does not occlude")
    p_vref.add_argument("--all-parts", action="store_true", help="Batch-verify every part_references entry from asset_spec.json / asset_brief.json / reference_dossier.json")
    p_vref.add_argument("--samples", type=int, default=16, help="Cycles samples for verification render")
    p_vref.add_argument("--res", type=int, default=420, help="Long-edge resolution for pose search / render")
    p_vref.add_argument("--fast", action="store_true", help="Use Workbench silhouette + EEVEE normal/depth/zone-ID (~20x faster than Cycles)")
    p_vref.add_argument("--geometry-engine", default="cycles", choices=["auto", "fast", "cycles"], help="Geometry engine ('fast'/'auto' = Workbench+EEVEE; 'cycles' = GPU Cycles)")
    p_vref.add_argument("--all-refs", action="store_true", help="Verify all staged references in asset_spec.json inside one Blender launch")
    p_vref.add_argument("--zone-deltas", action=argparse.BooleanOptionalAction, default=True, help="Compute semantic per-zone 3D mm/deg deltas (default: True)")
    p_vref.add_argument("--json", action="store_true", help="Print JSON summary")
    p_vref.add_argument("--threads", type=int, default=None)
    p_vref.add_argument("--device", default="auto", choices=["auto", "gpu", "optix", "cuda", "hip", "oneapi", "metal", "cpu"])
    p_vref.add_argument("--user-addons", action="store_true")

    p_cmat = sub.add_parser("calibrate-materials", help="Closed-loop per-region AgX/EEVEE PBR color & roughness calibration under actual asset lighting")
    p_cmat.add_argument("target", help="Path to build_*.py script or .blend file")
    p_cmat.add_argument("--ref", default="", help="Reference photo path (auto-reads asset_spec.json when omitted)")
    p_cmat.add_argument("--ref-index", type=int, default=0, help="Reference index inside asset_spec.json")
    p_cmat.add_argument("--lighting", default="auto", choices=["auto", "studio_negative_fill", "daylight_outdoor", "source_blend_actual"], help="Lighting rig mode (default: auto by category)")
    p_cmat.add_argument("--kind", default="", help="Optional asset category override (building, ugc, weapon, prop, cad, vehicle, organic, retexture)")
    p_cmat.add_argument("--samples", type=int, default=16, help="Samples per calibration preview render (default: 16)")
    p_cmat.add_argument("--res", type=int, default=384, help="Long-edge resolution for calibration preview (default: 384)")
    p_cmat.add_argument("--max-iters", type=int, default=2, help="Max closed-loop calibration iterations (default: 2)")
    p_cmat.add_argument("--target-de00", type=float, default=2.5, help="Convergence CIEDE2000 threshold (default: 2.5)")
    p_cmat.add_argument("--out-dir", default="", help="Output directory for material_calibration_report.json & preview PNGs")
    p_cmat.add_argument("--json", action="store_true", help="Print JSON calibration report")
    p_cmat.add_argument("--threads", type=int, default=None)
    p_cmat.add_argument("--device", default="auto", choices=["auto", "gpu", "optix", "cuda", "hip", "oneapi", "metal", "cpu"])
    p_cmat.add_argument("--user-addons", action="store_true")

    p_vexp = sub.add_parser("verify-export", help="Stage 6B post-export round-trip check on .blend/.fbx/.glb (ZERO_UV, NEG_VOL, glass, rigs, pure-Python GLB & PBR audits)")
    p_vexp.add_argument("target", help="Path to asset directory or .blend file")
    p_vexp.add_argument("--fbx", default="", help="Optional explicit .fbx path")
    p_vexp.add_argument("--glb", default="", help="Optional explicit .glb path")
    p_vexp.add_argument("--ugc-type", default="", help="Optional UGC accessory type for bounds validation")
    p_vexp.add_argument("--out-json", default="", help="Optional path to write verification JSON")
    p_vexp.add_argument("--pure-python", action="store_true", help="Run fast pure-Python GLB + PBR audit only (no Blender launch)")
    p_vexp.add_argument("--no-pbr-audit", action="store_true", help="Skip deterministic PBR texture map validation")
    p_vexp.add_argument("--json", action="store_true", help="Emit JSON report")
    p_vexp.add_argument("--threads", type=int, default=None)
    p_vexp.add_argument("--device", default="auto", choices=["auto", "gpu", "optix", "cuda", "hip", "oneapi", "metal", "cpu"])
    p_vexp.add_argument("--user-addons", action="store_true")

    # 3. REVIEW (Optional Core Feature: Iterative Critic & Honest Rating Reviews)
    p_rev = sub.add_parser("review", help="Optional Iterative Critic & Honest Rating Review tools (config, snapshot, log, status, prompt)")
    rev_sub = p_rev.add_subparsers(dest="review_cmd")

    p_rcfg = rev_sub.add_parser("config", help="Enable/disable or configure the Iterative Review Loop for an asset")
    p_rcfg.add_argument("asset_dir", help="Target asset directory")
    grp_en = p_rcfg.add_mutually_exclusive_group()
    grp_en.add_argument("--enable", action="store_true", help="Enable Iterative Review & Rating mode (always 10.0/10 strict target)")
    grp_en.add_argument("--disable", action="store_true", help="Disable Iterative Review mode (single-pass)")
    p_rcfg.add_argument("--rate-to-10", action="store_true", help="Enable Strict 10/10 mode (always enforced when enabled)")
    p_rcfg.add_argument("--high-poly", action=argparse.BooleanOptionalAction, default=None, help="Toggle opt-in High-Poly Uncapped Mode (--max-tris 0) on this asset")
    p_rcfg.add_argument("--web-research", action=argparse.BooleanOptionalAction, default=None, help="Toggle opt-in Web & Street-View Research on this asset")
    p_rcfg.add_argument("--botanics", action=argparse.BooleanOptionalAction, default=None, help="Toggle opt-in Botanics on this asset")
    p_rcfg.add_argument("--roads", action=argparse.BooleanOptionalAction, default=None, help="Toggle opt-in Roads & Site Apron on this asset")
    p_rcfg.add_argument("--lods", action=argparse.BooleanOptionalAction, default=None, help="Toggle opt-in LOD1-LOD3 generation on this asset")
    p_rcfg.add_argument("--variants", action=argparse.BooleanOptionalAction, default=None, help="Toggle opt-in Multi-Palette Variants on this asset")
    p_rcfg.add_argument("--detail-tier", default=None, choices=list(VALID_DETAIL_TIERS), help="Set Asset Detail Tier (low, standard, high, ultra)")
    p_rcfg.add_argument("--detail-override", action="append", default=None, help="Set per-category segment override(s) as 'category=segs' (repeatable)")
    p_rcfg.add_argument("--ref-url", action="append", default=None, help="Set reference URL(s) (Google Maps, website) on this asset (repeatable)")
    p_rcfg.add_argument("--target", type=float, default=None, help="Target honest rating (locked at 10.0/10)")
    p_rcfg.add_argument("--max-iter", type=int, default=None, help="Optional global lifetime iteration cap (0 = unlimited)")
    p_rcfg.add_argument("--session-budget", type=int, default=None, help="Per-session iteration limit to save quota (default: 10)")
    p_rcfg.add_argument("--plateau-patience", type=int, default=None, help="Consecutive flat iterations triggering 0-error hard-pass (default: 3)")
    p_rcfg.add_argument("--allow-qa-warnings", action="store_true", help="Allow QA warnings without capping rating at 8.9")
    p_rcfg.add_argument("--require-zero-warnings", action="store_true", help="Require 0 QA warnings to approve")
    p_rcfg.add_argument("--focus", default=None, help="Custom critic focus notes")

    p_rsnap = rev_sub.add_parser("snapshot", help="Archive current renders/ & qa_report.json into reviews/iter_XX/")
    p_rsnap.add_argument("asset_dir", help="Target asset directory")
    p_rsnap.add_argument("--iteration", type=int, default=None, help="Explicit iteration number")

    p_rlog = rev_sub.add_parser("log", help="Log an Honest Iteration Review (rating, strengths, categorized defects)")
    p_rlog.add_argument("asset_dir", help="Target asset directory")
    p_rlog.add_argument("--score", type=float, default=None, help="Honest overall rating (0.0 - 10.0)")
    p_rlog.add_argument("--rubric", action="append", default=[], help="Rubric subscore key=val (repeatable)")
    p_rlog.add_argument("--summary", default="", help="Concise honest summary of this iteration")
    p_rlog.add_argument("--strength", action="append", default=[], help="Strength / win bullet (repeatable)")
    p_rlog.add_argument("--defect", action="append", default=[], help="Defect as 'Category|critical/major/minor|Description|Fix' (repeatable)")
    p_rlog.add_argument("--iteration", type=int, default=None, help="Explicit iteration number")
    p_rlog.add_argument("--json-file", default="", help="Optional JSON file containing review payload")
    p_rlog.add_argument("--no-snapshot", action="store_true", help="Skip snapshotting renders/ before logging")
    p_rlog.add_argument("--json", action="store_true", help="Output JSON instead of formatted Markdown review")

    p_rstat = rev_sub.add_parser("status", help="Show iteration rating history, trajectory & approval verdict")
    p_rstat.add_argument("asset_dir", help="Target asset directory")
    p_rstat.add_argument("--json", action="store_true")

    p_rprm = rev_sub.add_parser("prompt", help="Print the targeted Next-Iteration Defect Fix prompt for an AI agent")
    p_rprm.add_argument("asset_dir", help="Target asset directory")

    p_rns = rev_sub.add_parser("new-session", help="Start a fresh review session granting 10 more iterations for follow-up modifications")
    p_rns.add_argument("asset_dir", help="Target asset directory")
    p_rns.add_argument("--budget", type=int, default=None, help="Iterations allowed in this new session (default: 10)")
    p_rns.add_argument("--reason", default="user_modification", help="Reason for opening a new modification session")
    p_rns.add_argument("--json", action="store_true")

    # 4. SYSTEM / STUDIO / QA / BAKE / INSPECT
    p_doc = sub.add_parser("doctor", help="Check Blender 5.2+, CAD B-Rep venv, GPU & AI agent plugins")
    p_doc.add_argument("--json", action="store_true")

    p_sb = sub.add_parser("set-blender", help="Manually set & persist custom blender.exe path in ~/.velum-forge/config.json")
    p_sb.add_argument("path", help="Path to blender.exe (or its installation folder)")

    p_ai = sub.add_parser("install-ai", help="Install Velum Forge plugin & skills into Antigravity, Claude Code & workspace")
    p_ai.add_argument("--workspace", default="", help="Optional project folder to populate .agents/skills & .cursor/rules")
    p_ai.add_argument("--no-antigravity", action="store_true")
    p_ai.add_argument("--no-claude", action="store_true")

    p_stu = sub.add_parser("studio", help="Launch the interactive Velum Forge Desktop Studio App")
    p_stu.add_argument("--port", type=int, default=8765)
    p_stu.add_argument("--no-open", action="store_true")

    sub.add_parser("setup-gui", help="Launch the Setup & Workflow Installer GUI")

    p_new = sub.add_parser("new", help="Scaffold a blank 3D asset generator (`building`, `arch`, `ugc`, `weapon`, `prop`, `cad`, `vehicle`, `boat`, `organic`, `fish`, `retexture`)")
    p_new.add_argument("kind", choices=list(VALID_KINDS))
    p_new.add_argument("name", help="Asset name or slug")
    p_new.add_argument("--subcategory", default=None, help="Optional genre subcategory (e.g. commercial_retail, hospitality_cafe, industrial_bay, hat, back, stone_engraving)")
    p_new.add_argument("--ugc-type", default=None, help="Optional UGC accessory slot (hat, hair, face, neck, shoulder, front, back, waist)")
    p_new.add_argument("--prompt", default="", help="Optional prompt used to resolve subcategory methodology")
    p_new.add_argument("--source-blend", default=None, help="[retexture] Existing source .blend file path")
    p_new.add_argument("--object", default=None, help="[retexture] Target MESH object name inside source .blend")
    p_new.add_argument("--textures-dir", default=None, help="[retexture] Output folder for baked PBR + Height maps")
    p_new.add_argument("--in-place", action=argparse.BooleanOptionalAction, default=True, help="[retexture] Save directly into source .blend with backup")
    p_new.add_argument("--dir", default=str(EXAMPLES_DIR))
    p_new.add_argument("--botanics", action="store_true", help="Opt-in: include 3D botanicals (default: OFF)")
    p_new.add_argument("--roads", action="store_true", help="Opt-in: include sidewalk apron/road datum (default: OFF — walls flush at Z=0)")
    p_new.add_argument("--lods", action="store_true", help="Opt-in: generate LOD1-LOD3 in bake script (default: OFF)")
    p_new.add_argument("--variants", action="store_true", help="Opt-in: bake multi-palette variants (default: OFF)")
    p_new.add_argument("--detail-tier", default="standard", choices=list(VALID_DETAIL_TIERS), help="Asset detail tier: low (8 segs, 1 bevel), standard (16 segs, 2 bevels, default), high (24 segs, 3 bevels), ultra (32 segs, 4 bevels)")
    p_new.add_argument("--detail-override", action="append", default=[], help="Optional per-category segment override as 'category=segs'")

    p_qa = sub.add_parser("qa", help="Run the 10-view visual & geometric QA gate (+ matched perspective & multi-ref comparison)")
    p_qa.add_argument("asset", help="Path to asset directory or .py, .blend, .glb, .fbx, or .step file")
    p_qa.add_argument("--profile", default="auto", choices=["auto", "roblox", "roblox-ugc", "game", "render", "print"])
    p_qa.add_argument("--max-tris", type=int, default=None, help="BVH check tri threshold (default: 300000 or 0 when --high-poly; auto-reads asset_spec.json)")
    p_qa.add_argument("--high-poly", action="store_true", help="Opt-in High-Poly Uncapped Mode (no 300k BVH cap / no 20k part cap)")
    p_qa.add_argument("--detail-tier", default=None, choices=list(VALID_DETAIL_TIERS), help="Detail-consistency QA tier (default: auto-read from asset_spec.json or 'standard')")
    p_qa.add_argument("--forward-axis", default="+Y", choices=["+Y", "-Y"])
    p_qa.add_argument("--ref", default="", help="Optional explicit reference image path for side-by-side comparison")
    p_qa.add_argument("--ortho-grid", action="store_true", help="Overlay subtle metric blueprint grid strictly on ORTHO views")
    p_qa.add_argument("--snapshot-iteration", action="store_true", help="Archive renders & qa_report.json into reviews/iter_XX/")
    p_qa.add_argument("--threads", type=int, default=None, help="Cap Blender CPU threads (default: safe <= 8)")
    p_qa.add_argument("--device", default="auto", choices=["auto", "gpu", "optix", "cuda", "hip", "oneapi", "metal", "cpu"], help="Cycles compute device")
    p_qa.add_argument("--user-addons", action="store_true", help="Load user Blender add-ons instead of --factory-startup")
    p_qa.add_argument("--fast", action="store_true")
    p_qa.add_argument("--siblings", action="store_true", help="Print compact sibling-class forensic parity table")
    p_qa.add_argument("--include-hidden", action="store_true", help="Include hidden modular alternate objects in geometry/topology QA audits")

    p_bake = sub.add_parser("bake", help="Run hardware-safe headless Blender 5.2+ 2K Cycles PBR bake (+ optional variants/LODs) script")
    p_bake.add_argument("script", help="Path to bake_lod_variants.py (pass script args after `--`)")
    p_bake.add_argument("--blend", default=None, help="Optional .blend file to open before running the script")
    p_bake.add_argument("--lods", action=argparse.BooleanOptionalAction, default=None, help="Enable/disable LOD1-LOD3 generation via VELUM_GENERATE_LODS (default: asset_spec.json / OFF)")
    p_bake.add_argument("--variants", action=argparse.BooleanOptionalAction, default=None, help="Enable/disable multi-palette variants via VELUM_GENERATE_VARIANTS (default: asset_spec.json / OFF)")
    p_bake.add_argument("--detail-tier", default=None, choices=list(VALID_DETAIL_TIERS), help="Optional detail tier override via VELUM_DETAIL_TIER")
    p_bake.add_argument("--threads", type=int, default=None, help="Cap Blender/OIDN CPU threads (default: safe <= 8)")
    p_bake.add_argument("--device", default="auto", choices=["auto", "gpu", "optix", "cuda", "hip", "oneapi", "metal", "cpu"], help="Cycles compute device (default: auto GPU-only)")
    p_bake.add_argument("--cooldown", type=float, default=1.0, help="Seconds to pause between heavy Cycles passes (default: 1.0)")
    p_bake.add_argument("--tile-size", type=int, default=512, help="Cycles tile size in px to prevent power/VRAM spikes (default: 512)")
    p_bake.add_argument("--no-lock", action="store_true", help="Bypass the sequential cross-process GPU bake lock")
    p_bake.add_argument("--user-addons", action="store_true", help="Load user Blender add-ons instead of --factory-startup")

    p_run = sub.add_parser("run", help="Run ANY custom/close-up headless Blender script with full GPU-only & thermal guardrails")
    p_run.add_argument("script", help="Path to Python script for Blender (pass script args after `--`)")
    p_run.add_argument("--blend", default=None, help="Optional .blend file to open before running the script")
    p_run.add_argument("--threads", type=int, default=None, help="Cap Blender/OIDN CPU threads (default: safe <= 8)")
    p_run.add_argument("--device", default="auto", choices=["auto", "gpu", "optix", "cuda", "hip", "oneapi", "metal", "cpu"], help="Cycles compute device (default: auto GPU-only)")
    p_run.add_argument("--cooldown", type=float, default=1.0, help="Seconds to pause between Cycles render/bake passes (default: 1.0)")
    p_run.add_argument("--tile-size", type=int, default=512, help="Cycles tile size in px to prevent power/VRAM spikes (default: 512)")
    p_run.add_argument("--no-lock", action="store_true", help="Bypass the sequential cross-process GPU lock")
    p_run.add_argument("--user-addons", action="store_true", help="Load user Blender add-ons instead of --factory-startup")

    p_ins = sub.add_parser("inspect", help="Inspect mesh watertightness, Euler number, m/studs size & 20k tri cap")
    p_ins.add_argument("mesh", help="Path to .glb/.stl/.obj/.ply")
    p_ins.add_argument("--json", action="store_true")

    return parser, p_rev


def build_parser() -> argparse.ArgumentParser:
    """Return the configured top-level `vforge` CLI `ArgumentParser`."""
    return _build_parser()[0]


def main(argv: list[str] | None = None) -> int:
    parse_argv, extra_script_args = _split_script_argv(argv)
    parser, p_rev = _build_parser()
    args = parser.parse_args(parse_argv)

    if args.cmd in (None, "studio"):
        port = getattr(args, "port", 8765)
        no_open = getattr(args, "no_open", False)
        launch_studio(port=port, open_window=not no_open)
        return 0

    if args.cmd == "generate":
        slug = slugify(args.name)
        title = args.name.replace("_", " ").title()
        asset_dir = Path(args.dir).resolve() / slug
        staged = stage_local_reference_files(asset_dir, args.ref, view=args.ref_view) if args.ref else []
        hp_on = bool(args.high_poly)
        c_kind = canonical_kind(args.kind)
        meth = resolve_methodology(args.kind, subcategory=args.subcategory or args.ugc_type, prompt=args.prompt or title)
        if args.profile == "auto":
            if c_kind == "ugc":
                resolved_profile = "roblox-ugc"
            elif hp_on or args.kind in ("building", "arch") or c_kind == "building":
                resolved_profile = "game"
            else:
                resolved_profile = meth.qa_profile or "roblox"
        else:
            resolved_profile = args.profile
        iter_enabled = bool(args.iterate or args.rate_to_10)
        review_cfg = {
            "enabled": iter_enabled,
            "target_score": 10.0,
            "max_iterations": int(args.max_iterations),
            "require_zero_qa_warnings": not bool(args.allow_qa_warnings),
            "strict_ten": True,
            "focus_notes": str(args.focus_notes or ""),
        }
        resolved_tier = normalize_detail_tier(args.detail_tier, high_poly=hp_on)
        clean_overrides = normalize_detail_overrides(args.detail_override)
        created = generate_parametric_scripts(
            asset_dir,
            slug=slug,
            title=title,
            kind=args.kind,
            subcategory=meth.subcategory,
            ugc_type=args.ugc_type,
            prompt=args.prompt or title,
            length_m=args.length,
            references=staged,
            reference_urls=args.ref_url,
            allow_web_research=bool(args.web_research or args.ref_url),
            profile=resolved_profile,
            bake_res=args.bake_res,
            ortho_blueprint_grid=bool(args.ortho_grid),
            review_loop=review_cfg,
            rate_to_ten=True if iter_enabled else None,
            high_poly_uncapped=hp_on,
            include_botanics=bool(args.botanics),
            include_roads=bool(args.roads),
            generate_lods=bool(args.lods),
            generate_variants=bool(args.variants),
            detail_tier=resolved_tier,
            detail_overrides=clean_overrides,
            source_blend=args.source_blend,
            target_object=args.object,
            in_place=bool(args.in_place),
            textures_out_dir=args.textures_dir,
        )
        print(f"[Velum Forge] Staged spec & baseline generator at: {asset_dir}")
        if args.engine == "handoff":
            print("\n=== COPY & PASTE INTO ANTIGRAVITY / CURSOR / CLAUDE ===\n")
            print(build_agent_handoff_prompt(asset_dir))
            return 0
        if args.engine in ("claude", "codex", "gemini"):
            ai_cmd = build_ai_cli_invocation(args.engine, asset_dir)
            if not ai_cmd:
                print(f"ERROR: AI CLI '{args.engine}' not found on PATH. Printing AI Handoff Prompt instead:\n", file=sys.stderr)
                print(build_agent_handoff_prompt(asset_dir))
                return 1
            return subprocess.call(ai_cmd, cwd=str(asset_dir))

        if c_kind == "retexture":
            if not args.source_blend:
                print("ERROR: `--kind retexture` with `--engine parametric` requires `--source-blend <path.blend>`.", file=sys.stderr)
                return 2
            retex_args: list[str] = []
            if args.object:
                retex_args.extend(["--object", args.object])
            if args.textures_dir:
                retex_args.extend(["--textures-dir", str(Path(args.textures_dir).resolve())])
            retex_args.append("--in-place" if args.in_place else "--no-in-place")
            return _run_safe_blender_script(
                created["build_script"],
                blend_file=str(Path(args.source_blend).resolve()),
                extra_script_args=retex_args,
            )

        gen_max_tris = 0 if hp_on else (4000 if resolved_profile == "roblox-ugc" else 300000)
        rc = _run_qa_cli(
            created["build_script"],
            profile=resolved_profile,
            forward_axis="+Y",
            ortho_grid=bool(args.ortho_grid),
            snapshot_iteration=iter_enabled,
            max_tris=gen_max_tris,
            high_poly=hp_on,
            detail_tier=resolved_tier,
        )
        if rc != 0:
            return rc
        if created.get("bake_script"):
            blender_exe = find_blender_exe()
            if blender_exe:
                cmd = build_safe_blender_bake_cmd(blender_exe, created["bake_script"])
                env = build_safe_cycles_env(
                    generate_lods=bool(args.lods),
                    generate_variants=bool(args.variants),
                    detail_tier=resolved_tier,
                )
                with gpu_bake_lock(enabled=True, label=slug):
                    return subprocess.call(cmd, env=env, creationflags=windows_creationflags())
        return 0

    if args.cmd == "retexture":
        src_blend = Path(args.source_blend).resolve()
        raw_name = args.name or args.object or f"{src_blend.stem}_retexture"
        slug = slugify(raw_name)
        title = raw_name.replace("_", " ").title()
        asset_dir = Path(args.dir).resolve() / slug
        staged = stage_local_reference_files(asset_dir, args.ref) if args.ref else []
        in_place_eff = bool(args.in_place) and not bool(args.out_blend)
        created = generate_parametric_scripts(
            asset_dir,
            slug=slug,
            title=title,
            kind="retexture",
            subcategory=args.subcategory,
            prompt=args.prompt or f"Retexture and UV unwrap {args.object or title} inside {src_blend.name}",
            references=staged,
            bake_res=args.bake_res,
            source_blend=str(src_blend),
            target_object=args.object or None,
            in_place=in_place_eff,
            textures_out_dir=args.textures_dir,
        )
        print(f"[Velum Forge] Staged in-place retexture project at: {asset_dir}")
        if args.engine == "handoff":
            print("\n=== COPY & PASTE INTO ANTIGRAVITY / CURSOR / CLAUDE ===\n")
            print(build_agent_handoff_prompt(asset_dir, subcategory=args.subcategory))
            return 0
        if args.engine in ("claude", "codex", "gemini"):
            ai_cmd = build_ai_cli_invocation(args.engine, asset_dir)
            if not ai_cmd:
                print(f"ERROR: AI CLI '{args.engine}' not found on PATH. Printing AI Handoff Prompt instead:\n", file=sys.stderr)
                print(build_agent_handoff_prompt(asset_dir, subcategory=args.subcategory))
                return 1
            return subprocess.call(ai_cmd, cwd=str(asset_dir))
        retex_args: list[str] = []
        if args.object:
            retex_args.extend(["--object", args.object])
        if args.textures_dir:
            retex_args.extend(["--textures-dir", str(Path(args.textures_dir).resolve())])
        if args.out_blend:
            retex_args.extend(["--out-blend", str(Path(args.out_blend).resolve())])
        retex_args.append("--in-place" if in_place_eff else "--no-in-place")
        if args.bake_res:
            retex_args.extend(["--res", str(int(args.bake_res))])
        return _run_safe_blender_script(
            created["build_script"],
            blend_file=str(src_blend),
            threads=args.threads,
            device=args.device,
            user_addons=args.user_addons,
            extra_script_args=retex_args,
        )

    if args.cmd == "add-ref":
        ad = Path(args.asset_dir).resolve()
        staged_local: list[dict] = []
        if args.images:
            staged_local = stage_local_reference_files(
                ad, args.images, view=args.view, projection=args.projection, lens_mm=args.lens
            )
            sync_references_into_spec(ad, staged_local)
        if args.web_research or args.query or args.ref_url:
            views_list = [v.strip() for v in str(args.views or "").split(",") if v.strip()] or None
            web_res = add_references_from_web_research(
                ad,
                query=str(args.query or ""),
                count=int(args.max_images),
                ref_urls=list(args.ref_url or []),
                views=views_list,
                kind=args.kind,
                projection=args.projection,
                lens_mm=args.lens,
                min_short_edge=int(args.min_short_edge),
            )
            if staged_local:
                web_res["local_staged"] = staged_local
            print(json.dumps(web_res, indent=2))
            return 0 if (web_res.get("ok") or staged_local) else 2
        if not staged_local:
            print(
                "ERROR: Provide local image path(s) OR pass --web-research --query \"...\" / --ref-url <url>.",
                file=sys.stderr,
            )
            return 2
        print(json.dumps(staged_local, indent=2))
        return 0

    if args.cmd == "synth-ref":
        ad = Path(args.asset_dir).resolve()
        views_list = [v.strip() for v in str(args.views or "").split(",") if v.strip()] or None
        parts_list = [p.strip() for p in str(args.parts or "").split(",") if p.strip()] or None
        res = synthesize_nanobanana_reference_sheet(
            ad,
            prompt=str(args.prompt or ""),
            kind=str(args.kind or ""),
            views=views_list,
            parts=parts_list,
            style=str(args.style or "photorealistic_studio"),
            image_model=str(args.nanobanana_model or DEFAULT_NANOBANANA_IMAGE_MODEL),
            auto_analyze=bool(args.auto_analyze),
            use_nanobanana=bool(args.nanobanana),
        )
        print(json.dumps(res, indent=2))
        return int(res.get("exit_code", 0 if res.get("ok") else 3))

    if args.cmd == "analyze-ref":
        ad = Path(args.asset_dir).resolve()

        def _parse_map_kv(items: list[str]) -> dict[str, str]:
            out_m: dict[str, str] = {}
            for raw in items or []:
                if "=" in raw:
                    k, v = raw.split("=", 1)
                    if k.strip() and v.strip():
                        out_m[k.strip()] = v.strip()
            return out_m

        summary = analyze_references_dir(
            ad,
            kind=args.kind,
            use_nanobanana=bool(args.nanobanana),
            nanobanana_model=args.nanobanana_model,
            include_depth=bool(args.include_depth),
            generate_turnaround=bool(args.turnaround),
            import_depth_maps=_parse_map_kv(args.import_depth) or None,
            import_normal_maps=_parse_map_kv(args.import_normal) or None,
            depth_backend=args.depth_backend,
        )
        ref_dir = ad / "references"
        if (ad / "asset_spec.json").is_file() and ref_dir.is_dir():
            updated = []
            for item in summary.get("references") or []:
                if item.get("source") and Path(item["source"]).is_file():
                    meta = analyze_reference_image(Path(item["source"]))
                    if item.get("suggested_role"):
                        meta["suggested_role"] = item["suggested_role"]
                    if item.get("depth_path"):
                        meta["depth_path"] = item["depth_path"]
                    if item.get("normal_path"):
                        meta["normal_path"] = item["normal_path"]
                    if item.get("relief_sheet_path"):
                        meta["relief_sheet_path"] = item["relief_sheet_path"]
                    updated.append(meta)
            if updated:
                sync_references_into_spec(ad, updated)
        print(json.dumps(summary, indent=2))
        return 0

    if args.cmd == "brief":
        ad = Path(args.asset_dir).resolve()
        if args.write_brief or args.kind or args.subcategory or args.ugc_type or args.json or not (ad / "asset_brief.json").is_file():
            try:
                brief_data = build_asset_brief(
                    ad,
                    kind=args.kind,
                    subcategory=args.subcategory,
                    prompt=args.prompt,
                    ugc_type=args.ugc_type,
                    run_ref_analysis=True,
                    require_references=not bool(args.allow_no_refs),
                    allow_no_refs=bool(args.allow_no_refs),
                )
            except ReferenceGateError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            if args.json:
                print(json.dumps(brief_data, indent=2))
                return 0
        print(
            build_next_iteration_prompt(ad)
            if args.next_iteration
            else build_agent_handoff_prompt(
                ad,
                subcategory=args.subcategory,
                rate_to_ten=args.rate_to_10,
                high_poly=args.high_poly,
                web_research=args.web_research,
                include_botanics=args.botanics,
                include_roads=args.roads,
                generate_lods=args.lods,
                generate_variants=args.variants,
                detail_tier=args.detail_tier,
            )
        )
        return 0

    if args.cmd == "verify-ref":
        tgt = Path(args.target).resolve()
        asset_dir = tgt if tgt.is_dir() else tgt.parent
        spec_path = asset_dir / "asset_spec.json"
        ref_file = args.ref
        if not ref_file and spec_path.is_file():
            try:
                sp = json.loads(spec_path.read_text(encoding="utf-8-sig"))
                sp_refs = sp.get("references") or []
                idx_r = max(0, min(len(sp_refs) - 1, int(args.ref_index))) if sp_refs else 0
                if sp_refs and sp_refs[idx_r].get("path"):
                    ref_file = str(sp_refs[idx_r]["path"])
            except Exception:
                ref_file = ""
        if not ref_file and (asset_dir / "references").is_dir():
            cands = [
                p for p in sorted((asset_dir / "references").iterdir())
                if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
                and not p.stem.startswith(("grid_", "annotated_", "crop_"))
            ]
            if not cands and (asset_dir / "references" / "real_photos").is_dir():
                cands = [
                    p for p in sorted((asset_dir / "references" / "real_photos").iterdir())
                    if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
                ]
            if cands:
                ref_file = str(cands[0])
        if not ref_file and not bool(args.all_refs) and not bool(args.all_parts):
            print("ERROR: No reference image found. Pass --ref <img_path> or stage references first.", file=sys.stderr)
            return 2

        ref_script = str(BLENDER_ENGINE_DIR / "vflib" / "ref_audit.py")
        extra_args: list[str] = []
        blend_file: str | None = None
        if tgt.suffix.lower() == ".blend":
            blend_file = str(tgt)
            extra_args.extend(["--blend", str(tgt)])
        else:
            extra_args.extend(["--script", str(tgt)])
        if ref_file:
            extra_args.extend(["--ref", str(Path(ref_file).resolve())])
        if args.out_dir:
            extra_args.extend(["--out-dir", str(Path(args.out_dir).resolve())])
        if spec_path.is_file():
            extra_args.extend(["--spec", str(spec_path)])
        if args.target_objects:
            extra_args.extend(["--target-objects", str(args.target_objects)])
        if args.target_pattern:
            extra_args.extend(["--target-pattern", str(args.target_pattern)])
        if args.macro_part:
            extra_args.extend(["--macro-part", str(args.macro_part)])
        if args.interior_elevation:
            extra_args.append("--interior-elevation")
        if args.all_parts:
            extra_args.append("--all-parts")
        extra_args.extend(["--ref-index", str(args.ref_index), "--samples", str(args.samples), "--res", str(args.res)])
        use_fast = bool(args.fast or args.geometry_engine in ("fast", "auto"))
        if args.fast:
            extra_args.append("--fast")
        extra_args.extend(["--geometry-engine", str(args.geometry_engine)])
        if args.all_refs:
            extra_args.append("--all-refs")
        if not bool(args.zone_deltas):
            extra_args.append("--no-zone-deltas")
        if args.solve_pose:
            extra_args.append("--solve-pose")
        if args.update_spec:
            extra_args.append("--update-spec")
        if args.json:
            extra_args.append("--json")
        return _run_safe_blender_script(
            ref_script,
            blend_file=blend_file,
            threads=args.threads,
            device=args.device,
            cooldown=0.0 if use_fast else 0.4,
            fast_geometry_only=use_fast,
            user_addons=args.user_addons,
            extra_script_args=extra_args,
        )

    if args.cmd == "calibrate-materials":
        tgt = Path(args.target).resolve()
        asset_dir = tgt if tgt.is_dir() else tgt.parent
        spec_path = asset_dir / "asset_spec.json"
        ref_file = args.ref
        if not ref_file and spec_path.is_file():
            try:
                sp = json.loads(spec_path.read_text(encoding="utf-8-sig"))
                sp_refs = sp.get("references") or []
                idx_r = max(0, min(len(sp_refs) - 1, int(args.ref_index))) if sp_refs else 0
                if sp_refs and sp_refs[idx_r].get("path"):
                    ref_file = str(sp_refs[idx_r]["path"])
            except Exception:
                ref_file = ""
        if not ref_file and (asset_dir / "references").is_dir():
            cands = [
                p for p in sorted((asset_dir / "references").iterdir())
                if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
                and not p.stem.startswith(("grid_", "annotated_", "crop_"))
            ]
            if cands:
                ref_file = str(cands[0])
        if not ref_file:
            print("ERROR: No reference image found. Pass --ref <img_path> or stage references first.", file=sys.stderr)
            return 2

        ref_script = str(BLENDER_ENGINE_DIR / "vflib" / "ref_audit.py")
        extra_args = ["--calibrate-materials", "--ref", str(Path(ref_file).resolve())]
        blend_file = None
        if tgt.suffix.lower() == ".blend":
            blend_file = str(tgt)
            extra_args.extend(["--blend", str(tgt)])
        else:
            extra_args.extend(["--script", str(tgt)])
        if args.out_dir:
            extra_args.extend(["--out-dir", str(Path(args.out_dir).resolve())])
        if spec_path.is_file():
            extra_args.extend(["--spec", str(spec_path)])
        if args.kind:
            extra_args.extend(["--kind", str(args.kind)])
        extra_args.extend(
            [
                "--ref-index",
                str(args.ref_index),
                "--lighting",
                str(args.lighting),
                "--samples",
                str(args.samples),
                "--res",
                str(args.res),
                "--max-iters",
                str(args.max_iters),
                "--target-de00",
                str(args.target_de00),
            ]
        )
        if args.json:
            extra_args.append("--json")
        return _run_safe_blender_script(
            ref_script,
            blend_file=blend_file,
            threads=args.threads,
            device=args.device,
            cooldown=0.25,
            user_addons=args.user_addons,
            extra_script_args=extra_args,
        )

    if args.cmd == "verify-export":
        tgt = Path(args.target).resolve()
        explicit_glb = Path(args.glb).resolve() if args.glb else None
        include_pbr = not bool(getattr(args, "no_pbr_audit", False))
        if bool(getattr(args, "pure_python", False)):
            glb_res = audit_asset_glb(tgt, glb_path=explicit_glb)
            pbr_res = audit_asset_pbr(tgt) if include_pbr else {"available": False, "passed": True, "issues": []}
            report = {
                "target": str(tgt),
                "mode": "pure_python",
                "passed": bool(glb_res.get("passed", True)),
                "glb_audit": glb_res,
                "pbr_audit": pbr_res,
            }
            if args.out_json:
                out_p = Path(args.out_json).resolve()
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(json.dumps(report, indent=2), encoding="utf-8")
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                if glb_res.get("available"):
                    arch_note = " [4x ARCH_SCALE]" if glb_res.get("detected_arch_scale_4x") else ""
                    print(
                        f"[GLB Audit] {'PASS' if glb_res.get('passed') else 'FAIL'}{arch_note}: "
                        f"{glb_res.get('part_count', 0)} parts, {glb_res.get('total_tris', 0)} tris, "
                        f"degen={glb_res.get('degenerate_tris', 0)}, non_manifold={glb_res.get('non_manifold_edges', 0)}"
                    )
                else:
                    print(f"[GLB Audit] Skipped: {glb_res.get('error', 'no .glb found')}")
                if pbr_res.get("available"):
                    print(
                        f"[PBR Audit] Score {pbr_res.get('score', 10.0)}/10 "
                        f"({pbr_res.get('checked_maps', 0)} map(s), {len(pbr_res.get('issues') or [])} issue(s))"
                    )
            return 0 if report["passed"] else 1

        integ_script = str(BLENDER_ENGINE_DIR / "vflib" / "integrity.py")
        extra_args = ["--verify-export", str(tgt)]
        if args.fbx:
            extra_args.extend(["--fbx", str(Path(args.fbx).resolve())])
        if args.glb:
            extra_args.extend(["--glb", str(explicit_glb)])
        ugc_t = args.ugc_type
        if not ugc_t:
            spec_cand = (tgt / "asset_spec.json") if tgt.is_dir() else (tgt.parent / "asset_spec.json")
            if spec_cand.is_file():
                try:
                    sp = json.loads(spec_cand.read_text(encoding="utf-8-sig"))
                    ugc_t = str(sp.get("ugc_type") or "")
                except Exception:
                    ugc_t = ""
        if ugc_t:
            extra_args.extend(["--ugc-type", ugc_t])
        if args.out_json:
            extra_args.extend(["--out-json", str(Path(args.out_json).resolve())])
        if args.json:
            extra_args.append("--json")
        rc = _run_safe_blender_script(
            integ_script,
            blend_file=str(tgt) if tgt.suffix.lower() == ".blend" else None,
            threads=args.threads,
            device=args.device,
            cooldown=0.0,
            no_lock=True,
            user_addons=args.user_addons,
            extra_script_args=extra_args,
        )
        glb_res = audit_asset_glb(tgt, glb_path=explicit_glb)
        pbr_res = audit_asset_pbr(tgt) if include_pbr else {"available": False, "passed": True, "issues": []}
        if args.out_json:
            out_p = Path(args.out_json).resolve()
            if out_p.is_file():
                try:
                    existing = json.loads(out_p.read_text(encoding="utf-8-sig"))
                    if isinstance(existing, dict):
                        existing["glb_audit"] = glb_res
                        existing["pbr_audit"] = pbr_res
                        out_p.write_text(json.dumps(existing, indent=2), encoding="utf-8")
                except Exception:
                    pass
        if not args.json:
            if glb_res.get("available"):
                arch_note = " [4x ARCH_SCALE]" if glb_res.get("detected_arch_scale_4x") else ""
                print(
                    f"[GLB Audit] {'PASS' if glb_res.get('passed') else 'FAIL'}{arch_note}: "
                    f"{glb_res.get('part_count', 0)} parts, {glb_res.get('total_tris', 0)} tris, "
                    f"degen={glb_res.get('degenerate_tris', 0)}, non_manifold={glb_res.get('non_manifold_edges', 0)}"
                )
            if pbr_res.get("available"):
                print(
                    f"[PBR Audit] Score {pbr_res.get('score', 10.0)}/10 "
                    f"({pbr_res.get('checked_maps', 0)} map(s), {len(pbr_res.get('issues') or [])} issue(s))"
                )
        if rc != 0:
            return rc
        if glb_res.get("available") and not glb_res.get("passed", True):
            return 1
        return 0

    if args.cmd == "review":
        if not args.review_cmd:
            p_rev.print_help()
            return 0
        ad = Path(args.asset_dir).resolve()
        if args.review_cmd == "config":
            en = True if args.enable else (False if args.disable else None)
            req_w = False if args.allow_qa_warnings else (True if args.require_zero_warnings else None)
            cfg = set_review_config(
                ad,
                enabled=en,
                target_score=args.target,
                max_iterations=args.max_iter,
                max_iterations_per_session=args.session_budget,
                plateau_patience=args.plateau_patience,
                require_zero_qa_warnings=req_w,
                strict_ten=True if args.rate_to_10 else None,
                focus_notes=args.focus,
                high_poly_uncapped=args.high_poly,
                allow_web_research=args.web_research,
                reference_urls=args.ref_url,
                include_botanics=args.botanics,
                include_roads=args.roads,
                generate_lods=args.lods,
                generate_variants=args.variants,
                detail_tier=args.detail_tier,
                detail_overrides=args.detail_override,
            )
            print(json.dumps(cfg, indent=2))
            return 0
        if args.review_cmd == "snapshot":
            snap = snapshot_iteration_renders(ad, iteration=args.iteration)
            print(json.dumps(snap, indent=2))
            return 0
        if args.review_cmd == "log":
            if args.json_file:
                payload = json.loads(Path(args.json_file).read_text(encoding="utf-8-sig"))
                entry = record_iteration_review(
                    ad,
                    honest_rating=payload.get("honest_rating", args.score),
                    rubric_scores=payload.get("rubric_scores"),
                    summary=payload.get("summary", args.summary),
                    strengths=payload.get("strengths", args.strength),
                    defects=payload.get("defects", args.defect),
                    iteration=payload.get("iteration", args.iteration),
                    snapshot_renders=not args.no_snapshot,
                    notes=payload.get("notes", ""),
                )
            else:
                entry = record_iteration_review(
                    ad,
                    honest_rating=args.score,
                    rubric_scores=_parse_rubric_kv(args.rubric) or None,
                    summary=args.summary,
                    strengths=args.strength,
                    defects=args.defect,
                    iteration=args.iteration,
                    snapshot_renders=not args.no_snapshot,
                )
            if args.json:
                print(json.dumps(entry, indent=2))
            else:
                print(entry["markdown"])
            return 0
        if args.review_cmd == "status":
            hist = load_review_history(ad)
            if args.json:
                print(json.dumps(hist, indent=2))
            else:
                cfg = hist.get("config") or get_review_config(ad)
                sess_st = get_active_session_status(hist, cfg)
                print(f"=== Velum Forge Review Status: {hist.get('asset_title')} ===")
                print(
                    f"Iterative Mode: {'ENABLED' if cfg.get('enabled') else 'DISABLED (Optional)'} | Target: {cfg.get('target_score')}/10 | "
                    f"Session #{sess_st['session_id']}: {sess_st['iterations_used']}/{sess_st['budget']} "
                    f"(allowed up to Iter {sess_st['max_allowed_iteration']}, rem={sess_st['iterations_remaining']}) | "
                    f"Plateau: {cfg.get('plateau_patience', 3)} flat iters"
                )
                print(f"Status: {hist.get('status')} | Latest: {hist.get('latest_rating')} | Best: {hist.get('best_rating')}")
                for it in hist.get("iterations") or []:
                    d = it.get("delta_from_previous")
                    ds = f" ({d:+.1f})" if isinstance(d, (int, float)) else ""
                    qa = it.get("qa_snapshot") or {}
                    qa_s = f"QA={'PASS' if qa.get('pass') else 'FAIL'}({qa.get('errors_count',0)}E/{qa.get('warnings_count',0)}W)" if qa.get("available") else "QA=n/a"
                    print(f"  Iter {it['iteration']}: {float(it['honest_rating']):.1f} / 10{ds}  [{it['verdict']}]  {qa_s}  defects={len(it.get('defects') or [])}")
                if hist.get("progression_sheet"):
                    print(f"Progression Sheet: {hist['progression_sheet']}")
            return 0
        if args.review_cmd == "prompt":
            print(build_next_iteration_prompt(ad))
            return 0
        if args.review_cmd == "new-session":
            st = start_new_review_session(ad, budget=args.budget, reason=args.reason)
            if args.json:
                print(json.dumps(st, indent=2))
            else:
                print(
                    f"Started Review Session #{st['session_id']} (iterations {st['start_iteration']}..{st['max_allowed_iteration']}, "
                    f"budget={st['budget']})."
                )
            return 0

    if args.cmd == "setup-gui":
        from .installer_gui import run_installer_gui

        return run_installer_gui()

    if args.cmd == "set-blender":
        res = set_custom_blender_exe(args.path)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "doctor":
        rep = run_doctor()
        if args.json:
            print(json.dumps(rep, indent=2))
        else:
            print(f"=== Velum Forge Doctor (v{__version__}) ===")
            for chk in rep["checks"]:
                badge = "[OK]  " if chk["ok"] else "[WARN]"
                print(f"  {badge} {chk['label']:38s} -> {chk['detail']}")
        return 0 if rep["ok"] else 1

    if args.cmd == "install-ai":
        res = install_ai_integrations(
            antigravity=not args.no_antigravity,
            claude_code=not args.no_claude,
            workspace_dir=args.workspace or None,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "new":
        res = scaffold_asset(
            args.kind,
            args.name,
            args.dir,
            subcategory=args.subcategory,
            prompt=args.prompt,
            ugc_type=args.ugc_type,
            include_botanics=bool(args.botanics),
            include_roads=bool(args.roads),
            generate_lods=bool(args.lods),
            generate_variants=bool(args.variants),
            detail_tier=args.detail_tier,
            detail_overrides=normalize_detail_overrides(args.detail_override),
            source_blend=args.source_blend,
            target_object=args.object,
            in_place=bool(args.in_place),
            textures_out_dir=args.textures_dir,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "qa":
        return _run_qa_cli(
            args.asset,
            profile=args.profile,
            forward_axis=args.forward_axis,
            ref_path=args.ref,
            fast=args.fast,
            siblings=bool(args.siblings),
            include_hidden=bool(args.include_hidden),
            ortho_grid=args.ortho_grid,
            snapshot_iteration=args.snapshot_iteration,
            threads=args.threads,
            device=args.device,
            user_addons=args.user_addons,
            max_tris=args.max_tris,
            high_poly=bool(args.high_poly),
            detail_tier=args.detail_tier,
        )

    if args.cmd == "bake":
        return _run_safe_blender_script(
            args.script,
            blend_file=args.blend,
            threads=args.threads,
            device=args.device,
            cooldown=args.cooldown,
            tile_size=args.tile_size,
            lods=args.lods,
            variants=args.variants,
            detail_tier=args.detail_tier,
            no_lock=args.no_lock,
            user_addons=args.user_addons,
            extra_script_args=extra_script_args,
        )

    if args.cmd == "run":
        return _run_safe_blender_script(
            args.script,
            blend_file=args.blend,
            threads=args.threads,
            device=args.device,
            cooldown=args.cooldown,
            tile_size=args.tile_size,
            no_lock=args.no_lock,
            user_addons=args.user_addons,
            extra_script_args=extra_script_args,
        )

    if args.cmd == "roblox-verify":
        from .roblox_verify import generate_roblox_verify_luau

        ad = Path(args.asset_dir).resolve()
        spec_p = ad / "asset_spec.json"
        if not spec_p.is_file():
            print(f"ERROR: Missing asset_spec.json in {ad}", file=sys.stderr)
            return 2
        spec = json.loads(spec_p.read_text(encoding="utf-8-sig"))
        qa_p = ad / "renders" / "qa_report.json"
        bbox_min = (-0.03, -0.30, 0.0)
        bbox_max = (0.03, 0.30, 0.25)
        if qa_p.is_file():
            try:
                qa_d = json.loads(qa_p.read_text(encoding="utf-8-sig"))
                bb = qa_d.get("bbox_m") or qa_d.get("bounds_m") or {}
                if isinstance(bb, dict) and "min" in bb and "max" in bb:
                    bbox_min = tuple(float(v) for v in bb["min"][:3])
                    bbox_max = tuple(float(v) for v in bb["max"][:3])
                elif isinstance(qa_d.get("dimensions_m"), (list, tuple)) and len(qa_d["dimensions_m"]) >= 3:
                    dx, dy, dz = (float(v) for v in qa_d["dimensions_m"][:3])
                    bbox_min = (-0.5 * dx, -0.5 * dy, 0.0)
                    bbox_max = (0.5 * dx, 0.5 * dy, dz)
            except Exception:
                pass
        slug_name = str(spec.get("slug") or ad.name)
        model_nm = args.model_name.strip() or slug_name
        out_luau = Path(args.out).resolve() if args.out else (ad / f"{slug_name}_RobloxVerifyCam.luau")
        written = generate_roblox_verify_luau(
            spec_p,
            bbox_min,
            bbox_max,
            out_luau,
            model_name=model_nm,
            studs_per_meter=float(args.studs_per_meter),
        )
        print(json.dumps({"ok": True, "luau_path": str(written), "model_name": model_nm}, indent=2))
        return 0

    if args.cmd == "inspect":
        py = find_venv_python()
        cmd = [py, str(CAD_ENGINE_DIR / "cad_bridge.py"), "inspect", args.mesh]
        if args.json:
            cmd.append("--json")
        return subprocess.call(cmd)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
