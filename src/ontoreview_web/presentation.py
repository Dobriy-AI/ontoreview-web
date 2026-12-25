"""Read presentation assets from the pinned engine without starting its local UI."""

import ast
from functools import cache
from importlib.resources import files


@cache
def upstream_presentation():
    # Importing ontoreview.ui would initialize its single-user session. Read only
    # the literal presentation constants, with no execution of upstream UI code.
    source = files("ontoreview").joinpath("ui.py").read_text(encoding="utf-8")
    values = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in {"CSS", "NAV", "FORMATS"}:
                    values[target.id] = ast.literal_eval(node.value)
    if not isinstance(values.get("CSS"), str) or not isinstance(values.get("NAV"), list):
        raise RuntimeError("Upstream presentation contract changed")
    return values


def brand_asset(name):
    return files("ontoreview").joinpath("ui_assets", "brand", name).read_bytes()


def navigation_icon(name):
    for key, _path, _label, paths in upstream_presentation()["NAV"]:
        if key == name:
            return (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
                'fill="none" stroke="#C9D1DB" stroke-width="1.8" '
                'stroke-linecap="round" stroke-linejoin="round">' + paths + "</svg>"
            )
    return None
