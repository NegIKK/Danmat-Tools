"""Utilities: Manage Utilities modal (manage_utils, utility_tree, utility_highlight),
DNMT Boolean (bools), toggle / parenting operators (operators)."""


def register():
    from . import bools, operators
    operators.register()
    bools.register()


def unregister():
    from . import bools, operators
    bools.unregister()
    operators.unregister()
