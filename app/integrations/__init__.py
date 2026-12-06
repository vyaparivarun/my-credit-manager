"""Choose the data sources from MCM_SOURCES:

  offline  - no source checks (format checks only)
  mock     - built-in fictional test data (default for the demo)
  gateway  - HTTP to an integration gateway (MCM_GATEWAY_URL, MCM_GATEWAY_KEY, MCM_GATEWAY_LIVE)
  vendor   - direct vendor adapters (vendor_template.py, filled in during integration)
"""
from __future__ import annotations

import os

from .base import DataSources, SourceError  # noqa: F401


def get_sources(kind: str | None = None):
    src = _base_sources(kind)
    if src is not None and os.getenv("MCM_WEB_RESEARCH", "").lower() == "gemini":
        from .web_research import GeminiWebResearch, WithWebResearch
        src = WithWebResearch(src, GeminiWebResearch())
    return src


def _base_sources(kind: str | None = None):
    kind = (kind or os.getenv("MCM_SOURCES", "mock")).lower()
    if kind == "offline":
        return None
    if kind == "mock":
        from .mock import MockSources
        return MockSources()
    if kind == "gateway":
        from .gateway import GatewaySources
        return GatewaySources(os.getenv("MCM_GATEWAY_URL", ""), os.getenv("MCM_GATEWAY_KEY", ""),
                              live=os.getenv("MCM_GATEWAY_LIVE", "false").lower() == "true")
    if kind == "vendor":
        from .vendor_template import VendorSources
        return VendorSources()
    raise ValueError(f"Unknown MCM_SOURCES={kind}")
