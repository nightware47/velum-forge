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


if __name__ == "__main__":
    unittest.main()
