"""Edit Mode tools: Smart Edge, Align, Symmetrize, Custom Bridge; test operators in dev/."""

INFO = {"name": "DNMT Mesh", "description": "Edit Mode tools: Smart Edge, Align, Symmetrize, Set Length"}


def panels():
    from . import panel
    return panel.CLASSES


def register():
    import bpy
    from . import props, operators, dev
    for module in (props, operators, dev):
        module.register()
    for cls in panels():
        bpy.utils.register_class(cls)


def unregister():
    import bpy
    from . import props, operators, dev
    for cls in reversed(panels()):
        bpy.utils.unregister_class(cls)
    for module in reversed((props, operators, dev)):
        module.unregister()
