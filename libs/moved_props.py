"""Scene settings that moved from ``scene.danmat_tools_props`` to a property group of their own."""

import bpy

OLD = "danmat_tools_props"


def adopt(group, names):
    """Copy the values stored in older files into ``scene.<group>`` where they are not set yet."""
    for scene in bpy.data.scenes:
        try:
            stored = scene.bl_system_properties_get()
            stored = stored.get(OLD) if stored is not None else None
        except (AttributeError, TypeError):
            return
        if stored is None or scene.library is not None:
            continue
        target = getattr(scene, group)
        for name in names:
            if name in stored and not target.is_property_set(name):
                try:
                    setattr(target, name, stored[name])
                except TypeError:                       # Blender 5 keeps a boolean as a number
                    setattr(target, name, bool(stored[name]))
