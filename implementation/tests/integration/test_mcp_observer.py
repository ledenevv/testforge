import asyncio
import importlib.metadata
import json
import os
import shutil
import sys
from functools import partial
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from testforge.web_suites import mcp_observer
from testforge.web_suites.mcp_observer import observe_page
from testforge.web_suites.profiles import WebProfile


_DLL_HANDLES = []


def _activate_optional_sdk():
    target = os.environ.get("TESTFORGE_MCP_SDK_PATH")
    if target:
        root = Path(target)
        sys.path[:0] = [str(root), *(str(root / name) for name in ("win32", "win32/lib", "pywin32_system32"))]
        dll_dir = root / "pywin32_system32"
        if dll_dir.is_dir() and hasattr(os, "add_dll_directory"):
            _DLL_HANDLES.append(os.add_dll_directory(str(dll_dir)))
    try:
        return importlib.metadata.version("mcp")
    except importlib.metadata.PackageNotFoundError:
        pytest.skip("Install testforge[web-mcp] or set TESTFORGE_MCP_SDK_PATH for the real MCP proof")


class _Server(ThreadingHTTPServer):
    daemon_threads = True


def test_real_mcp_observes_demo_and_blocks_redirect_and_popup(monkeypatch):
    cli = os.environ.get("TESTFORGE_PLAYWRIGHT_MCP_CLI")
    node = os.environ.get("TESTFORGE_NODE") or shutil.which("node")
    if not cli or not Path(cli).is_file() or not node:
        pytest.skip("Configure TESTFORGE_PLAYWRIGHT_MCP_CLI and Node for the real MCP proof")
    assert _activate_optional_sdk() == "2.3.0"
    package = Path(cli).parent / "package.json"
    assert json.loads(package.read_text(encoding="utf-8"))["version"] == "0.0.86"
    chromium = os.environ.get("TESTFORGE_CHROMIUM_PATH")
    if chromium:
        assert Path(chromium).is_file()

    denied_popup_hits = []
    denied_path_hits = []

    class DeniedHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            denied_popup_hits.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass

    denied = _Server(("127.0.0.1", 0), DeniedHandler)

    demo = Path(__file__).parents[2] / "fixtures" / "web" / "demo"

    class DemoHandler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(demo), **kwargs)

        def do_GET(self):
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "/not-allowed")
                self.end_headers()
            elif self.path == "/not-allowed":
                denied_path_hits.append(self.path)
                self.send_response(200)
                self.end_headers()
            elif self.path == "/popup":
                target = f"http://127.0.0.1:{denied.server_port}/popup-hit"
                body = f'<h1>Popup demo</h1><script>window.open("{target}", "_blank")</script>'.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/":
                body = (demo / "index.html").read_bytes().replace(
                    b"</main>", b'<a href="/popup">Local next</a></main>'
                )
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                super().do_GET()

        def log_message(self, *_):
            pass

    source = _Server(("127.0.0.1", 0), DemoHandler)
    servers = [source, denied]
    threads = [Thread(target=server.serve_forever, daemon=True) for server in servers]
    for thread in threads:
        thread.start()
    captured_proxies = []

    class CaptureProxy(mcp_observer._GuardedProxy):
        def __init__(self, profile):
            super().__init__(profile)
            captured_proxies.append(self)

    monkeypatch.setattr(mcp_observer, "_GuardedProxy", CaptureProxy)
    origin = f"http://127.0.0.1:{source.server_port}"
    profile = WebProfile(
        id="mcp-demo",
        base_url=origin,
        allowed_origins=[origin],
        allowed_paths=["/", "/redirect", "/popup"],
    )
    try:
        demo_page = asyncio.run(observe_page(profile, "/"))
        assert any(item.role == "heading" and item.name == "TestForge web demo" for item in demo_page.elements)
        assert any(item.role == "searchbox" and item.name == "Search" for item in demo_page.elements)
        assert [(item.name, item.path) for item in demo_page.links] == [("Local next", "/popup")]

        asyncio.run(observe_page(profile, "/redirect"))
        assert denied_path_hits == []
        assert captured_proxies[-1].denied_requests >= 1

        asyncio.run(observe_page(profile, "/popup"))
        assert denied_popup_hits == []
        assert captured_proxies[-1].denied_requests >= 1
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
        for thread in threads:
            thread.join(timeout=2)
