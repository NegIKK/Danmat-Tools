"""Bake: _low / _high rename, bake group selection and the bake groups browser."""

INFO = {"name": "DNMT Bake", "description": "Names and groups of high and low poly objects for baking"}


def panels():
    from . import panel
    return panel.CLASSES


def register():
    import bpy
    from . import props, operators, bake_groups
    for module in (props, operators, bake_groups):
        module.register()
    for cls in panels():
        bpy.utils.register_class(cls)


def unregister():
    import bpy
    from . import props, operators, bake_groups
    for cls in reversed(panels()):
        bpy.utils.unregister_class(cls)
    for module in reversed((props, operators, bake_groups)):
        module.unregister()
