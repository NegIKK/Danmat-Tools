"""Future separate add-ons, kept in this repository until they get their own.

- bake/  _low / _high names, bake groups browser
- mesh/  Edit Mode tools: Smart Edge, Align, Symmetrize, Custom Bridge, Set Length

The rules that keep them separable (tests/parts_smoke.py checks them):
- a part imports only itself, ``libs`` and ``core.config_visual``; never another part, ui or modules;
- the rest of DNMTools imports nothing from a part, only this package, and works when a part's folder
  is gone (the pie menu asks Blender whether the operator exists).
``tools/build_part.py`` makes a stand-alone add-on of a part today.
"""

import importlib
import pkgutil


def _parts():
    names = sorted(m.name for m in pkgutil.iter_modules(__path__) if m.ispkg)
    return [importlib.import_module("." + name, __name__) for name in names]


def panels():
    """N-panel classes of every part, parents before children."""
    return [cls for part in _parts() for cls in part.panels()]


def register(category=None):
    for cls in panels():
        if category:
            cls.bl_category = category
    for part in _parts():
        part.register()


def unregister():
    for part in reversed(_parts()):
        part.unregister()
