#!/usr/bin/env python3
"""Make a stand-alone add-on (extension folder) of a part: parts/<name> + the shared code it uses.

    python3 tools/build_part.py bake <folder>        -> <folder>/dnmt_bake/

Same layout as here, so the relative imports stay. The HUD asks core.preferences for the user's
look; the stand-alone copy has a stub there and draws with the defaults.
"""

import ast
import pathlib
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SHARED = ("libs/dnmt_draw", "libs/hud", "libs/__init__.py", "libs/orientation.py", "libs/moved_props.py",
          "core/__init__.py", "core/config_visual.py", "LICENSE", "parts/__init__.py")
ASSETS = ("dnmt_symbols.ttf", "hud_jetbrains_mono.ttf", "LICENSE-hud-fonts-OFL.txt", "LICENSE-nerd-fonts.txt")
VERSION = (0, 1, 0)

INIT = '''bl_info = {{
    "name": {name!r},
    "description": {description!r},
    "author": "Daniel Matus",
    "version": {version},
    "blender": (5, 1, 0),
    "location": "View3D > N-Panel > DNMT",
    "category": "Object",
}}

from . import libs, parts


def register():
    parts.register()


def unregister():
    parts.unregister()
    libs.release_gpu()
'''
MANIFEST = '''schema_version = "1.0.0"
id = "{id}"
version = "{version}"
name = "{name}"
tagline = "{description}"
maintainer = "Daniel Matus"
type = "add-on"
blender_version_min = "5.1.0"
license = ["SPDX:GPL-3.0-or-later"]
'''
STUB = '''"""The stand-alone add-on has no preferences of DNMTools: every caller falls back to its defaults."""


def get_prefs():
    return None


def highlight_lift():
    return 0.0
'''


def info(part):
    tree = ast.parse((ROOT / "parts" / part / "__init__.py").read_text(encoding="utf-8"))
    return next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == "INFO")


def build(part, folder):
    target = pathlib.Path(folder) / f"dnmt_{part}"
    if target.exists():
        raise SystemExit(f"{target} is there already")
    skip = shutil.ignore_patterns("__pycache__", "*.pyc")
    for item in SHARED + (f"parts/{part}",) + tuple("assets/" + a for a in ASSETS):
        source, copy = ROOT / item, target / item
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, copy, ignore=skip) if source.is_dir() else shutil.copy2(source, copy)
    values = dict(info(part), id=f"dnmt_{part}")
    (target / "__init__.py").write_text(INIT.format(version=VERSION, **values), encoding="utf-8")
    (target / "blender_manifest.toml").write_text(MANIFEST.format(version=".".join(map(str, VERSION)), **values), encoding="utf-8")
    (target / "core/preferences.py").write_text(STUB, encoding="utf-8")
    return target


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    print(build(sys.argv[1], sys.argv[2]))
