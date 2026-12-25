"""Test operators of the mesh tools (Set Length and debug) and the drawing they use."""


def register():
    from . import dev_operators, draw_3d
    draw_3d.register()
    dev_operators.register()


def unregister():
    from . import dev_operators, draw_3d
    dev_operators.unregister()
    draw_3d.unregister()
