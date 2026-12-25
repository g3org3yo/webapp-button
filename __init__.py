"""Webapp Button (package id: webapp-button) — the agent half of the plugin.

The plugin's active logic lives in two halves:
* ``dashboard/plugin_api.py`` — backend route mounted at ``/api/plugins/webapp-button/``
  to resolve the configured Webapp / Dashboard URL and check read-only liveness.
* ``desktop/plugin.js`` — desktop UI half (``Webapp`` statusbar chip + sidebar launcher)
  using ordinary browser navigation and supported host actions.
"""

__version__ = "1.4.0"


def register(ctx) -> None:  # noqa: ARG001 - loader contract, nothing to register
    """No tools, no hooks: the plugin's surface is the dashboard + desktop half."""
    return None
