"""Host-side registration of Vite-bundled single-file third-party ViewerRenderers."""
from __future__ import annotations

from pathlib import Path

from trevidev.engine.viewer import ViewerPayload, register_renderer, safe_json_for_script

_REPO_ROOT = Path(__file__).resolve().parents[2]
_WEB_DIST_DIR = _REPO_ROOT / "web" / "dist"
_PAYLOAD_PLACEHOLDER = "__TREVIDEV_PAYLOAD_DATA__"


class BundledViewerRenderer:
    """ViewerRenderer backed by a self-contained single-file HTML bundle under web/dist/."""

    def __init__(self, name: str, description: str, bundle_path: Path) -> None:
        self.name = name
        self.description = description
        self.bundle_path = bundle_path

    def render(self, payload: ViewerPayload) -> str:
        """Embed ViewerPayload v1 safely into the prebuilt single-file HTML bundle."""
        if not self.bundle_path.is_file():
            raise RuntimeError(
                f"bundled viewer {self.name!r} is not built ({self.bundle_path}); "
                "run `npm --prefix web run build` first"
            )
        template = self.bundle_path.read_text(encoding="utf-8")
        if _PAYLOAD_PLACEHOLDER not in template:
            raise RuntimeError(f"bundle {self.bundle_path} is missing payload placeholder {_PAYLOAD_PLACEHOLDER}")
        return template.replace(_PAYLOAD_PLACEHOLDER, safe_json_for_script(payload), 1)


_BUNDLED_SPECS: tuple[tuple[str, str, str], ...] = (
    ("web", "TreviDev interactive architecture viewer", "index.html"),
)


def default_html_renderer(dist_dir: Path | None = None) -> str | None:
    """Return 'web' when the built interactive viewer bundle is available."""
    base = dist_dir if dist_dir is not None else _WEB_DIST_DIR
    return "web" if (base / "index.html").is_file() else None


def register_bundled_renderers(dist_dir: Path | None = None) -> tuple[str, ...]:
    """Register all bundled third-party ViewerRenderers into trevidev.engine.viewer."""
    base = dist_dir if dist_dir is not None else _WEB_DIST_DIR
    registered: list[str] = []
    for name, desc, filename in _BUNDLED_SPECS:
        register_renderer(BundledViewerRenderer(name=name, description=desc, bundle_path=base / filename), replace=True)
        registered.append(name)
    return tuple(registered)
