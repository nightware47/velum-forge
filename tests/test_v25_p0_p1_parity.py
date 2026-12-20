"""Velum Forge v2.5 P0/P1 Engine, CLI & QA Parity Test Suite.

Verifies:
1. `--siblings` / `-Siblings` QA flag wired end-to-end across `velum_forge/cli.py`,
   `engine/cad/run_qa.ps1`, and `engine/blender/qa_pipeline.py`.
2. `engine/blender/vflib/__init__.py` version parity (`2.5.0`) and `__all__` exports
   including `ref_audit` and `ugc`.
3. `engine/blender/vflib/retexture.py` 3D text `space_word` default (`1.20`) and
   `audit_3d_text_spacing_consistency` rejection of cramped (`< 0.95`), cavernous (`> 1.80`),
   and mismatched sibling `space_word`.
4. Universal zero-byte (`st_size == 0`) bake & export corruption guard in
   `vflib/bake.py` (`_atomic_copy_fsync`) and `vflib/integrity.py`
   (`audit_export_file_sizes` + `audit_post_export_roundtrip`).
5. `examples/auto_bay_customs_miami/bake_lod_variants.py` never wires `Emission Color`
   on baked Roblox PBR materials (non-bulb atlas variants).
"""
from __future__ import annotations

import ast
import importlib.util
import inspect
import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from velum_forge import cli, studio_server  # noqa: E402


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


retexture_mod = _load_module("vf_retexture_v25_test", REPO_ROOT / "engine" / "blender" / "vflib" / "retexture.py")
bake_mod = _load_module("vf_bake_v25_test", REPO_ROOT / "engine" / "blender" / "vflib" / "bake.py")
integrity_mod = _load_module("vf_integrity_v25_test", REPO_ROOT / "engine" / "blender" / "vflib" / "integrity.py")


class _MockVec:
    def __init__(self, x: float = 1.0) -> None:
        self.x = x


class _MockCharFmt:
    def __init__(self, kerning: int = 0) -> None:
        self.kerning = kerning


class _MockTextCurve:
    def __init__(
        self,
        *,
        align_x: str = "LEFT",
        space_character: float = 1.0,
        space_word: float = 1.20,
        size: float = 0.04,
        body: str = "HELLO WORLD",
        kerns: list[int] | None = None,
    ) -> None:
        self.align_x = align_x
        self.space_character = space_character
        self.space_word = space_word
        self.size = size
        self.body = body
        ks = kerns if kerns is not None else [0] * len(body)
        self.body_format = [_MockCharFmt(k) for k in ks]


class _MockTextObj:
    def __init__(self, name: str, data: _MockTextCurve, scale_x: float = 1.0) -> None:
        self.name = name
        self.data = data
        self.scale = _MockVec(scale_x)


class TestV25P1EngineCliParity(unittest.TestCase):
    def test_cli_qa_parses_and_forwards_siblings_flag(self) -> None:
        parser = cli.build_parser()
        args = parser.parse_args(["qa", "examples/cmp9_smg", "--fast", "--siblings"])
        self.assertEqual(args.cmd, "qa")
        self.assertTrue(args.fast)
        self.assertTrue(args.siblings)

        args_default = parser.parse_args(["qa", "examples/cmp9_smg"])
        self.assertFalse(args_default.siblings)

        # Verify forwarding on both Windows (`-Siblings`) and non-Windows (`--siblings`)
        with tempfile.TemporaryDirectory() as td:
            asset_file = Path(td) / "demo.blend"
            asset_file.write_bytes(b"BLENDER-test")

            captured_win: list[list[str]] = []
            with mock.patch.object(cli.platform, "system", return_value="Windows"), mock.patch.object(
                cli.subprocess, "call", side_effect=lambda cmd, **kw: captured_win.append(list(cmd)) or 0
            ):
                rc = cli._run_qa_cli(str(asset_file), fast=True, siblings=True)
            self.assertEqual(rc, 0)
            self.assertEqual(len(captured_win), 1)
            self.assertIn("-Fast", captured_win[0])
            self.assertIn("-Siblings", captured_win[0])

            captured_posix: list[list[str]] = []
            with mock.patch.object(cli.platform, "system", return_value="Linux"), mock.patch.object(
                cli, "find_blender_exe", return_value="/usr/bin/blender"
            ), mock.patch.object(
                cli.subprocess, "call", side_effect=lambda cmd, **kw: captured_posix.append(list(cmd)) or 0
            ):
                rc = cli._run_qa_cli(str(asset_file), fast=True, siblings=True)
            self.assertEqual(rc, 0)
            self.assertEqual(len(captured_posix), 1)
            self.assertIn("--fast", captured_posix[0])
            self.assertIn("--siblings", captured_posix[0])

    def test_run_qa_ps1_and_qa_pipeline_wire_siblings(self) -> None:
        ps1_src = (REPO_ROOT / "engine" / "cad" / "run_qa.ps1").read_text(encoding="utf-8")
        self.assertIn("[switch]$Siblings", ps1_src)
        self.assertIn('if ($Siblings) { $PipelineArgs += "--siblings" }', ps1_src)

        qa_pipe_path = REPO_ROOT / "engine" / "blender" / "qa_pipeline.py"
        qa_pipe_src = qa_pipe_path.read_text(encoding="utf-8")
        tree = ast.parse(qa_pipe_src, filename=str(qa_pipe_path))
        self.assertIn('"--siblings"', qa_pipe_src)
        self.assertIn("siblings=bool(getattr(args, \"siblings\", False))", qa_pipe_src)

        # Execute `build_arg_parser` from qa_pipeline AST cleanly without Blender `bpy`
        fn_node = next(
            (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build_arg_parser"),
            None,
        )
        self.assertIsNotNone(fn_node, "qa_pipeline.py must define build_arg_parser()")
        ns: dict = {"argparse": __import__("argparse")}
        exec(compile(ast.Module(body=[fn_node], type_ignores=[]), str(qa_pipe_path), "exec"), ns)
        qp = ns["build_arg_parser"]()
        parsed = qp.parse_args(["--out-dir", "/tmp/qa", "--fast", "--siblings"])
        self.assertTrue(parsed.fast)
        self.assertTrue(parsed.siblings)
        parsed_off = qp.parse_args(["--out-dir", "/tmp/qa"])
        self.assertFalse(parsed_off.siblings)

    def test_vflib_init_version_250_and_exports_ref_audit_and_ugc(self) -> None:
        init_path = REPO_ROOT / "engine" / "blender" / "vflib" / "__init__.py"
        src = init_path.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(init_path))

        version_val = None
        all_val = None
        imported_names: set[str] = set()
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                imported_names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id == "__version__":
                        version_val = ast.literal_eval(node.value)
                    elif isinstance(tgt, ast.Name) and tgt.id == "__all__":
                        all_val = ast.literal_eval(node.value)

        self.assertIsInstance(version_val, str)
        ver_tuple = tuple(int(p) for p in version_val.split("."))
        self.assertGreaterEqual(ver_tuple, (2, 5, 0))

        # Verify vflib.__version__ == velum_forge.__version__ parity (pure-AST, zero bpy)
        pkg_init_path = REPO_ROOT / "velum_forge" / "__init__.py"
        pkg_tree = ast.parse(pkg_init_path.read_text(encoding="utf-8"), filename=str(pkg_init_path))
        pkg_version_val = None
        for node in pkg_tree.body:
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id == "__version__":
                        pkg_version_val = ast.literal_eval(node.value)
        self.assertEqual(version_val, pkg_version_val)

        self.assertIsInstance(all_val, list)
        self.assertIn("ref_audit", all_val)
        self.assertIn("ugc", all_val)
        self.assertIn("pbr_patterns", all_val)
        self.assertIn("uv", all_val)
        self.assertIn("ref_audit", imported_names)
        self.assertIn("ugc", imported_names)
        self.assertIn("pbr_patterns", imported_names)
        self.assertIn("uv", imported_names)
        self.assertTrue((init_path.parent / "ref_audit.py").is_file())
        self.assertTrue((init_path.parent / "ugc.py").is_file())
        self.assertTrue((init_path.parent / "pbr_patterns.py").is_file())
        self.assertTrue((init_path.parent / "uv.py").is_file())

    def test_retexture_space_word_default_and_spacing_audit(self) -> None:
        sig = inspect.signature(retexture_mod.create_roblox_safe_3d_text_rows)
        self.assertAlmostEqual(float(sig.parameters["space_word"].default), 1.20, places=6)

        # Valid 1.20 space_word passes cleanly
        ok_rows = [
            _MockTextObj("Row_01", _MockTextCurve(space_word=1.20)),
            _MockTextObj("Row_02", _MockTextCurve(space_word=1.20)),
        ]
        res_ok = retexture_mod.audit_3d_text_spacing_consistency(ok_rows)
        self.assertTrue(res_ok["passed"], res_ok["errors"])
        self.assertEqual(res_ok["checked"], 2)

        # Cramped space_word < 0.95 (e.g., old buggy default 0.90) is rejected
        cramped_rows = [_MockTextObj("Row_Cramped", _MockTextCurve(space_word=0.90))]
        res_cramped = retexture_mod.audit_3d_text_spacing_consistency(cramped_rows)
        self.assertFalse(res_cramped["passed"])
        self.assertTrue(any("space_word=0.9000 < 0.95" in e for e in res_cramped["errors"]), res_cramped["errors"])

        # Cavernous space_word > 1.80 (e.g., 2.0) is rejected
        cav_rows = [_MockTextObj("Row_Cavern", _MockTextCurve(space_word=2.00))]
        res_cav = retexture_mod.audit_3d_text_spacing_consistency(cav_rows)
        self.assertFalse(res_cav["passed"])
        self.assertTrue(any("space_word=2.0000 > 1.80" in e for e in res_cav["errors"]), res_cav["errors"])

        # Mismatched sibling space_word is rejected
        mismatch_rows = [
            _MockTextObj("Row_A", _MockTextCurve(space_word=1.20)),
            _MockTextObj("Row_B", _MockTextCurve(space_word=1.35)),
        ]
        res_mis = retexture_mod.audit_3d_text_spacing_consistency(mismatch_rows)
        self.assertFalse(res_mis["passed"])
        self.assertTrue(any("differs from sibling" in e for e in res_mis["errors"]), res_mis["errors"])

    def test_atomic_copy_fsync_rejects_zero_byte_and_copies_valid(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            empty_src = root / "empty.png"
            empty_src.write_bytes(b"")
            dst = root / "out" / "tex_Color.png"
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(b"EXISTING_GOOD_DATA")

            # Zero-byte source must raise RuntimeError AND leave existing good destination untouched
            with self.assertRaises(RuntimeError) as ctx:
                bake_mod._atomic_copy_fsync(str(empty_src), str(dst))
            self.assertIn("Zero-byte", str(ctx.exception))
            self.assertEqual(dst.read_bytes(), b"EXISTING_GOOD_DATA")

            # Missing source must raise RuntimeError
            with self.assertRaises(RuntimeError):
                bake_mod._atomic_copy_fsync(str(root / "does_not_exist.png"), str(dst))

            # Valid non-empty source succeeds and replaces destination atomically
            good_src = root / "good.png"
            payload = b"\x89PNG\r\n\x1a\nVALID_PAYLOAD_BYTES"
            good_src.write_bytes(payload)
            bake_mod._atomic_copy_fsync(str(good_src), str(dst))
            self.assertEqual(dst.read_bytes(), payload)

    def test_integrity_zero_byte_export_and_texture_guard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tex_dir = root / "textures"
            rbx_dir = root / "roblox"
            rbx_tex_dir = rbx_dir / "textures"
            tex_dir.mkdir()
            rbx_tex_dir.mkdir(parents=True)

            # 1. Valid non-empty files pass size audit
            (root / "demo.blend").write_bytes(b"BLENDER-valid")
            (root / "demo.glb").write_bytes(b"glTF-valid")
            (rbx_dir / "demo.fbx").write_bytes(b"Kaydara FBX Binary")
            (tex_dir / "hero_Color.png").write_bytes(b"\x89PNG-ok")
            (rbx_tex_dir / "hero_Color.png").write_bytes(b"\x89PNG-ok")

            res_ok = integrity_mod.audit_export_file_sizes(root)
            self.assertTrue(res_ok["pass"], res_ok["errors"])
            self.assertGreaterEqual(res_ok["checked_count"], 5)

            # 2. Zero-byte baked texture triggers hard error
            (tex_dir / "hero_Normal.png").write_bytes(b"")
            res_tex_bad = integrity_mod.audit_export_file_sizes(root)
            self.assertFalse(res_tex_bad["pass"])
            self.assertTrue(any("hero_Normal.png" in e and "zero-byte" in e.lower() for e in res_tex_bad["errors"]))

        # 3. Zero-byte .blend/.fbx/.glb + texture caught directly by `audit_post_export_roundtrip`
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "textures").mkdir()
            (root / "roblox").mkdir()
            (root / "corrupt.blend").write_bytes(b"")
            (root / "corrupt.glb").write_bytes(b"")
            (root / "roblox" / "corrupt.fbx").write_bytes(b"")
            (root / "textures" / "hero_ORM.png").write_bytes(b"")

            rt = integrity_mod.audit_post_export_roundtrip(root)
            self.assertFalse(rt["pass"])
            joined = "\n".join(rt["errors"])
            for fname in ("corrupt.blend", "corrupt.glb", "corrupt.fbx", "hero_ORM.png"):
                self.assertIn(fname, joined)
            self.assertTrue(rt["blend"].get("zero_byte_corrupt"))
            self.assertTrue(rt["fbx"].get("zero_byte_corrupt"))
            self.assertTrue(rt["glb"].get("zero_byte_corrupt"))

    def test_auto_bay_baked_pbr_has_no_emission_color_linkage(self) -> None:
        bake_script = REPO_ROOT / "examples" / "auto_bay_customs_miami" / "bake_lod_variants.py"
        src = bake_script.read_text(encoding="utf-8")
        compile(src, str(bake_script), "exec")
        self.assertNotIn("emit_g = 0.10", src)
        self.assertNotIn('bsdf.inputs["Emission Color"]', src)


class _QuietStudioHandler(studio_server.StudioHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


class TestV25P0StudioUiServerParity(unittest.TestCase):
    def _post_json(self, port: int, route: str, payload: dict) -> tuple[int, dict]:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}{route}",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_studio_server_review_config_new_session_and_analyze_ref(self) -> None:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _QuietStudioHandler)
        port = srv.server_address[1]
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as td:
                asset_dir = Path(td) / "demo_weapon"
                asset_dir.mkdir(parents=True, exist_ok=True)
                (asset_dir / "asset_spec.json").write_text(
                    json.dumps({"slug": "demo_weapon", "title": "Demo Weapon", "kind": "weapon"}),
                    encoding="utf-8",
                )

                # 1. POST /api/review/config persists max_iterations_per_session & plateau_patience
                st_cfg, res_cfg = self._post_json(
                    port,
                    "/api/review/config",
                    {
                        "asset_dir": str(asset_dir),
                        "enabled": True,
                        "max_iterations_per_session": 12,
                        "plateau_patience": 4,
                    },
                )
                self.assertEqual(st_cfg, 200)
                self.assertTrue(res_cfg["ok"])
                self.assertEqual(res_cfg["config"]["max_iterations_per_session"], 12)
                self.assertEqual(res_cfg["config"]["plateau_patience"], 4)
                self.assertIn("session_status", res_cfg)

                # 2. POST /api/review/new-session opens a fresh session with custom budget
                st_sess, res_sess = self._post_json(
                    port,
                    "/api/review/new-session",
                    {"asset_dir": str(asset_dir), "budget": 10, "reason": "parity_test"},
                )
                self.assertEqual(st_sess, 200)
                self.assertTrue(res_sess["ok"])
                self.assertEqual(res_sess["session"]["budget"], 10)
                self.assertEqual(res_sess["session"]["started_session"]["reason"], "parity_test")
                self.assertIn("session_status", res_sess)
                self.assertEqual(res_sess["session_status"]["budget"], 10)

                # 3. POST /api/analyze-ref forwards NB3 Normal/Depth & turnaround flags cleanly
                captured_kwargs: dict = {}

                def _fake_analyze(target_dir, **kwargs):
                    captured_kwargs["target_dir"] = Path(target_dir)
                    captured_kwargs.update(kwargs)
                    return {"kind": kwargs.get("kind") or "weapon", "references": []}

                with mock.patch.object(studio_server, "analyze_references_dir", side_effect=_fake_analyze):
                    st_ar, res_ar = self._post_json(
                        port,
                        "/api/analyze-ref",
                        {
                            "asset_dir": str(asset_dir),
                            "kind": "weapon",
                            "use_nanobanana": True,
                            "include_depth": False,
                            "generate_turnaround": True,
                            "prompt": "tactical smg",
                        },
                    )
                self.assertEqual(st_ar, 200)
                self.assertTrue(res_ar["ok"])
                self.assertEqual(captured_kwargs["target_dir"], asset_dir.resolve())
                self.assertEqual(captured_kwargs["kind"], "weapon")
                self.assertTrue(captured_kwargs["use_nanobanana"])
                self.assertFalse(captured_kwargs["include_depth"])
                self.assertTrue(captured_kwargs["generate_turnaround"])
                self.assertEqual(captured_kwargs["prompt"], "tactical smg")
                self.assertTrue(res_ar["options"]["use_nanobanana"])
                self.assertFalse(res_ar["options"]["include_depth"])
                self.assertTrue(res_ar["options"]["generate_turnaround"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_studio_ui_v25_branding_controls_toggles_and_zero_bypasses(self) -> None:
        html_path = REPO_ROOT / "velum_forge" / "ui" / "index.html"
        html = html_path.read_text(encoding="utf-8")

        # 1. v2.5 branding & zero stale v1.2/v1.3 brand strings
        self.assertIn("v2.5 &bull; Perspective &bull; Critic Loop", html)
        self.assertIn("Synced Velum Forge v2.5 plugin", html)
        self.assertNotRegex(html, r"v1\.[23]\b")

        # 2. weapon, vehicle, organic AND preserved arch kinds
        for kind_opt in ('value="weapon"', 'value="vehicle"', 'value="organic"', 'value="arch"', 'value="retexture"'):
            self.assertIn(kind_opt, html)

        # 3. Preserved nightware47 controls: Lens:, Interior Photo, Web & Maps Research, detail_overrides
        self.assertIn("Lens:", html)
        self.assertIn("Interior Photo", html)
        self.assertTrue("Web & Maps Research" in html or "Web &amp; Maps Research" in html)
        self.assertIn("detail_overrides", html)
        self.assertIn('id="gen-detail-overrides"', html)

        # 4. All 4 opt-in toggles strictly unchecked by default
        for toggle_id in ("gen-botanics", "gen-roads", "gen-lods", "gen-variants"):
            m = re.search(rf'<input[^>]*\bid="{toggle_id}"[^>]*>', html)
            self.assertIsNotNone(m, f"Missing checkbox #{toggle_id}")
            tag_no_handlers = re.sub(r'\bon\w+="[^"]*"', "", m.group(0), flags=re.IGNORECASE)
            self.assertNotRegex(
                tag_no_handlers,
                r"\bchecked\b",
                f"Toggle #{toggle_id} must be OFF by default",
            )

        # 5. ZERO Rule #8 / anti-vision / Velumix bypass / auto-update strings in UI & server
        server_src = (REPO_ROOT / "velum_forge" / "studio_server.py").read_text(encoding="utf-8")
        combined = html + "\n" + server_src
        for forbidden in (
            "Rule #8",
            "forge_verify",
            "velum_live_snapshot",
            "verify_signoff_card",
            "Software-First Eco Loop",
            "DO NOT open PNG",
            "verification_mode",
            "live_preview.py",
            "auto_update",
            "auto-update",
        ):
            self.assertNotIn(forbidden, combined, f"Forbidden bypass/auto-update token found: {forbidden}")


if __name__ == "__main__":
    unittest.main()
