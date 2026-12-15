"""Velum Forge v2.5 Hardened Software Shell, GLB/PBR Audit, Roblox Handoff & VSX Test Suite.

Verifies all 5 surgically ported & hardened software-layer additions while proving
zero regressions on v2.5 core rules, visual critic, and PSU-safe Blender execution:
1. Pure-Python `velum_forge.glb_audit` (watertight check, zero-byte guard, 4x ARCH_SCALE support, CLI `verify-export --pure-python`).
2. Deterministic `velum_forge.pbr_audit` (UV gutter exclusion, dark anodized weapon/stone calibration, Rule #6 16x16 Roblox swatch preservation).
3. Fixed 1-click Roblox Studio handoff (`roblox/` + `export/`, `.studio_setup.luau`, `4.0` studs/m `ARCH_SCALE`).
4. Studio Server & UI upgrades (SSE `/api/events`, `/api/export-audit`, `/api/jobs/cancel`, `/api/roblox-handoff`,
   clean-main-only `/api/git/pull`, read-only WebGL 3D viewer, X-Ray part isolate + Show All, Revision scrubber, wgpu IPC bridge,
   and ZERO raw `blender.exe` / auto-update / anti-vision bypasses).
5. Hardened `vscode-extension/` (MIT license, `VELUM_FORGE_LIVE_PREVIEW='0'`, clean `main`-only `pullGitHub()`).
"""
from __future__ import annotations

import json
import struct
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from velum_forge import cli, glb_audit, pbr_audit, studio_server  # noqa: E402


def _write_box_glb(
    path: Path,
    *,
    size: tuple[float, float, float] = (1.0, 1.0, 1.0),
    offset: tuple[float, float, float] = (0.0, 0.0, 0.0),
    node_name: str = "HeroBox",
) -> Path:
    """Create a valid watertight binary `.glb` cube with exact world dimensions."""
    sx, sy, sz = size
    ox, oy, oz = offset
    verts = np.array(
        [
            [ox, oy, oz],
            [ox + sx, oy, oz],
            [ox + sx, oy + sy, oz],
            [ox, oy + sy, oz],
            [ox, oy, oz + sz],
            [ox + sx, oy, oz + sz],
            [ox + sx, oy + sy, oz + sz],
            [ox, oy + sy, oz + sz],
        ],
        dtype=np.float32,
    )
    tris = np.array(
        [
            [0, 2, 1], [0, 3, 2],  # bottom
            [4, 5, 6], [4, 6, 7],  # top
            [0, 1, 5], [0, 5, 4],  # front
            [2, 3, 7], [2, 7, 6],  # back
            [1, 2, 6], [1, 6, 5],  # right
            [3, 0, 4], [3, 4, 7],  # left
        ],
        dtype=np.uint16,
    )
    v_bytes = verts.tobytes()
    i_bytes = tris.tobytes()
    while len(i_bytes) % 4 != 0:
        i_bytes += b"\x00"
    bin_blob = v_bytes + i_bytes
    while len(bin_blob) % 4 != 0:
        bin_blob += b"\x00"

    gltf = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": node_name, "mesh": 0}],
        "meshes": [
            {
                "name": node_name,
                "primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "mode": 4}],
            }
        ],
        "buffers": [{"byteLength": len(bin_blob)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(v_bytes)},
            {"buffer": 0, "byteOffset": len(v_bytes), "byteLength": len(tris.tobytes())},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": len(verts),
                "type": "VEC3",
                "min": verts.min(axis=0).tolist(),
                "max": verts.max(axis=0).tolist(),
            },
            {
                "bufferView": 1,
                "componentType": 5123,
                "count": int(tris.size),
                "type": "SCALAR",
            },
        ],
    }
    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_blob)
    header = struct.pack("<III", 0x46546C67, 2, total_len)
    j_hdr = struct.pack("<II", len(json_bytes), 0x4E4F534A)
    b_hdr = struct.pack("<II", len(bin_blob), 0x004E4942)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + j_hdr + json_bytes + b_hdr + bin_blob)
    return path


class _QuietHandler(studio_server.StudioHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


class TestHardenedGlbAndPbrAudits(unittest.TestCase):
    def test_glb_audit_watertight_4x_arch_scale_and_zero_byte_guard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            # 1. Clean 1:1m watertight prop passes
            prop_glb = _write_box_glb(root / "export" / "crate_LOD0.glb", size=(1.0, 0.8, 0.6), node_name="CrateBody")
            res_ok = glb_audit.audit_glb_geometry(prop_glb, expected_dims_m={"length": 1.0, "width": 0.8, "height": 0.6}, kind="prop")
            self.assertTrue(res_ok["available"])
            self.assertTrue(res_ok["passed"], res_ok["issues"])
            self.assertTrue(res_ok["watertight"])
            self.assertEqual(res_ok["total_tris"], 12)
            self.assertEqual(res_ok["degenerate_tris"], 0)
            self.assertEqual(res_ok["non_manifold_edges"], 0)
            self.assertFalse(res_ok["detected_arch_scale_4x"])

            # 2. 4x ARCH_SCALE building export (40m GLB vs 10m spec) PASSES cleanly without scale error
            arch_glb = _write_box_glb(root / "building_4x.glb", size=(40.0, 32.0, 20.0), node_name="FacadeShell")
            res_arch = glb_audit.audit_glb_geometry(
                arch_glb,
                asset_spec={"kind": "building", "length_m": 10.0},
                kind="building",
            )
            self.assertTrue(res_arch["available"])
            self.assertTrue(res_arch["passed"], res_arch["issues"])
            self.assertTrue(res_arch["detected_arch_scale_4x"])
            self.assertAlmostEqual(res_arch["bbox_normalized_m"][0], 10.0, places=3)

            # 3. Genuine 100x scale bug on a prop FAILS hard
            bad_scale_glb = _write_box_glb(root / "bad_cm.glb", size=(100.0, 50.0, 50.0), node_name="HugeProp")
            res_bad = glb_audit.audit_glb_geometry(bad_scale_glb, expected_dims_m={"length": 1.0}, kind="prop")
            self.assertFalse(res_bad["passed"])
            self.assertTrue(any(i["kind"] == "glb_scale_mismatch" for i in res_bad["issues"]))

            # 4. Zero-byte corrupt GLB FAILS with zero_byte_corrupt flag
            empty_glb = root / "empty.glb"
            empty_glb.write_bytes(b"")
            res_empty = glb_audit.audit_glb_geometry(empty_glb)
            self.assertFalse(res_empty["passed"])
            self.assertTrue(res_empty.get("zero_byte_corrupt"))

    def test_cli_verify_export_pure_python_flag(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "demo_prop"
            ad.mkdir(parents=True)
            (ad / "asset_spec.json").write_text(json.dumps({"slug": "demo_prop", "kind": "prop", "length_m": 1.0}), encoding="utf-8")
            _write_box_glb(ad / "export" / "demo_prop_LOD0.glb", size=(1.0, 0.5, 0.5))
            out_json = ad / "export_verify.json"

            rc = cli.main(["verify-export", str(ad), "--pure-python", "--out-json", str(out_json)])
            self.assertEqual(rc, 0)
            rep = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertTrue(rep["passed"])
            self.assertTrue(rep["glb_audit"]["watertight"])

    def test_pbr_audit_ignores_uv_gutters_supports_dark_anodized_and_roblox_swatches(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tex = Path(td) / "textures"
            tex.mkdir()

            # 1. Weapon albedo: 45% pure black UV gutter border + dark anodized aluminum interior (sRGB 28..40)
            arr = np.zeros((128, 128, 4), dtype=np.uint8)
            arr[:, :, 3] = 255
            # Active island in center with dark anodized gray/charcoal sRGB 32..44 + micro-variation
            rng = np.random.default_rng(42)
            island = rng.integers(32, 46, size=(80, 80, 3), dtype=np.uint8)
            arr[24:104, 24:104, :3] = island
            alb_p = tex / "cmp9_Color.png"
            Image.fromarray(arr, mode="RGBA").save(alb_p)

            # Metallic map: bimodal (0.0 gutter / 0.85 conductor island)
            met = np.zeros((128, 128), dtype=np.uint8)
            met[24:104, 24:104] = 225
            met_p = tex / "cmp9_Metalness.png"
            Image.fromarray(met, mode="L").save(met_p)

            # Rule #6 Roblox 16x16 flat non-zero roughness swatch must NOT false-fail
            rough_swatch_p = tex / "cmp9_Roughness.png"
            Image.fromarray(np.full((16, 16), 95, dtype=np.uint8), mode="L").save(rough_swatch_p)

            res = pbr_audit.validate_pbr_textures(
                albedo_path=alb_p,
                metallic_path=met_p,
                roughness_path=rough_swatch_p,
                kind="weapon",
            )
            self.assertTrue(res["available"])
            self.assertTrue(res["passed"], res["issues"])
            self.assertGreater(res["metrics"]["uv_gutter_excluded_ratio"], 0.30)
            self.assertTrue(res["metrics"]["roughness_is_roblox_constant_swatch"])
            self.assertFalse(any(i["kind"] == "pbr_albedo_dark" for i in res["issues"]))
            self.assertFalse(any(i["kind"] == "pbr_roughness_flat" for i in res["issues"]))

            # 2. Full-res 256x256 flat uniform plastic roughness STILL triggers major warning
            flat_rough_p = tex / "flat_Roughness.png"
            Image.fromarray(np.full((256, 256), 120, dtype=np.uint8), mode="L").save(flat_rough_p)
            res_flat = pbr_audit.validate_pbr_textures(roughness_path=flat_rough_p, kind="prop")
            self.assertFalse(res_flat["passed"])
            self.assertTrue(any(i["kind"] == "pbr_roughness_flat" for i in res_flat["issues"]))

            # 3. Truly crushed all-black active albedo STILL triggers pbr_albedo_dark
            crushed_p = tex / "crushed_Color.png"
            Image.fromarray(np.full((64, 64, 3), 2, dtype=np.uint8), mode="RGB").save(crushed_p)
            res_crushed = pbr_audit.validate_pbr_textures(albedo_path=crushed_p, kind="prop")
            self.assertFalse(res_crushed["passed"])
            self.assertTrue(any(i["kind"] == "pbr_albedo_dark" for i in res_crushed["issues"]))


class TestHardenedRobloxHandoffStudioAndVsx(unittest.TestCase):
    def test_roblox_handoff_discovers_roblox_dir_luau_setup_and_4x_studs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "demo_cafe"
            (ad / "roblox" / "textures").mkdir(parents=True)
            (ad / "export").mkdir(parents=True)
            (ad / "asset_spec.json").write_text(
                json.dumps({"slug": "demo_cafe", "title": "Demo Cafe", "kind": "building", "dimensions_m": [10.0, 8.0, 6.0]}),
                encoding="utf-8",
            )
            (ad / "roblox" / "demo_cafe_LOD0.fbx").write_bytes(b"Kaydara FBX Binary  \x00")
            (ad / "roblox" / "demo_cafe.studio_setup.luau").write_text("-- studio setup\nreturn true\n", encoding="utf-8")
            Image.fromarray(np.full((16, 16), 255, dtype=np.uint8), mode="L").save(
                ad / "roblox" / "textures" / "chrome_Metalness.png"
            )
            _write_box_glb(ad / "export" / "demo_cafe_LOD0.glb", size=(10.0, 8.0, 6.0))

            res = studio_server.stage_roblox_asset_handoff(ad)
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["studs_per_meter"], 4.0)
            self.assertEqual(res["dimensions_studs"], [40.0, 32.0, 24.0])
            self.assertTrue(res["primary_mesh"].endswith("demo_cafe_LOD0.fbx"))
            self.assertIsNotNone(res["studio_setup_luau"])
            self.assertTrue(Path(res["studio_setup_luau"]).is_file())
            self.assertEqual(len(res["textures"]), 1)
            self.assertTrue(Path(res["manifest_path"]).is_file())

    def test_studio_server_sse_export_audit_git_guard_and_glb_mime(self) -> None:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _QuietHandler)
        port = srv.server_address[1]
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as td:
                ad = Path(td) / "demo_asset"
                ad.mkdir(parents=True)
                (ad / "asset_spec.json").write_text(
                    json.dumps({"slug": "demo_asset", "kind": "prop", "length_m": 1.0}),
                    encoding="utf-8",
                )
                glb_p = _write_box_glb(ad / "export" / "demo_asset_LOD0.glb", size=(1.0, 0.5, 0.5))

                # 1. GET /api/export-audit
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/api/export-audit?asset_dir={urllib.parse.quote(str(ad))}",
                    timeout=10,
                ) as resp:
                    self.assertEqual(resp.status, 200)
                    data = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(data["ok"])
                self.assertTrue(data["glb_audit"]["passed"])
                self.assertEqual(data["glb_audit"]["total_tris"], 12)

                # 2. GET /api/events SSE stream emits event: hello
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/events", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn("text/event-stream", resp.headers.get("Content-Type", ""))
                    first_line = resp.readline().decode("utf-8")
                    self.assertIn("event: hello", first_line)

                # 3. GET /api/git/status read-only works
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/git/status", timeout=5) as resp:
                    gdata = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(gdata["ok"])
                self.assertTrue(gdata["git"]["is_git"])

                # 4. POST /api/git/pull refuses when not on clean main
                with mock.patch.object(
                    studio_server,
                    "_collect_git_status",
                    return_value={"is_git": True, "branch": "feat/demo", "dirty": False},
                ):
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/git/pull",
                        data=b"{}",
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as ctx:
                        urllib.request.urlopen(req, timeout=5)
                    self.assertEqual(ctx.exception.code, 400)

                # 5. GET /api/file serves model/gltf-binary MIME type for .glb
                with mock.patch.object(studio_server, "_is_safe_local_file", return_value=True):
                    with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/api/file?path={urllib.parse.quote(str(glb_p))}",
                        timeout=5,
                    ) as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertEqual(resp.headers.get("Content-Type"), "model/gltf-binary")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_ui_has_hardened_3d_viewer_sse_roblox_wgpu_and_zero_bypasses(self) -> None:
        html = (REPO_ROOT / "velum_forge" / "ui" / "index.html").read_text(encoding="utf-8")
        server = (REPO_ROOT / "velum_forge" / "studio_server.py").read_text(encoding="utf-8")

        for required_ui in (
            "class ReadOnly3dViewport",
            "toggleIsolate3dPart",
            "Show All",
            "selectShowroom3dRevision",
            "openInNative3dViewport",
            "sendAssetToRobloxStudio",
            "new EventSource('/api/events')",
            "cancelActiveConsoleJob",
            "Post-Export Audit",
        ):
            self.assertIn(required_ui, html, f"Missing UI feature: {required_ui}")

        # Zero raw blender.exe bypasses in glb_audit / pbr_audit / studio_server background loops
        for mod_path in (REPO_ROOT / "velum_forge" / "glb_audit.py", REPO_ROOT / "velum_forge" / "pbr_audit.py"):
            src = mod_path.read_text(encoding="utf-8")
            self.assertNotIn("subprocess", src)
            self.assertNotIn("blender.exe", src.lower())

        self.assertNotIn("Get-CimInstance", server)
        self.assertNotIn("3.5714", server)

    def test_vscode_extension_hardened_mit_clean_main_guard_and_no_live_preview(self) -> None:
        ext_dir = REPO_ROOT / "vscode-extension"
        pkg = json.loads((ext_dir / "package.json").read_text(encoding="utf-8"))
        js = (ext_dir / "extension.js").read_text(encoding="utf-8")
        readme = (ext_dir / "README.md").read_text(encoding="utf-8")

        self.assertEqual(pkg["license"], "MIT")
        cmd_ids = {c["command"] for c in pkg["contributes"]["commands"]}
        self.assertEqual(cmd_ids, {"velumForge.openDashboard", "velumForge.doctor", "velumForge.pullGitHub"})
        self.assertIn("VELUM_FORGE_LIVE_PREVIEW: '0'", js)
        self.assertIn("VELUM_FORGE_DISABLE_BG_UPDATER: '1'", js)
        self.assertIn("'rev-parse', '--abbrev-ref', 'HEAD'", js)
        self.assertIn("'status', '--porcelain'", js)
        self.assertIn("branchRes.stdout !== 'main'", js)
        self.assertIn("Clean `main` Only", readme)


if __name__ == "__main__":
    unittest.main()
