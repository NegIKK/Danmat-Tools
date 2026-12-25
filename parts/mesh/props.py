"""Scene settings of the mesh tools: ``scene.dnmt_mesh``."""

import bpy

from ...libs import moved_props

MOVED = ("set_length_ignore_wire_bbox",)


class DNMTMeshProps(bpy.types.PropertyGroup):
    set_length_ignore_wire_bbox: bpy.props.BoolProperty(
        name="Ignore Wire/Bounds Objects",
        description=("Set Length: do not snap to objects displayed as Wire or Bounds "
                     "and do not let them block snapped points"),
        default=False)  # type: ignore


@bpy.app.handlers.persistent
def _loaded(*_args):
    moved_props.adopt("dnmt_mesh", MOVED)


def _adopt_now():
    """bpy.data is locked while Blender starts with the add-on on."""
    _loaded()


def register():
    bpy.utils.register_class(DNMTMeshProps)
    bpy.types.Scene.dnmt_mesh = bpy.props.PointerProperty(type=DNMTMeshProps)
    bpy.app.handlers.load_post.append(_loaded)
    bpy.app.timers.register(_adopt_now, first_interval=0.0)


def unregister():
    if bpy.app.timers.is_registered(_adopt_now):
        bpy.app.timers.unregister(_adopt_now)
    bpy.app.handlers.load_post.remove(_loaded)
    del bpy.types.Scene.dnmt_mesh
    bpy.utils.unregister_class(DNMTMeshProps)
