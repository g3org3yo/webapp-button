# Webapp Button — Hermes desktop plugin

[![release](https://img.shields.io/github/v/release/g3org3yo/webapp-button?label=download)](https://github.com/g3org3yo/webapp-button/releases/latest)

One-click access to the **Hermes Webapp** (or standalone Dashboard) from the Hermes Desktop app — resolves the configured Webapp URL, checks read-only `/api/status` liveness, and opens it in your default browser **already signed in**, via a one-use launch ticket minted by the backend (the same handoff `hermes webapp` prints).

**[Install in Hermes](hermes://plugin/install?repo=g3org3yo/webapp-button)** — or paste the link below into a chat / browser address bar on the machine running Hermes Desktop:

```
hermes://plugin/install?repo=g3org3yo/webapp-button
```

## What it gives you

- **Statusbar chip "Webapp"** — live status dot (green: online · red: offline). Clicking it opens the Webapp / Dashboard in your default browser via `ctx.os.openExternal(url)`, signed in automatically through a one-use launch ticket (`GET /api/plugins/webapp-button/launch-url`); falls back to the plain URL when ticket minting is unavailable.
- **Sidebar row "Webapp"** (`/webapp`) — displays live liveness status, mode (`webapp`, `dashboard`, or `custom`), resolved URL, **Open Webapp in Browser**, **Copy URL**, **Web Access Settings** (`ctx.runAction('nav.settings')`), and an optional auto-open toggle.
- **No host credentials, no private core imports** — reads configuration strictly through the public `hermes_cli.config.load_config_readonly()` API, probes the unauthenticated `/api/status` endpoint, and never touches gateway control sockets. Auto sign-in mints the host's own one-use launch ticket directly in its ticket store (`app.state.webapp_window_tickets`, the same handoff `hermes webapp` prints), stamping the live session credential's SHA-256 generation read from the already-loaded web server module — no `hermes_cli` imports beyond stdlib-visible module attributes, nothing leaves the server but the opaque ticket. On hosts without the ticket store (Hermes core < 1.0.1) the button falls back to plain navigation and the normal sign-in screen.

## Migrating from `dashboard-button`

`webapp-button` replaces the earlier `dashboard-button` plugin ID (`v1.0.x`–`v1.1.x`):

1. Install `webapp-button`: `hermes plugins install g3org3yo/webapp-button --enable` (and optionally remove the old `dashboard-button` directory from `~/.hermes/plugins/dashboard-button` / `desktop-plugins/dashboard-button`).
2. **Preferences migration**:
   - Desktop `autoOpen` stored in `localStorage` under `hermes.plugin.dashboard-button.autoOpen` is migrated automatically to `hermes.plugin.webapp-button.autoOpen` on first load.
   - Any `plugins.entries.dashboard-button.settings` (`webapp_url`, `probe_timeout_ms`) in `config.yaml` is read automatically as a fallback if `plugins.entries.webapp-button.settings` is not set yet.

## Requirements

- Hermes **desktop** `>= 0.21.2` (earlier 0.20.x builds fail to load *any* on-disk desktop plugin; see below). Automatic sign-in via the one-use launch ticket needs Hermes core `>= 1.0.1`; older cores open the Webapp with the normal sign-in screen.
- Either:
  - Hermes **Webapp** enabled (`webapp.enabled: true` in `config.yaml` or via **Settings → Web Access**),
  - standalone `hermes dashboard` running, or
  - an explicit `webapp_url` configured in plugin settings (`plugins.entries.webapp-button.settings.webapp_url`).

### Why 0.21.2 and not 0.20.x

On 0.20.x the app captured the plugin-SDK namespaces at module scope, before the module defining them had run, so the app's **own** plugin loader threw `Cannot convert undefined or null to object` and every desktop plugin showed `failed` — before any plugin code ran. That is fixed upstream (commit `6c3d4a4af70`), first shipped in **0.21.2**, so this plugin requires `>= 0.21.2`.

### Why Webapp opens in the browser instead of an iframe

Hermes Webapp enforces `Content-Security-Policy: frame-ancestors 'none'`, so browsers and Electron refuse to embed it in an `<iframe>`. Webapp Button opens the Webapp URL in your browser using ordinary navigation, carrying a one-use launch ticket so authentication completes automatically — no manual sign-in screen, even when Webapp auth is enabled.

## Install

1. Click the install link above (opens Hermes Desktop with a confirmation dialog), or in the app: **Settings → Plugins → Install from Git** and paste `g3org3yo/webapp-button` — or from a terminal:

   ```bash
   hermes plugins install g3org3yo/webapp-button --enable
   ```
2. **Turn the desktop half on**: **Settings → Plugins → Desktop plugins** → enable *webapp-button* (**Webapp Button**).
3. The **Webapp** sidebar row and **Webapp** statusbar chip appear immediately.

To replace an existing install: `hermes://plugin/install?repo=g3org3yo/webapp-button&force=1`.

## Configuration (`config_schema`)

Optional settings under `plugins.entries.webapp-button.settings` in `config.yaml`:

- `webapp_url` (string, default `""`): explicit `http://` or `https://` Webapp/Dashboard URL override (e.g. a Tailscale Serve or reverse-proxy URL). Credentials and fragments are stripped.
- `probe_timeout_ms` (int, default `1500`): timeout in milliseconds (`300`–`5000`) for the read-only `/api/status` liveness probe.

## Layout

```
plugin.yaml              manifest (id: webapp-button, version, requires_hermes, config_schema)
__init__.py              agent half — intentionally empty, registers nothing
dashboard/manifest.json  hidden dashboard manifest mounting plugin_api.py
dashboard/plugin_api.py  read-only GET /status + GET /launch-url routes (public imports only, no credentials)
desktop/plugin.js        desktop half: "Webapp" sidebar launcher + "Webapp" statusbar chip
companion/               optional Windows auto-start watchdog for standalone `hermes dashboard`
tests/                   unit tests for URL sanitization, config resolution, and security invariants
```

## License

MIT — see [LICENSE](LICENSE).
