"""Bounded, loopback-only observations through the official Playwright MCP CLI."""

from __future__ import annotations

import asyncio
import http.client
import ipaddress
import json
import os
import re
import shutil
import socket
import tempfile
import threading
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from testforge.reporting.agent_actions import AgentActionJournal
from testforge.web_suites.profiles import WebProfile

OBSERVATION_LIMIT = 8 * 1024
SNAPSHOT_INPUT_LIMIT = 32 * 1024
OBSERVE_TIMEOUT = 35
_MAX_PATH_BYTES = 1024
_MCP_VERSION = "0.0.86"
_SDK_VERSION = "2.3.0"
_TOOL_NAMES = {"browser_navigate", "browser_snapshot"}
_ROLES = {
    "alert", "button", "checkbox", "combobox", "dialog", "form", "heading", "img",
    "link", "list", "listitem", "main", "menu", "menuitem", "navigation", "option",
    "radio", "searchbox", "slider", "spinbutton", "tab", "table", "textbox",
}
_SNAPSHOT_LINE = re.compile(
    r'^\s*[-*]\s+([a-zA-Z][\w-]*)\s+"([^"\r\n]*)"'
    r'(?:\s+\[[^\]\r\n]*\])*\s*(?::\s*(.*))?$'
)
_LINK_URL = re.compile(r"^\s*[-*]\s+/url:\s*(\S+)\s*$")


@dataclass(frozen=True, slots=True)
class ObservedElement:
    role: str
    name: str


@dataclass(frozen=True, slots=True)
class InternalLink:
    name: str
    path: str


@dataclass(frozen=True, slots=True)
class PageObservation:
    path: str
    elements: tuple[ObservedElement, ...]
    links: tuple[InternalLink, ...]
    status: str
    observation_id: str


class ObservationError(RuntimeError):
    """Safe, stable observer failure code; contains no browser or process data."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _origin(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme != "http" or not parsed.hostname:
        return ""
    try:
        port = parsed.port
        ipaddress.ip_address(parsed.hostname)
    except ValueError:
        return ""
    host = parsed.hostname
    if ":" in host:
        host = f"[{host}]"
    return f"http://{host}" + (f":{port}" if port is not None else "")


def _validate_request(profile: WebProfile, path: str) -> str:
    if not isinstance(profile, WebProfile):
        raise ValueError("profile must be a validated WebProfile")
    if not isinstance(path, str) or path not in profile.allowed_paths:
        raise ValueError("path must exactly match an allowed profile path")
    if len(path.encode("utf-8")) > _MAX_PATH_BYTES or any(ord(char) < 0x21 or ord(char) == 0x7F for char in path):
        raise ValueError("path is too long or contains control characters")
    origins = {profile.base_url, *profile.allowed_origins}
    for origin in origins:
        parsed = urlsplit(origin)
        try:
            address = ipaddress.ip_address(parsed.hostname or "")
        except ValueError as exc:
            raise ValueError("only literal loopback HTTP profiles are supported") from exc
        if parsed.scheme != "http" or not address.is_loopback or _origin(origin) != origin:
            raise ValueError("only literal loopback HTTP profiles are supported")
    return profile.base_url + path


def _safe_path(value: str, profile: WebProfile) -> str | None:
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc:
        if _origin(value) not in profile.allowed_origins:
            return None
    if parsed.query or parsed.fragment or not parsed.path.startswith("/"):
        return None
    if parsed.path not in profile.allowed_paths:
        return None
    return parsed.path


def _bounded(value: str, limit: int) -> str:
    raw = value.encode("utf-8", errors="replace")[:limit]
    return raw.decode("utf-8", errors="ignore")


def _parse_snapshot(snapshot: str, path: str, profile: WebProfile) -> PageObservation:
    if len(path.encode("utf-8")) > _MAX_PATH_BYTES:
        raise ObservationError("OBSERVATION_TOO_LARGE")
    snapshot = _bounded(snapshot, SNAPSHOT_INPUT_LIMIT)
    elements: list[ObservedElement] = []
    links: list[InternalLink] = []
    pending_link: int | None = None
    for line in snapshot.splitlines():
        href = _LINK_URL.match(line)
        if href and pending_link is not None:
            link_path = _safe_path(href.group(1), profile)
            if link_path is not None:
                links.append(InternalLink(name=elements[pending_link].name, path=link_path))
            pending_link = None
            continue
        match = _SNAPSHOT_LINE.match(line)
        if not match:
            if line.strip() and not line.startswith(" "):
                pending_link = None
            continue
        role, name, detail = match.groups()
        role = role.lower()
        name = _bounded(name.strip(), 240)
        if not name or role not in _ROLES:
            continue
        if role == "link":
            pending_link = len(elements)
            link_path = _safe_path((detail or "").strip(), profile)
            if link_path is not None:
                links.append(InternalLink(name=name, path=link_path))
                pending_link = None
        elements.append(ObservedElement(role=role, name=name))
        if len(elements) >= 100:
            break

    observation = PageObservation(
        path=path,
        elements=tuple(elements),
        links=tuple(links),
        status="observed",
        observation_id=str(uuid.uuid4()),
    )
    while len(json.dumps(asdict(observation), ensure_ascii=False).encode("utf-8")) > OBSERVATION_LIMIT:
        if observation.links:
            observation = PageObservation(
                path=observation.path,
                elements=observation.elements,
                links=observation.links[:-1],
                status=observation.status,
                observation_id=observation.observation_id,
            )
        elif observation.elements:
            observation = PageObservation(
                path=observation.path,
                elements=observation.elements[:-1],
                links=observation.links,
                status=observation.status,
                observation_id=observation.observation_id,
            )
        else:
            break
    if len(json.dumps(asdict(observation), ensure_ascii=False).encode("utf-8")) > OBSERVATION_LIMIT:
        raise ObservationError("OBSERVATION_TOO_LARGE")
    return observation


class _GuardedProxy:
    """HTTP-only loopback proxy; all upstream dials stay on explicit loopback IPs."""

    def __init__(self, profile: WebProfile) -> None:
        origins = set(profile.allowed_origins)
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_CONNECT(self) -> None:
                self.send_error(403)

            def do_GET(self) -> None:
                self._forward()

            def do_HEAD(self) -> None:
                self._forward()

            def do_POST(self) -> None:
                self.send_error(403)

            do_PUT = do_POST
            do_PATCH = do_POST
            do_DELETE = do_POST
            do_OPTIONS = do_POST

            def _forward(self) -> None:
                target = urlsplit(self.path)
                origin = _origin(self.path)
                try:
                    address = ipaddress.ip_address(target.hostname or "")
                except ValueError:
                    self.send_error(403)
                    return
                is_document = self.headers.get("Sec-Fetch-Dest", "").lower() == "document"
                allowed = (
                    target.scheme == "http"
                    and address.is_loopback
                    and origin in origins
                    and (not is_document or (target.path in profile.allowed_paths and not target.query))
                )
                if not allowed:
                    owner._record_denied()
                    self.send_error(403)
                    return
                port = target.port or 80
                connection = http.client.HTTPConnection(target.hostname, port, timeout=3)
                headers = {
                    key: self.headers[key]
                    for key in ("Accept", "Accept-Language", "User-Agent", "Sec-Fetch-Dest", "Sec-Fetch-Mode")
                    if self.headers.get(key)
                }
                host = target.netloc
                headers["Host"] = host
                try:
                    connection.connect()
                    upstream_socket = connection.sock
                    if upstream_socket is None or not owner._register(upstream_socket):
                        self.send_error(502)
                        return
                    request_path = target.path or "/"
                    if target.query:
                        request_path += f"?{target.query}"
                    connection.request(self.command, request_path, headers=headers)
                    response = connection.getresponse()
                    body = response.read(8 * 1024 * 1024 + 1)
                    if len(body) > 8 * 1024 * 1024:
                        self.send_error(502)
                        return
                    self.send_response(response.status)
                    for key in ("Content-Type", "Content-Length", "Location", "Cache-Control", "Last-Modified", "ETag"):
                        value = response.getheader(key)
                        if value is not None:
                            self.send_header(key, value)
                    self.send_header("Connection", "close")
                    self.end_headers()
                    if self.command != "HEAD":
                        self.wfile.write(body)
                except (OSError, http.client.HTTPException):
                    self.send_error(502)
                finally:
                    connection.close()
                    if "upstream_socket" in locals():
                        owner._unregister(upstream_socket)

            def log_message(self, *_: Any) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._active_lock = threading.Lock()
        self._active_sockets: set[socket.socket] = set()
        self._closing = False
        self._denied_lock = threading.Lock()
        self._denied_requests = 0

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"

    def start(self) -> None:
        self.thread.start()

    def _register(self, upstream_socket: socket.socket) -> bool:
        with self._active_lock:
            if self._closing:
                upstream_socket.close()
                return False
            self._active_sockets.add(upstream_socket)
            return True

    def _unregister(self, upstream_socket: socket.socket) -> None:
        with self._active_lock:
            self._active_sockets.discard(upstream_socket)

    def _record_denied(self) -> None:
        with self._denied_lock:
            self._denied_requests += 1

    @property
    def denied_requests(self) -> int:
        with self._denied_lock:
            return self._denied_requests

    def close(self) -> None:
        with self._active_lock:
            self._closing = True
            sockets = tuple(self._active_sockets)
            self._active_sockets.clear()
        for upstream_socket in sockets:
            try:
                upstream_socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            upstream_socket.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


def _mcp_configuration(proxy_url: str) -> dict[str, Any]:
    launch_options: dict[str, Any] = {
        "headless": True,
        "proxy": {"server": proxy_url, "bypass": "<-loopback>"},
    }
    executable = os.environ.get("TESTFORGE_CHROMIUM_PATH")
    if executable:
        launch_options["executablePath"] = executable
    return {
        "browser": {
            "browserName": "chromium",
            "isolated": True,
            "contextOptions": {"serviceWorkers": "block"},
            "launchOptions": launch_options,
        },
        "capabilities": ["core"],
    }


@asynccontextmanager
async def _open_session(config_path: str):
    cli = os.environ.get("TESTFORGE_PLAYWRIGHT_MCP_CLI")
    node = os.environ.get("TESTFORGE_NODE") or shutil.which("node")
    if not cli or not Path(cli).is_file() or not node:
        raise ObservationError("MCP_NOT_CONFIGURED")
    try:
        package = json.loads((Path(cli).parent / "package.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise ObservationError("MCP_VERSION_UNVERIFIED") from None
    if package.get("version") != _MCP_VERSION:
        raise ObservationError("MCP_VERSION_UNSUPPORTED")
    try:
        from importlib.metadata import version

        if version("mcp") != _SDK_VERSION:
            raise ObservationError("MCP_SDK_VERSION_UNSUPPORTED")
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError:
        raise ObservationError("MCP_SDK_UNAVAILABLE") from None
    params = StdioServerParameters(command=node, args=[cli, "--config", config_path], cwd=str(Path(cli).parent))
    try:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                yield session
    except ObservationError:
        raise
    except Exception:
        raise ObservationError("MCP_FAILED") from None


async def _call_tool(
    session: Any,
    name: str,
    arguments: dict[str, str],
    *,
    journal: AgentActionJournal | None,
    test_id: str | None,
    step: int | None,
    error_code: str,
    timeout_scope: asyncio.Timeout,
) -> Any:
    if journal is None:
        result = await session.call_tool(name, arguments)
        if result.is_error:
            raise ObservationError(error_code)
        return result
    with journal.action(name, test_id=test_id, step=step) as span:
        try:
            result = await session.call_tool(name, arguments)
        except asyncio.CancelledError:
            if timeout_scope.expired():
                span.finish("timeout", error_code="MCP_TIMEOUT")
            raise
        if result.is_error:
            span.finish("failed", error_code=error_code)
            raise ObservationError(error_code)
        return result


async def observe_page(
    profile: WebProfile,
    path: str,
    *,
    journal: AgentActionJournal | None = None,
    test_id: str | None = None,
    step: int | None = None,
) -> PageObservation:
    """Observe one allowed page; optionally journal fixed MCP calls without arguments."""
    url = _validate_request(profile, path)
    proxy = _GuardedProxy(profile)
    proxy.start()
    try:
        with tempfile.TemporaryDirectory(prefix="testforge-mcp-") as temp_dir:
            config_path = Path(temp_dir) / "config.json"
            config_path.write_text(json.dumps(_mcp_configuration(proxy.url)), encoding="utf-8")
            async with asyncio.timeout(OBSERVE_TIMEOUT) as timeout_scope:
                async with _open_session(str(config_path)) as session:
                    await session.initialize()
                    listed = await session.list_tools()
                    available = {tool.name for tool in listed.tools}
                    if not _TOOL_NAMES.issubset(available):
                        raise ObservationError("MCP_TOOLS_UNSUPPORTED")
                    await _call_tool(
                        session,
                        "browser_navigate",
                        {"url": url},
                        journal=journal,
                        test_id=test_id,
                        step=step,
                        error_code="MCP_NAVIGATION_FAILED",
                        timeout_scope=timeout_scope,
                    )
                    result = await _call_tool(
                        session,
                        "browser_snapshot",
                        {},
                        journal=journal,
                        test_id=test_id,
                        step=step,
                        error_code="MCP_SNAPSHOT_FAILED",
                        timeout_scope=timeout_scope,
                    )
                    text = "\n".join(block.text for block in result.content if getattr(block, "type", None) == "text")
                    return _parse_snapshot(text, path, profile)
    except TimeoutError:
        raise ObservationError("MCP_TIMEOUT") from None
    except ObservationError:
        raise
    except Exception:
        raise ObservationError("MCP_FAILED") from None
    finally:
        await asyncio.to_thread(proxy.close)
