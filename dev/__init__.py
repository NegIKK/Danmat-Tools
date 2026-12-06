"""Development / testing: operators of the Testing panel (incl. Mirror by Axis, Set Length) and
the legacy drawing modules they still use (draw_3d, overlay_3d, viewport_helpers)."""


def register():
    from . import dev_operators, draw_3d
    draw_3d.register()
    dev_operators.register()


def unregister():
    from . import dev_operators, draw_3d
    dev_operators.unregister()
    draw_3d.unregister()
