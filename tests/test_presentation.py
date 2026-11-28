"""The web shell consumes presentation assets from the pinned upstream package."""

import sys

from ontoreview_web.presentation import brand_asset, navigation_icon, upstream_presentation


def test_upstream_design_is_available_without_initializing_local_ui():
    assert "ontoreview.ui" not in sys.modules
    presentation = upstream_presentation()
    assert "--or-side:#0F1724" in presentation["CSS"]
    assert "or-pagehead" in presentation["CSS"]
    assert b"<svg" in brand_asset("logo-dark.svg")
    assert b"<svg" in brand_asset("favicon.svg")
    assert "<svg" in navigation_icon("build")
    assert navigation_icon("../../secret") is None
    assert "ontoreview.ui" not in sys.modules
