"""Unit tests for Webapp Button v1.3.0 (security, config resolution, and migration)."""

from __future__ import annotations

import ast
import importlib.util
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_API_PATH = ROOT / "dashboard" / "plugin_api.py"
DESKTOP_JS_PATH = ROOT / "desktop" / "plugin.js"


def _load_plugin_api():
    spec = importlib.util.spec_from_file_location("webapp_button_plugin_api", PLUGIN_API_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestWebappButton(unittest.TestCase):
    def test_no_private_core_imports_or_credential_apis(self):
        src = PLUGIN_API_PATH.read_text(encoding="utf-8")
        tree = ast.parse(src)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)

        forbidden = {
            "hermes_cli.gateway_client",
            "gateway.host_rendezvous",
            "hermes_cli.web_routers.webapp",
            "hermes_cli.profiles",
            "hermes_cli.url_utils",
        }
        self.assertTrue(
            imported.isdisjoint(forbidden),
            f"Forbidden private imports found: {imported & forbidden}",
        )
        for forbidden_token in (
            "private_control_query",
            "read_token",
            "window-ticket",
            "X-Hermes-Session-Token",
            "webapp-launch",
        ):
            self.assertNotIn(forbidden_token, src)

        js_src = DESKTOP_JS_PATH.read_text(encoding="utf-8")
        self.assertNotIn("/link", js_src)
        self.assertNotIn("sign-in ticket", js_src.lower())
        self.assertIn("LEGACY_ID = 'dashboard-button'", js_src)
        self.assertIn("LEGACY_AUTO_OPEN_KEY", js_src)
        self.assertIn("runActionFn('nav.settings')", js_src)

    def test_sanitize_http_url_strips_tokens_and_rejects_unsafe(self):
        api = _load_plugin_api()
        self.assertEqual(
            api.sanitize_http_url("https://example.ts.net/app?token=abc#ticket=xyz"),
            "https://example.ts.net/app",
        )
        self.assertEqual(api.sanitize_http_url("http://127.0.0.1:9120"), "http://127.0.0.1:9120/")
        self.assertEqual(api.sanitize_http_url("http://[::1]:9120/ui"), "http://[::1]:9120/ui")
        self.assertEqual(api.sanitize_http_url("javascript:alert(1)"), "")
        self.assertEqual(api.sanitize_http_url("file:///etc/passwd"), "")
        self.assertEqual(api.sanitize_http_url("http://user:pass@127.0.0.1:9120/"), "")

    def test_compute_status_webapp_enabled_and_serving(self):
        api = _load_plugin_api()
        cfg = {
            "webapp": {
                "enabled": True,
                "host": "0.0.0.0",
                "port": 9120,
                "public_url": "https://hermes.example.ts.net",
            }
        }
        calls = []

        def fake_probe(url, timeout_s):
            calls.append((url, timeout_s))
            return True, ""

        res = api.compute_status(cfg=cfg, probe_fn=fake_probe)
        self.assertTrue(res["ok"])
        self.assertTrue(res["up"])
        self.assertEqual(res["state"], "serving")
        self.assertEqual(res["mode"], "webapp")
        self.assertEqual(res["url"], "https://hermes.example.ts.net/")
        self.assertTrue(res["enabled"])
        self.assertEqual(calls[0][0], "http://127.0.0.1:9120")

    def test_compute_status_falls_back_to_standalone_dashboard(self):
        api = _load_plugin_api()
        cfg = {
            "webapp": {"enabled": False},
            "dashboard": {"host": "127.0.0.1", "port": 9119},
        }

        def fake_probe(url, _timeout):
            return (url == "http://127.0.0.1:9119"), ""

        res = api.compute_status(cfg=cfg, probe_fn=fake_probe)
        self.assertTrue(res["up"])
        self.assertEqual(res["mode"], "dashboard")
        self.assertEqual(res["url"], "http://127.0.0.1:9119/")
        self.assertFalse(res["enabled"])

    def test_compute_status_custom_url_and_legacy_settings_migration(self):
        api = _load_plugin_api()
        cfg = {
            "plugins": {
                "entries": {
                    "dashboard-button": {
                        "settings": {
                            "webapp_url": "https://my-hermes.local:8443/chat",
                            "probe_timeout_ms": 900,
                        }
                    }
                }
            }
        }
        seen = []

        def fake_probe(url, timeout_s):
            seen.append((url, timeout_s))
            return True, ""

        res = api.compute_status(cfg=cfg, probe_fn=fake_probe)
        self.assertTrue(res["up"])
        self.assertEqual(res["mode"], "custom")
        self.assertEqual(res["url"], "https://my-hermes.local:8443/chat")
        self.assertEqual(seen, [("https://my-hermes.local:8443/chat", 0.9)])

    def test_compute_status_off_when_disabled_and_dashboard_down(self):
        api = _load_plugin_api()
        cfg = {"webapp": {"enabled": False}}

        res = api.compute_status(cfg=cfg, probe_fn=lambda _u, _t: (False, "Connection refused"))
        self.assertTrue(res["ok"])
        self.assertFalse(res["up"])
        self.assertEqual(res["state"], "off")
        self.assertFalse(res["enabled"])
        self.assertIn("disabled", res["reason"].lower())

    def test_probe_status_endpoint_with_mocked_urlopen(self):
        api = _load_plugin_api()

        class _Resp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, _n):
                return b'{"ok": true}'

        with mock.patch("urllib.request.urlopen", return_value=_Resp()) as m_open:
            up, err = api._probe_status_endpoint("http://127.0.0.1:9120/", 1.5)
            self.assertTrue(up)
            self.assertEqual(err, "")
            req = m_open.call_args[0][0]
            self.assertEqual(req.full_url, "http://127.0.0.1:9120/api/status")
            self.assertEqual(req.get_method(), "GET")


    def test_mint_launch_ticket_uses_host_store_and_live_generation(self):
        import hashlib
        import types

        api = _load_plugin_api()

        fake_module = types.ModuleType("hermes_cli.web_server")
        fake_module._SESSION_TOKEN = "test-credential-token"
        saved = sys.modules.get("hermes_cli.web_server")
        sys.modules["hermes_cli.web_server"] = fake_module
        try:
            class _State:
                webapp_window_tickets = {}

            state = _State()
            ticket = api._mint_launch_ticket(state)
            self.assertTrue(ticket)
            entry = state.webapp_window_tickets[ticket]
            self.assertGreater(entry[0], api.time.monotonic())
            self.assertEqual(
                entry[1],
                hashlib.sha256(b"test-credential-token").hexdigest(),
            )
            self.assertFalse(entry[2])  # hand-opened link, no launcher argv check
        finally:
            if saved is None:
                sys.modules.pop("hermes_cli.web_server", None)
            else:
                sys.modules["hermes_cli.web_server"] = saved

    def test_mint_launch_ticket_falls_back_without_credential_or_store(self):
        api = _load_plugin_api()
        saved = sys.modules.get("hermes_cli.web_server")
        sys.modules.pop("hermes_cli.web_server", None)
        try:
            class _State:
                webapp_window_tickets = {}

            state = _State()
            self.assertEqual(api._mint_launch_ticket(state), "")
            self.assertEqual(state.webapp_window_tickets, {})

            class _NoStore:
                pass

            self.assertEqual(api._mint_launch_ticket(_NoStore()), "")
        finally:
            if saved is not None:
                sys.modules["hermes_cli.web_server"] = saved


if __name__ == "__main__":
    unittest.main()
