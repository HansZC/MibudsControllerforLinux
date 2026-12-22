from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from typing import Protocol
from urllib.parse import urlparse

from . import __version__
from .protocol import ANC_LEVEL_COUNT


ANC_MODES = {
    "off": 0,
    "0": 0,
    "anc": 1,
    "nc": 1,
    "noise_cancelling": 1,
    "noise-cancelling": 1,
    "noise cancelling": 1,
    "1": 1,
    "transparency": 2,
    "transparent": 2,
    "ambient": 2,
    "2": 2,
}

ENDPOINTS = [
    "GET /",
    "GET /status",
    "POST /anc {\"mode\": \"off|anc|transparency\" or 0|1|2}",
    "POST /noise_level {\"level\": 1..20}",
    "POST /low_latency {\"enabled\": true|false}",
    "POST /config/<id> {\"value\": \"<hex bytes>\"}",
    "POST /reconnect",
    "POST /disconnect",
    "POST /refresh",
    "POST /show",
    "POST /mini",
]


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class ControlProvider(Protocol):
    def status(self) -> dict[str, object]: ...

    def dispatch(self, action: str, params: dict[str, object]) -> tuple[bool, str | None]: ...


def _parse_config_id(raw: str) -> int:
    try:
        value = int(raw, 0)
    except ValueError as exc:
        raise ApiError(400, "invalid config id") from exc
    if not 0 <= value <= 0xFF:
        raise ApiError(400, "config id out of range")
    return value


def _parse_hex_value(raw: object) -> str:
    if not isinstance(raw, str) or not raw:
        raise ApiError(400, "config value must be a non-empty hex string")
    try:
        bytes.fromhex(raw)
    except ValueError as exc:
        raise ApiError(400, "config value must be a valid hex string") from exc
    if len(raw) > 0xFD * 2:
        raise ApiError(400, "config value is too long")
    return raw.lower()


def resolve_post(path: str, params: dict[str, object]) -> tuple[str, dict[str, object]]:
    if path == "/anc":
        raw = params.get("mode")
        if isinstance(raw, bool):
            raise ApiError(400, "invalid ANC mode")
        if isinstance(raw, int):
            mode = raw
        elif isinstance(raw, str):
            mode = ANC_MODES.get(raw.strip().lower())
            if mode is None:
                raise ApiError(400, "invalid ANC mode")
        else:
            raise ApiError(400, "missing ANC mode")
        if mode not in (0, 1, 2):
            raise ApiError(400, "invalid ANC mode")
        return "anc", {"mode": mode}
    if path == "/noise_level":
        raw = params.get("level")
        if isinstance(raw, bool) or not isinstance(raw, int) or not 1 <= raw <= ANC_LEVEL_COUNT:
            raise ApiError(400, "invalid noise cancelling level")
        return "noise_level", {"level": raw}
    if path == "/low_latency":
        raw = params.get("enabled")
        if not isinstance(raw, (bool, int)):
            raise ApiError(400, "missing enabled flag")
        return "low_latency", {"enabled": bool(raw)}
    if path.startswith("/config/"):
        config_id = _parse_config_id(path.rsplit("/", 1)[1])
        value = _parse_hex_value(params.get("value"))
        return "config", {"id": config_id, "value": value}
    for name in ("reconnect", "disconnect", "refresh", "show", "mini"):
        if path == f"/{name}":
            return name, {}
    raise ApiError(404, "not found")


class ControlApiServer:
    def __init__(self, provider: ControlProvider, host: str = "127.0.0.1", port: int = 8765) -> None:
        self.provider = provider
        self.host = host
        self._requested_port = port
        self.port = port
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._server is not None:
            return
        server = self

        class Handler(BaseHTTPRequestHandler):
            server_version = f"MiBudsController/{__version__}"

            def log_message(self, _format: str, *args: object) -> None:
                return

            def _send(self, status: int, payload: dict[str, object]) -> None:
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _body(self) -> dict[str, object]:
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError as exc:
                    raise ApiError(400, "invalid Content-Length") from exc
                if length <= 0:
                    return {}
                if length > 65536:
                    raise ApiError(413, "request body too large")
                raw = self.rfile.read(length)
                try:
                    data = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, ValueError) as exc:
                    raise ApiError(400, "invalid JSON body") from exc
                if not isinstance(data, dict):
                    raise ApiError(400, "JSON body must be an object")
                return data

            def do_GET(self) -> None:
                path = urlparse(self.path).path.rstrip("/") or "/"
                try:
                    if path == "/":
                        self._send(200, {"name": "mibuds-controller", "version": __version__, "endpoints": ENDPOINTS})
                    elif path == "/status":
                        self._send(200, server.provider.status())
                    else:
                        raise ApiError(404, "not found")
                except ApiError as exc:
                    self._send(exc.status, {"ok": False, "error": str(exc)})
                except Exception as exc:
                    self._send(500, {"ok": False, "error": str(exc)})

            def do_POST(self) -> None:
                path = urlparse(self.path).path.rstrip("/")
                try:
                    action, payload = resolve_post(path, self._body())
                    accepted, error = server.provider.dispatch(action, payload)
                    if not accepted:
                        raise ApiError(409, error or "action rejected")
                    self._send(202, {"ok": True, "action": action, "params": payload})
                except ApiError as exc:
                    self._send(exc.status, {"ok": False, "error": str(exc)})
                except Exception as exc:
                    self._send(500, {"ok": False, "error": str(exc)})

        self._server = ThreadingHTTPServer((self.host, self._requested_port), Handler)
        self._server.daemon_threads = True
        self.port = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, name="mibuds-http", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        server = self._server
        self._server = None
        if server is not None:
            server.shutdown()
            server.server_close()
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.join(timeout=2)