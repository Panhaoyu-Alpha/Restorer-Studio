from __future__ import annotations

import http.client
import json
import threading
import unittest
from pathlib import Path

from restorer import __version__
from restorer.web import make_server
from tests.nbt_helper import make_litematic


class WebIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        static = Path(__file__).resolve().parents[1] / "static"
        cls.server = make_server("127.0.0.1", 0, "test-token", static)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.port = cls.server.server_port

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(2)

    def request(self, method, path, body=None, authorized=True, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        request_headers = dict(headers or {})
        if authorized:
            request_headers["X-Restorer-Token"] = "test-token"
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            request_headers["Content-Type"] = "application/json"
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        data = response.read()
        content_type = response.getheader("Content-Type", "")
        result = json.loads(data) if "json" in content_type else data
        status = response.status
        connection.close()
        return status, result

    def test_01_static_and_token_protection(self):
        status, content = self.request("GET", "/", authorized=False)
        self.assertEqual(status, 200)
        self.assertIn(b"Restorer Studio", content)
        self.assertIn(b"site-remote", content)
        self.assertIn(b"RCON", content)
        self.assertNotIn(b"channel-tab", content)
        self.assertNotIn(b"chat-key", content)
        self.assertIn(b"test-agent", content)
        self.assertIn("进程内 Agent".encode("utf-8"), content)
        for asset in ("/static/app.js", "/static/style.css"):
            asset_status, asset_content = self.request("GET", asset, authorized=False)
            self.assertEqual(asset_status, 200)
            self.assertNotIn(b"rcon", asset_content.lower())
        status, content = self.request("GET", "/api/health", authorized=False)
        self.assertEqual(status, 403)

    def test_http_release_identity_matches_package(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            connection.request("GET", "/")
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            self.assertTrue(response.getheader("Server").startswith(f"RestorerStudio/{__version__} "))
            response.read()
        finally:
            connection.close()

    def test_player_has_versions_before_first_refresh(self):
        status, page = self.request("GET", "/", authorized=False)
        self.assertEqual(status, 200)
        html = page.decode()
        picker = html.split('id="site-player"', 1)[1].split('id="site-hosts"', 1)[0]
        for kind in ("all", "release", "snapshot", "preview"):
            self.assertIn(f'data-track="{kind}"', picker)
        self.assertIn("快照版", picker)
        catalogue = json.loads(picker.split('id="java-catalog">', 1)[1].split("</script>", 1)[0])
        enabled = {v["id"] for v in catalogue["versions"] if v["ready"] and v["player"]}
        self.assertTrue({"26.4-snapshot-10", "26w14a", "26.2-pre-1", "26.4.1-rc-4"} <= enabled)

    def test_02_upload_plan_preview_and_export(self):
        data = make_litematic([{"name": "小屋", "size": (2, 1, 1), "palette": ["minecraft:stone"], "indices": [0, 0]}])
        status, summary = self.request("POST", "/api/schematic/upload?name=test.litematic", body=data, headers={"Content-Type": "application/octet-stream"})
        self.assertEqual(status, 200)
        self.assertEqual(summary["region_count"], 1)
        status, plan = self.request("POST", "/api/plan", {"center": [10, 70, 20], "regions": ["小屋"]})
        self.assertEqual(status, 200)
        self.assertEqual(plan["block_count"], 2)
        self.assertEqual(plan["command_count"], 1)
        status, preview = self.request("GET", "/api/preview?y=70")
        self.assertEqual(status, 200)
        self.assertEqual(len(preview["cells"]), 2)
        status, function = self.request("GET", "/api/export")
        self.assertEqual(status, 200)
        self.assertIn(b"fill 10 70 20 11 70 20 minecraft:stone replace", function)
        status, error = self.request("POST", "/api/build/start", {"plan_id": plan["plan_id"], "confirm": False, "channel": "chat", "pid": 1})
        self.assertEqual(status, 400)
        status, error = self.request("POST", "/api/build/start", {"plan_id": plan["plan_id"], "confirm": True, "channel": "rcon", "pid": 1})
        self.assertEqual(status, 400)
        self.assertIn("仅支持游戏内 Agent", error["error"])
        status, error = self.request("POST", "/api/build/start", {"plan_id": plan["plan_id"], "confirm": True, "channel": "chat", "pid": 1})
        self.assertEqual(status, 400)
        self.assertIn("仅支持游戏内 Agent", error["error"])

    def test_04_agent_test_endpoint(self):
        status, bad = self.request("POST", "/api/agent/test", {"pid": 0})
        self.assertEqual(status, 400)
        fake = {"ok": True, "in_world": True, "profile": "official-named", "mc_class": "net.minecraft.client.Minecraft", "message": "Agent ok"}
        from unittest.mock import patch
        with patch("restorer.service.test_agent_connection", return_value=fake):
            status, result = self.request("POST", "/api/agent/test", {"pid": 1234, "jdk_path": ""})
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])

    def test_capture_connection(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        path = "/api/capture"
        req = {"op":"connect", "pid":23456}
        status, _ = self.request("POST", path, req, authorized=False)
        self.assertEqual(status, 403)
        status, data = self.request("POST", path, {"op":"launch"})
        self.assertEqual(status, 200)
        self.assertTrue(data["argument"].endswith('restorer-agent.jar=studio"'))
        with patch("restorer.web.find_minecraft_processes", return_value=[]) as ps, patch(
                "restorer.web.activate_capture", return_value={"ok":True}) as activate:
            self.assertEqual(self.request("POST", path, req)[0], 400)
            activate.assert_not_called()
            ps.return_value=[SimpleNamespace(pid=23456,likely_minecraft=True)]
            status, data = self.request("POST", path, req)
            self.assertEqual((status, data), (200, {"ok":True}))
            activate.assert_called_once_with(23456, "")

    def test_03_process_endpoint(self):
        status, result = self.request("GET", "/api/processes?all=1")
        self.assertEqual(status, 200)
        self.assertIsInstance(result["processes"], list)


if __name__ == "__main__":
    unittest.main()
