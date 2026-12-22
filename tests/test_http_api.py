from __future__ import annotations

import json
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from mibuds_probe.http_api import ControlApiServer


class FakeProvider:
    def __init__(self) -> None:
        self.actions: list[tuple[str, dict[str, object]]] = []
        self.accept = True

    def status(self) -> dict[str, object]:
        return {"connected": True, "battery": {"left": [86, True]}, "anc_mode": 1}

    def dispatch(self, action: str, params: dict[str, object]) -> tuple[bool, str | None]:
        if not self.accept:
            return False, "Not connected"
        self.actions.append((action, params))
        return True, None


class HttpApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.provider = FakeProvider()
        self.server = ControlApiServer(self.provider, port=0)
        self.server.start()
        self.base = f"http://127.0.0.1:{self.server.port}"

    def tearDown(self) -> None:
        self.server.stop()

    def _request(self, method: str, path: str, body: dict[str, object] | None = None) -> tuple[int, dict[str, object]]:
        data = json.dumps(body).encode() if body is not None else None
        request = Request(self.base + path, data=data, method=method, headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=3) as response:
                return response.status, json.loads(response.read().decode())
        except HTTPError as error:
            return error.code, json.loads(error.read().decode())

    def test_index_and_status(self) -> None:
        status, payload = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertEqual(payload["name"], "mibuds-controller")
        self.assertIn("GET /status", payload["endpoints"])
        self.assertIn("POST /noise_level {\"level\": 1..20}", payload["endpoints"])
        status, payload = self._request("GET", "/status")
        self.assertEqual(status, 200)
        self.assertTrue(payload["connected"])
        self.assertEqual(payload["anc_mode"], 1)

    def test_anc_and_low_latency(self) -> None:
        status, payload = self._request("POST", "/anc", {"mode": "anc"})
        self.assertEqual(status, 202)
        self.assertEqual(payload["action"], "anc")
        status, _ = self._request("POST", "/anc", {"mode": 0})
        self.assertEqual(status, 202)
        status, _ = self._request("POST", "/low_latency", {"enabled": True})
        self.assertEqual(status, 202)
        self.assertEqual(self.provider.actions, [
            ("anc", {"mode": 1}),
            ("anc", {"mode": 0}),
            ("low_latency", {"enabled": True}),
        ])

    def test_noise_level(self) -> None:
        status, payload = self._request("POST", "/noise_level", {"level": 10})
        self.assertEqual(status, 202)
        self.assertEqual(payload["action"], "noise_level")
        self.assertEqual(payload["params"], {"level": 10})
        self.assertEqual(self.provider.actions[-1], ("noise_level", {"level": 10}))
        for bad in (0, 21, True, "10", 9.5):
            self.assertEqual(self._request("POST", "/noise_level", {"level": bad})[0], 400)
        self.assertEqual(self._request("POST", "/noise_level", {})[0], 400)

    def test_invalid_payloads(self) -> None:
        self.assertEqual(self._request("POST", "/anc", {"mode": "loud"})[0], 400)
        self.assertEqual(self._request("POST", "/anc", {})[0], 400)
        self.assertEqual(self._request("POST", "/low_latency", {"enabled": "yes"})[0], 400)
        self.assertEqual(self._request("POST", "/config/0x25", {"value": "zz"})[0], 400)
        self.assertEqual(self._request("POST", "/config/0x125", {"value": "01"})[0], 400)
        self.assertEqual(self._request("GET", "/missing")[0], 404)
        self.assertEqual(self._request("POST", "/missing", {})[0], 404)

    def test_config_and_plain_actions(self) -> None:
        status, payload = self._request("POST", "/config/0x25", {"value": "01"})
        self.assertEqual(status, 202)
        self.assertEqual(payload["params"], {"id": 0x25, "value": "01"})
        for action in ("show", "mini", "disconnect", "refresh"):
            status, _ = self._request("POST", f"/{action}", {})
            self.assertEqual(status, 202)
        self.assertEqual(self.provider.actions[-1], ("refresh", {}))

    def test_provider_rejection_returns_conflict(self) -> None:
        self.provider.accept = False
        status, payload = self._request("POST", "/anc", {"mode": 1})
        self.assertEqual(status, 409)
        self.assertEqual(payload["error"], "Not connected")


if __name__ == "__main__":
    unittest.main()
