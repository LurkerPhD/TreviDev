"""Command-line and host entry points."""
from __future__ import annotations

from trevidev.interfaces.viewer_bundles import register_bundled_renderers

register_bundled_renderers()
