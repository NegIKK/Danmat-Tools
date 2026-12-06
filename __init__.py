bl_info = {
    "name": "DNMTools",
    "description": "Handy naming for bake and better modifier utilities control",
    "author": "Daniel Matus",
    "version": (0, 7, 19),
    "blender": (5, 0, 1),
    "location": "View3D > N-Panel",
    "category": "Tool (by Default)",
}

from . import properties
from . import preferences
from . import operators
from . import panels
from . import draw_3d
from . import focus_frame
from . import bake_groups
from . import mods
from . import bools
from . import hud_assets

from . import dev_operators


def register():
    properties.register()
    preferences.register()

    draw_3d.register()
    focus_frame.register()

    # preferences.apply_panel_category()

    operators.register()
    bake_groups.register()
    dev_operators.register()
    panels.register()
    mods.register()
    bools.register()

def unregister(): # Выгружается все в обратном порядке
    bools.unregister()
    hud_assets.unregister()
    mods.unregister()
    panels.unregister()
    bake_groups.unregister()
    operators.unregister()
    dev_operators.unregister()
    focus_frame.unregister()
    draw_3d.unregister()
    preferences.unregister()
    properties.unregister()


if __name__ == "__main__":
    register()
    