"""Edit Mode tools: Smart Edge, Align, Symmetrize, Custom Bridge, Loop Curve; test operators in dev/."""

INFO = {"name": "DNMT Mesh", "description": "Edit Mode tools: Smart Edge, Align, Symmetrize, Set Length"}


def panels():
    from . import panel
    return panel.CLASSES


def register():
    import bpy
    from . import props, operators, loop_curve, dev
    for module in (props, operators, loop_curve, dev):
        module.register()
    for cls in panels():
        bpy.utils.register_class(cls)


def unregister():
    import bpy
    from . import props, operators, loop_curve, dev
    for cls in reversed(panels()):
        bpy.utils.unregister_class(cls)
    for module in reversed((props, operators, loop_curve, dev)):
        module.unregister()
