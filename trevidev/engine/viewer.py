"""Pure swappable visualization contract and renderer registry."""
from __future__ import annotations

import json
import re
from typing import Literal, Protocol, TypedDict

from trevidev.engine.projection import render_html as render_legacy_html

VIEWER_PAYLOAD_SCHEMA_VERSION: Literal["1.0"] = "1.0"
VIEWER_PAYLOAD_ELEMENT_ID: str = "trevidev-viewer-payload"
DEFAULT_RENDERER: str = "simple"

_RENDERER_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]*$")


class ViewerCapabilities(TypedDict):
    """Capabilities exposed by the hosting environment to the viewer."""

    mode: Literal["offline", "live"]
    can_export_delta: bool
    can_preview: bool
    can_commit: bool
    can_subscribe: bool
    can_approve_governance: bool
    can_sync_folders: bool


class ViewerPayload(TypedDict):
    """Versioned read-only payload consumed by every HTML/Webview renderer."""

    schema_version: str
    renderer: str
    capabilities: ViewerCapabilities
    report: dict[str, object]
    layout: dict[str, object] | None


class ViewerRenderer(Protocol):
    """Swappable renderer contract converting ViewerPayload v1 into HTML."""

    name: str
    description: str

    def render(self, payload: ViewerPayload) -> str:
        """Render a self-contained HTML document from a ViewerPayload."""
        ...


def offline_capabilities() -> ViewerCapabilities:
    """Return default capabilities for offline single-file HTML exports."""
    return {
        "mode": "offline",
        "can_export_delta": True,
        "can_preview": False,
        "can_commit": False,
        "can_subscribe": False,
        "can_approve_governance": False,
        "can_sync_folders": False,
    }


def live_capabilities(governance: bool = False, sync_folders: bool = False) -> ViewerCapabilities:
    """Return capabilities for a live local HTTP/SSE workbench host."""
    return {
        "mode": "live",
        "can_export_delta": True,
        "can_preview": True,
        "can_commit": True,
        "can_subscribe": True,
        "can_approve_governance": governance,
        "can_sync_folders": sync_folders,
    }


def safe_json_for_script(data: object) -> str:
    """Serialize JSON safely for inline <script type='application/json'> embedding."""
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


class _LegacyRenderer:
    """Adapter wrapping the original Phase 1 offline projection renderer."""

    name: str = "legacy"
    description: str = "Original Phase 1 flexbox-and-canvas architecture projection"

    def render(self, payload: ViewerPayload) -> str:
        return render_legacy_html(dict(payload["report"]))


from trevidev.engine.viewer_simple import SimpleViewerRenderer

_RENDERERS: dict[str, ViewerRenderer] = {}


def register_renderer(renderer: ViewerRenderer, replace: bool = False) -> None:
    """Register a swappable ViewerRenderer implementation."""
    name = renderer.name
    if not _RENDERER_NAME_RE.match(name):
        raise ValueError(f"invalid renderer name {name!r}; expected lowercase identifier")
    if name in _RENDERERS and not replace:
        raise ValueError(f"renderer {name!r} is already registered")
    _RENDERERS[name] = renderer


def available_renderers() -> tuple[str, ...]:
    """Return sorted registered renderer names."""
    return tuple(sorted(_RENDERERS))


def get_renderer(name: str | None = None) -> ViewerRenderer:
    """Resolve a registered renderer by name, defaulting to DEFAULT_RENDERER."""
    selected = DEFAULT_RENDERER if name is None else name
    if selected not in _RENDERERS:
        choices = ", ".join(available_renderers())
        raise ValueError(f"unknown viewer renderer {selected!r}; available: {choices}")
    return _RENDERERS[selected]


def build_viewer_payload(
    report: dict[str, object],
    renderer: str | None = None,
    layout: dict[str, object] | None = None,
    capabilities: ViewerCapabilities | None = None,
) -> ViewerPayload:
    """Construct a versioned ViewerPayload v1 without mutating the input report."""
    resolved = get_renderer(renderer)
    caps: ViewerCapabilities = (
        {
            "mode": capabilities["mode"],
            "can_export_delta": capabilities["can_export_delta"],
            "can_preview": capabilities["can_preview"],
            "can_commit": capabilities["can_commit"],
            "can_subscribe": capabilities["can_subscribe"],
            "can_approve_governance": capabilities["can_approve_governance"],
            "can_sync_folders": capabilities["can_sync_folders"],
        }
        if capabilities is not None
        else offline_capabilities()
    )
    return {
        "schema_version": VIEWER_PAYLOAD_SCHEMA_VERSION,
        "renderer": resolved.name,
        "capabilities": caps,
        "report": dict(report),
        "layout": dict(layout) if layout is not None else None,
    }


def render_viewer_html(
    report: dict[str, object],
    renderer: str | None = None,
    layout: dict[str, object] | None = None,
    capabilities: ViewerCapabilities | None = None,
) -> str:
    """Render HTML via the selected ViewerRenderer using ViewerPayload v1."""
    resolved = get_renderer(renderer)
    payload = build_viewer_payload(report, renderer=resolved.name, layout=layout, capabilities=capabilities)
    return resolved.render(payload)


register_renderer(_LegacyRenderer())
register_renderer(SimpleViewerRenderer())
