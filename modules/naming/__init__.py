"""Naming: _low / _high rename, bake group selection and the bake groups browser."""


def register():
    from . import bake_groups, operators
    operators.register()
    bake_groups.register()


def unregister():
    from . import bake_groups, operators
    bake_groups.unregister()
    operators.unregister()
