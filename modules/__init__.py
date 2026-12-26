"""Features of the add-on. Each sub-package registers its own operators.

- utilities/  Manage Utilities (tree modal), DNMT Boolean, Toggle Utils, Mirror Object
- view/       Focus and its frame
- mods/       Bevels and Print Offset
- visual/     Silhouette and Non-Manifold edges
"""


def _features():
    # imported here, not at module level: core.preferences imports parts of modules
    from . import utilities, view, visual
    from . import mods
    return (view, utilities, mods, visual)


def register():
    for feature in _features():
        feature.register()


def unregister():
    for feature in reversed(_features()):
        feature.unregister()
