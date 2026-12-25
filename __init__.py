bl_info = {
    "name": "DNMTools",
    "description": "Handy naming for bake and better modifier utilities control",
    "author": "Daniel Matus",
    "version": (0, 9, 35),
    "blender": (5, 0, 1),
    "location": "View3D > N-Panel",
    "category": "Tool (by Default)",
}

"""DNMTools. Layout:

    core/     preferences, scene properties, theme, visual defaults
    libs/     shared code (dnmt_draw, hud, main_tools, mesh_tools, bridge)
    modules/  features: utilities, naming, mesh, view, mods
    ui/       N-panel and pie menu
    dev/      testing operators and legacy drawing
    assets/   bundled icons and fonts (tools/build_hud_assets.py)
"""

from .core import preferences, properties
from . import dev, libs, modules, ui


def register():
    properties.register()
    preferences.register()
    modules.register()
    dev.register()
    ui.register()


def unregister():  # reverse order
    ui.unregister()
    dev.unregister()
    modules.unregister()
    preferences.unregister()
    properties.unregister()
    libs.release_gpu()
