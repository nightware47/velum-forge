# CLAUDE.md — Claude Code Instructions for Velum Forge (v2.5)

Follow all rules in [`AGENTS.md`](AGENTS.md), [`docs/AI_AGENT_PLAYBOOK.md`](docs/AI_AGENT_PLAYBOOK.md), and the **8** bundled skills mirrored to `~/.claude/skills/velum-*` (`velum-3d-workflow`, `velum-architecture-environments`, `velum-weapons-firearms`, `velum-cad-brep`, `velum-organic-species`, `velum-ugc-accessories`, `velum-pbr-bake-lods`, `velum-in-place-retexture`).

> **Mandatory Pre-Build Rule:** Before writing geometry code for any building or complex asset, grill/interview the user on anything unclear (style, interior layout, usable hinged/bay doors, Detail Tier, opt-in features) — and when reference photos are provided without explicit mention, ALWAYS ask whether to add **Botanics**, **Roads**, and **Variants** (keep **LODs** OFF unless asked/toggled). All 4 opt-in toggles (`--botanics`, `--roads`, `--lods`, `--variants`) default to **OFF**; when `--roads` is OFF, walls sit flush at `Z = 0.0000 m` with zero apron/road/curb/streetlamp/hydrant.

## Quick Commands (`vforge`)

```bash
# 1. Generate a 3D asset (4 opt-in toggles ALL default OFF: --botanics --roads --lods --variants; --detail-tier defaults to standard)
vforge generate ocean_dr_800 --kind building --length 18.0 --detail-tier standard --ref ./gsv_front.jpg --ref ./gsv_corner.jpg --iterate
vforge generate la_cafe --kind building --length 22.0 --detail-tier high --high-poly --botanics --roads --ref ./hero.jpg --ref-url "https://maps.google.com/?q=La+Cafe" --iterate --engine handoff
vforge retexture "D:/Blender/Blender Saves/Project Americas9.blend" --object "USS Thresher Memorial" --subcategory stone_engraving --in-place

# 2. Stage 0 Normal-First NB3 Forensics, Perspective Refs, Brief & Stage 2.5 / 6B Verification
vforge add-ref examples/mahi_mahi ./mahi_photo.jpg --view hero --lens 50
vforge analyze-ref examples/cmp9_smg --kind weapon --nanobanana
vforge brief examples/mahi_mahi --detail-tier high --rate-to-10 --high-poly --web-research [--botanics] [--roads] [--lods] [--variants]
vforge brief examples/mahi_mahi --next-iteration
vforge verify-ref examples/cmp9_smg
vforge roblox-verify examples/cmp9_smg
vforge verify-export examples/cmp9_smg

# 3. Optional Iterative Critic & Honest 10.0/10 Rating Loop (10/session budget & 3-iter plateau hard-pass at 0 QA errors)
vforge review config examples/mahi_mahi --enable --detail-tier high --high-poly --web-research [--botanics] [--roads] [--lods] [--variants]
vforge review config examples/mahi_mahi --rate-to-10
vforge review snapshot examples/mahi_mahi
vforge review log examples/mahi_mahi --score 7.8 --summary "Strong progress, not 10/10 yet." --strength "Welded walls & usable doors" --defect "Detail|major|Hero lift below tier density|Upgrade bevels and hydraulic assembly"
vforge review status examples/mahi_mahi
vforge review prompt examples/mahi_mahi
vforge review new-session examples/mahi_mahi --budget 10

# 4. Run 10-view QA + Hard Detail-Consistency & Architectural Audits (`--detail-tier low|standard|high|ultra`)
vforge qa examples/news_cafe_south_beach/build_news_cafe_south_beach.py --profile game --detail-tier high --high-poly --max-tris 0 --forward-axis +Y
vforge qa examples/mahi_mahi/build_mahi_mahi.py --profile roblox --detail-tier standard --forward-axis +Y --snapshot-iteration
vforge qa examples/cmp9_smg --profile roblox --fast --siblings

# 5. Check Blender 5.2+/5.3, sync AI skills, scaffold, inspect, and bake dedicated 2K PBR (1 finish + LOD0 default; opt-in --variants / --lods)
vforge doctor
vforge install-ai
vforge new building corner_bistro --detail-tier standard [--botanics] [--roads] [--lods] [--variants]
vforge inspect path/to/mesh.glb
vforge bake examples/mahi_mahi/bake_lod_variants.py [--blend scene.blend] [--lods] [--variants] [--threads 8] [--device auto|gpu|optix|cuda|cpu] [--cooldown 1.0] [--tile-size 512] [--no-lock] [--user-addons] [-- args...]
vforge run path/to/custom_or_closeup.py [--blend scene.blend] [--threads 8] [--device auto|gpu|optix|cuda|cpu] [--cooldown 1.0] [-- args...]
```
*(Never invoke raw `blender.exe` directly for Cycles renders/bakes — always wrap custom scripts with `vforge run` or `vforge bake`.)*
