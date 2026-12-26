bl_info = {
    "name": "DNMTools",
    "description": "Handy naming for bake and better modifier utilities control",
    "author": "Daniel Matus",
    "version": (0, 9, 56),
    "blender": (5, 0, 1),
    "location": "View3D > N-Panel",
    "category": "Tool (by Default)",
}

"""DNMTools. Layout:

    core/     preferences, scene properties, theme, visual defaults, update from git
    libs/     shared code (dnmt_draw, hud, main_tools, mesh_tools, bridge)
    modules/  features, Object Mode: utilities, view, mods
    parts/    future separate add-ons: bake, mesh
    ui/       N-panel and pie menu
    assets/   bundled icons and fonts (tools/build_hud_assets.py)
"""

from .core import preferences, properties, updater
from . import libs, modules, parts, ui


def register():
    properties.register()
    preferences.register()
    updater.register()
    modules.register()
    ui.register()
    parts.register(ui.category())


def unregister():  # reverse order
    parts.unregister()
    ui.unregister()
    modules.unregister()
    updater.unregister()
    preferences.unregister()
    properties.unregister()
    libs.release_gpu()
