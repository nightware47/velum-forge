"""Unit & live HTTP integration tests for the Velum Forge v2.2 Mission Control Dashboard & SSE server."""
from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from PIL import Image

from velum_forge import studio_server


def _make_png(path: Path, color: tuple[int, int, int] = (40, 120, 200)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 64), color).save(path)


class TestMissionControlDashboard(unittest.TestCase):
    def setUp(self) -> None:
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), studio_server.StudioHandler)
        self.port = self.srv.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()

    def _get_json(self, path: str) -> dict:
        with urllib.request.urlopen(f"{self.base}{path}", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def _post_json(self, path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            f"{self.base}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def test_dashboard_html_and_api_payload(self) -> None:
        with urllib.request.urlopen(f"{self.base}/", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            html = resp.read().decode("utf-8")
            self.assertIn("Live AI Mission Control Dashboard", html)
            self.assertIn("tab-dashboard", html)
            self.assertIn("Stage 0 Ref Intel", html)
            self.assertIn("weapon", html)
            self.assertIn("Send to Velum Agent", html)

        dash = self._get_json("/api/dashboard")
        self.assertTrue(dash["ok"])
        self.assertIn("kpis", dash)
        self.assertIn("assets", dash)
        self.assertIn("git", dash)
        self.assertIn("agent_telemetry", dash)

    def test_agent_telemetry_and_live_activity(self) -> None:
        res = self._post_json(
            "/api/agent-telemetry",
            {
                "active": True,
                "source": "velum-code-2",
                "thread_title": "Build CMP 9 SMG",
                "bot": "Claude",
                "phase": "Running tools",
                "active_tool": "run_command · vforge qa",
                "detail": "Checking topology hygiene",
            },
        )
        self.assertTrue(res["ok"])
        self.assertTrue(res["agent_telemetry"]["active"])
        self.assertEqual(res["agent_telemetry"]["bot"], "Claude")

        live = self._get_json("/api/live-activity")
        self.assertTrue(live["ok"])
        self.assertTrue(live["agent_telemetry"]["active"])
        self.assertEqual(live["agent_telemetry"]["thread_title"], "Build CMP 9 SMG")

    def test_sse_stream_emits_hello_and_events(self) -> None:
        received: list[str] = []

        def _reader() -> None:
            with urllib.request.urlopen(f"{self.base}/api/events", timeout=5) as resp:
                for _ in range(10):
                    line = resp.readline().decode("utf-8", errors="replace")
                    if not line:
                        break
                    received.append(line.strip())
                    if any("agent_telemetry" in r for r in received):
                        break

        t = threading.Thread(target=_reader, daemon=True)
        t.start()
        time.sleep(0.25)
        self._post_json(
            "/api/agent-telemetry",
            {"active": False, "bot": "Muse", "phase": "Idle"},
        )
        t.join(timeout=3.0)
        joined = "\n".join(received)
        self.assertIn("event: hello", joined)
        self.assertIn("event: agent_telemetry", joined)

    def test_workspace_registration_v22_discovery_and_new_session(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            asset_dir = ws / "assets" / "models" / "test_weapon_smg"
            asset_dir.mkdir(parents=True)
            (asset_dir / "asset_spec.json").write_text(
                json.dumps({"title": "Test Weapon SMG", "kind": "weapon", "subcategory": "smg_pdw"}),
                encoding="utf-8",
            )
            (asset_dir / "build_test_weapon_smg.py").write_text("# build script\n", encoding="utf-8")
            _make_png(asset_dir / "references" / "01_side.png", (60, 60, 60))
            _make_png(asset_dir / "references" / "depth_normal" / "01_side_relief_sheet.png", (100, 120, 220))
            _make_png(asset_dir / "references" / "parts" / "01_side" / "optic_top_rail_card.png", (180, 90, 90))
            _make_png(asset_dir / "renders" / "qa_contact_topology.png", (200, 200, 200))

            ws_res = self._post_json("/api/workspace", {"workspace_dir": str(ws)})
            self.assertTrue(ws_res["ok"])

            assets_res = self._get_json("/api/assets")
            found = next((a for a in assets_res["assets"] if a["name"] == "test_weapon_smg"), None)
            self.assertIsNotNone(found)
            assert found is not None
            self.assertEqual(found["canonical_kind"], "weapon")
            self.assertEqual(len(found["relief_sheets"]), 1)
            self.assertEqual(len(found["part_cards"]), 1)
            self.assertEqual(len(found["pipeline"]["stages"]), 7)
            self.assertTrue(any(im["category"] == "topology" for im in found["images"]))

            # Start a fresh review session (+10 budget)
            sess_res = self._post_json(
                "/api/review/new-session",
                {"asset_dir": str(asset_dir), "budget": 10, "reason": "test_followup"},
            )
            self.assertTrue(sess_res["ok"])
            self.assertEqual(sess_res["session"]["budget"], 10)
            self.assertGreaterEqual(sess_res["session"]["session_id"], 2)

    def test_git_status_local(self) -> None:
        res = self._get_json("/api/git/status")
        self.assertTrue(res["ok"])
        self.assertEqual(res["git"]["repo"], "velumix/velum-forge")
        self.assertTrue(res["git"]["is_git"])
        self.assertTrue(len(res["git"]["local_short"]) >= 7)
        self.assertIn("auto_update", res["git"])

    def test_git_auto_update_config_toggle(self) -> None:
        off = self._post_json("/api/git/config", {"auto_update": False, "check_now": False})
        self.assertTrue(off["ok"])
        self.assertFalse(off["auto_update"])
        self.assertFalse(off["git"]["auto_update"])

        on = self._post_json("/api/git/config", {"auto_update": True, "check_now": False})
        self.assertTrue(on["ok"])
        self.assertTrue(on["auto_update"])
        self.assertTrue(on["git"]["auto_update"])

    def test_roblox_asset_handoff_staging(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws_dir = tmp_path / "workspace"
            ws_dir.mkdir()
            asset_dir = tmp_path / "sci_fi_rifle"
            (asset_dir / "exports").mkdir(parents=True)
            (asset_dir / "textures").mkdir(parents=True)
            (asset_dir / "asset_spec.json").write_text(
                json.dumps({"slug": "sci_fi_rifle", "title": "Sci-Fi Rifle", "length_m": 0.9}),
                encoding="utf-8",
            )
            (asset_dir / "qa_report.json").write_text(
                json.dumps({"dimensions_m": [0.9, 0.28, 0.1]}),
                encoding="utf-8",
            )
            (asset_dir / "exports" / "sci_fi_rifle.fbx").write_bytes(b"FBX_DATA")
            (asset_dir / "exports" / "sci_fi_rifle.glb").write_bytes(b"GLB_DATA")
            (asset_dir / "textures" / "rifle_albedo.png").write_bytes(b"PNG_ALBEDO")
            (asset_dir / "textures" / "rifle_normal.png").write_bytes(b"PNG_NORMAL")

            res = self._post_json(
                "/api/roblox-handoff",
                {"asset_dir": str(asset_dir), "workspace_dir": str(ws_dir)},
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["asset_name"], "sci_fi_rifle")
            self.assertTrue(res["primary_mesh"].endswith("sci_fi_rifle.fbx"))
            self.assertEqual(len(res["textures"]), 2)
            self.assertEqual(len(res["dimensions_studs"]), 3)
            self.assertTrue((ws_dir / "assets" / "roblox" / "sci_fi_rifle" / "roblox_import_manifest.json").is_file())

    def test_live_3d_preview_api_config_and_glb_serving(self) -> None:
        # Dashboard HTML contains embedded offline WebGL live 3D viewport
        with urllib.request.urlopen(f"{self.base}/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
        self.assertIn('id="live-3d-canvas"', html)
        self.assertIn("live_model_updated", html)
        self.assertIn("live_model_building", html)
        self.assertIn("class Live3dViewport", html)

        # Toggle Auto-3D config
        off = self._post_json("/api/live-preview/config", {"auto_build": False})
        self.assertTrue(off["ok"])
        self.assertFalse(off["auto_build"])
        on = self._post_json("/api/live-preview/config", {"auto_build": True})
        self.assertTrue(on["ok"])
        self.assertTrue(on["auto_build"])

        # Asset with live_preview.glb + metadata + revision history
        with tempfile.TemporaryDirectory() as tmp:
            ws_dir = Path(tmp)
            asset_dir = ws_dir / "assets" / "models" / "live_blade"
            live_dir = asset_dir / ".velum_live"
            hist_dir = live_dir / "history"
            hist_dir.mkdir(parents=True)
            (asset_dir / "asset_spec.json").write_text(
                json.dumps({"slug": "live_blade", "title": "Live Blade"}),
                encoding="utf-8",
            )
            (asset_dir / "build_live_blade.py").write_text("# blender build\n", encoding="utf-8")
            glb_bytes = b"glTF\x02\x00\x00\x00\x14\x00\x00\x00\x00\x00\x00\x00JSON"
            live_glb = live_dir / "live_preview.glb"
            rev1_glb = hist_dir / "rev_001.glb"
            live_glb.write_bytes(glb_bytes)
            rev1_glb.write_bytes(glb_bytes)
            (live_dir / "live_preview_meta.json").write_text(
                json.dumps(
                    {
                        "ok": True,
                        "revision": 2,
                        "total_verts": 1400,
                        "total_tris": 2600,
                        "object_count": 3,
                        "parts": [
                            {"name": "Blade", "verts": 800, "tris": 1500, "material": "Steel"},
                            {"name": "Guard", "verts": 350, "tris": 650, "material": "Brass"},
                            {"name": "Grip", "verts": 250, "tris": 450, "material": "Leather"},
                        ],
                        "dimensions_m": [0.95, 0.14, 0.05],
                        "dimensions_studs": [3.39, 0.5, 0.18],
                        "history": [
                            {"revision": 1, "path": str(rev1_glb), "tris": 1200, "verts": 700, "parts": 1, "label": "blockout"}
                        ],
                    }
                ),
                encoding="utf-8",
            )

            self._post_json("/api/workspace", {"workspace_dir": str(ws_dir)})
            q = urllib.parse.urlencode({"asset_dir": str(asset_dir)})
            res = self._get_json(f"/api/live-preview?{q}")
            self.assertTrue(res["ok"])
            lp = res["live_preview"]
            self.assertTrue(lp["has_live_glb"])
            self.assertTrue(lp["can_build"])
            self.assertEqual(lp["revision"], 2)
            self.assertEqual(lp["total_tris"], 2600)
            self.assertEqual(lp["object_count"], 3)
            self.assertEqual(len(lp["history"]), 1)

            # Verify /api/file serves live_preview.glb with model/gltf-binary MIME
            fq = urllib.parse.urlencode({"path": lp["model_path"]})
            with urllib.request.urlopen(f"{self.base}/api/file?{fq}", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("Content-Type"), "model/gltf-binary")
                self.assertEqual(resp.read(), glb_bytes)

    def test_software_first_verify_pipeline_and_compact_ticket(self) -> None:
        from PIL import Image
        from velum_forge.review import build_next_iteration_prompt
        from velum_forge.verify import format_compact_defect_ticket, run_software_verify

        with tempfile.TemporaryDirectory() as tmp:
            asset_dir = Path(tmp) / "tactical_smg"
            (asset_dir / "renders").mkdir(parents=True)
            (asset_dir / "references").mkdir(parents=True)
            (asset_dir / ".velum_live").mkdir(parents=True)
            (asset_dir / "asset_spec.json").write_text(
                json.dumps({"slug": "tactical_smg", "title": "Tactical SMG", "kind": "weapon"}),
                encoding="utf-8",
            )
            # Create synthetic render + reference images
            Image.new("RGB", (320, 240), (45, 50, 58)).save(asset_dir / "renders" / "hero.png")
            Image.new("RGB", (320, 240), (48, 52, 60)).save(asset_dir / "references" / "ref_side.png")

            # Case 1: Failing software gates (unbeveled razor edges + slivers + low IoU) -> vision_required=False
            (asset_dir / "renders" / "qa_report.json").write_text(
                json.dumps({"pass": True, "errors": [], "warnings": [], "total_tris": 8200, "reference_audit": {"silhouette_iou": 0.78}}),
                encoding="utf-8",
            )
            (asset_dir / ".velum_live" / "craft_audit.json").write_text(
                json.dumps(
                    {
                        "ok": True,
                        "total_tris": 8200,
                        "bevel_coverage": 0.62,
                        "unbeveled_parts": [{"part": "Upper_Receiver", "razor_edges": 14, "hard_edges": 36}],
                        "sliver_tris": 16,
                        "sliver_parts": [{"part": "Rail", "sliver_tris": 16}],
                        "warped_quads": 0,
                        "sharp_unseamed_edges": 0,
                        "texel_density_spread": 1.15,
                    }
                ),
                encoding="utf-8",
            )
            res = self._post_json(
                "/api/verify/run",
                {"asset_dir": str(asset_dir), "mode": "hybrid", "run_craft": False, "sync": True},
            )
            self.assertTrue(res["ok"])
            self.assertFalse(res["gate_pass"])
            self.assertFalse(res["vision_required"])
            self.assertGreaterEqual(res["estimated_tokens_saved"], 20000)
            self.assertTrue(any(d.get("part") == "Upper_Receiver" and d.get("kind") == "bevel" for d in res["top_defects"]))

            ticket = format_compact_defect_ticket(res)
            self.assertLess(len(ticket), 1400)
            prompt = build_next_iteration_prompt(asset_dir)
            self.assertIn("DO NOT open or inspect PNG renders yet", prompt)

            # Case 2: Passing software gates in hybrid mode -> vision_required=True + single 1024px sign-off card
            (asset_dir / "renders" / "qa_report.json").write_text(
                json.dumps({"pass": True, "errors": [], "warnings": [], "total_tris": 9400, "reference_audit": {"silhouette_iou": 0.94}}),
                encoding="utf-8",
            )
            (asset_dir / ".velum_live" / "craft_audit.json").write_text(
                json.dumps(
                    {
                        "ok": True,
                        "total_tris": 9400,
                        "bevel_coverage": 0.98,
                        "unbeveled_parts": [],
                        "sliver_tris": 0,
                        "warped_quads": 0,
                        "sharp_unseamed_edges": 0,
                        "texel_density_spread": 1.1,
                    }
                ),
                encoding="utf-8",
            )
            res_pass = run_software_verify(asset_dir, mode="hybrid", run_craft=False)
            self.assertTrue(res_pass["gate_pass"])
            self.assertTrue(res_pass["vision_required"])
            self.assertGreaterEqual(res_pass["software_score"], 9.5)
            self.assertIsNotNone(res_pass["signoff_card_path"])
            self.assertTrue(Path(res_pass["signoff_card_path"]).is_file())

            # Case 3: Software-only mode -> vision_required stays False (0 vision tokens)
            mode_res = self._post_json("/api/verify/mode", {"asset_dir": str(asset_dir), "mode": "software"})
            self.assertTrue(mode_res["ok"])
            self.assertEqual(mode_res["verification_mode"], "software")
            res_sw = run_software_verify(asset_dir, mode="software", run_craft=False)
            self.assertTrue(res_sw["gate_pass"])
            self.assertFalse(res_sw["vision_required"])

    def test_phase4_5_6_pbr_audit_autofit_and_object_id_attribution(self) -> None:
        import numpy as np
        from PIL import Image
        from velum_forge.autofit import compute_silhouette_loss, run_zero_token_autofit
        from velum_forge.pbr_audit import audit_asset_pbr
        from velum_forge.perceptual_onnx import attribute_error_map_to_parts

        with tempfile.TemporaryDirectory() as tmp:
            asset_dir = Path(tmp) / "hero_rifle"
            tex_dir = asset_dir / "textures"
            tex_dir.mkdir(parents=True)

            # 1. Phase 4 PBR Physics Validator: catches flat plastic roughness + illegal black albedo + midtone metallic
            Image.new("RGB", (64, 64), (4, 4, 4)).save(tex_dir / "rifle_albedo.png")
            Image.new("L", (64, 64), 128).save(tex_dir / "rifle_roughness.png")
            Image.new("L", (64, 64), 120).save(tex_dir / "rifle_metallic.png")
            pbr_bad = audit_asset_pbr(asset_dir)
            self.assertTrue(pbr_bad["available"])
            kinds = {iss["kind"] for iss in pbr_bad["issues"]}
            self.assertIn("pbr_albedo_dark", kinds)
            self.assertIn("pbr_roughness_flat", kinds)
            self.assertIn("pbr_metallic", kinds)
            self.assertLess(pbr_bad["score"], 7.5)

            # Now write physically valid PBR maps with micro-grain roughness + clean bimodal metallic + AO contrast
            rng = np.random.default_rng(7)
            Image.fromarray(np.full((64, 64, 3), 115, dtype=np.uint8), mode="RGB").save(tex_dir / "rifle_albedo.png")
            rough_grain = np.clip(140 + rng.normal(0, 22, (64, 64)), 60, 220).astype(np.uint8)
            Image.fromarray(rough_grain, mode="L").save(tex_dir / "rifle_roughness.png")
            met_bimodal = np.zeros((64, 64), dtype=np.uint8)
            met_bimodal[:, :32] = 250
            Image.fromarray(met_bimodal, mode="L").save(tex_dir / "rifle_metallic.png")
            ao_grad = np.tile(np.linspace(120, 250, 64, dtype=np.uint8), (64, 1))
            Image.fromarray(ao_grad, mode="L").save(tex_dir / "rifle_ao.png")
            pbr_good = audit_asset_pbr(asset_dir)
            self.assertEqual(pbr_good["issues"], [])
            self.assertEqual(pbr_good["score"], 10.0)

            # 2. Phase 5 Zero-Token Parametric Proportion Auto-Fitter
            (asset_dir / "asset_spec.json").write_text(
                json.dumps(
                    {
                        "slug": "hero_rifle",
                        "tunable_params": {
                            "width_scale": {"value": 0.65, "min": 0.4, "max": 1.4},
                            "height_scale": {"value": 1.35, "min": 0.4, "max": 1.6},
                        },
                    }
                ),
                encoding="utf-8",
            )
            (asset_dir / "hero_dims.py").write_text("width_scale = 0.65\nheight_scale = 1.35\n", encoding="utf-8")

            def _make_rect_mask(w_s: float, h_s: float) -> np.ndarray:
                m = np.zeros((128, 128), dtype=bool)
                hw = max(6, min(58, int(30 * w_s)))
                hh = max(6, min(58, int(30 * h_s)))
                m[64 - hh : 64 + hh, 64 - hw : 64 + hw] = True
                return m

            target_mask = _make_rect_mask(1.0, 0.8)
            fit_res = run_zero_token_autofit(
                asset_dir,
                max_evals=40,
                apply=True,
                custom_evaluator=lambda p: compute_silhouette_loss(
                    _make_rect_mask(p["width_scale"], p["height_scale"]),
                    target_mask,
                ),
            )
            self.assertTrue(fit_res["ok"])
            self.assertGreater(fit_res["final"]["iou"], fit_res["initial"]["iou"])
            self.assertGreater(fit_res["final"]["iou"], 0.90)

            # 3. Phase 6 Exact 2D-to-3D Object-ID Error Attribution
            obj_id_rgba = np.zeros((64, 64, 4), dtype=np.uint8)
            obj_id_rgba[:, :32] = [1, 0, 0, 255]  # id=1 -> Upper_Receiver
            obj_id_rgba[:, 32:] = [2, 0, 0, 255]  # id=2 -> Optic_Mount_Rail
            err_grid = np.zeros((16, 16), dtype=np.float32)
            err_grid[:, :8] = 0.05
            err_grid[:, 8:] = 0.72
            attrib = attribute_error_map_to_parts(
                err_grid,
                obj_id_rgba,
                {"1": "Upper_Receiver", "2": "Optic_Mount_Rail"},
                top_k=2,
            )
            self.assertEqual(len(attrib), 2)
            self.assertEqual(attrib[0]["part"], "Optic_Mount_Rail")
            self.assertGreater(attrib[0]["mean_error"], 0.5)

    def test_live_object_id_attribution_doctor_onnx_and_handoff(self) -> None:
        import numpy as np
        from PIL import Image
        from velum_forge.generator import build_agent_handoff_prompt
        from velum_forge.verify import run_software_verify

        # 1. Doctor API reports ONNX scorers & check entry
        doc = self._get_json("/api/doctor")
        self.assertIn("onnx_scorers", doc)
        self.assertTrue(any(c["id"] == "onnx_scorers" for c in doc["checks"]))

        # 2. End-to-end Object-ID attribution inside run_software_verify
        with tempfile.TemporaryDirectory() as tmp:
            ad = Path(tmp) / "carbine_v2"
            (ad / "renders").mkdir(parents=True)
            (ad / "references").mkdir(parents=True)
            (ad / ".velum_live").mkdir(parents=True)
            (ad / "asset_spec.json").write_text(
                json.dumps({"slug": "carbine_v2", "title": "Carbine V2", "kind": "weapon"}),
                encoding="utf-8",
            )
            (ad / "renders" / "qa_report.json").write_text(
                json.dumps({"pass": True, "errors": [], "warnings": [], "total_tris": 6500, "reference_audit": {"silhouette_iou": 0.75}}),
                encoding="utf-8",
            )
            # Left half matches ref; right half has strong visual/silhouette diff -> attributed to Stock_Buttpad
            ren = np.full((64, 64, 3), 240, dtype=np.uint8)
            ren[16:48, 8:56] = (40, 44, 50)
            ref = np.full((64, 64, 3), 240, dtype=np.uint8)
            ref[16:48, 8:32] = (40, 44, 50)
            Image.fromarray(ren, mode="RGB").save(ad / "renders" / "hero.png")
            Image.fromarray(ref, mode="RGB").save(ad / "references" / "ref_side.png")

            oid = np.zeros((64, 64, 4), dtype=np.uint8)
            oid[16:48, 8:32] = [1, 0, 0, 255]  # Barrel
            oid[16:48, 32:56] = [2, 0, 0, 255]  # Stock_Buttpad
            Image.fromarray(oid, mode="RGBA").save(ad / ".velum_live" / "object_id.png")
            (ad / ".velum_live" / "object_id_map.json").write_text(
                json.dumps({"1": "Barrel", "2": "Stock_Buttpad"}),
                encoding="utf-8",
            )

            res = run_software_verify(ad, mode="hybrid", run_craft=False)
            self.assertTrue(res["ok"])
            self.assertTrue(res["attributed_parts"])
            self.assertEqual(res["attributed_parts"][0]["part"], "Stock_Buttpad")
            self.assertTrue(
                any(d.get("kind") == "silhouette" and d.get("part") == "Stock_Buttpad" for d in res["top_defects"])
            )

            # 3. Handoff prompt includes software-first zero-token verification directive
            handoff = build_agent_handoff_prompt(ad)
            self.assertIn("vforge verify", handoff)
            self.assertIn("vforge autofit", handoff)

    def test_pure_python_glb_geometry_auditor_and_composite_render_filter(self) -> None:
        import struct
        from PIL import Image
        import numpy as np
        from velum_forge.glb_audit import audit_glb_geometry
        from velum_forge.verify import _find_best_render_and_ref, run_software_verify

        def _box_tris(cx: float, cy: float, cz: float, s: float):
            h = s * 0.5
            v = np.array([
                [cx-h, cy-h, cz-h], [cx+h, cy-h, cz-h], [cx+h, cy+h, cz-h], [cx-h, cy+h, cz-h],
                [cx-h, cy-h, cz+h], [cx+h, cy-h, cz+h], [cx+h, cy+h, cz+h], [cx-h, cy+h, cz+h],
            ], dtype=np.float32)
            t = np.array([
                [0,2,1], [0,3,2], [4,5,6], [4,6,7],
                [0,1,5], [0,5,4], [2,3,7], [2,7,6],
                [1,2,6], [1,6,5], [3,0,4], [3,4,7],
            ], dtype=np.uint16)
            return v, t

        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "glb_audit_asset"
            (ad / ".velum_live").mkdir(parents=True)
            (ad / "renders").mkdir(parents=True)
            (ad / "references").mkdir(parents=True)

            # Build a 2-part watertight GLB where Part_B floats 50mm above Part_A
            v1, t1 = _box_tris(0.0, 0.0, 0.0, 0.10)
            v2, t2 = _box_tris(0.0, 0.15, 0.0, 0.10)  # gap = 0.05m (50mm!)
            bin_b = bytearray()
            bvs, accs, meshes, nodes = [], [], [], []
            for i, (name, vv, tt) in enumerate([("Base_Body", v1, t1), ("Floating_Cap", v2, t2)]):
                off_v = len(bin_b); bin_b.extend(vv.tobytes())
                while len(bin_b) % 4: bin_b.append(0)
                off_t = len(bin_b); bin_b.extend(tt.tobytes())
                while len(bin_b) % 4: bin_b.append(0)
                bvs.append({"buffer": 0, "byteOffset": off_v, "byteLength": vv.nbytes, "target": 34962})
                bvs.append({"buffer": 0, "byteOffset": off_t, "byteLength": tt.nbytes, "target": 34963})
                accs.append({"bufferView": len(bvs)-2, "componentType": 5126, "count": len(vv), "type": "VEC3"})
                accs.append({"bufferView": len(bvs)-1, "componentType": 5123, "count": int(tt.size), "type": "SCALAR"})
                meshes.append({"name": name, "primitives": [{"attributes": {"POSITION": len(accs)-2}, "indices": len(accs)-1}]})
                nodes.append({"name": name, "mesh": i})
            gltf = {
                "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0, 1]}],
                "nodes": nodes, "meshes": meshes, "accessors": accs, "bufferViews": bvs,
                "buffers": [{"byteLength": len(bin_b)}],
            }
            jb = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
            while len(jb) % 4: jb += b" "
            glb_p = ad / ".velum_live" / "live_preview.glb"
            glb_p.write_bytes(
                struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(jb) + 8 + len(bin_b))
                + struct.pack("<II", len(jb), 0x4E4F534A) + jb
                + struct.pack("<II", len(bin_b), 0x004E4942) + bytes(bin_b)
            )

            aud = audit_glb_geometry(glb_p)
            self.assertTrue(aud["available"])
            self.assertEqual(aud["total_tris"], 24)
            self.assertTrue(aud["watertight"])
            self.assertEqual(aud["non_manifold_edges"], 0)
            self.assertEqual(len(aud["floating_parts"]), 2)
            self.assertTrue(any(iss["kind"] == "glb_floating_part" for iss in aud["issues"]))

            # Composite sheets must be skipped by _find_best_render_and_ref
            img_clean = np.full((128, 128, 3), 240, dtype=np.uint8)
            img_clean[30:98, 40:88] = [70, 80, 90]
            Image.fromarray(img_clean).save(ad / "renders" / "ref_comparison.png")
            Image.fromarray(img_clean).save(ad / "references" / "ref_front.png")
            Image.fromarray(np.full((128, 128, 3), 15, dtype=np.uint8)).save(ad / "renders" / "evolution_comparison.png")

            best_r, best_f = _find_best_render_and_ref(ad)
            self.assertIsNotNone(best_r)
            self.assertEqual(best_r.name, "ref_comparison.png")
            self.assertIsNotNone(best_f)

            # run_software_verify picks up glb_audit + direct silhouette IoU fallback automatically
            sv = run_software_verify(ad, mode="hybrid", run_craft=False)
            self.assertTrue(sv["ok"])
            self.assertTrue(sv["glb_audit"]["available"])
            self.assertIsNotNone(sv["metrics"]["silhouette_iou"])
            self.assertGreater(sv["metrics"]["silhouette_iou"], 0.95)
            self.assertTrue(any(d.get("kind") == "glb_floating_part" for d in sv["top_defects"]))


if __name__ == "__main__":
    unittest.main()
