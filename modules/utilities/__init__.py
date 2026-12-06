"""Utilities: Manage Utilities modal (manage_utils, utility_tree, utility_highlight),
DNMT Boolean (bools), toggle / parenting operators (operators)."""


def register():
    from . import bools, detach, operators
    operators.register()
    bools.register()
    detach.register()


def unregister():
    from . import bools, detach, operators
    detach.unregister()
    bools.unregister()
    operators.unregister()
