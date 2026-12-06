"""Features of the add-on. Each sub-package registers its own operators.

- utilities/  Manage Utilities (tree modal), DNMT Boolean, Toggle Utils
- naming/     _low / _high rename, bake groups browser
- mesh/       Align, Symmetrize, Custom Bridge, Smart Edge
- view/       Focus and its frame
- mods/       Bevels and Print Offset
"""


def _features():
    # imported here, not at module level: core.preferences imports parts of modules
    from . import mesh, naming, utilities, view
    from . import mods
    return (view, utilities, naming, mesh, mods)


def register():
    for feature in _features():
        feature.register()


def unregister():
    for feature in reversed(_features()):
        feature.unregister()
