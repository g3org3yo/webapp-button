"""Webapp Button (package id: webapp-button) — backend routes.

Mounted by the Hermes server at ``/api/plugins/webapp-button/`` and called
from ``desktop/plugin.js`` via ``ctx.rest(...)``.

Security & isolation model
--------------------------
* Uses only public Hermes configuration APIs (``hermes_cli.config``).
* Mints one-use Webapp launch tickets through the public ``web_routers.webapp``
  helpers (the same handoff ``hermes webapp`` prints), so the opened browser
  signs in automatically; never touches host credentials or control sockets.
* Performs only a read-only ``GET /api/status`` liveness probe against the
  resolved local/configured Webapp or Dashboard endpoint and returns an ordinary
  navigation URL.

Routes
------
GET /status     -> {ok, up, state, mode, url, enabled, reason}
GET /launch-url -> {url, launch_url}
"""

from __future__ import annotations

import ipaddress
import json
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit

from fastapi import APIRouter, Request

router = APIRouter()

DEFAULT_WEBAPP_HOST = "127.0.0.1"
DEFAULT_WEBAPP_PORT = 9120
DEFAULT_DASHBOARD_HOST = "127.0.0.1"
DEFAULT_DASHBOARD_PORT = 9119
DEFAULT_PROBE_TIMEOUT_MS = 1500
MIN_PROBE_TIMEOUT_MS = 300
MAX_PROBE_TIMEOUT_MS = 5000
_WILDCARD_HOSTS = {"", "0.0.0.0", "::", "[::]"}


def _read_config() -> Dict[str, Any]:
    """Read Hermes config using the public read-only config API."""
    try:
        from hermes_cli.config import load_config_readonly

        cfg = load_config_readonly()
        return cfg if isinstance(cfg, dict) else {}
    except Exception:
        return {}


def _plugin_settings(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Read plugin settings with fallback from legacy ``dashboard-button``."""
    plugins = cfg.get("plugins")
    if not isinstance(plugins, dict):
        return {}
    entries = plugins.get("entries")
    if not isinstance(entries, dict):
        return {}
    for plugin_id in ("webapp-button", "dashboard-button"):
        entry = entries.get(plugin_id)
        if isinstance(entry, dict) and isinstance(entry.get("settings"), dict):
            return entry["settings"]
    return {}


def _format_host_for_url(host: str) -> str:
    clean = host.strip()
    if clean.startswith("[") and clean.endswith("]"):
        clean = clean[1:-1]
    if clean in _WILDCARD_HOSTS:
        return "127.0.0.1"
    try:
        addr = ipaddress.ip_address(clean)
        if addr.version == 6:
            return f"[{clean}]"
    except ValueError:
        pass
    return clean


def _normalize_port(value: Any, default: int) -> int:
    try:
        port = int(value)
        if 1 <= port <= 65535:
            return port
    except (TypeError, ValueError):
        pass
    return default


def _clamp_timeout_seconds(value: Any) -> float:
    try:
        ms = int(value)
    except (TypeError, ValueError):
        ms = DEFAULT_PROBE_TIMEOUT_MS
    ms = max(MIN_PROBE_TIMEOUT_MS, min(MAX_PROBE_TIMEOUT_MS, ms))
    return ms / 1000.0


def sanitize_http_url(raw: Any) -> str:
    """Return a clean http(s) URL without credentials, query tokens, or fragments."""
    if not isinstance(raw, str):
        return ""
    candidate = raw.strip()
    if not candidate:
        return ""
    try:
        parts = urlsplit(candidate)
    except ValueError:
        return ""
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        return ""
    if not parts.hostname or parts.username or parts.password:
        return ""
    host_fmt = _format_host_for_url(parts.hostname)
    try:
        port = parts.port
    except ValueError:
        return ""
    netloc = f"{host_fmt}:{port}" if port is not None else host_fmt
    path = parts.path or "/"
    return urlunsplit((scheme, netloc, path, "", ""))


def _build_local_origin(host: Any, port: Any, default_host: str, default_port: int) -> str:
    host_str = str(host).strip() if isinstance(host, str) and host.strip() else default_host
    dial_host = _format_host_for_url(host_str)
    dial_port = _normalize_port(port, default_port)
    return f"http://{dial_host}:{dial_port}"


def _probe_status_endpoint(base_url: str, timeout_s: float) -> Tuple[bool, str]:
    """Read-only GET ``/api/status`` probe with no credentials or redirects."""
    clean = sanitize_http_url(base_url)
    if not clean:
        return False, "Invalid URL"
    parts = urlsplit(clean)
    status_url = urlunsplit((parts.scheme, parts.netloc, "/api/status", "", ""))
    req = urllib.request.Request(
        status_url,
        method="GET",
        headers={"Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            if resp.status != 200:
                return False, f"HTTP {resp.status}"
            body = resp.read(16384).decode("utf-8", errors="replace")
            data = json.loads(body)
            if isinstance(data, dict):
                return True, ""
            return False, "Unexpected /api/status response"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except Exception as exc:
        return False, str(exc)


def resolve_targets(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Resolve ordinary Webapp / Dashboard URLs and probe targets from config."""
    settings = _plugin_settings(cfg)
    timeout_s = _clamp_timeout_seconds(settings.get("probe_timeout_ms"))
    custom_url = sanitize_http_url(settings.get("webapp_url"))

    raw_webapp = cfg.get("webapp")
    webapp_cfg: Dict[str, Any] = raw_webapp if isinstance(raw_webapp, dict) else {}
    webapp_enabled = webapp_cfg.get("enabled") is True
    webapp_local = _build_local_origin(
        webapp_cfg.get("host"),
        webapp_cfg.get("port"),
        DEFAULT_WEBAPP_HOST,
        DEFAULT_WEBAPP_PORT,
    )
    webapp_public = sanitize_http_url(webapp_cfg.get("public_url"))
    webapp_url = webapp_public or f"{webapp_local}/"

    raw_dash = cfg.get("dashboard")
    dash_cfg: Dict[str, Any] = raw_dash if isinstance(raw_dash, dict) else {}
    dash_local = _build_local_origin(
        dash_cfg.get("host"),
        dash_cfg.get("port"),
        DEFAULT_DASHBOARD_HOST,
        DEFAULT_DASHBOARD_PORT,
    )
    dash_public = sanitize_http_url(dash_cfg.get("public_url"))
    dash_url = dash_public or f"{dash_local}/"

    return {
        "timeout_s": timeout_s,
        "custom_url": custom_url,
        "webapp_enabled": webapp_enabled,
        "webapp_local": webapp_local,
        "webapp_url": webapp_url,
        "dash_local": dash_local,
        "dash_url": dash_url,
    }


def compute_status(
    cfg: Optional[Dict[str, Any]] = None,
    probe_fn=_probe_status_endpoint,
) -> Dict[str, Any]:
    """Compute ordinary-navigation Webapp/Dashboard status without host secrets."""
    resolved_cfg = cfg if cfg is not None else _read_config()
    targets = resolve_targets(resolved_cfg)
    timeout_s = targets["timeout_s"]

    if targets["custom_url"]:
        up, err = probe_fn(targets["custom_url"], timeout_s)
        return {
            "ok": True,
            "up": up,
            "state": "serving" if up else "off",
            "mode": "custom",
            "url": targets["custom_url"],
            "enabled": True,
            "reason": "" if up else (err or "Configured Webapp URL did not respond on /api/status."),
        }

    webapp_reason = ""
    if targets["webapp_enabled"]:
        up, err = probe_fn(targets["webapp_local"], timeout_s)
        if not up and targets["webapp_url"] != f"{targets['webapp_local']}/":
            up, err = probe_fn(targets["webapp_url"], timeout_s)
        if up:
            return {
                "ok": True,
                "up": True,
                "state": "serving",
                "mode": "webapp",
                "url": targets["webapp_url"],
                "enabled": True,
                "reason": "",
            }
        webapp_reason = err or "Webapp listener is not responding yet."

    # Check standalone `hermes dashboard` on its ordinary local/configured endpoint
    dash_up, dash_err = probe_fn(targets["dash_local"], timeout_s)
    if dash_up:
        return {
            "ok": True,
            "up": True,
            "state": "serving",
            "mode": "dashboard",
            "url": targets["dash_url"],
            "enabled": targets["webapp_enabled"],
            "reason": "",
        }

    if targets["webapp_enabled"]:
        return {
            "ok": True,
            "up": False,
            "state": "off",
            "mode": "webapp",
            "url": targets["webapp_url"],
            "enabled": True,
            "reason": webapp_reason or dash_err or "Webapp is enabled but not responding yet.",
        }

    return {
        "ok": True,
        "up": False,
        "state": "off",
        "mode": "webapp",
        "url": targets["webapp_url"],
        "enabled": False,
        "reason": "Webapp is disabled in config.yaml (enable Web Access in Settings, or start `hermes dashboard`).",
    }


@router.get("/status")
def status() -> Dict[str, Any]:
    return compute_status()


@router.get("/launch-url")
def launch_url(request: Request) -> Dict[str, Any]:
    """One-use signed launch URL for the resolved Webapp/Dashboard origin.

    Mints the same handoff ticket ``hermes webapp`` prints, so opening the
    returned URL signs the browser in automatically instead of showing the
    "Sign in to Hermes" screen. Falls back to the plain URL when ticket
    minting is unavailable (e.g. non-private surface).
    """
    st = compute_status()
    plain = st.get("url") or ""
    result: Dict[str, Any] = {"url": plain, "launch_url": plain}
    if not st.get("up") or not plain:
        return result
    try:
        from hermes_cli.web_routers.webapp import launch_link, mint_printed_launch_ticket

        parts = urlsplit(plain)
        origin = f"{parts.scheme}://{parts.netloc}"
        result["launch_url"] = launch_link(origin, mint_printed_launch_ticket(request.app.state))
    except Exception:
        pass  # keep the plain URL
    return result
