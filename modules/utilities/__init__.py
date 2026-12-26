"""Utilities: Manage Utilities modal (manage_utils, utility_tree, utility_highlight),
DNMT Boolean (bools), node modifiers (nodes), toggle / parenting operators (operators)."""


def register():
    from . import auto_move, bools, detach, mirror, nodes, operators
    operators.register()
    bools.register()
    nodes.register()
    detach.register()
    auto_move.register()
    mirror.register()


def unregister():
    from . import auto_move, bools, detach, mirror, nodes, operators
    mirror.unregister()
    auto_move.unregister()
    detach.unregister()
    nodes.unregister()
    bools.unregister()
    operators.unregister()
